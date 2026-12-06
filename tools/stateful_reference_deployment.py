"""Derive exact app HTTP triggers, optional inbox binding and installed targets."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.dev_workflow.common import decode, encode
from tools.dev_workflow.transaction_binding import validate
from tools.guest_runtime_profiles import RUNTIME, profiles
from tools.transaction_guest_project import (
    EVENT_REQUIREMENTS, HTTP_REQUIREMENTS, REFERENCE_WORLD, reference_event_requirements, reference_http_requirements,
)

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = "examples:order-draft/api@1.0.0"
HOST = "stateful.localhost:19092"
RENDERER_SERVICE = "stateful-reference"
RENDERER_HTTP = "latent:http/client@0.2.0"
RENDERER_PROVIDER_BINDING = "reference-render-installed"
RENDERER_POLICY = "reference-render-read"
MAX_U64 = (1 << 64) - 1
ENTITIES = ("alice", "bob")
INBOX_FIELDS = {"id", "principalSubject", "stream", "consumer", "filterSubject",
                "processingScope", "qualification", "duplicateWindowMillis", "budget"}
QUALIFICATION_FIELDS = {"formatVersion", "serverVersion", "streamCreated", "maximumMessages",
                        "maximumBytes", "maximumAgeMillis", "maximumMessageBytes"}
BUDGET_FIELDS = {"cpuFuel", "memoryBytes", "wallTimeMillis", "childCalls", "outboundRequests",
                 "blobReadBytes", "blobWriteBytes", "logBytes"}


def digest(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def pinned(value: object, prefix: str) -> str:
    require(isinstance(value, str) and re.fullmatch(re.escape(prefix) + r"[0-9a-f]{64}", value) is not None,
            "published order-draft identity is invalid")
    return value


def renderer_triggers(published: dict, entity: str) -> list[dict]:
    require(entity in ENTITIES, "only the two finite synthetic draft entities are supported")
    require(isinstance(published, dict) and set(published) == {
        "publication", "revision", "deploymentGeneration"}, "published renderer inputs must be closed")
    target = {
        "service": RENDERER_SERVICE, "contract": "latent:web/application@0.1.0",
        "function": "handle", "route": RENDERER_SERVICE,
        "publication": pinned(published["publication"], "publication:sha256:"),
        "revision": pinned(published["revision"], "revision-v1:sha256:"),
        "deploymentGeneration": published["deploymentGeneration"],
    }
    require(type(target["deploymentGeneration"]) is int and 1 <= target["deploymentGeneration"] <= MAX_U64,
            "published renderer deployment generation must be u64")
    return [{
        "apiVersion": "latent.dev/v1alpha1", "kind": "HttpTrigger",
        "metadata": {"name": f"order-draft-{entity}-document-{method.lower()}", "tenant": "examples"},
        "spec": {"target": dict(target), "configuration": {
            "profile": "buffered-v1", "scheme": "http", "host": HOST,
            "path": "/drafts/" + entity, "pathMatch": "exact", "method": method}},
    } for method in ("GET", "HEAD")]


def renderer_access(provider: dict, publication: str) -> dict:
    """Derive the two finite read permissions from the installed HTTP owner."""
    publication = pinned(publication, "publication:sha256:")
    require(isinstance(provider, dict) and set(provider) == {
        "id", "tenant", "service", "capability", "profile", "configurationDigest", "configurationEpoch",
    }, "closed installed HTTP provider descriptor required")
    require(provider["tenant"] == "examples" and provider["capability"] == RENDERER_HTTP
            and provider["profile"] == "bounded-http-v1", "installed renderer HTTP provider mismatch")
    for field in ("id", "service"):
        require(isinstance(provider[field], str) and re.fullmatch(r"[a-z][a-z0-9-]{0,127}", provider[field]),
                "bounded installed renderer HTTP identity required")
    configuration = pinned(provider["configurationDigest"], "sha256:")
    epoch = provider["configurationEpoch"]
    require(isinstance(epoch, str) and re.fullmatch(r"[1-9][0-9]{0,19}", epoch)
            and int(epoch) <= MAX_U64, "bounded installed renderer HTTP epoch required")
    rules = [{
        "id": "read-" + entity, "effect": "allow", "principals": [{"kind": "user", "subject": entity}],
        "services": [RENDERER_SERVICE], "publications": [publication], "capability": RENDERER_HTTP,
        "operations": ["send"], "resources": {"kind": "http",
            "origins": [{"scheme": "http", "host": entity + "-read.test", "port": 19092}],
            "methods": ["GET"], "paths": [f"/drafts/{entity}/query"], "pathPrefixes": []},
        "ceiling": {"operations": 1, "inputBytes": 8192, "outputBytes": 65536, "wallTimeMillis": 5000},
    } for entity in ENTITIES]
    return {
        "providerBinding": {"id": RENDERER_PROVIDER_BINDING, "document": {
            "formatVersion": 1, "tenant": "examples", "capability": RENDERER_HTTP,
            "providerProfile": provider["profile"], "configurationDigest": configuration,
            "configurationEpoch": int(epoch), "restriction": {"operations": ["send"]}}},
        "policy": {"id": RENDERER_POLICY, "document": {"formatVersion": 1, "tenant": "examples", "rules": rules}},
        "grant": {"capability": RENDERER_HTTP, "policy": RENDERER_POLICY, "operations": ["send"]},
    }


def positive_u64(value: object) -> bool:
    return (isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value) is not None
            and int(value) <= MAX_U64)


def runtime_access(language: str, surface: dict, providers: list[dict], target: dict, entity: str) -> list[dict]:
    """Use the built draft imports and current configured provider identities."""
    require(isinstance(surface, dict) and surface.get("world") == REFERENCE_WORLD
            and isinstance(surface.get("imports"), list), "built order-draft surface required")
    imports = surface["imports"]
    require(len(imports) <= 64 and all(isinstance(item, str) and len(item) <= 256 for item in imports),
            "bounded order-draft runtime imports required")
    require(isinstance(providers, list) and len(providers) <= 64 and all(isinstance(item, dict) for item in providers),
            "bounded installed runtime providers required")
    profiles_for_language = {} if language == "typescript" else profiles(language)
    capabilities = {capability for capability, _, _, _ in RUNTIME.values()} & set(imports)
    selected = {name: row for name, row in profiles_for_language.items() if row[0] in capabilities}
    require({row[0] for row in selected.values()} == capabilities, "unreviewed order-draft runtime import")
    deploy, service, publication = target["route"], target["service"], target["publication"]
    require(entity in ENTITIES and re.fullmatch(r"[a-z][a-z0-9-]{0,63}", deploy), "bounded draft runtime target required")
    access = []
    for name, (capability, profile, function, kind) in selected.items():
        owners = [item for item in providers if item.get("tenant") == "examples" and item.get("capability") == capability]
        require(len(owners) == 1, "one configured provider required for each draft runtime import")
        provider, = owners
        require(provider.get("profile") == profile and positive_u64(provider.get("configurationEpoch"))
                and isinstance(provider.get("service"), str)
                and re.fullmatch(r"[a-z][a-z0-9-]{0,127}", provider["service"]), "installed draft runtime provider mismatch")
        configuration = pinned(provider.get("configurationDigest"), "sha256:")
        binding = f"{deploy}-{name.lower()}-runtime"
        policy = binding + "-allow"
        operations = [function]
        rules = [{"id": "runtime-" + subject, "effect": "allow", "principals": [{"kind": "user", "subject": subject}],
                  "services": [service], "publications": [publication], "capability": capability,
                  "operations": operations, "resources": {"kind": kind},
                  "ceiling": {"operations": 4096, "inputBytes": 8 if kind == "random" else 0,
                              "outputBytes": 32768, "wallTimeMillis": 12000}}
                 for subject in (entity, "ref-ssr-" + entity)]
        access.append({
            "hostBinding": {"name": binding, "tenant": "examples", "consumerService": service,
                            "providerService": provider["service"], "contract": capability, "providerBinding": binding},
            "providerBinding": {"id": binding, "document": {
                "formatVersion": 1, "tenant": "examples", "capability": capability, "providerProfile": profile,
                "configurationDigest": configuration, "configurationEpoch": int(provider["configurationEpoch"]),
                "restriction": {"operations": operations}}},
            "policy": {"id": policy, "document": {"formatVersion": 1, "tenant": "examples", "rules": rules}},
            "grant": {"capability": capability, "policy": policy, "operations": operations},
        })
    return access


def approved_inbox_retry(proof: object) -> dict:
    epochs = {"streamSequence", "attemptGeneration"}
    identities = {"commandId", "transactionId", "ownerFence"}
    require(isinstance(proof, dict) and set(proof) == epochs | identities | {"requestId"},
            "approved inbox retry must contain the complete original selector")
    require(all(positive_u64(proof[key]) for key in epochs), "approved inbox retry positions must be exact positive u64")
    require(all(isinstance(proof[key], str) and re.fullmatch(r"[0-9a-f]{64}", proof[key]) is not None
                and proof[key] != "0" * 64 for key in identities), "invalid approved inbox retry identity")
    request = proof["requestId"]
    require(isinstance(request, str) and 1 <= len(request.encode()) <= 256 and "\0" not in request,
            "invalid approved inbox retry request ID")
    return dict(proof)


def inbox_binding(source: dict, command: dict, namespace: str, incarnation: int, entity: str) -> dict:
    require(isinstance(source, dict) and INBOX_FIELDS <= set(source) <= INBOX_FIELDS | {"approvedRetry"},
            "inbox inputs must be closed")
    for key in ("id", "principalSubject"):
        value = source[key]
        require(isinstance(value, str) and re.fullmatch(r"[^\x00-\x1f\x7f]{1,128}", value) is not None
                and len(value.encode()) <= 128, f"invalid inbox {key}")
    for key in ("stream", "consumer", "processingScope", "filterSubject"):
        value = source[key]
        pattern = r"[a-zA-Z0-9-][a-zA-Z0-9_-]*(?:\.[a-zA-Z0-9_-]+)*" if key == "filterSubject" else (
            r"[a-zA-Z0-9-][a-zA-Z0-9_-]*"
        )
        require(isinstance(value, str) and len(value) <= 128 and re.fullmatch(pattern, value) is not None,
                f"invalid inbox {key}")
    qualification = source["qualification"]
    require(isinstance(qualification, dict) and set(qualification) == QUALIFICATION_FIELDS,
            "inbox stream qualification must be closed")
    budget = source["budget"]
    require(isinstance(budget, dict) and set(budget) == BUDGET_FIELDS
            and all(type(value) is int and 0 <= value <= MAX_U64 for value in budget.values())
            and all(budget[key] > 0 for key in ("cpuFuel", "memoryBytes", "wallTimeMillis"))
            and budget["childCalls"] == budget["outboundRequests"] == 0, "invalid strict inbox activation budget")
    window = source["duplicateWindowMillis"]
    require(type(window) is int and 1000 <= window <= 86_400_000, "invalid inbox duplicate window")
    transaction = {"namespace": namespace, "incarnation": incarnation, "entity": entity,
                   "processingScope": source["processingScope"], "qualification": dict(qualification),
                   "duplicateWindowMillis": window, "stateReadBytes": 1024 * 1024, "stateWriteBytes": 64 * 1024,
                   "effectCount": 2}
    if "approvedRetry" in source:
        transaction["approvedRetry"] = approved_inbox_retry(source["approvedRetry"])
    return {key: source[key] for key in ("id", "principalSubject", "stream", "consumer", "filterSubject")} | {
        "tenant": command["metadata"]["tenant"],
        **{key: command["spec"]["target"][key] for key in ("service", "contract", "function", "route")},
        "budget": dict(budget),
        "transaction": transaction,
    }


def effect_installations(companion: bytes, declaration: dict, selections: dict,
                         assets: dict[str, bytes]) -> dict:
    families = {"deferredHttp": (HTTP_REQUIREMENTS, reference_http_requirements),
                "deferredEvent": (EVENT_REQUIREMENTS, reference_event_requirements)}
    require(isinstance(selections, dict) and selections.keys() == families.keys()
            and isinstance(assets, dict) and set(assets) == {name for name, _ in families.values()},
            "both exact order-draft effect bindings and requirement assets are required")
    project = {"service": declaration["capsule"], "name": declaration["deployment"], "world": REFERENCE_WORLD}
    installed = {}
    identities = ("providerId", "credentialReference", "stagingBinding", "dispatchBinding")
    policies = ("stagingPolicies", "dispatchPolicies")
    fields = {*identities, *policies, "providerIncarnation"}
    authority = {"formatVersion": 1, "mode": "signed-service-integration"}

    def identity(value):
        return isinstance(value, str) and 0 < len(value.encode("utf-8")) <= 256 and not any(
            unicodedata.category(char) == "Cc" for char in value)

    for name, (asset, requirements) in families.items():
        selected = selections[name]
        required = fields | ({"dispatchAuthority"} if name == "deferredEvent" else set())
        require(isinstance(selected, dict) and required <= selected.keys() <= fields | {"dispatchAuthority"},
                "closed order-draft provider installation required")
        require(all(identity(selected[field]) for field in identities), "invalid provider installation identity")
        pinned(selected["providerIncarnation"], "")
        for field in policies:
            entries = selected[field]
            require(isinstance(entries, list) and 1 <= len(entries) <= 8 and all(map(identity, entries))
                    and len(entries) == len(set(entries)), "invalid provider policy identities")
        if "dispatchAuthority" in selected:
            require(encode(selected["dispatchAuthority"]) == encode(authority), "invalid effect dispatch authority")
        raw = assets[asset]
        actual = decode(raw, 8192)
        require(isinstance(actual, dict), "closed order-draft requirements required")
        expected = requirements(project, companion, actual.get("idempotencyProfile"))
        require(encode(actual) == encode(expected), "order-draft requirements do not match the selected companion")
        installed[name] = {**selected, "requirementsDigest": digest(raw)}
    return installed


def verify_effect_inspection(family: str, raw: bytes, selected: dict, requirements: dict) -> None:
    report = decode(raw, 256 * 1024)
    require(isinstance(report, dict) and set(report) == {"schemaVersion", "adapters"}
            and report["schemaVersion"] == f"latent.configured-{family}-effect-inspection.v1"
            and isinstance(report["adapters"], list), f"invalid configured {family} effect inspection")
    field, prefix = ("endpointIncarnation", "") if family == "http" else ("configurationDigest", "sha256:")
    expected = {"provider": selected["providerId"], "adapter": requirements["adapter"],
                "payload_format": requirements["payloadFormat"], "intent_format": 1,
                "idempotency_profile": requirements["idempotencyProfile"]}
    matches = [row for row in report["adapters"] if isinstance(row, dict)
               and row.get(field) == prefix + selected["providerIncarnation"]
               and isinstance(row.get("profile"), dict)
               and all(encode(row["profile"].get(key)) == encode(value) for key, value in expected.items())]
    require(len(matches) == 1, f"configured {family} inspection must match one selected provider incarnation and signed profile")


def derive(companion: bytes, published: dict, *, entity: str, incarnation: str,
           result_policy: str, state_policies: list[str], inbox_source: dict | None = None,
           effect_bindings: dict | None = None, effect_assets: dict[str, bytes] | None = None) -> dict:
    """Emit constraints only. Signing, namespace creation and grants stay separate."""
    require(entity in ENTITIES, "only the two finite synthetic draft entities are supported")
    require(positive_u64(incarnation), "namespace incarnation must be exact positive u64")
    require(isinstance(published, dict) and set(published) == {
        "componentDigest", "publication", "revision", "deploymentGeneration", "companionDigest"},
        "published order-draft inputs must be closed")
    component = pinned(published["componentDigest"], "sha256:")
    publication = pinned(published["publication"], "publication:sha256:")
    revision = pinned(published["revision"], "revision-v1:sha256:")
    companion_digest = pinned(published["companionDigest"], "sha256:")
    require(companion_digest == digest(companion), "published companion does not match its exact bytes")
    generation = published["deploymentGeneration"]
    require(type(generation) is int and 1 <= generation <= MAX_U64, "published deployment generation must be u64")
    require(isinstance(result_policy, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,127}", result_policy) is not None,
            "result-read policy identity is invalid")
    require(isinstance(state_policies, list) and 1 <= len(state_policies) <= 8
            and len(set(state_policies)) == len(state_policies)
            and all(isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,127}", value) for value in state_policies),
            "state policy identities must be finite and unique")
    require(len(companion) <= 128 * 1024, "order-draft companion exceeds its existing bound")
    declaration = json.loads(companion)
    declaration = validate(companion, capsule=declaration.get("capsule"),
        deployment=declaration.get("deployment"), binding=declaration.get("binding"))
    require(declaration["namespace"] == "order-drafts-" + entity, "companion belongs to another draft namespace")
    require(declaration["stateSchema"] == digest((ROOT / "examples/stateful-reference/state-schema.json").read_bytes()),
            "companion state schema differs from the maintained application")
    require(declaration["operations"] == [
        {"operation": name, "mode": mode, "inputFormat": "lsf-wit-values-v1", "resultFormat": "lsf-wit-values-v1"}
        for name, mode in (("edit", "strict-command"), ("query", "fresh-query"))],
        "companion does not describe the exact common application operations")
    base = "/drafts/" + entity
    triggers, operations = [], []
    for mode, function, method, host in (
        ("command", "edit", "POST", HOST), ("query", "query", "GET", HOST),
        ("result", "edit", "GET", HOST), ("query", "query", "GET", entity + "-read.test:19092"),
    ):
        name = "order-draft-" + entity + "-" + mode + ("-ssr" if host != HOST else "")
        suffix = "edit" if mode == "command" else mode
        route = {
            "profile": "transaction-http-v1", "scheme": "http", "host": host,
            "path": base + "/" + suffix, "pathMatch": "exact", "method": method,
            "transactionMode": mode, "namespace": declaration["namespace"], "incarnation": incarnation,
            "stateSchema": declaration["stateSchema"], "companionDigest": companion_digest,
            "stateBinding": declaration["binding"], "resultPolicy": result_policy, "entity": entity,
        }
        if mode == "command":
            route["preconditionKey"] = base64.b64encode(("drafts/" + entity + "/draft").encode()).decode()
        triggers.append({"apiVersion": "latent.dev/v1alpha1", "kind": "HttpTrigger",
            "metadata": {"name": name, "tenant": "examples"}, "spec": {"target": {
                "service": declaration["capsule"], "contract": CONTRACT, "function": function,
                "route": declaration["deployment"], "publication": publication, "revision": revision,
                "deploymentGeneration": generation}, "configuration": route}})
    for function in ("edit", "query"):
        operations.append({"tenant": "examples", "componentDigest": component, "publication": publication,
            "contract": CONTRACT, "function": function, "deployment": declaration["deployment"],
            "route": declaration["deployment"], "binding": declaration["binding"], "companionDigest": companion_digest,
            "incarnation": int(incarnation), "resultPolicy": result_policy, "statePolicies": list(state_policies),
            "entity": entity})
    require((effect_bindings is None) == (effect_assets is None), "order-draft effect selections require captured assets")
    if effect_bindings is not None:
        operations[0].update(effect_installations(companion, declaration, effect_bindings, effect_assets))
    inputs = {"schemaVersion": "latent.stateful-reference.deployment-inputs.v1", "entity": entity,
              "namespace": declaration["namespace"], "triggers": triggers, "stateOperations": operations,
              "createsGrants": False, "signed": False, "nodeQualified": False}
    if inbox_source is not None:
        inputs["transactionalTrigger"] = inbox_binding(
            inbox_source, triggers[0], declaration["namespace"], int(incarnation), entity
        )
    return inputs


def read_effect_input(path: Path, maximum: int) -> bytes:
    require(path.is_file() and not path.is_symlink(), "bounded regular order-draft effect input required")
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    require(0 < len(raw) <= maximum, "order-draft effect input exceeds its byte limit")
    return raw


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--companion", type=Path)
    parser.add_argument("--published", type=Path)
    parser.add_argument("--entity", choices=ENTITIES)
    parser.add_argument("--incarnation")
    parser.add_argument("--result-policy")
    parser.add_argument("--state-policy", action="append")
    parser.add_argument("--inbox-binding", type=Path)
    parser.add_argument("--effect-bindings", type=Path, help="protected HTTP and JetStream installation selections")
    parser.add_argument("--http-provider-inspection", type=Path, help="latentd inspect-configured-http-effects output")
    parser.add_argument("--event-provider-inspection", type=Path, help="latentd inspect-configured-event-effects output")
    parser.add_argument("--renderer-selection", type=Path)
    parser.add_argument("--renderer-provider", type=Path, help="exact installed HTTP provider descriptor")
    parser.add_argument("--renderer-publication", help="admitted frontend publication for the read grant")
    parser.add_argument("--runtime-providers", type=Path, help="configuredProviders array from protected host inspection")
    parser.add_argument("--runtime-surface", type=Path, help="surface.json from the assembled draft build")
    parser.add_argument("--runtime-language", choices=("rust", "c", "typescript", "go", "java", "dotnet"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    backend_args = (args.companion, args.published, args.entity, args.incarnation, args.result_policy, args.state_policy)
    runtime_args = (args.runtime_providers, args.runtime_surface, args.runtime_language)
    if args.renderer_provider is not None or args.renderer_publication is not None:
        if (args.renderer_provider is None or args.renderer_publication is None
                or any(backend_args + runtime_args + (args.effect_bindings, args.inbox_binding, args.renderer_selection))):
            parser.error("renderer access requires --renderer-provider and --renderer-publication alone")
        provider = decode(read_effect_input(args.renderer_provider, 4096), 4096)
        access = renderer_access(provider, args.renderer_publication)
        with args.output.open("x", encoding="utf8", newline="\n") as stream:
            stream.write(json.dumps(access, indent=2) + "\n")
        return 0
    if not all(item is not None for item in backend_args):
        parser.error("draft routes require --companion, --published, --entity, --incarnation, --result-policy and --state-policy")
    if any(runtime_args) and not all(runtime_args):
        parser.error("runtime access requires --runtime-providers, --runtime-surface and --runtime-language")
    require(args.companion.is_file() and not args.companion.is_symlink()
            and args.companion.stat().st_size <= 128 * 1024, "companion must be a bounded regular file")
    require(args.published.is_file() and not args.published.is_symlink()
            and args.published.stat().st_size <= 16384, "publication inputs must be a bounded regular file")
    inbox_source = None
    if args.inbox_binding is not None:
        require(args.inbox_binding.is_file() and not args.inbox_binding.is_symlink()
                and args.inbox_binding.stat().st_size <= 16384, "inbox binding must be a bounded regular file")
        inbox_source = json.loads(args.inbox_binding.read_bytes())
        require(isinstance(inbox_source, dict), "inbox binding must be an object")
    effects = {}
    inspections = (("http", "deferredHttp", HTTP_REQUIREMENTS, args.http_provider_inspection),
                   ("event", "deferredEvent", EVENT_REQUIREMENTS, args.event_provider_inspection))
    require(args.effect_bindings is not None or all(path is None for _, _, _, path in inspections),
            "provider inspections require protected effect bindings")
    if args.effect_bindings is not None:
        selections = decode(read_effect_input(args.effect_bindings, 16384), 16384)
        require(isinstance(selections, dict), "order-draft effect bindings must be an object")
        assets = {name: read_effect_input(args.companion.parent / name, 8192)
                  for name in (HTTP_REQUIREMENTS, EVENT_REQUIREMENTS)}
        effects = {"effect_bindings": selections, "effect_assets": assets}
    value = derive(args.companion.read_bytes(), json.loads(args.published.read_bytes()), entity=args.entity,
                   incarnation=args.incarnation, result_policy=args.result_policy, state_policies=args.state_policy,
                   inbox_source=inbox_source, **effects)
    for family, key, asset, path in inspections:
        if path is not None:
            verify_effect_inspection(family, read_effect_input(path, 256 * 1024), selections[key], decode(assets[asset], 8192))
    if args.renderer_selection is not None:
        path = args.renderer_selection
        require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 16384,
                "renderer selection must be a bounded regular file")
        value["triggers"].extend(renderer_triggers(json.loads(path.read_bytes()), args.entity))
    if args.runtime_providers is not None:
        surface = decode(read_effect_input(args.runtime_surface, 65536), 65536)
        providers = decode(read_effect_input(args.runtime_providers, 65536), 65536)
        target = value["triggers"][0]["spec"]["target"]
        value["runtimeAccess"] = runtime_access(args.runtime_language, surface, providers, target, args.entity)
    with args.output.open("x", encoding="utf8", newline="\n") as stream:
        stream.write(json.dumps(value, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
