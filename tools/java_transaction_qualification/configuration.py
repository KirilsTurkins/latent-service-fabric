"""Explicit disposable production configuration; declarations do not grant access."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import socket

from tools.build_observation import file_identity
from tools.phase2_operator_process import read_json, write_json
from tools.phase2_operator_scenario import configure_node
from tools.rust_capsule_project import read_file

from .inputs import ComponentInput, decode, digest, require

TENANT = "examples"
SERVICE = "examples/transaction-java-aggregate"
EARLY_HTTP_SERVICE = "examples/transaction-java-forbidden-http-before-stage"
CONTRACT = "examples:transactional-aggregate/api@1.0.0"
NAMESPACE = "transactional-aggregate"
DEPLOYMENT = "transaction-java-aggregate"
RESULT_POLICY = "java-original-result-v1"
STATE_POLICY = "java-state"
STAGING_POLICY = "java-staging"
DISPATCH_POLICY = "java-dispatch"
RECIPIENT_CREDENTIAL = "java-put-once"
ALICE = "java-transaction-alice"
BOB = "java-transaction-bob"
FOREIGN = "java-transaction-foreign"
OPERATOR = "workflow-operator"
POLICY_PAGE_RECORDS = 16
# These credentials belong only to this private disposable test configuration.
TOKENS = {ALICE: "LSF-PUBLIC-JAVA-TRANSACTION-ALICE-TEST-ONLY",
          BOB: "LSF-PUBLIC-JAVA-TRANSACTION-BOB-TEST-ONLY",
          FOREIGN: "LSF-PUBLIC-JAVA-TRANSACTION-FOREIGN-TEST-ONLY"}
CLOCKS = {"clockMonotonic": ("latent:clock/monotonic@0.1.0", "now-nanos"),
          "clockWall": ("latent:clock/wall@0.1.0", "now-unix-millis")}

# An explicit disposable startup constraint. These twelve limits do not create
# a namespace, authorize a caller, select a schema, or approve retained work.
# They cover the separately authorized 4096-row/8 MiB namespace fixture with
# bounded space for original results, effects, tombstones and recovery records.
TENANT_QUOTA_PROFILE = {
    "stateKeys": 8192, "stateBytes": 16777216,
    "tombstoneKeys": 8192, "tombstoneBytes": 16777216,
    "resultRows": 8192, "resultBytes": 16777216,
    "effectRows": 8192, "effectBytes": 16777216,
    "payloadBytes": 16777216, "recoveryBytes": 8388608,
    "metadataRows": 8192, "metadataBytes": 16777216,
}


@dataclass(frozen=True)
class Configuration:
    path: Path
    value: dict
    authority: str
    recipient_origin: dict

    def selected(self, path: Path, operations: list[dict], *, diagnostic=False) -> Path:
        require(type(diagnostic) is bool and isinstance(operations, list) and len(operations) <= (15 if diagnostic else 12),
                "bounded-installed-operation-set")
        value = dict(self.value)
        value["state"] = dict(value["state"], operations=operations)
        require(len(json.dumps(value).encode()) <= 65536, "native-config-byte-bound")
        write_json(path, value)
        return path


def configure(directory: Path, signed: Path, compiler: Path, tls: Path,
              checkpoint: Path | None, recipient_port: int, credential: Path, *, deferred_endpoint=None,
              current_http_installation=None, protected_clock_only=False) -> Configuration:
    require(type(protected_clock_only) is bool and (not protected_clock_only
            or checkpoint is None and current_http_installation is None and deferred_endpoint is None),
            'explicit-protected-clock-without-deferred-installation')
    require(type(recipient_port) is int and 1 <= recipient_port <= 65535,
            "actual-recipient-listener-port")
    require(compiler.is_file() and not compiler.is_symlink()
            and ((checkpoint is None and (current_http_installation is not None or protected_clock_only))
                 or isinstance(checkpoint, Path) and checkpoint.is_file() and not checkpoint.is_symlink()),
            "native-owned-configuration-inputs")
    original = configure_node(directory, signed, TENANT)
    value = read_json(original)
    # Provision private empty directories only. The native protected owner must
    # still exclusively create both actual file anchors and certify emptiness.
    data = directory / "data"
    data.mkdir(mode=0o700)
    (data / "state").mkdir(mode=0o700)
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    authority = f"localhost:{port}"
    origin = {"scheme": "https", "host": "localhost", "port": recipient_port}
    value.update(securityProfile="external-capsule-v1", engine={"javaGuest": True},
        limits={"maximumComponentBytes": 32 * 1024 * 1024, "maximumPayloadBytes": 2 * 1024 * 1024},
        budgetProfile={"mode": "phase4", "maximumStateReadBytes": 4194304,
                       "maximumStateWriteBytes": 2097152, "maximumEffectCount": 1},
        capabilityPolicies={"formatVersion": 1, "maximumControlJobs": 2,
            "store": {"maximumRecords": 64, "maximumOutcomes": 256, "maximumCatalogBytes": 4194304,
                      "maximumReadOwners": 64, "maximumPageRecords": POLICY_PAGE_RECORDS}})
    value["cells"][0].update(capacity=2, queueCapacity=4, maximumMemoryBytes=134217728)
    value["execution"].update(maximumWallTimeMillis=120000)
    value["cache"].update(sourceBytes=128 * 1024 * 1024, compiledImageBytes=256 * 1024 * 1024)
    value["catalogs"].update(releaseEntries=8, deployments=8)
    value["audit"].update(records=4096, diskBytes=67108864)
    value["retention"].update(terminalEntries=128, terminalTtlMillis=120000)
    value["shutdownGraceMillis"] = 5000
    key = directory / "native.key"
    with key.open("xb") as target:
        target.write(bytes([83]) * 32)
    key.chmod(0o600)
    value["isolatedAot"] = {"compilerExecutable": str(compiler.resolve()),
        "compilerDigest": file_identity(compiler, "aot-compiler", 256 * 1024 * 1024)["digest"], "keyFile": "native.key",
        "blobRoot": "native-blobs", "receiptRoot": "native-receipts",
        "process": {"jobTimeoutMillis": 300000, "maximumOutputBytes": 134217728,
                    "addressSpaceBytes": 4294967296},
        "cache": {"entries": 8, "diskBytes": 536870912},
        "images": {"maximumImages": 4, "maximumImageBytes": 134217728, "maximumTotalBytes": 536870912}}
    value["credentials"] += [{"token": token, "subject": subject,
        "tenant": "foreign" if subject == FOREIGN else TENANT, "role": "invoke"}
        for subject, token in TOKENS.items()]
    value["httpIngress"] = {"formatVersion": 1, "bind": f"127.0.0.1:{port}",
        "transport": {"mode": "loopback"}, "authentication": {"mode": "bearer"},
        "browserOrigins": [{"authority": authority, "tenant": TENANT}],
        "limits": {"maximumConnections": 16, "maximumExchanges": 4,
                   "maximumBufferBytes": 50331648, "maximumRequestsPerConnection": 8}}
    providers = {"formatVersion": 1, "bindings": []}
    for name, (contract, _operation) in CLOCKS.items():
        providers[name] = {"identity": {"id": name, "tenant": TENANT, "service": "runtime-host", "epoch": 1}}
        providers["bindings"].append({"name": name + "-transaction", "tenant": TENANT,
            "consumerService": SERVICE, "providerService": "runtime-host",
            "contract": contract, "providerBinding": {
                "clockMonotonic": "clock-monotonic-installed",
                "clockWall": "clock-wall-installed"}[name]})
    providers["http"] = {"identity": {"id": "http", "tenant": TENANT,
        "service": "runtime-host", "epoch": 1},
        "configuration": {"formatVersion": 1, "publicRoots": False,
            "extraRoots": [list(read_file(tls / "ca.der", 65536))],
            "limits": {"maximumRequestBodyBytes": 32768, "maximumResponseBodyBytes": 32768,
                "maximumEncodedResponseBytes": 32768, "maximumHeaderBytes": 8192,
                "maximumHeaders": 32, "maximumRedirects": 0},
            "destinations": [{"origin": origin,
                "addresses": {"networks": ["127.0.0.1/32"], "specialAddresses": ["127.0.0.1"]},
                "resolution": {"kind": "static", "addresses": ["127.0.0.1"]},
                "allowedRequestHeaders": [], "redirectDestinations": []}]},
        "credentialDirectory": str(credential.parent),
        "credentials": [{"reference": RECIPIENT_CREDENTIAL, "file": credential.name,
                         "destination": 0, "header": "authorization"}]}
    value["providers"] = providers
    if deferred_endpoint is not None:
        from .current_recipient import endpoint
        require(isinstance(deferred_endpoint, dict)
                and deferred_endpoint == endpoint(origin, deferred_endpoint["endpointIncarnation"]),
                "exact-current-configured-http-endpoint")
        providers["http"]["deferred"] = [deferred_endpoint]
    if current_http_installation is not None:
        require(deferred_endpoint is not None
                and current_http_installation["deferred"] == [deferred_endpoint],
                "exact-current-installation-endpoint")
        selected = decode(json.dumps(current_http_installation).encode(), 65536)
        require(selected["identity"] == providers["http"]["identity"]
                and selected["configuration"]["extraRoots"] == [list(read_file(tls / "ca.der", 65536))],
                "same-current-provider-identity-and-tls-root")
        selected["credentialDirectory"] = str(credential.parent)
        selected["credentials"][0]["file"] = credential.name
        providers["http"] = selected
    from .state_configuration import declaration
    checkpoint_root = (directory / "installed-state-checkpoint" if checkpoint is None
                       else checkpoint.parent / "installed-state-checkpoint")
    checkpoint_root.mkdir(mode=0o700)
    value["state"] = declaration(checkpoint_root.resolve())
    value["state"]["tenantQuotas"] = [{"tenant": TENANT, "limits": dict(TENANT_QUOTA_PROFILE)}]
    path = directory / "bootstrap-node.json"
    write_json(path, value)
    return Configuration(path, value, authority, origin)


def installed(items: tuple[ComponentInput, ...], publications: dict[str, str],
              recipient_incarnation: str, *, credential_reference=RECIPIENT_CREDENTIAL,
              service_integration_dispatch=False) -> list[dict]:
    import re
    require(re.fullmatch(r"[0-9a-f]{64}", recipient_incarnation), "actual-recipient-incarnation")
    require(credential_reference in {RECIPIENT_CREDENTIAL, "java-current-http"},
            "explicit-current-recipient-credential-reference")
    require(type(service_integration_dispatch) is bool
            and (not service_integration_dispatch or credential_reference == 'java-current-http'),
            'explicit-current-service-integration-dispatch')
    result = []
    accepted = tuple(item for item in items if item.name != "forbidden-http")
    from .diagnostic_inputs import NAME
    from .inputs import VARIANTS
    expected_names = set(VARIANTS) - {"forbidden-http"}
    if any(item.name == NAME for item in accepted):
        expected_names.add(NAME)
    require(len(accepted) == len(expected_names) and {item.name for item in accepted} == expected_names,
            "exact-original-components-and-optional-diagnostic")
    require(set(publications) == {item.name for item in accepted}, "exact-admitted-publication-set")
    for item in accepted:
        require(re.fullmatch(r"publication:sha256:[0-9a-f]{64}", publications[item.name]),
                "actual-admitted-publication-required")
        raw = read_file(item.directory / "project/transaction-binding.json", 128 * 1024)
        require(digest(raw) == item.companion_digest, "original-companion-recheck")
        companion = decode(raw)
        require(companion["capsule"] == SERVICE and companion["namespace"] == NAMESPACE
                and companion["deployment"] == DEPLOYMENT and companion["binding"] == DEPLOYMENT,
                "exact-signed-operation-links")
        for operation in companion["operations"]:
            name = operation["operation"]
            require(name in {"update", "query", "scan"}
                    and operation["mode"] == ("strict-command" if name == "update" else "fresh-query"),
                    "exact-original-operation-mode")
            row = {"tenant": TENANT, "componentDigest": item.component_digest,
                "publication": publications[item.name], "contract": CONTRACT, "function": name,
                "deployment": DEPLOYMENT, "route": DEPLOYMENT, "binding": DEPLOYMENT,
                "companionDigest": item.companion_digest, "incarnation": 1,
                "resultPolicy": RESULT_POLICY, "statePolicies": [STATE_POLICY]}
            if name == "update" and item.requirements_digest:
                row["deferredHttp"] = {"requirementsDigest": item.requirements_digest,
                    "providerId": "http", "providerIncarnation": recipient_incarnation,
                    "credentialReference": credential_reference, "stagingBinding": "java-staging-installed",
                    "stagingPolicies": [STAGING_POLICY], "dispatchBinding": "java-dispatch-installed",
                    "dispatchPolicies": [DISPATCH_POLICY]}
                if service_integration_dispatch:
                    row['deferredHttp']['dispatchAuthority'] = {
                        'formatVersion': 1, 'mode': 'signed-service-integration'}
            result.append(row)
    count = len(expected_names) * 3
    require(len(result) == count and len({(row["publication"], row["function"]) for row in result}) == count,
            "exact-original-twelve-operation-set")
    return result


def active_operations(operations: list[dict], publication: str, component_digest: str) -> list[dict]:
    """Select one actual publication's three operations; create no authority."""
    import copy
    import re
    require(isinstance(operations, list) and 0 < len(operations) <= 15
            and re.fullmatch(r"publication:sha256:[0-9a-f]{64}", publication or "")
            and re.fullmatch(r"sha256:[0-9a-f]{64}", component_digest or ""),
            "explicit-active-publication-and-component")
    selected = [row for row in operations if row["publication"] == publication]
    require(len(selected) == 3 and {row["function"] for row in selected} == {"update", "query", "scan"}
            and all(row["componentDigest"] == component_digest and row["tenant"] == TENANT
                    and row["contract"] == CONTRACT and row["binding"] == DEPLOYMENT
                    and row["deployment"] == DEPLOYMENT and row["incarnation"] == 1
                    for row in selected), "exact-one-current-runtime-operation-set")
    return copy.deepcopy(selected)


