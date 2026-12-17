"""One active build and one latest edit, followed by an explicit focused test hook."""
from pathlib import Path
import time

from tools.application_dependency_store import DependencyError

from . import build_client, state
from .common import DevError, MAX_DEPLOY_SECONDS, require


def validate_selection(workspace: str, selection: list[str]) -> None:
    require(not selection or workspace.startswith("test-"), "focused-watch-tests-require-test-workspace")
    require(len(selection) <= 128 and len(set(selection)) == len(selection), "focused-test-selection-limit")


def run(workspace: Path, connection, source: Path, tool_root: str, *, build, emit,
        editor_diagnostics: bool = False, check_session=lambda: None, test_selection: list[str] | None = None,
        executable_approval=None, measure_runtime=False, build_only=False) -> dict:
    from tools.build_process_signals import owned_cancellation
    require(source is not None, "watch-project-required")
    selection = test_selection or []
    require(type(build_only) is bool and not (build_only and (selection or measure_runtime)),
            "build-only-without-deployment-tests-required")
    validate_selection(workspace.name, selection)
    source = source.absolute()
    if executable_approval is not None:
        from . import project
        from .executable_approval import selection as approval_selection
        approval_selection(project.load(source)[0], executable_approval)
    approval = {'executable_approval': executable_approval} if executable_approval is not None else {}
    if build_only:
        approval["build_only"] = True
    last_observed, last_error = None, None
    current = state.load(workspace, "watch-deployment.json") if (workspace / "watch-deployment.json").exists() else None
    def event(name: str, **fields):
        emit({"event": name, "workspace": workspace.name, "currentDeployment": current, **fields})
    def observation():
        trusted = state.load(workspace, "trust.json") if (workspace / "trust.json").exists() else None
        selected = (build_client.selection(source, test_selection=selection) if selection
                    else build_client.selection(source))
        return selected, trusted
    with owned_cancellation() as cancellation:
        while True:
            cancellation.check()
            check_session()
            observed = connection.call("status", {})
            if observed.get("state") != "ready":
                return observed
            try:
                observed_source = observation()
                selected = observed_source[0]
                if observed_source == last_observed:
                    time.sleep(0.25)
                    continue
                # Two coherent full observations; only the latest identity is pending.
                time.sleep(0.2)
                if observation() != observed_source:
                    continue
            except (DevError, OSError, ValueError) as error:
                code = (error.code if isinstance(error, DevError)
                        else "dependency-native-lock-drift" if isinstance(error, DependencyError)
                        and str(error) == "dependency-native-lock-drift"
                        else "source-unavailable-during-edit")
                diagnostics = error.diagnostics if isinstance(error, DevError) else []
                if (code, diagnostics) != last_error:
                    event("edit-failed", phase="source", code=code, uncertain=False, diagnostics=diagnostics)
                    last_error = code, diagnostics
                time.sleep(0.25)
                continue
            last_observed, last_error = observed_source, None
            phase = "build"
            try:
                with state.lock(workspace):
                    built = build(workspace, connection, source, tool_root, selected=selected,
                                  editor_diagnostics=editor_diagnostics, **approval)
                    require(observation() == observed_source, "guest-build-superseded")
                    require(connection.call("status", {}).get("state") == "ready", "workspace-stopped-before-deployment")
                    if build_only:
                        event("built", build=built, publicationAttempted=False)
                        continue
                    phase = "deploy"
                    # Once dispatched, this mutation completes or becomes uncertain.
                    # A subsequent edit never cancels it into an automatic replay.
                    began = time.monotonic_ns()
                    deployed = connection.call("deploy", {}, timeout=MAX_DEPLOY_SECONDS + 15)
                    deploy_micros = (time.monotonic_ns() - began) // 1000
                    current = deployed
                    state.atomic(workspace, "watch-deployment.json", deployed)
                    event("deployed", build=built, deployment=deployed, deployMicros=deploy_micros)
                    if selection:
                        phase = "test"
                        arguments = {"environment": "node", "selection": selection}
                        if measure_runtime:
                            arguments["measureRuntime"] = True
                        report = connection.call("test", arguments, timeout=315)
                        event("post-deploy-tests", passed=report["passed"], report=report, rollbackPerformed=False)
                    else:
                        event("post-deploy-tests-not-selected")
            except DevError as error:
                event("build-superseded" if error.code == "guest-build-superseded" else "edit-failed",
                      phase=phase, source=selected[1], code=error.code, uncertain=error.uncertain,
                      diagnostics=error.diagnostics, rollbackPerformed=False, **error.link_fields())
                if error.uncertain:
                    raise
            time.sleep(0.25)
