"""Serialized, journaled installation and explicit retention/purge boundaries."""

from __future__ import annotations

from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import re
import secrets
import stat
import time

from . import archive, cgroups, configuration, files, transition
from .checks import current
from .common import InstallError, document, encode, execute, require
from .configuration import LOCAL, approve_compiler, load, provision, validate_layout
from .layout import Layout, node_identity
from .transition import identity as release_identity
from .verify import VerifiedRelease, development_publisher, manifest, publisher_id, publisher_policy, transaction_engine, version

UNIT = Path("/etc/systemd/system/lsf.service")
MAX_STATE = 4_194_304
RETAINED_PREFLIGHT_REFUSED = "retained-transaction-state-check-failed-original-release-still-selected"


def systemctl(*arguments: str, timeout: float = 100) -> tuple[int, bytes]:
    return execute(["/usr/bin/systemctl", "--no-ask-password", "--no-pager", *arguments],
                   timeout=timeout, maximum=32768)


def require_retired_service() -> None:
    status, output = systemctl("show", "lsf.service", "--property=MainPID", "--value")
    require(status == 0 and output.strip() == b"0", "node-process-not-stopped")
    status, output = systemctl("show", "lsf.service", "--property=ControlGroup", "--value")
    require(status == 0, "service-cgroup-observation-failed")
    cgroups.require_empty(output)


def stop_service(*, stateful: bool = False) -> None:
    started = False
    if stateful:
        status, pid = systemctl("show", "lsf.service", "--property=MainPID", "--value")
        require(status == 0 and pid.strip().isdigit(), "service-main-process-observation-failed")
        started = int(pid) != 0
    status, _output = systemctl("stop", "lsf.service")
    require(status == 0, "service-stop-failed")
    require_retired_service()
    if stateful:
        status, output = systemctl("show", "lsf.service", "--property=Result", "--property=ExecMainCode",
                                   "--property=ExecMainStatus", "--property=ExecMainStartTimestampMonotonic")
        properties = dict(line.split(b"=", 1) for line in output.splitlines() if b"=" in line)
        observed_start = properties.get(b"ExecMainStartTimestampMonotonic", b"")
        # CLD_EXITED is 1. systemd can report success for SIGTERM, so also require
        # the node's own orderly exit status once a main process has started.
        exit_code = properties.get(b"ExecMainCode")
        clean = status == 0 and properties.get(b"Result") == b"success" and observed_start.isdigit()
        if clean:
            expected = b"1" if started or int(observed_start) else b"0"
            clean = exit_code == expected and properties.get(b"ExecMainStatus") == b"0"
        require(clean, "stateful-service-shutdown-unconfirmed-recover-with-original-release")


def read_state(layout: Layout) -> dict | None:
    if not layout.state.exists():
        return None
    value = document(files.read(layout.state, MAX_STATE, owners={0, os.geteuid()}), MAX_STATE)
    require(set(value) == {"schemaVersion", "installationId", "system", "profile", "status", "currentVersion",
                           "releases", "roots", "unitSha256"}, "installed-state-members")
    require(value["schemaVersion"] == "latent.native-installation.v1" and value["system"] == layout.system
            and re.fullmatch(r"[0-9a-f]{32}", value["installationId"])
            and value["status"] in {"installed", "removing-stopped", "removed", "purged"}, "installed-state-identity")
    version(value["currentVersion"])
    require(isinstance(value["releases"], dict) and 1 <= len(value["releases"]) <= 4
            and value["currentVersion"] in value["releases"], "installed-release-history")
    for selected, release in value["releases"].items():
        require(set(release) == {"publisher", "metadata", "authentication"}
                and re.fullmatch(r"[0-9a-f]{64}", release["publisher"]),
                "installed-publisher-identity")
        manifest(release["metadata"], selected)
        policy = publisher_policy(release["authentication"]["policy"], selected, allow_candidate=True)
        development_publisher(release["metadata"], policy)
        require(policy["sourceCommit"] == release["metadata"]["sourceCommit"]
                and publisher_id(policy) == release["publisher"], "installed-attestation-identity")
    require(set(value["roots"]) == set(layout.roots()), "installed-root-inventory")
    return value