def select_retained_dispatch(writer, legacy):
    """Select the earlier signed HTTP sender without registering a second guest."""
    active, = (op for op in writer if op['function'] == 'update')
    prior, = (op for op in legacy if op['function'] == 'update')
    left, right = active['deferredHttp'], prior['deferredHttp']
    require(all(active[key] == prior[key] for key in ('tenant', 'deployment', 'binding', 'incarnation', 'contract'))
            and all(active[key] != prior[key] for key in ('publication', 'componentDigest', 'companionDigest'))
            and left['dispatchAuthority'] == {'formatVersion': 1, 'mode': 'signed-service-integration'}
            and right['requirementsDigest'] != left['requirementsDigest']
            and left == dict(right, requirementsDigest=left['requirementsDigest'])
            and 'retainedDispatch' not in left, 'matching-current-service-only-dispatch')
    left['retainedDispatch'] = {key: prior[key] for key in ('publication', 'componentDigest', 'companionDigest')}
    left['retainedDispatch']['requirementsDigest'] = right['requirementsDigest']


def current_event_operations(item: ComponentInput, publication: str, provider_incarnation: str, *,
                             provider_id: str, credential_reference: str,
                             staging_binding: str, staging_policy: str,
                             dispatch_binding: str, dispatch_policy: str) -> list[dict]:
    """Select exact captured event inputs; these constraints do not grant authority."""
    import re
    import unicodedata
    from tools.transaction_guest_project import CURRENT_EVENT_PROFILE, EVENT_REQUIREMENTS, current_java_event_requirements
    require(item.name == "aggregate" and item.requirements_digest is None
            and isinstance(item.event_requirements_digest, str)
            and re.fullmatch(r"sha256:[0-9a-f]{64}", item.event_requirements_digest)
            and re.fullmatch(r"sha256:[0-9a-f]{64}", item.component_digest or "")
            and re.fullmatch(r"publication:sha256:[0-9a-f]{64}", publication or "")
            and re.fullmatch(r"[0-9a-f]{64}", provider_incarnation or ""),
            "explicit-current-event-component-and-provider")
    for identity in (provider_id, credential_reference, staging_binding, staging_policy, dispatch_binding, dispatch_policy):
        require(isinstance(identity, str) and 0 < len(identity.encode("utf-8")) <= 256
                and not any(unicodedata.category(ch) == "Cc" for ch in identity), "bounded-event-owner-identity")
    project = item.directory / "project"
    companion = read_file(project / "transaction-binding.json", 128 * 1024)
    requirements = read_file(project / EVENT_REQUIREMENTS, 8192)
    marker = decode(read_file(project / CURRENT_EVENT_PROFILE, 8192), 8192)
    require(digest(companion) == item.companion_digest and digest(requirements) == item.event_requirements_digest
            and isinstance(marker, dict) and set(marker) == {"schemaVersion", "idempotencyProfile"}
            and marker["schemaVersion"] == "latent.java.current-event-source-input.v1",
            "exact-current-event-captured-inputs")
    descriptor = decode(read_file(project / "capsule-project.json", 128 * 1024))
    expected = current_java_event_requirements(descriptor, companion, marker["idempotencyProfile"])
    require(decode(requirements, 8192) == expected and expected["capsule"] == SERVICE
            and expected["namespace"] == NAMESPACE and expected["deployment"] == DEPLOYMENT
            and expected["stateBinding"] == DEPLOYMENT, "exact-current-event-operation-scope")
    rows = []
    for name in ("update", "query", "scan"):
        row = {"tenant": TENANT, "componentDigest": item.component_digest, "publication": publication,
               "contract": CONTRACT, "function": name, "deployment": DEPLOYMENT, "route": DEPLOYMENT,
               "binding": DEPLOYMENT, "companionDigest": item.companion_digest, "incarnation": 1,
               "resultPolicy": RESULT_POLICY, "statePolicies": [STATE_POLICY]}
        if name == "update":
            row["deferredEvent"] = {"requirementsDigest": item.event_requirements_digest, "providerId": provider_id,
                                    "providerIncarnation": provider_incarnation, "credentialReference": credential_reference,
                                    "stagingBinding": staging_binding, "stagingPolicies": [staging_policy],
                                    "dispatchBinding": dispatch_binding, "dispatchPolicies": [dispatch_policy],
                                    "dispatchAuthority": {"formatVersion": 1, "mode": "signed-service-integration"}}
        rows.append(row)
    return active_operations(rows, publication, item.component_digest)


