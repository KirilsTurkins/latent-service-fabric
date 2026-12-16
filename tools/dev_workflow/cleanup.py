"""Linux-only removal of exact recorded development outputs, never project sources."""
from pathlib import Path

from . import paths, state
from .common import decode, digest, require


def snapshot_bound(directory: Path) -> int:
    from . import snapshot
    name = 'snapshot.json' if (directory / 'snapshot.json').exists() else 'snapshot-intent.json'
    record = state.load(directory, name)
    snapshot.validate(record)
    require(record['identity'] == 'sha256:' + directory.name, 'snapshot-owner-identity')
    return 8192 + (record['capturedInputs']['objectCount'] + 512 if 'capturedInputs' in record else 0)


def prune_snapshots(root: Path, *, incoming: str) -> None:
    from tools.native_runtime import files
    directory = root / "snapshots"
    if not directory.exists():
        return
    protected = {incoming}
    for name in ("last-deployment.json", "last-build.json", "project.json"):
        if (root / name).exists():
            value = state.load(root, name)
            protected.add(value.get("snapshot", value.get("source", value.get("receipt", {}).get("source"))))
    if (root / "operations.json").exists():
        pending = state.load(root, "operations.json")["pending"]
        if pending:
            protected.add(pending["intent"].get("source"))
    candidates = sorted(directory.iterdir(), key=lambda path: path.name)
    require(len(candidates) <= 4, "snapshot-retention-inventory-invalid")
    for path in candidates:
        if len(candidates) < 4:
            break
        if "sha256:" + path.name in protected:
            continue
        require(path.parent == directory and len(path.name) == 64 and all(c in "0123456789abcdef" for c in path.name),
                "unowned-snapshot-path")
        files.remove_tree(path, maximum=snapshot_bound(path))
        candidates = [item for item in candidates if item != path]


def legacy_failure(root: Path) -> str | None:
    """Identify a prior supervisor's private diagnostic before any removal."""
    path = root / "node-start-failure.json"
    if not path.exists() and not path.is_symlink():
        return None
    raw = paths.read(root, path.name, 262144)
    report = decode(raw)
    require(isinstance(report, dict) and set(report) == {"code", "diagnostics"}
            and isinstance(report["code"], str) and isinstance(report["diagnostics"], str)
            and len(report["diagnostics"]) <= 8192, "unrecognized-node-failure-record")
    return digest(raw)


def purge(root: Path, workspace: str, confirmation: str) -> dict:
    from tools.native_runtime import files, lifecycle
    from tools.native_runtime.layout import Layout
    from . import service
    require(workspace == confirmation, "confirm-exact-workspace-required")
    try:
        status = service.request(root, "status")
    except (FileNotFoundError, ConnectionRefusedError):
        status = state.load(root, "lifecycle.json") if (root / "lifecycle.json").exists() else {"state": "stopped"}
    require(status["state"] in {"stopped", "purged"}, "stop-and-confirm-cleanup-before-purge")
    caller = root / "transaction-caller.json"
    if (root / "operations.json").exists():
        pending = state.load(root, "operations.json")["pending"]
        require(pending is None or (pending["kind"] not in {"transaction-command", "aggregate-create"}
                and not caller.exists() and not (root / "aggregate-peer-owner.json").exists()),
                "recover-original-transaction-before-purge")
    if caller.exists() or caller.is_symlink():
        from .helper import client
        from .transaction_profile import application_client
        selected, _ = application_client(root, client(root)[0])
        require(selected.config == caller, "transaction-application-client-owner")
        caller_digest = selected.expected_config_digest
    else:
        caller_digest = None
    from . import aggregate_peer, fixture_cleanup
    # Validate every private fixture before deleting any owned runtime or build
    # state. Reject an existing foreign file or link before the first removal.
    fixtures = fixture_cleanup.plan(root)
    peer_plan = aggregate_peer.purge_plan(root)
    prior_failure = legacy_failure(root)
    snapshots = root / 'snapshots'
    snapshot_entries = list(snapshots.iterdir()) if snapshots.exists() else []
    require(len(snapshot_entries) <= 4, 'snapshot-retention-inventory-invalid')
    snapshot_maximum = sum(snapshot_bound(path) for path in snapshot_entries) + 4
    captures = root / 'captures'
    capture_entries = list(captures.iterdir()) if captures.exists() else []
    require(len(capture_entries) <= 4, 'captured-input-retention-inventory-invalid')
    if capture_entries:
        from . import assets as transfers, captured_inputs
        for path in capture_entries:
            value = transfers.manifest(state.load(path, 'transfer.json'))
            require(value.get('domain') == captured_inputs.DOMAIN and value['identity'] == 'sha256:' + path.name,
                    'captured-input-cleanup-owner')
    from . import local_service_fixture
    local_service_fixture.purge(root)
    builds = root / "builds"
    if builds.exists():
        from . import build_cache
        attempts = list(builds.iterdir())
        require(len(attempts) <= build_cache.MAX_ATTEMPTS, "build-cache-entry-limit")
        for attempt in attempts:
            require(build_cache.owner(attempt)["state"] not in {"running", "uncertain"},
                    "build-cleanup-unconfirmed-inspect-owned-workspace")
        files.remove_tree(builds, maximum=(build_cache.MAX_ENTRIES + 8) * build_cache.MAX_ATTEMPTS)
    layout = Layout.local(root / "runtime")
    installed = lifecycle.read_state(layout)
    if installed is None:
        require(not layout.prefix.exists(), "interrupted-native-install-requires-explicit-resume")
        receipt = {"state": "not-installed"}
    else:
        if installed["status"] not in {"removed", "purged"}:
            lifecycle.remove(layout)
        receipt = lifecycle.remove(layout, purge=installed["installationId"])
    if caller_digest is not None:
        require(paths.digest_file(root, caller.name, 8192)[0] == caller_digest, "transaction-application-client-changed")
        caller.unlink()
    if snapshots.exists():
        files.remove_tree(snapshots, maximum=snapshot_maximum)
    from .tool_install import purge as purge_tools
    purge_tools(root)
    assets = root / "assets"
    if assets.exists():
        files.remove_tree(assets, maximum=256)
    if captures.exists():
        files.remove_tree(captures, maximum=64)
    if (root / "test-profile-plan.json").exists():
        paths.read(root, "test-profile-plan.json")
        (root / "test-profile-plan.json").unlink()
    if (root / "test-signing").exists():
        require(root.name.startswith("test-") and (root / "test-signing-intent.json").exists(), "test-signing-owner-required")
        paths.read(root, "test-signing-intent.json")
        files.remove_tree(root / "test-signing", maximum=8192)
    removed_fixtures = fixture_cleanup.purge(root, fixtures)
    removed_fixtures.extend(aggregate_peer.purge(root, peer_plan))
    if prior_failure is not None:
        require(legacy_failure(root) == prior_failure, "node-failure-record-changed")
        (root / "node-start-failure.json").unlink()
    state.atomic(root, "lifecycle.json", {"state": "purged", "dataRetained": False, "reaped": True})
    return {"workspace": workspace, "state": "purged", "runtime": receipt, "sourceTreeRetained": True,
            "fixtureDirectoriesRemoved": removed_fixtures}
