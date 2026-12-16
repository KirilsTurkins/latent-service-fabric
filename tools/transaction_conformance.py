#!/usr/bin/env python3
"""Compare the executed transaction cases without a node, network, or bearer credentials."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import stateful_reference_matrix as application
from tools import transaction_recovery_metrics as recovery_costs
from tools.phase4_client_campaign import retry_history
from tools.phase4_client_metrics import summarize
from tools.java_transaction_qualification.evidence import Evidence
from tools.java_transaction_qualification.read_observer import kind as read_kind
from tools.phase4_client_probes import EXPECTED, LANGUAGES, probes
from tools.java_transaction_qualification.inputs import require
from tools.stateful_reference_browser_protocol import digest as is_digest
from tools.stateful_reference_conductor import decode, digest, regular


# Select claims narrowly. An input capture can include unexecuted variants.
PROFILES = {
    "terminal": ("java-transaction.focused-native", "signedGuestExecutionQualified", """
        actual-post-stage-trap actual-post-stage-fuel actual-post-stage-cancel actual-post-stage-memory
        lost-response-after-commit canonical-duplicate-original changed-input-same-id
        declared-rejection-after-change stale-original-key-version result-isolation-caller
        command-isolation-caller result-isolation-tenant command-isolation-tenant
        current-result-read-revocation explicit-current-read-restoration bounded-native-scan
        compatible-original-commit compatible-original-rejection ambiguous-provider-acceptance
        crash-restart-original-recovery cancellation-after-commit fresh-java-invocations
        schema-refuses-stale-query-minimum actual-java-schema-migration restore-refuses-stale-query-minimum
        actual-java-terminal-history-restore actual-physical-retirement"""),
    "pending": ("java-transaction.pending-recovery", "signedPendingRestoreCloseQualified", """
        signed-pending-original-remote-acceptance actual-signed-pending-backup-restore-close
        actual-pending-physical-retirement"""),
    "migration": ("java-transaction.pending-migration", "signedPendingMigrationQualified", """
        signed-v1-pending-compatible-reader signed-migration-refuses-unselected-pause
        actual-java-schema-migration signed-v2-retained-v1-pending signed-mixed-writer-delivery
        actual-pending-physical-retirement"""),
    "precommit": ("java-transaction.precommit-crash", "signedPrecommitCrashQualified", """
        actual-precommit-crash-recovery actual-precommit-physical-retirement"""),
    "early": ("java.early-http-qualification", "immediateHttpDenialQualified", """
        signed-early-http-typed-denial early-physical-retirement"""),
    "poststage": ("java.poststage-qualification", "postStageRollbackQualified", """
        signed-poststage-http-denial values-physical-retirement"""),
    "values": ("java.values-qualification", "valueRoundtripQualified", """
        signed-java-over-limit-input-and-fresh-query signed-java-query-value-boundaries
        signed-java-state-value-roundtrips values-physical-retirement"""),
    "child": ("java.child-admission", "admissionRejectionQualified", ""),
    "external": ("external-client-recovery", "externalRecoveryQualified", """
        external-reply-loss-pause fresh-recovery-credential external-result-read-revocation
        external-first-authorized-dispatch external-after-acceptance external-effect-acceptance
        external-process-usage values-physical-retirement"""),
}
SINGLE = {"early": "forbidden-http-before-stage", "poststage": "put-once-poststage-http-denial",
          "values": "put-once-values", "external": "put-once-values", "child": "forbidden-child"}
CAPTURE = ("aggregate", "put-once-legacy-v1", "put-once-compatible-v2", "put-once-writer-v2",
           "forbidden-http", "put-once-diagnostics")


def fingerprint(record):
    return digest(json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def components(name, result, abi, selected):
    inputs = [result["input"]] if name in SINGLE else result["originalInputs"] + [result["diagnosticInput"]["input"]]
    require(tuple(item["variant"] for item in inputs) == ((SINGLE[name],) if name in SINGLE else CAPTURE),
            "conformance-capture-variants")
    for item in inputs:
        key = item["variant"]
        require(item["compilerSource"] == result["compilerSourceCommit"] and item["hostAbiDigest"] == abi
                and all(is_digest(item[k]) for k in ("componentDigest", "companionDigest", "sourceDigest"))
                and (is_digest(item["requirementsDigest"]) if key.startswith("put-once-")
                     else item["requirementsDigest"] is None)
                and item["signedNodeExecutionQualified"] is False, "conformance-compiler-input")
        public = {k: item[k] for k in ("componentDigest", "companionDigest", "sourceDigest", "compilerSource",
                                       "hostAbiDigest", "requirementsDigest")}
        require(selected.setdefault(key, public) == public, "conformance-changed-capture")
    return [i["variant"] for i in inputs]


def admission(result):
    refusal = result["refusal"]
    require(result["signedGuestExecutionQualified"] is False and result["strictChildDenialQualified"] is False
            and result["postStageRollbackQualified"] is False and result["cliProcesses"] == 0
            and refusal["schemaVersion"] == "latent.java.child-import-refusal.v1"
            and refusal["contract"] == "latent:service/invoke@0.1.0"
            and refusal["code"] == "unsupported-transaction-host-import" and refusal["path"] == "$.imports[3]"
            and is_digest(refusal["manifestDigest"])
            and [(c["stage"], c["exitCode"]) for c in result["commands"]] ==
            [("forbidden-child-contracts", 0), ("child-import-check", 0)], "conformance-child-admission")


def observations(name, root, result, *, observe=None):
    if name == "child":
        admission(result)
        return {}
    require(result["trust"] == "ephemeral-native-package-test-only"
            and result["sourceIdentityKind"] == "supplied-build-identity"
            and type(result["cliProcesses"]) is int and 0 < result["cliProcesses"] <= 256,
            "conformance-native-context")
    directory = root / "evidence"
    raw = regular(directory, "inventory.json", 1048576)
    require(result["evidenceInventory"] == {"path": "inventory.json", "bytes": len(raw), "digest": digest(raw)},
            "conformance-inventory-binding")
    inventory = decode(raw)
    require(inventory["cases"] == result["measuredCases"]
            and set(PROFILES[name][2].split()) <= set(inventory["cases"]), "conformance-required-observations")
    return Evidence.verify(directory, inventory, sealed=True, observe=observe)


def run(name, directory, abi, selected):
    raw = regular(directory, "campaign-receipt.json", 1048576)
    result = decode(raw)
    schema, qualified, _ = PROFILES[name]
    require(result["schemaVersion"] == f"latent.{schema}.v1" and result["passed"] is True
            and result[qualified] is True and result["packagedDistributionQualified"] is False,
            "conformance-campaign-kind")
    sources = {key: result[key + "SourceCommit"] for key in ("native", "conductor", "compiler")}
    require(all(re.fullmatch(r"[a-f0-9]{40}", value) for value in sources.values())
            and result["collectorDigests"] and all(is_digest(v) for v in result["collectorDigests"].values()),
            "conformance-attribution")
    tools = {k: v["digest"] for k, v in result["nativeTools"].items()}
    keys = {"contracts_tool", "signer"}
    if name != "child":
        keys.update(("cli", "aot_compiler", "node"))
    if name not in SINGLE:
        keys.add("recovery_helper")
    require(tools.keys() == keys and all(is_digest(v) for v in tools.values()), "conformance-native-tools")
    inputs = components(name, result, abi, selected)
    recovery = recovery_costs.Intervals() if name in recovery_costs.ACTIONS else None
    cases = observations(name, directory, result, observe=recovery.observe if recovery else None)
    summary = {"claim": qualified, "receipt": digest(raw), "tools": tools, "sources": sources,
               "collector": fingerprint(result["collectorDigests"]), "compilerInputs": inputs,
               "cliProcesses": result["cliProcesses"], "caseCount": len(cases),
               "checkedCases": PROFILES[name][2].split()}
    if recovery:
        summary["recoveryCosts"] = recovery.summary(name)
    if name not in ("child", "early"):
        summary["endpoint"] = fingerprint(result["currentHttpEndpoint"])
    if name == "migration":
        summary["migratedEffectPair"] = migration(result, cases)
    return summary, result, cases


def migrated_delivery(held, delivered, key):
    command, effect = held["command"], held["effect"]
    confirmed, remote = delivered["effect"], delivered["remote"]
    identity = effect["effectId"]
    require(command["key"]["clientKey"] == key and command["outcome"] == "COMMAND_OUTCOME_COMMITTED"
            and command["commit"]["effectIds"] == [identity] and re.fullmatch(r"[a-f0-9]{64}", identity)
            and command["commandId"] == effect["commandId"] == confirmed["commandId"]
            and command["attemptId"] == effect["commandAttemptId"] == confirmed["commandAttemptId"]
            and effect["disposition"] == "EFFECT_DISPOSITION_PENDING" and effect["dispatchAttempt"] == 0
            and effect["providerReceipt"] is None and confirmed["effectId"] == identity
            and confirmed["disposition"] == "EFFECT_DISPOSITION_PROVIDER_ACKNOWLEDGED"
            and confirmed["dispatchAttempt"] == 1 and confirmed["providerReceipt"] is not None
            and remote["idempotencyKey"] == "lsf-effect-" + identity, "conformance-migrated-effect")
    return identity


def migration(result, cases):
    campaign = result["campaign"]
    legacy = cases["signed-v1-pending-compatible-reader"]
    rewritten = cases["signed-v2-retained-v1-pending"]
    pair = cases["signed-mixed-writer-delivery"]
    prior = legacy["original"]
    require(campaign["pendingAcrossMigration"] == 1 and campaign["acknowledgedAfterMigration"] == 2
            and campaign["originalPublications"] == 2 and campaign["recipientMutations"] == 4
            and cases["actual-pending-physical-retirement"]["ordinaryNodeSessions"] == 8
            and cases["actual-pending-physical-retirement"]["restoreAuthoritySessions"] == 0
            and all(row[k] == prior[k] for row in (legacy["compatible"], rewritten["prior"],
                    rewritten["writer"], pair["legacy"]) for k in ("command", "effect"))
            and all(prior["command"]["source"][k] != pair["writer"]["command"]["source"][k]
                    for k in ("publicationId", "stateSchema")), "conformance-migration-history")
    records = pair["recipients"]
    effects = {migrated_delivery(pair[role], records[key], key)
               for role, key in (("legacy", "held-v1"), ("writer", "held-v2"))}
    require(len(effects) == len(records) == 2 and {r["remote"]["sequence"] for r in records.values()} == {3, 4}
            and all(observed["mutations"] == observed["posts"] == observed["retainedRecords"] == count
                    and observed["duplicatePosts"] == 0
                    for observed, count in ((pair["requestsBefore"], 2), (pair["requestsAfter"], 4)))
            and all(pair["stopped"][k + "Effects"] == "0" for k in ("pending", "uncertain", "blocked")),
            "conformance-migration-delivery")
    return fingerprint(sorted(effects))


def held_command(language, observation, original_version, *, shutdown=False):
    index = LANGUAGES.index(language)
    key = language + ("-sdk-shutdown" if shutdown else "-sdk-before-commit")
    marker = "SHUTDOWN_COMMIT_UNKNOWN" if shutdown else "CANCELLED_COMMIT_UNKNOWN"
    require(observation["clientKey"] == key and observation["localOutcome"] == marker
            and observation["commands"] == str(1 + 2 * index) and observation["pending"] == str(1 + index)
            and read_kind(observation["lookup"], "transaction lookup", missing=True) == "missing"
            and observation["before"] == observation["after"]
            and bytes(observation["before"]["some"]).hex() == original_version and original_version,
            "client-held-command-changed-state")
    return {"clientKey": observation["clientKey"], "localOutcome": observation["localOutcome"],
            "lookup": observation["lookup"]["category"], "originalVersion": original_version}


def participant(language, participant, cases, identities):
    prefix = "" if language == "rust" else language.upper() + "_"
    previous = {"recover": EXPECTED["recover"], "rejection": EXPECTED["rejection"],
                "sameTenant": EXPECTED["scope"], "otherTenant": EXPECTED["scope"],
                "conflict": EXPECTED["conflict"], "query": EXPECTED["query"], "stale": prefix + "STALE_EDIT_ABORTED"}
    pause = cases["external-" + language + "-pause"]
    receipt = pause["receipt"]
    operation = receipt["receiptId"]
    delegated = {case: "DELEGATED_RESULT_RECOVERED" for case in ("commit", "reject")}
    require(participant["delegated"] == delegated and participant["delegationRevoked"] == EXPECTED["scope"]
            and cases[language + "-delegated-results"] == {"results": delegated, "selector": "order-support"},
            "client-installed-delegation")
    require(participant["revoked"] == EXPECTED["scope"] and cases[language + "-restart-recovery"] == previous
            and pause["application"] == EXPECTED["pending"] and is_digest(operation)
            and receipt["action"] == "DISPATCHER_ACTION_PAUSE"
            and receipt["disposition"] == "STATE_OPERATION_DISPOSITION_COMMITTED"
            and participant["observations"] == dict(previous, pauseReceipt=operation,
                **{k: EXPECTED[k] for k in ("management", "pending", "settled")}), "client-guarded-observations")
    identities["pauses"].add(operation)
    commands = participant["commands"]
    require(commands.keys() == {"commit", "reject"}, "client-lost-reply-pair")
    unknown = {"commit": "CANCELLED_COMMIT_UNKNOWN", "reject":
               "DROPPED_DISPATCH_UNKNOWN" if language == "rust" else "CANCELLED_DISPATCH_UNKNOWN"}
    for kind, marker in unknown.items():
        command = commands[kind]
        original = command["original"]
        require(command == cases[language + "-unknown-" + kind] and command["localOutcome"] == marker
                and original["ORIGINAL_ATTEMPT"] == "1"
                and all(re.fullmatch(r"[a-f0-9]{64}", original[k]) for k in ("ORIGINAL_ID", "ORIGINAL_FINGERPRINT")),
                "client-original-command")
        identities["commands"].add(original["ORIGINAL_ID"])
    identities["effects"].add(commands["commit"]["original"]["ORIGINAL_EFFECT"])
    return unknown


def settlement(cases, identities, endpoint):
    accepted = cases["external-effect-acceptance"]
    records = accepted["receipts"]
    require(len(identities["pauses"]) == len(identities["effects"]) == 6 and len(identities["commands"]) == 12
            and len(records) == 7 and identities["effects"] <= records.keys()
            and {r["sequence"] for r in records.values()} == set(range(1, 8))
            and all(re.fullmatch(r"[a-f0-9]{64}", key) and r["idempotencyKey"] == "lsf-effect-" + key
                    and r["endpointIncarnation"] == endpoint for key, r in records.items())
            and all(accepted["dispatcher"][k + "Effects"] == "0" for k in
                    ("accepted", "blocked", "deadLetter", "dispatching", "pending", "uncertain")),
            "client-effect-settlement")
    stopped = cases["values-physical-retirement"]
    recipient = stopped["recipient"]
    record = recipient["record"]
    require(len(stopped["nodeSessions"]) == 6
            and all(s["reaped"] is True and s["record"]["clean"] is True and s["record"]["event"] == "stopped"
                    for s in stopped["nodeSessions"])
            and recipient["reaped"] is True and record["listenerClosed"] is True
            and record["endpointIncarnation"] == endpoint and record["activeConnections"] == 0
            and record["posts"] == record["mutations"] == record["retainedRecords"] == len(records)
            and record["duplicatePosts"] == 0, "client-physical-retirement")


def clients(result, cases, products):
    campaign = result["campaign"]
    require(campaign["guest"] == "java" and campaign["guestComponentDigest"] == result["input"]["componentDigest"]
            and re.fullmatch(r"publication:sha256:[0-9a-f]{64}", campaign["targetPublication"])
            and campaign["afterRestart"] is True and campaign["pausedBeforeDispatch"] == 7
            and campaign["pausedOperations"] == 6 and campaign["recipientRecords"] == 7
            and campaign["pendingEffects"] == 0 and campaign["deliveryQualified"] is False
            and campaign["participants"].keys() == set(LANGUAGES), "external-client-campaign")
    require(products == campaign["probes"] and products.keys() == set(LANGUAGES), "client-probe-drift")
    identities = {k: set() for k in ("commands", "pauses", "effects")}
    usage = cases["external-process-usage"]
    require(usage["samples"].keys() == usage["totals"].keys() == set(LANGUAGES)
            and usage["totals"] == campaign["clientUsage"], "client-usage-coverage")
    retries, rows = set(), []
    for language in LANGUAGES:
        source = campaign["participants"][language]
        held = held_command(language, cases[language + "-before-commit"], source["expectedVersion"])
        shutdown = held_command(language, cases[language + "-shutdown"], source["expectedVersion"], shutdown=True)
        markers = participant(language, source, cases, identities)
        lineage = cases[language + "-fenced-retry"]
        retry = retry_history(lineage["original"], lineage["latest"], language + "-sdk-stale-edit",
                              campaign["targetPublication"])
        require(retry == source["retry"] and re.fullmatch(r"[a-f0-9]{64}", retry["command"]),
                "client-fenced-retry")
        retries.add(retry["command"])
        costs = summarize(usage["samples"][language])
        require(costs == usage["totals"][language], "client-usage-recomputed")
        rows.append({"client": language, "products": fingerprint(products[language]),
                     "guest": "java", "component": campaign["guestComponentDigest"],
                     "publication": campaign["targetPublication"], "withheld": markers,
                     "beforeCommit": held, "shutdown": shutdown, "retry": retry, "processUsage": costs})
    require(len(retries) == len(LANGUAGES) and not retries & identities["commands"], "client-retry-coverage")
    settlement(cases, identities, result["currentHttpEndpoint"]["endpointIncarnation"])
    return rows


def compare(args):
    matrix = application.compare(args)
    abi = matrix["rows"][0]["alice"]["hostAbiDigest"]
    selected, runs = {}, {}
    for name in PROFILES:
        summary, result, cases = run(name, getattr(args, name), abi, selected)
        if name in recovery_costs.ACTIONS and args.require_recovery_costs:
            require(summary["recoveryCosts"] is not None, "missing-recovery-costs")
        runs[name] = summary
        if name == "external":
            root = args.client_products.absolute()
            products = probes(root)
            require(products == application.read(root, "probes.json"), "client-local-inventory")
            rows = clients(result, cases, products)
    require(len({r["endpoint"] for r in runs.values() if "endpoint" in r}) == 1, "conformance-mixed-endpoints")
    return {"schemaVersion": "latent.transaction-conformance.v1", "application": matrix,
            "javaCaptures": selected, "campaigns": runs, "externalClients": rows,
            "packagedDistributionQualified": False, "releaseQualified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    application.arguments(parser)
    parser.add_argument("--require-recovery-costs", action="store_true",
                        help="Require all three stopped-node schedules to have measured process costs")
    for name in (*PROFILES, "client-products"):
        parser.add_argument("--" + name, type=Path, required=True)
    try:
        result = compare(parser.parse_args())
    except (OSError, KeyError, TypeError, ValueError, RuntimeError, IndexError, AttributeError, RecursionError):
        sys.exit("Transaction comparison failed. Check the original builds, SDK products and run directories.")
    print(json.dumps(result, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    main()