def with_event_provider(configuration: Configuration, path: Path, *, port: int, ca: Path,
                        credential: Path, qualification: dict) -> Configuration:
    """Capture one bounded disposable provider configuration; this grants no authority."""
    import copy
    import re
    require(isinstance(configuration, Configuration) and isinstance(path, Path) and path.is_absolute()
            and not path.exists() and not path.is_symlink(), "fresh-event-node-configuration")
    require(type(port) is int and 1 <= port <= 65535, "actual-event-listener-port")
    require(all(isinstance(item, Path) and item.is_absolute() and item.is_file() and not item.is_symlink()
                for item in (ca, credential)), "explicit-original-event-tls-and-credential-files")
    require(re.fullmatch(r"[A-Za-z0-9_.@-]{1,128}", credential.name) is not None
            and credential.name not in {".", ".."} and not credential.parent.is_symlink(),
            "protected-event-credential-path")
    root_bytes = read_file(ca, 65536)
    require(0 < len(root_bytes) <= 65536 and 0 < len(read_file(credential, 4096)) <= 4096,
            "bounded-original-event-tls-and-credential")
    fields = {"formatVersion", "serverVersion", "streamCreated", "maximumMessages", "maximumBytes",
              "maximumAgeMillis", "maximumMessageBytes"}
    require(isinstance(qualification, dict) and set(qualification) == fields
            and type(qualification["formatVersion"]) is int and qualification["formatVersion"] == 1
            and qualification["serverVersion"] == "2.14.6"
            and isinstance(qualification["streamCreated"], str)
            and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,9})?Z", qualification["streamCreated"])
            and all(type(qualification[name]) is int for name in
                    ("maximumMessages", "maximumBytes", "maximumAgeMillis", "maximumMessageBytes"))
            and qualification["maximumMessages"] == 64 and qualification["maximumBytes"] == 1048576
            and qualification["maximumAgeMillis"] == 0 and qualification["maximumMessageBytes"] == 65536,
            "exact-original-event-broker-qualification")
    value = copy.deepcopy(configuration.value)
    providers = value.get("providers")
    require(isinstance(providers, dict) and "events" not in providers, "one-explicit-event-provider")
    providers["events"] = {
        "identity": {"id": "events", "tenant": TENANT, "service": "event-host", "epoch": 1},
        "configuration": {"formatVersion": 1,
            "endpoint": {"serverName": "127.0.0.1", "peer": f"127.0.0.1:{port}", "allowNonPublicPeer": True},
            "publicRoots": False, "extraRoots": [list(root_bytes)],
            "topics": [{"tenant": TENANT, "topic": "updated", "subject": "lsf.deferred.allowed",
                        "stream": "DURABLE", "duplicateWindowMillis": 30000}],
            "idempotencyNamespace": "lsf-java-transaction-event", "maximumPayloadBytes": 8192,
            "timeoutMillis": 5000},
        "credentialDirectory": str(credential.parent), "credentialReference": "java-event-token",
        "credentialFile": credential.name,
        "deferred": [{"topic": "updated", "qualification": copy.deepcopy(qualification)}],
    }
    write_json(path, value)
    return Configuration(path, value, configuration.authority, configuration.recipient_origin)
