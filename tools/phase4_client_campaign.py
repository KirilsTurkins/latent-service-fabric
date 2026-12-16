"""Cross-language lost-reply campaign on one signed aggregate and two node owners."""
from __future__ import annotations

import base64
import copy
import secrets

from tools.phase2_operator_process import read_json, write_json
from tools.static_api.node import policy

from tools.java_transaction_qualification import configuration as cfg, lifecycle, pending_controls as dispatch, read_observer
from tools.java_transaction_qualification.campaign import Campaign, command_input, precondition
from tools.java_transaction_qualification.inputs import require
from tools import phase4_client_management, phase4_client_metrics
from tools.phase4_client_probes import LANGUAGES, invoke, probes


def raw(value):
    require(value["encoding"] == "base64", "client-binary-encoding")
    return base64.b64decode(value["data"], validate=True).hex()


def original_fields(command, publication, key, *, rejected):
    require(command["metadataDurable"] is True and command["applicationStateCommitted"] is (not rejected)
            and command["source"]["publicationId"] == publication and command["key"]["clientKey"] == key
            and command["key"]["operation"] == "update"
            and command["outcome"] == ("COMMAND_OUTCOME_REJECTED" if rejected else "COMMAND_OUTCOME_COMMITTED"),
            "client-actual-original-outcome")
    original = {"ORIGINAL_ID": command["commandId"], "ORIGINAL_ATTEMPT": command["attemptId"],
                "ORIGINAL_FINGERPRINT": raw(command["fingerprintSha256"])}
    result = command["retainedResult"]
    if rejected:
        require(command["commit"] is None and result["kind"] == "business-rejection", "client-rejection-no-commit")
        original.update(REJECTION_CODE=result["value"]["code"].encode().hex(),
                        REJECTION_PAYLOAD=raw(result["value"]["payload"]))
    else:
        effect, = command["commit"]["effectIds"]
        require(result["kind"] == "success" and result["value"]["effectIds"] == [effect],
                "client-exact-committed-effect")
        original.update(ORIGINAL_RECEIPT=command["commit"]["receiptId"], ORIGINAL_EFFECT=effect,
                        QUERY_MINIMUM_HEX=raw(command["commit"]["committedVersion"]))
    require(len(original["ORIGINAL_FINGERPRINT"]) == 64 and all(isinstance(value, str) and value for value in original.values()),
            "client-incomplete-command-identity")
    return original


def retry_history(first, latest, key, publication):
    """Match the current attempt to the prior abort recovered by its original ID."""
    for attempt, record in (("1", first), ("2", latest)):
        fence = record["provenAbort"]
        require(record["key"]["clientKey"] == key and record["source"]["publicationId"] == publication
                and record["metadataDurable"] is True and record["applicationStateCommitted"] is False
                and record["outcome"] == "COMMAND_OUTCOME_ABORTED" and record["commit"] is None
                and isinstance(fence, dict) and record["attemptId"] == fence["attemptId"] == attempt
                and fence["commandId"] == record["commandId"] and len(raw(fence["ownerFence"])) == 64
                and len(raw(record["fingerprintSha256"])) == 64, "external-client-abort-proof")
    require(all(first[k] == latest[k] for k in ("key", "commandId", "fingerprintSha256", "source"))
            and all(first["provenAbort"][k] != latest["provenAbort"][k] for k in ("transactionId", "ownerFence")),
            "external-client-retry-lineage")
    return {"command": first["commandId"], "fingerprint": raw(first["fingerprintSha256"]),
            "attempts": [first["attemptId"], latest["attemptId"]]}


def inspect_retry(client, language, publication, credential):
    key = language + "-sdk-stale-edit"
    with lifecycle.as_user(client, credential=credential):
        first = client.call("transaction", "lookup", *lifecycle.namespace_arguments(publication),
                            "--operation", "update", "--client-key", key, "--attempt-id", "1",
                            codes=(0, 3))["data"]["command"]
    latest = lifecycle.lookup(client, publication, key, credential=credential)
    summary = retry_history(first, latest, key, publication)
    client.evidence.passed(language + "-fenced-retry", {"original": first, "latest": latest})
    return summary