def validate_roots(layout: Layout, state: dict, identity: tuple[int, int]) -> None:
    for name, path in layout.roots().items():
        require(files.identity(path, {0, os.geteuid(), identity[0]}) == state["roots"][name],
                "installation-root-substitution")


def require_settled_installation(layout: Layout) -> None:
    require(not os.path.lexists(layout.transaction), "finish-interrupted-installation-before-running")


def require_local_start(layout: Layout, identity: tuple[int, int], *, original_after_refused_upgrade: bool = False) -> None:
    if not original_after_refused_upgrade:
        require_settled_installation(layout)
    state = read_state(layout)
    require(state is not None and state["status"] == "installed", "installed-runtime-required")
    if original_after_refused_upgrade:
        require_refused_upgrade_predecessor(layout, state, identity)


def require_refused_upgrade_predecessor(layout: Layout, state: dict, identity: tuple[int, int]) -> None:
    require(not layout.system and os.path.lexists(layout.transaction), "no-refused-rootless-upgrade")
    pending = document(files.read(layout.transaction, MAX_STATE, owners={0, os.geteuid()}), MAX_STATE)
    metadata = state["releases"][state["currentVersion"]]["metadata"]
    require(pending.get("schemaVersion") == "latent.native-transaction.v1"
            and pending.get("installationId") == state["installationId"]
            and pending.get("profile") == state["profile"]
            and pending.get("initial") is False
            and pending.get("refusedUpgradePredecessor") == release_identity(metadata),
            "no-refused-rootless-upgrade")
    verify_original_selection(layout, state, identity)


def verify_original_selection(layout: Layout, state: dict, identity: tuple[int, int]) -> None:
    original = layout.prefix / "releases" / state["currentVersion"]
    require(current(layout) == original, "refused-upgrade-original-release-is-no-longer-selected")
    validate_roots(layout, state, identity)
    archive.check_tree(original, state["releases"][state["currentVersion"]]["metadata"]["files"])


def compatible(state: dict, selected: VerifiedRelease, upgrade: bool, profile: str) -> None:
    require(state["profile"] == profile, "existing-security-profile-is-not-overwritten")
    previous = state["releases"][state["currentVersion"]]
    require(previous["publisher"] == selected.publisher, "publisher-workflow-change-needs-separate-reviewed-policy")
    old, new = previous["metadata"], selected.metadata
    if old["version"] == new["version"]:
        require(old == new, "same-version-different-content")
        return
    require(upgrade, "different-version-requires-explicit-upgrade")
    expected = release_identity(old)
    require(expected in new["compatibility"]["upgradeFrom"]
            and all(new["engine"][name] == old["engine"][name]
                    for name in ("wasmtimeVersion", "hostAbiProfile", "dynamicDependencies")),
            "unsupported-upgrade-or-downgrade-no-files-changed")
    retained = transaction_engine(old["engine"])
    if retained is not None:
        require(transaction_engine(new["engine"]) == retained,
                "retained-transaction-format-change-requires-qualified-upgrade")
    require(len(state["releases"]) < 4 or new["version"] in state["releases"], "retained-release-limit")


def installed_comparison(layout: Layout, state: dict, release: VerifiedRelease) -> dict:
    require(state["status"] in {"installed", "removed"}, "installed-or-retained-predecessor-required")
    owner = node_identity(layout)
    validate_roots(layout, state, owner)
    if state["status"] == "installed":
        require(current(layout) == layout.prefix / "releases" / state["currentVersion"],
                "current-release-link-substitution")
    else:
        require(not os.path.lexists(layout.current), "removed-installation-has-current-link")
    return transition.compare(layout, owner, state, release, UNIT)


