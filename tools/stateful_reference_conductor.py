"""Select actual admitted app publications through the existing operator APIs."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import base64
import json
from pathlib import Path
import re
from uuid import uuid4

from tools.dev_workflow.transaction_binding import validate
from tools.phase2_operator_process import require, write_json
from tools.phase2_operator_scenario import receipt
from tools.stateful_reference_deployment import derive

WORLD = "examples:order-draft/service@1.0.0"
STATE_CAPABILITY = "latent:state/key-value@0.2.0"
INTENT_CAPABILITY = "latent:intents/staging@0.1.0"
BUILD_TYPES = {language: "https://latent.dev/build/" + name + "/v1" for language, name in (
    ("rust", "rust-capsule"), ("c", "c-guest"), ("typescript", "typescript-capsule"),
    ("go", "go-capsule"), ("java", "java-capsule"), ("dotnet", "dotnet-capsule"))}


def digest(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def regular(directory: Path, name: str, maximum: int) -> bytes:
    require(directory.is_dir() and not directory.is_symlink(), "app-build-root-required")
    path = directory / name
    require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(directory.resolve()),
            "app-build-regular-owned-input")
    with path.open("rb") as source:
        data = source.read(maximum + 1)
    require(len(data) <= maximum, "app-build-input-byte-limit")
    return data


def decode(raw: bytes) -> dict:
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "duplicate-app-build-field")
            result[key] = value
        return result
    value = json.loads(raw, object_pairs_hook=pairs,
                       parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite-app-build-field")))
    require(isinstance(value, dict), "app-build-object-required")
    return value


@dataclass(frozen=True)
class Backend:
    language: str
    entity: str
    directory: Path
    publication: str
    component_digest: str
    compiler_inputs_digest: str
    source_snapshot_digest: str
    host_abi_digest: str
    companion: bytes
    deployment: dict

    @classmethod
    def read(cls, language: str, entity: str, directory: Path, publication: str) -> "Backend":
        require(language in BUILD_TYPES and entity in ("alice", "bob"), "finite-app-backend-selection")
        require(isinstance(publication, str) and re.fullmatch(r"publication:sha256:[0-9a-f]{64}", publication),
                "actual-app-publication-required")
        complete = decode(regular(directory, "BUILD-COMPLETE.json", 1_048_576))
        observation_raw = regular(directory, "build-observation.json", 262_144)
        observation = decode(observation_raw)
        source = regular(directory, "source-inputs.json", 4 * 1024 * 1024)
        component = regular(directory, "component.wasm", 32 * 1024 * 1024)
        manifest = decode(regular(directory, "capsule.json", 262_144))
        deployment = decode(regular(directory, "deployment.json", 262_144))
        companion = regular(directory, "transaction-binding.json", 128 * 1024)
        require(complete.get("formatVersion") == 1 and complete.get("packageAssembled") is True,
                "ordinary-assembled-app-build-required")
        require(observation.get("formatVersion") == 1 and observation.get("buildType") == BUILD_TYPES[language]
                and complete.get("observationDigest") == digest(observation_raw)
                and complete.get("sourceDigest") == digest(source) == observation.get("source", {}).get("snapshotDigest"),
                "actual-app-compiler-and-source-identity")
        require(component.startswith(b"\0asm\x0d\0\x01\0") and 0 < len(component) <= 32 * 1024 * 1024
                and digest(component) == complete.get("componentDigest") == observation.get("componentDigest")
                == manifest.get("component", {}).get("digest") == deployment.get("spec", {}).get("release")
                and manifest["component"].get("world") == WORLD
                and observation.get("componentSize") == len(component), "actual-app-component-identity")
        require(manifest.get("metadata", {}).get("tenant") == "examples"
                and deployment.get("metadata", {}).get("tenant") == "examples", "app-component-tenant")
        declaration = decode(companion)
        declaration = validate(companion, capsule=manifest["metadata"]["name"],
                               deployment=deployment["metadata"]["name"], binding=declaration.get("binding"))
        require(declaration["namespace"] == "order-drafts-" + entity, "app-component-entity-namespace")
        profile = declaration["hostAbiDigest"]
        require(re.fullmatch(r"sha256:[0-9a-f]{64}", profile), "app-component-host-identity")
        materials = observation.get("materials")
        parameters = observation.get("parameters")
        require(isinstance(materials, list) and 0 < len(materials) <= 256 and isinstance(parameters, dict),
                "actual-app-compiler-materials-required")
        # This is explicitly derived from the ordinary compiler's recorded
        # material/parameter bytes. It is not a claim of another tool execution.
        compiler_inputs = json.dumps({"materials": materials, "parameters": parameters},
                                    sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        return cls(language, entity, directory, publication, digest(component), digest(compiler_inputs),
                   digest(source), profile, companion, deployment)

    def observation(self) -> dict:
        return {"language": self.language, "entity": self.entity, "publication": self.publication,
                "componentDigest": self.component_digest, "compilerInputsDigest": self.compiler_inputs_digest,
                "compilerIdentityKind": "ordinary-build-recorded-materials-and-parameters",
                "sourceSnapshotDigest": self.source_snapshot_digest, "hostAbiDigest": self.host_abi_digest,
                "companionDigest": digest(self.companion)}


def grant_specifications(grants: list[dict]) -> dict:
    require(isinstance(grants, list) and 2 <= len(grants) <= 16,
            "explicit-app-state-and-intent-policy-grants")
    selected = {}
    for grant in grants:
        require(isinstance(grant, dict) and {"capability", "policy"} <= set(grant)
                and set(grant) <= {"capability", "policy", "operations"},
                "closed-app-deployment-grant")
        capability, policy = grant["capability"], grant["policy"]
        restriction = grant.get("operations", [])
        require(isinstance(capability, str) and capability not in selected
                and isinstance(policy, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,127}", policy)
                and isinstance(restriction, list) and len(restriction) <= 16
                and all(isinstance(operation, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,127}", operation)
                        for operation in restriction)
                and len(set(restriction)) == len(restriction), "bounded-app-deployment-grant")
        selected[capability] = (policy, frozenset(restriction))
    require({STATE_CAPABILITY, INTENT_CAPABILITY} <= selected.keys(), "explicit-app-state-and-intent-policy-grants")
    return selected


def prepare_backend(client, backend: Backend) -> None:
    """Prepare an admitted component before the browser's request deadline starts."""
    identity = {"id": backend.publication, "tenant": "examples"}
    lifecycle = client.call("release", "lifecycle", "--publication", backend.publication)
    status = lifecycle["data"].get("status")
    require(lifecycle["outcomeKnown"] is True and isinstance(status, dict),
            "known-app-publication-lifecycle")
    record = status.get("record")
    require(isinstance(record, dict) and record.get("publication") == identity
            and record.get("componentDigest") == backend.component_digest
            and record.get("state") == "RELEASE_LIFECYCLE_STATE_ADMITTED"
            and status.get("eligibility") == "RELEASE_LIVE_ELIGIBILITY_ELIGIBLE",
            "current-app-publication-lifecycle")
    generation = record.get("generation")
    require(isinstance(generation, str) and re.fullmatch(r"[1-9][0-9]{0,19}", generation)
            and int(generation) < 2**64, "bounded-app-publication-generation")
    prepared = client.call("--rpc-timeout-ms", "120000", "release", "prepare",
                           "--publication", backend.publication, "--lifecycle-generation", generation,
                           "--maximum-wait-ms", "120000", timeout=130)
    data = prepared["data"]
    require(prepared["outcomeKnown"] is True and isinstance(data, dict)
            and data.get("prepared") is True and data.get("executionAuthorized") is False and data == {
        "publication": identity, "lifecycleGeneration": generation,
        "componentDigest": backend.component_digest, "prepared": True, "executionAuthorized": False,
    }, "prepared-app-publication-identity")


