"""Grant the signed draft exactly one caller and the two inspected dispatch destinations."""
from __future__ import annotations

import time

from tools import dev_packaged_transaction_operator as ops
from tools.dev_workflow import helper, paths, service, state, transaction_profile
from tools.dev_workflow.client import successful
from tools.dev_workflow.common import decode, digest, require
from tools.transaction_guest_project import HTTP_REQUIREMENTS, EVENT_REQUIREMENTS


def operations(draft, ready, node, inputs):
    app = draft.source / "app"
    binding = paths.read(app, "transaction-binding.json")
    companion = decode(binding)
    name = companion["binding"]
    require(companion["namespace"] == "order-drafts-alice", "unexpected draft namespace")
    rows = [dict(tenant="examples", componentDigest=ready["componentDigest"], publication=ready["publication"],
                 contract="examples:order-draft/api@1.0.0", function=function, deployment=name, route=name,
                 binding=name, entity="alice", companionDigest=digest(binding), incarnation=1,
                 resultPolicy=ops.DATA, statePolicies=[ops.DATA]) for function in ("edit", "query")]
    for kind, field, filename in (("event", "deferredEvent", EVENT_REQUIREMENTS),
                                  ("http", "deferredHttp", HTTP_REQUIREMENTS)):
        credential = ("draft-credential" if kind == "http" else node["providers"]["events"]["credentialReference"])
        rows[0][field] = {
            **inputs[kind][1], "requirementsDigest": digest(paths.read(app, filename)),
            "credentialReference": credential,
            "stagingBinding": "draft-" + kind + "-stage", "stagingPolicies": [ops.STAGE],
            "dispatchBinding": "draft-" + kind + "-send", "dispatchPolicies": ["draft-" + kind + "-dispatch"],
            "dispatchAuthority": {"formatVersion": 1, "mode": "signed-service-integration"}}
    return companion, rows


def binding(capability, profile, checksum, epoch, actions):
    return dict(formatVersion=1, tenant="examples", capability=capability, providerProfile=profile,
                configurationDigest=checksum, configurationEpoch=int(epoch), restriction=dict(operations=actions))


def policy(*rules):
    return dict(formatVersion=1, tenant="examples", rules=list(rules))


def grants(language, providers, hosts, companion, edit, origin):
    publication, service_id = edit["publication"], companion["capsule"]

    def rule(user, kind, capability, actions, resources, maximum):
        return {"id": kind + "-access", "effect": "allow", "principals": [dict(kind=kind, subject=user)],
                "services": [service_id], "publications": [publication], "capability": capability,
                "operations": actions, "resources": resources,
                "ceiling": {"operations": 256, "inputBytes": maximum, "outputBytes": maximum, "wallTimeMillis": 120000}}

    def grant(user, capability, actions, maximum=4194304):
        actor, = (a for a in hosts["configuredTransportCallers"] if a["subject"] == user)
        kind = actor["ownerKind"]
        require(actor["tenant"] == "examples" and actor["recoveryKind"] == "original-caller", "wrong draft caller")
        scope = dict(namespace=companion["namespace"], incarnation=1, entity="alice" if kind == "user" else None,
                     resultPolicy=ops.DATA, recoveryKind=actor["recoveryKind"], recoveryScope=actor["recoveryScope"])
        return rule(user, kind, capability, actions, {"kind": "state", "scopes": [scope]}, maximum)

    api, intent = transaction_profile.STATE, transaction_profile.INTENT
    yield ("provider-binding", companion["binding"], binding(api, hosts["stateProviderProfile"],
           hosts["stateConfigurationDigest"], hosts["stateConfigurationEpoch"], []))
    yield ("policy", ops.DATA, policy(
        grant(ops.USER, api, list(transaction_profile.OPERATIONS["state"]) + ["inspect-effect"]),
        grant("installation-operator", api, ["namespace-create", "namespace-inspect"], 16777216)))
    yield ("policy", ops.STAGE, policy(grant(ops.USER, intent, ["stage"], 65536)))
    for family, provider, verbs, resource in (
            ("deferredEvent", "aggregate-events", ["publish"], {"kind": "events", "subjects": ["updated"]}),
            ("deferredHttp", "http", ["send"], {"kind": "http", "origins": [origin], "methods": ["GET", "POST"],
                                               "paths": ["/effect"], "pathPrefixes": ["/receipts/"]})):
        observed, = hosts[family]
        selection = edit[family]
        actual, = (p for p in providers if p["id"] == provider)
        require(observed["publication"] == publication and observed["service"] == service_id, "stale effect grant")
        yield ("provider-binding", selection["stagingBinding"], binding(intent, observed["providerProfile"],
               observed["configurationDigest"], observed["configurationEpoch"], ["stage"]))
        yield ("provider-binding", selection["dispatchBinding"], binding(actual["capability"], actual["profile"],
               actual["configurationDigest"], actual["configurationEpoch"], verbs))
        dispatch = rule(observed["dispatchSubject"], "service", actual["capability"], verbs, resource, 65536)
        yield "policy", selection["dispatchPolicies"][0], policy(dispatch)
    rest = [p for p in providers if p["id"] not in ("http", "aggregate-events")]
    yield from ops.runtime_documents(language, rest, publication, service=service_id)