def check_state(client, publication, commands, effects):
    status = lifecycle.inspect_namespace(client, publication)
    require(status["commandCount"] == str(commands) and status["pendingEffectCount"] == str(effects),
            "client-original-row-counts")
    dispatcher = dispatch.drained_dispatcher(client)
    require(dispatcher["pendingEffects"] == str(effects), "client-paused-effect-count")
    return status


def before_commit(root, client, campaign, language, shared, fields, costs, current, index, boundary):
    # Two distinct keys, neither retried. The relay holds every DATA byte
    # until the caller cancels a call or shuts down the entire transport.
    key = language + "-sdk-" + boundary
    marker = invoke(root, client, language, "commit", shared | fields, costs=costs, hold_key=key)
    publication = shared["PUBLICATION"]
    with lifecycle.as_user(client):
        observed = client.call("transaction", "lookup", *lifecycle.namespace_arguments(publication),
                               "--operation", "update", "--client-key", key, codes=(5, 6))
    require(read_observer.kind(observed, "transaction lookup", missing=True) == "missing",
            "held-command-was-recorded")
    state = check_state(client, publication, 1 + 2 * index, 1 + index)
    _, unchanged = campaign.query(index + 1)
    require(unchanged["key-version"] == current["key-version"], "held-command-changed-state")
    client.evidence.passed(language + "-" + boundary, {
        "clientKey": key, "localOutcome": marker, "lookup": observed,
        "commands": state["commandCount"], "pending": state["pendingEffectCount"],
        "before": current["key-version"], "after": unchanged["key-version"],
    })


def restart(client, campaign, node, path, shared, participants):
    node.stop()
    settings = read_json(path)
    user, = [c for c in settings["credentials"] if c["subject"] == cfg.ALICE and c["tenant"] == cfg.TENANT]
    require(user["token"] == shared["TOKEN"], "client-rotation-original-credential")
    user["token"] = secrets.token_urlsafe(32)
    replacement = path.with_name("external-rotated.json")
    write_json(replacement, settings)
    lifecycle.admission_lease_interval(client)
    node.start(replacement, current_session="early-http-recovery")
    # Prove the original bearer is no longer usable before the clients receive
    # their new credential for the same stable caller.
    original = participants["rust"]["commands"]["commit"]["clientKey"]
    expired = campaign.socket("result", original_key=original)
    require(expired["status"] == 401 and len(expired["body"]) < 64 and b"body-base64" not in expired["body"],
            "client-previous-token-must-fail")
    campaign.tokens = {**cfg.TOKENS, cfg.ALICE: user["token"]}
    shared.update(ENDPOINT=node.process.startup_record["endpoint"], TOKEN=user["token"])
    client.evidence.passed("fresh-recovery-credential", {"originalStatus": expired["status"],
                                                        "sameSubject": True, "sameTenant": True})


DELEGATION = {"selector": "order-support", "owner": cfg.ALICE, "delegate": cfg.BOB}


def delegated_reads(root, client, shared, participants, costs):
    for language, participant in participants.items():
        results = {}
        for case in ("commit", "reject"):
            saved = participant["commands"][case]
            selection = dict(shared, COMMAND_KEY=saved["clientKey"], SCOPE_TOKEN=cfg.TOKENS[cfg.BOB],
                             SCOPE_SELECTOR=DELEGATION["selector"])
            results[case] = invoke(root, client, language, "scope", selection | saved["original"], costs=costs)
        participant["delegated"] = results
        client.evidence.passed(language + "-delegated-results", {"results": dict(results), "selector": DELEGATION["selector"]})


