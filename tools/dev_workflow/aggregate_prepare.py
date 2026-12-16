"""Explicit operator steps for a disposable installed aggregate, over the existing test protocol."""
from __future__ import annotations

import os
from pathlib import Path
import re

from . import assets, paths
from .candidate_inputs import PEER_NAME, PEER_SHA256 as ARCHIVE, PEER_BYTES as ARCHIVE_SIZE
from .common import digest, encode, members, require, sha

PEER = "release/" + PEER_NAME
STEPS = ("configure", "profile", "review", "plan", "grant", "activate", "create", "observe")


def register(commands):
    command = commands.add_parser("prepare-aggregate", help="operator steps for a signed disposable aggregate")
    command.add_argument("--workspace", required=True)
    command.add_argument("--consent-test-fixtures", action="store_true", required=True)
    command.add_argument("--step", choices=STEPS, required=True)
    command.add_argument("--peer-archive", type=Path, help="pinned Linux JetStream archive for configure")
    command.add_argument("--output", type=Path, help="new public profile file for configure or profile")
    command.add_argument("--publication", help="exact signed publication ID for the reviewed aggregate")
    command.add_argument("--review-sha256", help="independently reviewed plan digest for grant")
    command.add_argument("--client-key", help="settled update to inspect with observe")
    command.add_argument("--effect-id", help="original effect in the selected commit")


def archive_manifest():
    result = {"schemaVersion": "latent.dev.inputs.v1", "files": [
        {"path": PEER, "sha256": ARCHIVE, "size": ARCHIVE_SIZE, "executable": False}]}
    return {**result, "identity": digest(encode(result))}


def validate(workspace, request):
    require(isinstance(request, dict) and workspace.startswith("test-") and request.get("consent") is True,
            "explicit-disposable-test-fixture-consent-required")
    step = request.get("step")
    require(step in STEPS, "unknown-aggregate-step")
    required = {"step", "consent"}
    if step == "configure":
        required.add("peer")
        require(request.get("peer") == archive_manifest()["identity"], "aggregate-peer-transfer-identity")
    if step not in ("configure", "profile"):
        required.add("publication")
        publication = request.get("publication")
        require(isinstance(publication, str) and re.fullmatch("publication:sha256:[0-9a-f]{64}", publication),
                "exact-aggregate-publication-required")
    if step == "grant":
        required.add("reviewSha256")
        sha(request.get("reviewSha256"))
    if step == "observe":
        from .node_transaction_status import validate as validate_selector
        required.update(("clientKey", "effectId"))
        validate_selector({"clientKey": request.get("clientKey"), "effectId": request.get("effectId")})
    members(request, required)
    return step


def preflight(args):
    request = {"step": args.step, "consent": args.consent_test_fixtures}
    for key, value in (("publication", args.publication), ("reviewSha256", args.review_sha256),
                       ("clientKey", args.client_key), ("effectId", args.effect_id)):
        if value is not None:
            request[key] = value
    require((args.peer_archive is not None) == (args.step == "configure"), "aggregate-configure-archive-only")
    require((args.output is not None) == (args.step in ("configure", "profile")), "aggregate-profile-output-required")
    if args.peer_archive is not None:
        request["peer"] = archive_manifest()["identity"]
    validate(args.workspace, request)
    if args.output is not None:
        target = args.output.absolute()
        with paths.directory(target.parent):
            require(not os.path.lexists(target), "new-aggregate-profile-file-required")
    if args.peer_archive is not None:
        archive = args.peer_archive.absolute()
        require(paths.digest_file(archive.parent, archive.name, ARCHIVE_SIZE) == (ARCHIVE, ARCHIVE_SIZE),
                "reviewed-aggregate-peer-archive-required")
    return request


def execute(connection, args, request):
    if args.peer_archive is not None:
        observed = assets.transfer(connection, {PEER: args.peer_archive.absolute()})
        require(observed["identity"] == request["peer"], "aggregate-peer-transfer-identity")
    result = connection.call("prepare-test", {"aggregate": request}, timeout=300)
    require(result["step"] == request["step"], "aggregate-step-mismatch")
    if args.output is not None:
        raw = encode(result["profile"])
        require(digest(raw) == result["profileSha256"], "aggregate-profile-checksum-mismatch")
        paths.write_new(args.output.absolute(), raw)
    return result