def prepare_frontend(client, frontend: dict) -> dict:
    publication = frontend.get("publication") if isinstance(frontend, dict) else None
    require(isinstance(publication, str) and re.fullmatch(r"publication:sha256:[0-9a-f]{64}", publication),
            "admitted-app-frontend-publication-required")
    identity = {"id": publication, "tenant": "examples"}
    response = client.call("web", "get", "--publication", publication)
    data = response["data"]
    record, renderer = data.get("record"), data.get("renderer")
    require(response["outcomeKnown"] is True and isinstance(record, dict) and isinstance(renderer, dict)
            and record.get("publication") == identity and record.get("state") == "RELEASE_LIFECYCLE_STATE_ADMITTED"
            and data.get("eligibility") == "RELEASE_LIVE_ELIGIBILITY_ELIGIBLE"
            and renderer.get("profile") == "WEB_RENDERER_PROFILE_ANGULAR_SSR_COMPONENT_V1",
            "current-app-frontend-publication")
    generation, component = record.get("generation"), renderer.get("componentDigest")
    require(isinstance(generation, str) and re.fullmatch(r"[1-9][0-9]{0,19}", generation)
            and int(generation) < 2**64 and isinstance(component, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", component),
            "bounded-app-frontend-generation-and-component")
    prepared = client.call("--rpc-timeout-ms", "120000", "web", "prepare", "--publication", publication,
                           "--lifecycle-generation", generation, "--maximum-wait-ms", "120000", timeout=130)
    require(prepared["outcomeKnown"] is True and prepared["data"] == {
        "publication": identity, "lifecycleGeneration": generation, "componentDigest": component,
        "prepared": True, "executionAuthorized": False,
    }, "prepared-app-frontend-identity")
    return prepared["data"]


def select(client, backend: Backend, *, result_policy: str, state_policies: list[str], grants: list[dict],
           install_triggers: bool = True) -> dict:
    """Verify the deployment kept by native state admission and switch its HTTP triggers."""
    require(type(install_triggers) is bool, "explicit-app-trigger-switch")
    expected_grants = grant_specifications(grants)
    require(state_policies == [expected_grants[STATE_CAPABILITY][0]], "exact-installed-app-state-policy")
    declaration = decode(backend.companion)
    release = client.call("release", "get", "--publication", backend.publication)["data"]["release"]
    require(isinstance(release, dict) and release["publication"]["id"] == backend.publication
            and release["publication"]["tenant"] == "examples" and release["digest"] == backend.component_digest
            and release.get("admitted") is True and release.get("world") == WORLD
            and release.get("service") == declaration["capsule"]
            and isinstance(release.get("packageDigest"), str)
            and re.fullmatch(r"sha256:[0-9a-f]{64}", release["packageDigest"]), "actual-admitted-app-publication")
    name = backend.deployment["metadata"]["name"]
    deployed = client.call("deployment", "get", name, codes=(0, 6))["data"].get("deployment")
    require(isinstance(deployed, dict) and (deployed.get("publication") or {}).get("id") == backend.publication,
            "selected-app-deployment-identity")
    spec = deployed["manifest"]["spec"]
    require(spec["release"] == backend.component_digest and spec["service"] == declaration["capsule"]
            and grant_specifications(spec["grants"]) == expected_grants, "selected-app-deployment-identity")
    routes = client.call("route", "get")["data"]["snapshot"]["services"]
    selected = [row for row in routes if row["routeId"] == name]
    require(len(selected) == 1 and len(selected[0]["revisions"]) == 1, "one-selected-app-revision")
    published = {"componentDigest": backend.component_digest, "publication": backend.publication,
                 "revision": selected[0]["revisions"][0]["revisionId"],
                 "deploymentGeneration": int(deployed["generation"]), "companionDigest": digest(backend.companion)}
    inputs = derive(backend.companion, published, entity=backend.entity, incarnation="1",
                    result_policy=result_policy, state_policies=state_policies)
    if install_triggers:
        prepare_backend(client, backend)
    mutations = []
    for trigger in inputs["triggers"] if install_triggers else []:
        trigger_name = trigger["metadata"]["name"]
        previous = client.call("trigger", "get", trigger_name, codes=(0, 6))["data"]
        operation = f"app-trigger-{uuid4().hex}"
        source = client.directory / f"{operation}.json"
        write_json(source, trigger)
        result = client.call("trigger", "apply", source, "--operation-id", operation,
                             "--expected-generation", previous["trigger"]["generation"] if previous["trigger"] else "0",
                             "--expected-state-version", previous["stateVersion"])
        mutations.append(receipt(result, operation))
    return {"backend": backend.observation(), "published": published, "deployment": deployed,
            "triggerReceipts": mutations, "nodeSelectionObserved": True, "httpTriggersSelected": install_triggers,
            "browserQualified": False}


def attest_originals(client, backend: Backend, browser: dict) -> list[dict]:
    """Use the current Alice client profile for real original-command lookup."""
    require(backend.entity == "alice" and browser.get("language") == backend.language,
            "original-browser-backend-association")
    records = []
    delivered = browser["deliveredCommits"]
    require(isinstance(delivered, list) and len(delivered) == 2, "original-app-delivered-commits")
    ordered = [(browser["lostCommit"], True), (browser["lostRejection"], False)]
    ordered.extend((item, True) for item in delivered)
    for observed, committed in ordered:
        expected = "COMMAND_OUTCOME_COMMITTED" if committed else "COMMAND_OUTCOME_REJECTED"
        require(isinstance(observed, dict) and re.fullmatch(r"[A-Za-z0-9._-]{1,128}", observed["clientKey"]),
                "original-browser-client-key")
        actual = client.call("transaction", "lookup", "--namespace", "order-drafts-alice",
                             "--incarnation", "1", "--authorization-publication", backend.publication,
                             "--operation", "edit", "--entity", "alice",
                             "--client-key", observed["clientKey"], codes=(0,) if committed else (3,))["data"]["command"]
        require(isinstance(actual, dict) and actual["commandId"] == observed["commandId"]
                and actual["metadataDurable"] is True and actual["outcome"] == expected
                and actual["applicationStateCommitted"] is committed
                and actual["source"]["publicationId"] == backend.publication
                and actual["source"]["componentDigest"] == backend.component_digest
                and actual["source"]["stateSchema"] == decode(backend.companion)["stateSchema"]
                and actual["key"]["entity"] == "alice"
                and actual["key"]["clientKey"] == observed["clientKey"], "actual-original-app-command")
        retained = actual["retainedResult"]
        require(retained["kind"] == ("success" if committed else "business-rejection")
                and retained["value"]["payload"]["encoding"] == "base64", "actual-original-app-result")
        encoded = retained["value"]["payload"]["data"]
        body = base64.b64decode(encoded, validate=True)
        require(base64.b64encode(body).decode() == encoded and len(body) <= 192 * 1024
                and digest(body) == observed["resultDigest"], "original-app-result-byte-identity")
        effects = observed["effectIds"]
        require(isinstance(effects, list) and len(effects) == (2 if committed else 0),
                "original-app-effect-count")
        if committed:
            require(actual["commit"]["effectIds"] == effects, "original-app-atomic-effect-set")
        effect_records = []
        for effect_id in effects:
            require(isinstance(effect_id, str) and re.fullmatch(r"[0-9a-f]{64}", effect_id), "original-app-effect-id")
            effect = client.call("transaction", "effect", "--namespace", "order-drafts-alice",
                                 "--incarnation", "1", "--authorization-publication", backend.publication,
                                 "--operation", "edit", "--entity", "alice", "--client-key", observed["clientKey"],
                                 "--effect-id", effect_id)["data"]["effect"]
            require(effect["effectId"] == effect_id and effect["commandId"] == actual["commandId"]
                    and effect["commandAttemptId"] == actual["attemptId"], "actual-original-app-effect-link")
            effect_records.append(effect)
        records.append({"command": actual, "effects": effect_records, "browserResultDigest": observed["resultDigest"]})
    return records