def review(layout: Layout, release: VerifiedRelease) -> dict:
    """Authenticate first, then compare without creating even the installation lock."""
    require(layout.system == (os.geteuid() == 0), "server-requires-root-local-requires-unprivileged-user")
    with files.lock(layout.prefix / "install.lock", create=False):
        prefix_inventory(layout)
        require_settled_installation(layout)
        require(not os.path.lexists(layout.prefix / "purge.json"), "finish-interrupted-purge-before-installation")
        state = read_state(layout)
        require(state is not None, "installation-state-required")
        compatible(state, release, True, state["profile"])
        return installed_comparison(layout, state, release)


def resume_approval(layout: Layout, state: dict | None, pending: dict, release: VerifiedRelease,
                    approved: str | None) -> None:
    if pending.get("approvedCompiler") == approved:
        return
    # An earlier installer could journal an upgrade before discovering
    # the missing approval. Only complete that single absent decision.
    require("releaseManifestSha256" not in pending and pending.get("approvedCompiler") is None
            and approved == release.metadata["engine"]["compilerSha256"]
            and state is not None and pending.get("initial") is False
            and state["currentVersion"] != release.metadata["version"]
            and state["installationId"] == pending.get("installationId"),
            "resume-requires-exact-original-release-and-profile")
    comparison = installed_comparison(layout, state, release)
    require(comparison["compilerApprovalSha256"] == approved, "resume-requires-exact-original-release-and-profile")
    pending["approvedCompiler"] = approved
    pending["releaseManifestSha256"] = release.manifest_sha256
    files.replace(layout.transaction, encode(pending), 0o600)


def prefix_inventory(layout: Layout) -> None:
    allowed = {"install.lock", "run.lock", "installed.json", "transaction.json", "purge.json", "releases", "current", "staging"}
    if not layout.system:
        allowed.update(path.name for path in layout.roots().values())
    with files.directory(layout.prefix, {0, os.geteuid()}) as descriptor:
        require(set(os.listdir(descriptor)) <= allowed, "untracked-files-in-installation-prefix")


