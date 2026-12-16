"""Run independent application and private operator probes on one retained node."""
from __future__ import annotations

import time

from tools.java_transaction_qualification import lifecycle, pending_controls as dispatch
from tools.java_transaction_qualification.inputs import require
from tools.phase4_client_probes import LANGUAGES, invoke


def application(shared, participant):
    saved = participant["commands"]["commit"]
    return dict(shared, COMMAND_KEY=saved["clientKey"], **saved["original"])


def check_pause(client, operation, before):
    # The operation lookup requires the exact original precondition. Do not
    # infer an operation's outcome from the current paused flag.
    reply = client.call("dispatcher", "operation", "--scope", "node", "--operation-id", operation,
                        "--expected-owner-epoch", before["ownerEpoch"], "--expected-revision", before["revision"],
                        "--original-action", "pause")
    receipt = reply["data"]["receipt"]
    after = {"ownerEpoch": before["ownerEpoch"], "revision": str(int(before["revision"]) + 1)}
    require(reply["outcomeKnown"] is True and reply["data"]["auditAcknowledgement"] is not None
            and receipt["authenticatedOperator"] == lifecycle.operator_actor()
            and receipt["actorTenant"] == lifecycle.cfg.TENANT
            and receipt["operationId"] == operation and receipt["action"] == "DISPATCHER_ACTION_PAUSE"
            and receipt["disposition"] == "STATE_OPERATION_DISPOSITION_COMMITTED"
            and receipt["beforeGeneration"] == before and receipt["afterGeneration"] == after
            and receipt["clockContinuityProven"] is True and not receipt["restoreReviewRequired"],
            "external-operation-does-not-match-original-pause")
    dispatch.durable_audit(reply["data"]["auditAcknowledgement"])
    return receipt


def controls(root, client, shared, participants, costs=None):
    for language in LANGUAGES:
        participant = participants[language]
        values = participant["observations"]
        values["pending"] = invoke(root, client, language, "pending", application(shared, participant), costs=costs)
        before = dispatch.drained_dispatcher(client)["generation"]
        operation = "external-" + language + "-pause"
        client.evidence.record(operation + "-request", {"operationId": operation, "generation": before})
        # Select the operator role only for the explicit management process.
        # Neither the application process nor its request inherits this token.
        options = dict(shared, TOKEN=lifecycle.TOKEN, CONTROL_ID=operation,
                       OWNER_EPOCH=before["ownerEpoch"], REVISION=before["revision"])
        values["management"] = invoke(root, client, language, "management", options, costs=costs)
        receipt = check_pause(client, operation, before)
        values["pauseReceipt"] = receipt["receiptId"]
        client.evidence.passed(operation, {"receipt": receipt, "application": values["pending"]})


def accepted(campaign, effects):
    require(len(effects) == 7, "external-original-effect-set")
    cutoff = min(campaign.client.deadline, time.monotonic() + 30)
    for _ in range(120):
        observed = campaign.recipient_observation()
        require(observed["mutations"] <= 7 and observed["duplicatePosts"] == 0
                and observed["lostRepliesAfterAcceptance"] == 0, "external-unexpected-recipient-activity")
        if observed["mutations"] == 7:
            break
        require(time.monotonic() < cutoff, "external-recipient-deadline")
        time.sleep(0.2)
    else:
        raise ValueError("external-effect-acceptance-incomplete")
    require(observed["posts"] == observed["retainedRecords"] == 7 and observed["originalRecords"] == 0,
            "external-original-recipient-count")
    rows = {effect: campaign.peer_record(effect) for effect in sorted(effects)}
    require({row["sequence"] for row in rows.values()} == set(range(1, 8)),
            "external-distinct-original-acceptance")
    return rows


def exercise(root, client, campaign, shared, participants, effects, costs):
    require(set(participants) == set(LANGUAGES), "external-incomplete-participants")
    controls(root, client, shared, participants, costs)
    held = dispatch.drained_dispatcher(client)
    require(held["pendingEffects"] == "7" and held["claims"] == "0",
            "external-paused-original-effects-only")
    dispatch.control_dispatcher(client, "resume", "external-first-authorized-dispatch")
    rows = accepted(campaign, effects)
    # Recipient acceptance and the dispatcher's recorded acknowledgement are
    # separate observations. Wait for the latter before pausing this owner.
    for _ in range(40):
        state = dispatch.inspect_dispatcher(client)
        if state["pendingEffects"] == state["dispatchingEffects"] == "0":
            break
        time.sleep(0.1)
    else:
        raise ValueError("external-provider-acknowledgements-incomplete")
    dispatch.control_dispatcher(client, "pause", "external-after-acceptance")
    stopped = dispatch.drained_dispatcher(client)
    require(all(stopped[key] == "0" for key in ("pendingEffects", "uncertainEffects", "blockedEffects",
                "deadLetterEffects", "unresolvedPayloadBytes")), "external-unresolved-effects")
    for language, participant in participants.items():
        values = application(shared, participant)
        participant["observations"]["settled"] = invoke(root, client, language, "settled", values, costs=costs)
    require(accepted(campaign, effects) == rows, "external-acceptance-changed-by-history")
    client.evidence.passed("external-effect-acceptance", {"receipts": rows, "dispatcher": stopped})
    return {"recipientRecords": len(rows), "pausedOperations": len(participants), "pendingEffects": 0}