def revoke_and_restore(root, client, documents, receipts, shared, participants, costs):
    original = documents["policies"][cfg.STATE_POLICY]
    delegated_reads(root, client, shared, participants, costs)
    denied = copy.deepcopy(original)
    delegated, = [rule for rule in denied["rules"] if rule["id"] == "support-result-reader"]
    denied["rules"].remove(delegated)
    denied["rules"][0]["operations"].remove("read-result")
    revoked = policy(client, "policy", cfg.STATE_POLICY, denied, receipts[cfg.STATE_POLICY]["generation"])
    for language, participant in participants.items():
        key = participant["commands"]["commit"]["clientKey"]
        participant["revoked"] = invoke(root, client, language, "scope",
                                        dict(shared, COMMAND_KEY=key, SCOPE_TOKEN=shared["TOKEN"]), costs=costs)
        participant["delegationRevoked"] = invoke(root, client, language, "scope",
            dict(shared, COMMAND_KEY=key, SCOPE_TOKEN=cfg.TOKENS[cfg.BOB], SCOPE_SELECTOR=DELEGATION["selector"]),
            costs=costs)
    restored = policy(client, "policy", cfg.STATE_POLICY, original, revoked["generation"])
    client.evidence.passed("external-result-read-revocation", {"denied": revoked, "restored": restored})