def restart(draft, admission, timings):
    """Include preparation of the same live publication in the restart interval."""
    start = time.monotonic_ns()
    draft.call("down")
    draft.call("up")
    up = time.monotonic_ns()
    operator, _ = helper.client(draft.root)
    transaction_profile.ensure_prepared(operator, admission)
    ready = time.monotonic_ns()
    timings.update(restartNs=ready - start, restartPreparationNs=ready - up)


def deploy(draft, layout, current, endpoint, inputs):
    started = time.monotonic_ns()
    draft.call("up")
    ready = draft.call("deploy", publishOnly=True)
    draft.measurements["component"] = ready["componentDigest"]
    draft.call("down")
    node = state.load(layout.node.parent, layout.node.name)
    node["state"]["createIfMissing"] = False
    service.wait_for_restart_lease(draft.root, node)
    companion, rows = operations(draft, ready, node, inputs)
    staged = dict(node, state=dict(node["state"], operations=rows))
    hosts = draft.inspect(current, "inspect-transaction-hosts", staged)
    state.atomic(layout.node.parent, layout.node.name, node)
    providers = draft.call("up")["providers"]
    cli, _ = helper.client(draft.root)
    for kind, label, value in grants(draft.language, providers, hosts, companion, rows[0], endpoint["origin"]):
        operation = kind + "-" + label
        filename = operation + ".json"
        state.atomic(draft.outside, filename, value)
        result = successful(cli.call("policy", "--kind", kind, "apply", "--id", label,
                                     "--file", draft.outside / filename, "--operation-id", operation,
                                     "--expected-generation", "0"))
        require(result["receipt"]["operationId"] == operation, "wrong draft grant receipt")
    admission = draft.call("deploy")
    require(admission["publication"] == ready["publication"], "wrong admitted draft")
    transaction_profile.ensure_prepared(cli, admission)
    draft.call("down")
    state.atomic(layout.node.parent, layout.node.name, staged)
    draft.call("up")
    state.atomic(draft.outside, "scope.json", {"stateSchema": companion["stateSchema"]})
    state.atomic(draft.outside, "namespace.json", ops.namespace_document(draft.outside))
    successful(cli.call("state", "create", "--namespace", companion["namespace"], "--incarnation", "1",
                        "--authorization-publication", ready["publication"], "--operation-id", "draft-create",
                        "--expected-generation", "0", "--configuration", draft.outside / "namespace.json"))
    draft.call("down")
    draft.call("up")
    transaction_profile.ensure_prepared(cli, admission)
    draft.measurements["deployNs"] = time.monotonic_ns() - started
    return staged, companion, admission
