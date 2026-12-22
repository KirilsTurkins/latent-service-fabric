"""Source synchronization and identity-scoped cancellation of a remote build."""
import base64
from pathlib import Path
import secrets
import sys
import tempfile
import time

from . import diagnostics, project, snapshot, state
from .common import DevError, require, work_units


def selection(source: Path, *, test_selection: list[str] | None = None) -> tuple[str, str]:
    descriptor, _ = project.load(source)
    record, content = snapshot.observe(source, descriptor["inputRoots"], tuple(descriptor["exclude"]))
    if test_selection:
        from .scenarios import check_watch
        check_watch(descriptor, content, test_selection)
    return project.trust_identity(descriptor), record["identity"]


class Observer:
    def __init__(self, source: Path, expected: tuple, connection, build_id: str, unchanged=None):
        self.unchanged = unchanged
        self.source, self.expected, self.connection, self.build_id = source, expected, connection, build_id
        self.previous, self.superseded, self.cancelled = 0.0, False, False

    def check(self):
        now = time.monotonic()
        if now - self.previous < 0.5:
            return
        try:
            changed = not self.unchanged() if self.unchanged else selection(self.source) != self.expected
        except (DevError, OSError, ValueError):
            changed = True  # An intermediate editor save is not the captured source.
        self.superseded |= changed
        if self.superseded and not self.cancelled:
            result = self.connection.call("cancel-build", {"buildId": self.build_id, "reason": "superseded"}, timeout=10)
            self.cancelled = result["accepted"]
        # A captured snapshot can take longer than the polling interval. Keep a
        # gap after completion instead of rescanning on every transport callback.
        self.previous = time.monotonic()


def cancel_and_confirm(connection, selected: str) -> None:
    from tools.build_process_signals import owned_cancellation
    with owned_cancellation() as cancellation, cancellation.defer():
        try:
            connection.call("cancel-build", {"buildId": selected, "reason": "cancelled"}, timeout=10)
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                observed = connection.call("build-status", {}, timeout=5)
                if observed.get("id") == selected:
                    if observed["state"] == "reaped":
                        return
                    if observed["state"] == "uncertain":
                        break
                time.sleep(0.05)
        except (OSError, DevError):
            pass
        raise DevError("build-cleanup-unconfirmed-inspect-owned-workspace", uncertain=True)


def run(workspace: Path, connection, source: Path, tool_root: str | None, *, editor_diagnostics: bool = False,
        selected: tuple[str, str] | None = None, executable_approval=None, expected_snapshot=None, build_only=False,
        shared=None, unchanged=None, observe_identity=None) -> dict:
    # A long-running editor task needs a completed diagnostic batch even when
    # compilation fails. These markers do not authorize or retry any operation.
    if editor_diagnostics:
        print(diagnostics.BUILD_START, file=sys.stderr, flush=True)
    try:
        return _run(workspace, connection, source, tool_root, editor_diagnostics=editor_diagnostics,
                    expected_snapshot=expected_snapshot, build_only=build_only, shared=shared,
                    selected=selected, executable_approval=executable_approval, unchanged=unchanged,
                    observe_identity=observe_identity)
    finally:
        if editor_diagnostics:
            print(diagnostics.BUILD_END, file=sys.stderr, flush=True)


def synchronize(connection, source, descriptor, identity, record, content, shared):
    expected = identity, record['identity']
    arguments = {"snapshot": record, "project": descriptor, "trustedRecipe": identity,
                 "content": {name: base64.b64encode(raw).decode() for name, raw in content.items()
                             if shared is None or not project.shared_source(name)}}
    if shared is not None:
        arguments['sdk'] = shared
    if 'capturedInputs' in record:
        from . import assets, captured_inputs
        with tempfile.TemporaryDirectory(prefix='lsf-captured-transfer-') as temporary:
            sources = captured_inputs.pack(source, record['capturedInputs'], Path(temporary) / 'inputs')
            completed = assets.transfer(connection, sources, domain=captured_inputs.DOMAIN)
            arguments['captureAsset'] = completed['identity']
        require(selection(source) == expected, 'captured-inputs-changed-before-association')
    synchronized = connection.call("snapshot", arguments, timeout=120)
    sent = sum(len(content[k]) for k in arguments['content'])
    work_units('snapshot-files', len(arguments['content']), sent)
    return synchronized, sent


def _run(workspace: Path, connection, source: Path, tool_root: str | None, *, editor_diagnostics: bool,
         selected: tuple[str, str] | None, executable_approval=None, expected_snapshot=None, build_only=False,
        shared=None, unchanged=None, observe_identity=None) -> dict:
    require(source is not None, "explicit-project-required")
    source = source.absolute()
    descriptor, raw_identity = project.load(source)
    from .executable_approval import selection as approval_selection
    approval_selection(descriptor, executable_approval)
    identity = project.trust_identity(descriptor)
    require((workspace / "trust.json").exists()
            and state.load(workspace, "trust.json") == {"project": str(source), "recipe": identity},
            "workspace-recipe-trust-required")
    if tool_root is None:
        from .tool_install import selected_root
        tool_root = selected_root(workspace, descriptor)
    record, content = snapshot.observe_project(source, descriptor, raw_identity, expected_snapshot)
    expected = identity, record["identity"]
    if observe_identity is not None:
        observe_identity(*expected)
    require(selected is None or selected == expected, "guest-build-superseded")
    synchronized, sent = synchronize(connection, source, descriptor, identity, record, content, shared)
    # Build-only watch never dispatches a signing, publication or deployment
    # operation. The original signer and deploy checks still pin the exact build.
    if selected is not None and "signedTestSource" in synchronized and not build_only:
        require(synchronized["signedTestSource"] == selected[1],
                "signed-test-build-changed-use-new-workspace")
    build_id = secrets.token_hex(16)
    observer = Observer(source, expected, connection, build_id) if selected is not None else None
    if unchanged:
        observer = Observer(source, expected, connection, build_id, unchanged)
    try:
        try:
            payload = {"toolRoot": tool_root, "buildId": build_id}
            if executable_approval is not None:
                payload['executableApproval'] = executable_approval
            result = connection.call("build", payload,
                timeout=descriptor["build"]["timeoutSeconds"] + 15, check=observer.check if observer else None)
        except BaseException as error:
            if not isinstance(error, DevError) or error.uncertain:
                cancel_and_confirm(connection, build_id)
            raise
        if observer is not None:
            require(not observer.superseded and selection(source) == expected and (not unchanged or unchanged()),
                    "guest-build-superseded")
    except DevError as error:
        error.diagnostics = diagnostics.for_host(error.diagnostics, source)
        if editor_diagnostics:
            for line in diagnostics.editor_lines(error.diagnostics):
                print(line, file=sys.stderr)
        raise
    if shared is not None:
        result['transfer'] = {'sentBytes': sent,
                              'sharedBytes': synchronized['sharedBytes']}
    result["diagnostics"] = diagnostics.for_host(result.get("diagnostics", []), source)
    if editor_diagnostics:
        for line in diagnostics.editor_lines(result["diagnostics"]):
            print(line, file=sys.stderr)
    return result
