"""Reserve a new helper workspace before a candidate can transfer or install anything."""
from __future__ import annotations

import os
from pathlib import Path

from . import state
from .common import DevError, digest, encode, identifier, members, require, sha


def check_available(name: str) -> None:
    """Read-only early check. Only reserve() can win a race to create the workspace."""
    from .helper import root_directory

    identifier(name)
    try:
        controller = root_directory(create=False)
    except FileNotFoundError:
        return
    require(not os.path.lexists(controller / name), state.CANDIDATE_CONFLICT)
    state.require_capacity(controller)


def reserve(name: str, arguments: dict) -> dict:
    from .helper import root_directory
    from tools.native_runtime.layout import Layout

    members(arguments, {"reserveWorkspace", "resume", "confirmed"})
    claim = sha(arguments["reserveWorkspace"])
    require(identifier(name).startswith("test-") and type(arguments["resume"]) is bool
            and type(arguments["confirmed"]) is bool and (not arguments["confirmed"] or arguments["resume"]),
            "explicit-disposable-workspace-reservation-required")
    controller = root_directory(create=not arguments["confirmed"])
    root = state.reserve(controller, name, claim, resume=arguments["resume"], confirmed=arguments["confirmed"])
    with state.lock(root):
        # A previous setup may have transferred inputs or installed a compiler.
        # Never resume into a workspace that has begun application work or purge.
        allowed = {"owner.json", "controller.lock", "assets", "runtime", "tools", "tool-selection.json"}
        require(all(item.name in allowed for item in root.iterdir()), "candidate-workspace-already-used")
        native = Layout.local(root / "runtime")
        resume_native = os.path.lexists(native.transaction)
        require(not resume_native or arguments["resume"], "explicit-native-install-resume-required")
        return {"workspace": name, "reserved": True, "resumeNative": resume_native}


def intent(workspace: Path, config: dict, args) -> dict:
    owner = state.load(workspace, "owner.json")
    claim = digest(encode({"owner": owner, "backend": config, "port": args.port,
                           "selection": args.selection_sha256, "profile": args.guest_profile,
                           "language": args.language}))
    return {"claim": claim, "stage": "pending"}


def begin(workspace: Path, record: dict) -> None:
    require(not os.path.lexists(workspace / "backend.json")
            and not os.path.lexists(workspace / state.CANDIDATE_SETUP), "new-workspace-required-inspect-existing-status")
    state.atomic(workspace, state.CANDIDATE_SETUP, record)


def bind(workspace: Path, connection, config: dict, args) -> dict:
    """The same controller can explicitly reconcile an unanswered reservation."""
    record = intent(workspace, config, args)
    confirmed = os.path.lexists(workspace / "backend.json")
    if args.resume or config["kind"] == "wsl2":
        require(state.setup_pending(workspace) and state.load(workspace, state.CANDIDATE_SETUP) == record,
                "resume-requires-original-candidate-setup")
        if confirmed:
            require(state.load(workspace, "backend.json") == config, "candidate-backend-changed")
    else:
        begin(workspace, record)
    try:
        receipt = connection.call("install", {"reserveWorkspace": record["claim"],
                                              "resume": args.resume, "confirmed": confirmed})
    except DevError as error:
        # A concurrent controller may have won after our read-only probe.
        # An unanswered reservation must still occupy its slot.
        if (not confirmed and config["kind"] != "wsl2" and not error.uncertain
                and error.code in (state.CANDIDATE_CONFLICT, state.WORKSPACE_LIMIT)):
            state.atomic(workspace, state.CANDIDATE_SETUP, {**record, "stage": "conflict"})
        raise
    members(receipt, {"workspace", "reserved", "resumeNative"})
    require(receipt["workspace"] == workspace.name and receipt["reserved"] is True
            and type(receipt["resumeNative"]) is bool and (args.resume or not receipt["resumeNative"]),
            "candidate-workspace-reservation-unconfirmed")
    if not confirmed:
        state.atomic(workspace, "backend.json", config)
    return receipt


def observe(root: Path, arguments: dict) -> dict:
    """Return only the public identities required to restore the original terminal."""
    members(arguments, {"candidateSetup"})
    claim = sha(arguments["candidateSetup"])
    with state.lock(root, create=False):
        return observe_locked(root, claim)


def observe_locked(root: Path, claim: str) -> dict:
    """Inspect current owner, tools and installation while holding the workspace lock."""
    from . import helper, installed_runtime, tool_install

    require(root.name.startswith("test-") and state.load(root, "owner.json").get("candidateClaim") == claim,
            "original-candidate-workspace-required")
    require(not state.helper_purged(root) and not state.purge_pending(root), "workspace-retiring-or-purged")
    layout, current = helper.installation(root)
    tools, manifest = tool_install.inspect(root)
    runtime = installed_runtime.inspect(layout, current)
    runtime.require_disposable(layout)
    return {"releaseManifestSha256": runtime.manifest_sha256, "bind": runtime.node["bind"],
            "tools": tools, "compilerManifestSha256": manifest}