def select_current(layout: Layout, selected: str, permitted: set[str]) -> None:
    with files.directory(layout.prefix, {0, os.geteuid()}) as parent:
        try:
            metadata = os.stat("current", dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            require(stat.S_ISLNK(metadata.st_mode) and os.readlink("current", dir_fd=parent) in permitted,
                    "current-release-link-substitution")
        name = ".current-" + secrets.token_hex(16)
        os.symlink("releases/" + selected, name, dir_fd=parent)
        os.replace(name, "current", src_dir_fd=parent, dst_dir_fd=parent)
        os.fsync(parent)


def child_check(layout: Layout, identity: tuple[int, int], command: str, candidate: str | None = None,
                *, retained_state: bool = False) -> dict:
    root = layout.prefix / "releases" / version(candidate) if candidate is not None else current(layout)
    location = ["--system"] if layout.system else ["--directory", str(layout.prefix)]
    if candidate is not None:
        location += ["--candidate-version", candidate]
    if retained_state:
        location.append("--retained-state")
    status, output = execute(["/usr/bin/python3", "-I", str(root / "lsf-install.pyz"), command, *location],
                             identity=identity, timeout=75, maximum=262144, cwd=str(layout.data))
    reason = (RETAINED_PREFLIGHT_REFUSED if retained_state
              else "service-identity-" + command + "-failed-installation-unactivated")
    require(status == 0, reason)
    return document(output, 262144)


def retained_upgrade_preflight(layout: Layout, state: dict, identity: tuple[int, int],
                               selected: str, pending: dict, restore_running: bool) -> dict:
    try:
        return child_check(layout, identity, "preflight", candidate=selected, retained_state=True)
    except InstallError as error:
        if state["status"] != "installed" or str(error) != RETAINED_PREFLIGHT_REFUSED:
            raise
        if restore_running:
            verify_original_selection(layout, state, identity)
            require(files.digest(UNIT) == state["unitSha256"], "refused-upgrade-original-unit-changed")
            require_retired_service()
            child_check(layout, identity, "preflight", retained_state=True)
            status, _output = systemctl("start", "lsf.service")
            require(status == 0, "refused-upgrade-original-service-start-failed")
            child_check(layout, identity, "readiness")
            raise InstallError(RETAINED_PREFLIGHT_REFUSED + "-systemd-original-restarted") from error
        if not layout.system:
            original = state["releases"][state["currentVersion"]]["metadata"]
            pending["refusedUpgradePredecessor"] = release_identity(original)
            files.replace(layout.transaction, encode(pending), 0o600)
        raise


def install(layout: Layout, release: VerifiedRelease, *, profile: str, policy: Path | None = None,
            port: int = 50051, start: bool = False, enable: bool = False, upgrade: bool = False,
            resume: bool = False, acknowledge: bool = False, approved_compiler: str | None = None,
            expected_transition: str | None = None) -> dict:
    if "developmentTest" in release.metadata:
        development_publisher(release.metadata, release.authentication["policy"])
        require(not layout.system and profile == LOCAL and layout.prefix.parent.name.startswith("test-"),
                "development-test-artifact-requires-disposable-local-workspace")
    require(profile != LOCAL or acknowledge, "local-experimental-profile-needs-explicit-acknowledgement")
    require(layout.system or not (start or enable), "rootless-never-starts-or-enables-systemd")
    require(layout.system == (os.geteuid() == 0), "server-requires-root-local-requires-unprivileged-user")
    require(approved_compiler is None or (upgrade and approved_compiler == release.metadata["engine"]["compilerSha256"]),
            "compiler-approval-must-match-exact-upgrade-release")
    if expected_transition is not None:
        require(re.fullmatch("sha256:[0-9a-f]{64}", expected_transition)
                and os.path.lexists(layout.state), "expected-transition-requires-existing-installation-and-digest")
    controller = (os.geteuid(), os.getegid())
    files.mkdir(layout.prefix, 0o755 if layout.system else 0o700, controller, owners={0, controller[0]})
    with ExitStack() as stack:
        stack.enter_context(files.lock(layout.prefix / "install.lock"))
        if not layout.system:
            stack.enter_context(files.lock(layout.prefix / "run.lock", timeout=0))
        prefix_inventory(layout)
        require(not os.path.lexists(layout.prefix / "purge.json"), "finish-interrupted-purge-before-installation")
        state = read_state(layout)
        if state is not None and state["status"] == "purged":
            require(all(not os.path.lexists(path) for path in layout.roots().values()), "purged-installation-has-untracked-roots")
            state = None
        require(not upgrade or state is not None, "upgrade-requires-installed-predecessor")
        if state:
            require(state["status"] != "removing-stopped", "finish-interrupted-removal-before-installation")
            compatible(state, release, upgrade, profile)
        require(state is not None or expected_transition is None, "expected-transition-requires-existing-installation")
        if os.path.lexists(layout.transaction):
            pending = document(files.read(layout.transaction, MAX_STATE, owners={0, controller[0]}), MAX_STATE)
            require(resume, "interrupted-installation-repeat-exact-command-with-resume")
            require(pending.get("schemaVersion") == "latent.native-transaction.v1"
                    and pending.get("target") == release.metadata and pending.get("publisher") == release.publisher
                    and pending.get("profile") == profile
                    and pending.get("releaseManifestSha256", release.manifest_sha256) == release.manifest_sha256
                    and pending.get("expectedTransition") == expected_transition,
                    "resume-requires-exact-original-release-and-profile")
            resume_approval(layout, state, pending, release, approved_compiler)
        else:
            require(not resume, "no-interrupted-installation")
            if state is None:
                require(all(not os.path.lexists(path) for path in layout.roots().values()),
                        "refuse-adopting-untracked-configuration-or-storage")
                require(not layout.system or not os.path.lexists(UNIT), "untracked-systemd-unit")
            else:
                comparison = installed_comparison(layout, state, release)
                require(expected_transition is None or expected_transition == comparison["sha256"],
                        "reviewed-installation-transition-changed")
                configuration.check_compiler(comparison["compilerApprovalSha256"], approved_compiler)
            pending = {"schemaVersion": "latent.native-transaction.v1", "target": release.metadata,
                       "releaseManifestSha256": release.manifest_sha256, "expectedTransition": expected_transition,
                       "publisher": release.publisher, "profile": profile,
                       "approvedCompiler": approved_compiler,
                       "installationId": state["installationId"] if state else secrets.token_hex(16),
                       "initial": state is None}
            files.create(layout.transaction, encode(pending))
        identity = node_identity(layout, create=True)
        if state:
            validate_roots(layout, state, identity)
        releases = layout.prefix / "releases"
        files.mkdir(releases, 0o755 if layout.system else 0o700, controller, owners={0, controller[0]})
        selected = release.metadata["version"]
        destination = releases / selected
        if os.path.lexists(destination):
            archive.check_tree(destination, release.metadata["files"])
        else:
            staging = layout.prefix / "staging"
            if os.path.lexists(staging):
                require(resume, "untracked-staging-directory")
                files.remove_tree(staging, maximum=8192)
            files.mkdir(staging, 0o700, controller, owners={0, controller[0]})
            archive.extract(release.archive_fd, staging, release.metadata["files"])
            archive.check_tree(staging, release.metadata["files"])
            with files.directory(staging, {0, controller[0]}) as descriptor:
                os.fchmod(descriptor, 0o755 if layout.system else 0o700)
                os.fsync(descriptor)
            with files.directory(layout.prefix, {0, controller[0]}) as parent, files.directory(releases, {0, controller[0]}) as target:
                os.rename("staging", selected, src_dir_fd=parent, dst_dir_fd=target)
                os.fsync(target)
                os.fsync(parent)
        node = provision(layout, identity, profile, release.metadata, policy, port, pending["initial"], approved_compiler)
        permitted = {"releases/" + selected}
        if state:
            permitted.add("releases/" + state["currentVersion"])
            if node.get("rendererProfile") is not None:
                previous = state["releases"][state["currentVersion"]]["metadata"]
                transition.check_renderer(node, transition.describe(previous), transition.describe(release.metadata))
        preflight = child_check(layout, identity, "preflight", candidate=selected)
        restore_running = False
        if layout.system and state and state["status"] == "installed" and state["currentVersion"] != selected:
            status, _output = systemctl("is-active", "--quiet", "lsf.service")
            require(status != 0 or start, "running-service-upgrade-requires-explicit-start")
            restore_running = status == 0
            stop_service(stateful=node.get("state") is not None)
            if node.get("supplyChain", {}).get("mode") == "enforced":
                # Preserve the stopped node's existing admission lease interval.
                time.sleep(6)
        # Reinstall after removal selects an executable again, even if its
        # version is unchanged. An in-place refresh of a running installation
        # must not open the live state store for stopped-node inspection.
        if (state and node.get("state") is not None
                and (state["status"] == "removed" or state["currentVersion"] != selected)):
            preflight = retained_upgrade_preflight(layout, state, identity, selected, pending, restore_running)
        # A resumed preflight can succeed and then stop during activation.
        # Retire the earlier refusal before changing configuration or selection.
        if "refusedUpgradePredecessor" in pending:
            del pending["refusedUpgradePredecessor"]
            files.replace(layout.transaction, encode(pending), 0o600)
        unit = files.read(destination / "systemd" / "lsf.service", 16384)
        unit_sha256 = hashlib.sha256(unit).hexdigest()
        allowed_units = {state["unitSha256"]} if state and state["status"] == "installed" else set()
        if resume:
            allowed_units.add(unit_sha256)
        if layout.system:
            transition.inspect_unit(UNIT, allowed_units)
        approve_compiler(layout, identity, node, release.metadata, approved_compiler)
        select_current(layout, selected, permitted)
        if layout.system:
            actual_unit = transition.inspect_unit(UNIT, allowed_units)
            if actual_unit is not None:
                if actual_unit != unit_sha256:
                    files.replace(UNIT, unit, 0o644)
            else:
                files.create(UNIT, unit, 0o644)
            status, _output = systemctl("daemon-reload")
            require(status == 0, "systemd-daemon-reload-failed")
        installed = {
            "schemaVersion": "latent.native-installation.v1", "installationId": pending["installationId"],
            "system": layout.system, "profile": profile, "status": "installed", "currentVersion": selected,
            "releases": dict(state["releases"]) if state else {},
            "roots": {name: files.identity(path, {0, controller[0], identity[0]}) for name, path in layout.roots().items()},
            "unitSha256": unit_sha256,
        }
        installed["releases"][selected] = {"publisher": release.publisher, "metadata": release.metadata,
                                            "authentication": release.authentication}
        files.replace(layout.state, encode(installed), 0o644)
        with files.directory(layout.prefix, {0, controller[0]}) as parent:
            os.unlink("transaction.json", dir_fd=parent)
            os.fsync(parent)
        ready = None
        if start:
            status, _output = systemctl("start", "lsf.service")
            require(status == 0, "service-start-or-authenticated-readiness-failed")
            child_check(layout, identity, "readiness")
            ready = True
        if enable:
            status, _output = systemctl("enable", "lsf.service")
            require(status == 0, "service-enable-failed")
        return {"schemaVersion": "latent.native-install-result.v1", "installationId": installed["installationId"],
                "version": selected, "sourceCommit": release.metadata["sourceCommit"], "profile": profile,
                "releaseManifestSha256": release.manifest_sha256,
                "archiveSha256": "sha256:" + release.metadata["archive"]["sha256"],
                "activationReady": ready, "preflight": preflight, "experimental": True}


def prepare_state_roots(layout: Layout) -> dict:
    identity = node_identity(layout)
    with ExitStack() as stack:
        stack.enter_context(files.lock(layout.prefix / "install.lock"))
        if not layout.system:
            stack.enter_context(files.lock(layout.prefix / "run.lock", timeout=0))
        require(not os.path.lexists(layout.transaction), "finish-interrupted-installation-before-state-provisioning")
        require(not os.path.lexists(layout.prefix / "purge.json"), "finish-interrupted-purge-before-state-provisioning")
        installation = read_state(layout)
        require(installation is not None and installation["status"] == "installed", "installed-runtime-required")
        validate_roots(layout, installation, identity)
        node = load(layout, identity)
        validate_layout(layout, node, installation["profile"])
        state = node.get("state")
        require(isinstance(state, dict) and state.get("createIfMissing") is True,
                "explicit-first-state-initialization-required-in-node-configuration")
        release = installation["releases"][installation["currentVersion"]]["metadata"]
        require(transaction_engine(release["engine"]) is not None,
                "selected-release-does-not-admit-transaction-state")
        expected_release = layout.prefix / "releases" / installation["currentVersion"]
        require(current(layout) == expected_release, "current-release-link-substitution")
        archive.check_tree(expected_release, release["files"])
        checkpoint = layout.data / "state-checkpoint"
        require(state.get("checkpointRoot") == str(checkpoint), "checkpoint-root-is-outside-managed-state-layout")
        if layout.system:
            status, active = systemctl("show", "lsf.service", "--property=ActiveState", "--value")
            require(status == 0 and active.strip() == b"inactive", "state-provisioning-requires-stopped-service")
            require_retired_service()
        owners = {0, os.geteuid(), identity[0]}
        store = layout.data / "state"
        created_store = files.mkdir(store, 0o700, identity, owners=owners)
        created_checkpoint = files.mkdir(checkpoint, 0o700, identity, owners=owners)
        preflight = child_check(layout, identity, "preflight")
        return {"schemaVersion": "latent.native-state-roots.v1", "storeRoot": str(store),
                "checkpointRoot": str(checkpoint), "createdStoreRoot": created_store,
                "createdCheckpointRoot": created_checkpoint, "preflight": preflight}


def remove(layout: Layout, *, purge: str | None = None, expected_installation: str | None = None) -> dict:
    identity = node_identity(layout)
    with ExitStack() as stack:
        stack.enter_context(files.lock(layout.prefix / "install.lock"))
        if not layout.system:
            stack.enter_context(files.lock(layout.prefix / "run.lock", timeout=0))
        require(not os.path.lexists(layout.transaction), "finish-interrupted-installation-before-removal")
        prefix_inventory(layout)
        state = read_state(layout)
        require(state is not None, "installation-state-required")
        require(expected_installation is None or expected_installation == state["installationId"],
                "removal-installation-changed")
        if purge is not None:
            require(purge == state["installationId"] and state["status"] in {"removed", "purged"}, "purge-requires-removal-and-exact-installation-id")
            journal = layout.prefix / "purge.json"
            if state["status"] == "purged":
                require(all(not os.path.lexists(path) for path in layout.roots().values()), "purged-installation-has-untracked-roots")
            elif not journal.exists():
                validate_roots(layout, state, identity)
                files.create(journal, encode({"installationId": purge}))
            else:
                require(document(files.read(journal, owners={0, os.geteuid()})) == {"installationId": purge},
                        "purge-journal-mismatch")
            for name, path in layout.roots().items():
                if os.path.lexists(path):
                    require(files.identity(path, {0, os.geteuid(), identity[0]}) == state["roots"][name],
                            "installation-root-substitution")
                    files.remove_tree(path)
            state["status"] = "purged"
            files.replace(layout.state, encode(state), 0o644)
            with files.directory(layout.prefix, {0, os.geteuid()}) as parent:
                if os.path.lexists(journal):
                    require(document(files.read(journal, owners={0, os.geteuid()})) == {"installationId": purge}, "purge-journal-mismatch")
                    os.unlink("purge.json", dir_fd=parent)
                os.fsync(parent)
            return {"schemaVersion": "latent.native-removal.v1", "purged": True, "accountRetained": layout.system,
                    "installationId": state["installationId"]}
        require(not os.path.lexists(layout.prefix / "purge.json"), "finish-interrupted-purge")
        require(state["status"] != "purged", "installation-already-purged")
        validate_roots(layout, state, identity)
        if layout.system and state["status"] == "installed":
            require(files.digest(UNIT) == state["unitSha256"], "operator-modified-unit-not-removed")
            stop_service(stateful=os.path.lexists(layout.data / "state"))
            status, _output = systemctl("disable", "lsf.service")
            require(status == 0, "service-disable-failed")
        if state["status"] != "removed":
            state["status"] = "removing-stopped"
            files.replace(layout.state, encode(state), 0o644)
        if layout.system and os.path.lexists(UNIT):
            require(files.digest(UNIT) == state["unitSha256"], "operator-modified-unit-not-removed")
            with files.directory(UNIT.parent, {0}) as parent:
                os.unlink(UNIT.name, dir_fd=parent)
                os.fsync(parent)
            status, _output = systemctl("daemon-reload")
            require(status == 0, "systemd-daemon-reload-failed")
        if os.path.lexists(layout.current):
            require(current(layout) == layout.prefix / "releases" / state["currentVersion"], "current-release-link-substitution")
            with files.directory(layout.prefix, {0, os.geteuid()}) as parent:
                os.unlink("current", dir_fd=parent)
                os.fsync(parent)
        for selected, release in state["releases"].items():
            root = layout.prefix / "releases" / selected
            if os.path.lexists(root):
                archive.check_tree(root, release["metadata"]["files"], allow_missing=state["status"] == "removing-stopped")
                files.remove_tree(root, maximum=8192)
        state["status"] = "removed"
        files.replace(layout.state, encode(state), 0o644)
        return {"schemaVersion": "latent.native-removal.v1", "purged": False, "configurationAndDataRetained": True,
                "installationId": state["installationId"]}