def execute(root, client, configuration, path, signed, item, publication, documents, receipts, peer, node):
    identities = probes(root)
    require(identities == read_json(root / "probes.json"), "client-build-inventory-changed")
    campaign = Campaign(client, configuration, path, signed, (item,), {item.name: publication},
                        documents, receipts, peer, node)
    dispatch.control_dispatcher(client, "pause", "external-reply-loss-pause")
    check_state(client, publication, 0, 0)
    _, empty = campaign.query(0)
    seed = campaign.result(campaign.socket("command", original_key="client-seed", condition=precondition(empty),
                                           body=command_input(1)))
    require(seed["disposition"] == "committed" and len(seed["effect-ids"]) == 1, "client-initial-version")
    _, current = campaign.query(1)
    all_commands, all_effects = {seed["command-id"]}, set(seed["effect-ids"])
    shared = {"TENANT": cfg.TENANT, "NAMESPACE": cfg.NAMESPACE, "INCARNATION": "1", "PUBLICATION": publication,
              "AGGREGATE_SERVICE": cfg.SERVICE, "AGGREGATE_ROUTE": cfg.DEPLOYMENT, "WALL_TIME_MILLIS": "120000",
              "TOKEN": cfg.TOKENS[cfg.ALICE], "ENDPOINT": node.process.startup_record["endpoint"]}
    participants = {}
    costs = {language: [] for language in LANGUAGES}
    for index, language in enumerate(LANGUAGES):
        fields = {"EXPECTED_VERSION_HEX": bytes(current["key-version"]["some"]).hex()}
        for boundary in ("before-commit", "shutdown"):
            before_commit(root, client, campaign, language, shared, fields, costs, current, index, boundary)
        saved = {}
        # The rejection loses its reply first. A distinct successful update changes
        # the aggregate before the original rejection is recovered.
        for case in ("reject", "commit"):
            rejected = case == "reject"
            key = language + "-sdk-lost-" + ("rejection" if rejected else "response")
            client.evidence.record(language + "-" + case + "-request",
                                   {"clientKey": key, "expectedVersion": fields["EXPECTED_VERSION_HEX"]})
            marker = invoke(root, client, language, case, shared | fields, costs=costs)
            command = lifecycle.lookup(client, publication, key)
            original = original_fields(command, publication, key, rejected=rejected)
            require(command["commandId"] not in all_commands, "client-command-identity-reused")
            all_commands.add(command["commandId"])
            if not rejected:
                require(original["ORIGINAL_EFFECT"] not in all_effects, "client-effect-identity-reused")
                all_effects.add(original["ORIGINAL_EFFECT"])
            saved[case] = {"clientKey": key, "original": original, "localOutcome": marker}
            check_state(client, publication, len(all_commands), len(all_effects))
            _, actual = campaign.query(index + (1 if rejected else 2))
            require((actual["key-version"] == current["key-version"]) is rejected, "client-edit-state-transition")
            current = actual
            client.evidence.passed(language + "-unknown-" + case, saved[case])
        participants[language] = {"commands": saved, "expectedVersion": fields["EXPECTED_VERSION_HEX"]}
    restart(client, campaign, node, path, shared, participants)
    revoke_and_restore(root, client, documents, receipts, shared, participants, costs)
    check_state(client, publication, 13, 7)
    view, current = campaign.query(7)
    for index, (language, row) in enumerate(participants.items()):
        results = row["observations"] = {}
        for case, mode in (("commit", "recover"), ("reject", "rejection")):
            saved = row["commands"][case]
            key = saved["clientKey"]
            command = lifecycle.lookup(client, publication, key, credential=shared["TOKEN"])
            require(original_fields(command, publication, key, rejected=case == "reject") == saved["original"],
                    "external-original-changed-after-restart")
            results[mode] = invoke(root, client, language, mode, shared | saved["original"], costs=costs)
        committed = row["commands"]["commit"]
        for caller, subject in (("sameTenant", cfg.BOB), ("otherTenant", cfg.FOREIGN)):
            results[caller] = invoke(root, client, language, "scope", dict(shared, COMMAND_KEY=committed["clientKey"],
                                                                        SCOPE_TOKEN=cfg.TOKENS[subject]), costs=costs)
        versions = dict(shared, EXPECTED_VERSION_HEX=row["expectedVersion"])
        results["conflict"] = invoke(root, client, language, "conflict", versions, costs=costs)
        results["query"] = invoke(root, client, language, "query", dict(shared, QUERY_EXPECTED_COUNT="7",
                                  QUERY_EXPECTED_HEX=base64.b64decode(view["state-view"], validate=True).hex(),
                                  QUERY_MINIMUM_HEX=committed["original"]["QUERY_MINIMUM_HEX"]), costs=costs)
        # Explicit test request on a durable abort only. The original captured
        # version remains stale, so a refreshed value would cause a real write.
        results["stale"] = invoke(root, client, language, "stale",
                                  dict(versions, RETRY_ID=language + "-explicit-stale-retry"), costs=costs)
        row["retry"] = inspect_retry(client, language, publication, shared["TOKEN"])
        check_state(client, publication, 14 + index, 7)
        # The durable abort advances the namespace view without replacing the business key.
        previous_view = view["state-view"]
        view, unchanged = campaign.query(7, minimum=previous_view)
        require(unchanged["key-version"] == current["key-version"] and view["state-view"] != previous_view,
                "client-stale-edit-changed-aggregate")
        client.evidence.passed(language + "-restart-recovery", results)
    # The policy change invalidates the process's original dispatch installation.
    # Re-admit the retained inputs under the restored policy before a first send.
    # No previously blocked or uncertain effect is submitted again.
    node.stop()
    lifecycle.admission_lease_interval(client)
    node.start(path.with_name("external-rotated.json"), current_session="external-dispatch")
    shared["ENDPOINT"] = node.process.startup_record["endpoint"]
    check_state(client, publication, 19, 7)
    management = phase4_client_management.exercise(root, client, campaign, shared, participants, all_effects, costs)
    check_state(client, publication, 19, 0)
    node.stop()
    peer.stop()
    require(probes(root) == identities, "client-probe-changed-during-campaign")
    totals = {language: phase4_client_metrics.summarize(rows) for language, rows in costs.items()}
    client.evidence.passed("external-process-usage", {"samples": costs, "totals": totals})
    return {"participants": participants, "probes": identities, "targetPublication": publication, "clientUsage": totals,
            "guest": "java", "guestComponentDigest": item.component_digest, "pausedBeforeDispatch": len(all_effects),
            "afterRestart": True, "deliveryQualified": False, **management}
