"""Package the reviewed preserved components; no guest compiler is invoked."""
from __future__ import annotations

import json
from pathlib import Path
import time

from tools.build_observation import build_environment, file_identity
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import fresh, inventory, read_file, snapshot, write_json
from tools.transaction_guest_project import package_companion

from .inputs import ComponentInput, WORLD, decode, digest, load, require

COMPANION_MEDIA = "application/vnd.latent.transaction-binding.v1+json"
LAYER_MEDIA = {"component.wasm": ("component", "application/wasm"),
               "capsule.json": ("capsule-manifest", "application/vnd.latent.capsule.manifest.v1+json"),
               "contracts.json": ("contracts", "application/vnd.latent.contracts.v1+json"),
               "wit-lock.json": ("wit-lock", "application/vnd.latent.wit-lock.v1+json")}
REPOSITORY = "https://github.com/KirilsTurkins/latent-service-fabric"
SCHEMA_ASSETS = ("application-schema-inputs.json", "schemas/application-aggregate-v1.schema.json",
                 "schemas/application-aggregate-v2.schema.json", "src/dev/latent/app/Capsule.java")
CODEC_ASSET = "src/dev/latent/app/AggregateCodec.java"


def schema_assets(files):
    """Retain exact compiler-captured declarations/source; this grants no review."""
    if "application-schema-inputs.json" not in files:
        return {}
    require(all(path in files and 0 < len(files[path]) <= 262144 for path in SCHEMA_ASSETS),
            "complete-original-schema-source-assets-required")
    declaration = decode(files[SCHEMA_ASSETS[0]])
    require(declaration.get("schemaVersion") == "latent.java.application-schema-inputs.v1"
            and declaration.get("variant") in ("legacy-v1", "compatible-v2", "writer-v2")
            and declaration.get("sourceDigest") == digest(files["src/dev/latent/app/Capsule.java"])
            and all(declaration.get(name) is False for name in
                    ("publicationReviewGranted", "componentCompiled", "stateExecutionQualified")),
            "captured-schema-declaration-is-not-native-review")
    selected = {path: files[path] for path in SCHEMA_ASSETS}
    if declaration.get("effect") == "current-http":
        from tools.transaction_guest_project import CURRENT_HTTP_PROFILE
        require(CURRENT_HTTP_PROFILE in files and 0 < len(files[CURRENT_HTTP_PROFILE]) <= 8192,
                "signed-current-http-profile-marker-required")
        marker = decode(files[CURRENT_HTTP_PROFILE], 8192)
        require(isinstance(marker, dict) and set(marker) == {"schemaVersion", "idempotencyProfile"}
                and marker["schemaVersion"] == "latent.java.current-http-source-input.v1",
                "closed-signed-current-http-marker")
        selected[CURRENT_HTTP_PROFILE] = files[CURRENT_HTTP_PROFILE]
    from tools.transaction_guest_project import CURRENT_EVENT_PROFILE, EVENT_REQUIREMENTS
    if CURRENT_EVENT_PROFILE in files or EVENT_REQUIREMENTS in files:
        require(declaration.get("effect") == "event" and CURRENT_EVENT_PROFILE in files
                and EVENT_REQUIREMENTS in files and 0 < len(files[CURRENT_EVENT_PROFILE]) <= 8192,
                "signed-current-event-profile-marker-required")
        marker = decode(files[CURRENT_EVENT_PROFILE], 8192)
        require(isinstance(marker, dict) and set(marker) == {"schemaVersion", "idempotencyProfile"}
                and marker["schemaVersion"] == "latent.java.current-event-source-input.v1",
                "closed-signed-current-event-marker")
        selected[CURRENT_EVENT_PROFILE] = files[CURRENT_EVENT_PROFILE]
    if declaration["variant"] != "legacy-v1":
        require(CODEC_ASSET in files and 0 < len(files[CODEC_ASSET]) <= 262144,
                "original-compatible-reader-codec-required")
        selected[CODEC_ASSET] = files[CODEC_ASSET]
    return selected


def captured_assets(item, files):
    assets = {path: raw for path, raw in files.items() if path.startswith('wit/') and path.endswith('.wit')}
    assets.update({name: files[name] for name in ('state-schema.json', 'transaction-profile.json')})
    assets.update(schema_assets(files))
    if item.requirements_digest:
        assets['deferred-http-requirements.json'] = files['deferred-http-requirements.json']
    from tools.transaction_guest_project import CURRENT_EVENT_PROFILE, EVENT_REQUIREMENTS, current_java_event_requirements
    if getattr(item, "event_requirements_digest", None) is not None:
        require(CURRENT_EVENT_PROFILE in files and EVENT_REQUIREMENTS in files
                and "transaction-binding.json" in files and "capsule-project.json" in files
                and digest(files[EVENT_REQUIREMENTS]) == item.event_requirements_digest,
                "current-marker-requires-exact-signed-event-requirements")
        marker = decode(files[CURRENT_EVENT_PROFILE], 8192)
        expected = current_java_event_requirements(decode(files["capsule-project.json"]),
                                                   files["transaction-binding.json"], marker["idempotencyProfile"])
        require(decode(files[EVENT_REQUIREMENTS], 8192) == expected, "signed-event-requirements-drift")
        assets[EVENT_REQUIREMENTS] = files[EVENT_REQUIREMENTS]
    elif CURRENT_EVENT_PROFILE in files or EVENT_REQUIREMENTS in files:
        raise ValueError("unselected-current-event-requirements")
    if 'java-current-http-profile.json' in files:
        require(item.requirements_digest is not None, 'current-marker-requires-signed-effect-requirements')
        assets['java-current-http-profile.json'] = files['java-current-http-profile.json']
    if item.name == 'put-once-poststage-http-denial':
        assets['java-poststage-http-denial-input.json'] = files['java-poststage-http-denial-input.json']
    if item.name == 'put-once-values':
        assets['transaction-value-inputs.json'] = files['transaction-value-inputs.json']
    if item.name in {'forbidden-http', 'forbidden-http-before-stage', 'forbidden-child'}:
        require('java-current-http-profile.json' not in files and item.requirements_digest is None
                and 0 < len(files[SCHEMA_ASSETS[-1]]) <= 262144,
                'original-forbidden-source-without-effect-marker')
        assets[SCHEMA_ASSETS[-1]] = files[SCHEMA_ASSETS[-1]]
        if item.name == 'forbidden-http-before-stage':
            assets['java-early-http-denial-input.json'] = files['java-early-http-denial-input.json']
    return assets


def prepare(item: ComponentInput, output: Path, contracts: Path, signer: Path, command: Commands):
    output.mkdir()
    files = snapshot(item.directory / "project")
    project = decode(files["capsule-project.json"])
    component = read_file(item.directory / "component.wasm", 32 * 1024 * 1024)
    require(digest(component) == item.component_digest, "original-component-recheck")
    for name in ("source-inputs.json", "source.tar.gz", "recipe-inputs.json", "compiler-inputs.json"):
        (output / name).write_bytes(read_file(item.directory / name, 32 * 1024 * 1024))
    report_raw = read_file(item.directory / "report.json")
    (output / "compiler-report.json").write_bytes(report_raw)
    report = decode(report_raw)
    (output / "component.wasm").write_bytes(component)
    write_json(output / "wit-inputs.json", {"world": WORLD, "sources": [
        {"path": path, "content": raw.decode("utf-8")} for path, raw in files.items()
        if path.startswith("wit/") and path.endswith(".wit")]})
    command.run(item.name + "-contracts", contracts, output / "wit-inputs.json", output / "derived")
    for name in ("contracts.json", "wit-lock.json"):
        (output / name).write_bytes(read_file(output / "derived" / name))
    surface = decode(read_file(output / "derived/surface.json"))
    seed = decode(read_file(Path(__file__).resolve().parents[2] / "examples/echo-contract/capsule.json"))
    seed["metadata"] = {"tenant": project["tenant"], "name": project["service"]}
    seed["component"] = {"digest": item.component_digest, "version": project["version"], "world": WORLD}
    seed["exports"], seed["imports"] = surface["exports"], [{"contract": name, "optional": False} for name in surface["imports"]]
    seed["execution"].update(limits=project["limits"], threading="single-threaded", snapshotEligible=False, fusionEligible=False)
    write_json(output / "capsule.json", seed)
    layers = [{"path": name, "source": name, "role": role, "mediaType": media}
              for name, (role, media) in LAYER_MEDIA.items()]
    companion = package_companion(output, project, files)
    require(companion == ("transaction-binding.json", "asset", COMPANION_MEDIA), "actual-companion-layer-contract")
    assets = captured_assets(item, files)
    if "transaction-diagnostic-inputs.json" in files:
        from .diagnostic_inputs import declaration
        declaration(files["transaction-diagnostic-inputs.json"], files)
        assets["transaction-diagnostic-inputs.json"] = files["transaction-diagnostic-inputs.json"]
    if "application-schema-inputs.json" in files:
        recipe = Path(__file__).resolve().parents[2] / "contracts/state/java-aggregate-v1-to-v2-migration.json"
        assets["java-aggregate-v1-to-v2-migration.json"] = read_file(recipe)
    layers.append({"path": companion[0], "source": companion[0], "role": companion[1], "mediaType": companion[2]})
    for path, raw in assets.items():
        (output / path).parent.mkdir(parents=True, exist_ok=True)
        (output / path).write_bytes(raw)
        layers.append({"path": path, "source": path, "role": "asset",
                       "mediaType": "text/plain" if path.endswith((".wit", ".java")) else "application/json"})
    write_json(output / "package-source.json", {"formatVersion": 1, "kind": "capsule", "name": "java718-" + item.name,
               "version": project["version"], "entrypoint": "component.wasm", "annotations": {}, "layers": layers})
    seed = decode(read_file(Path(__file__).resolve().parents[2] / "examples/echo-contract/deployment.json"))
    seed["metadata"] = {"tenant": project["tenant"], "name": project["name"]}
    seed["spec"].update(service=project["service"], release=item.component_digest, grants=[], resources=project["limits"])
    write_json(output / "deployment.json", seed)
    _fixture(item, output, files, report, contracts, signer)


def _fixture(item, output, files, report, contracts, signer):
    # These are actual retained compiler material identities, plus the current
    # native metadata/signing tools. The model is synthetic test trust, expressly
    # not an observation of another Java compiler execution.
    materials = list(report["details"]["tools"])
    for name, data in (("source-snapshot", read_file(output / "source-inputs.json", 4*1024*1024)),
                       ("build-recipe", read_file(output / "recipe-inputs.json", 4*1024*1024)),
                       ("compiler-closure", read_file(output / "compiler-inputs.json", 4*1024*1024)),
                       ("toolchain-config", files["vendor/lsf/tools/toolchain.toml"]),
                       ("dependency-lock", files["vendor/lsf/sdk/java-guest/feasibility/dependencies.lock.json"]),
                       ("generated-bindings", json.dumps(report["details"]["bindings"], sort_keys=True).encode())):
        materials.append({"name": name, "digest": digest(data), "size": len(data)})
    source = decode(read_file(output / "package-source.json"))
    package_files = {"package-source.json": read_file(output / "package-source.json")}
    package_files.update({layer["source"]: read_file(output / layer["source"], 32*1024*1024) for layer in source["layers"]})
    raw = inventory(package_files)
    (output / "package-inputs.json").write_bytes(raw)
    materials.append({"name": "package-inputs", "digest": digest(raw), "size": len(raw)})
    materials += [file_identity(contracts, "contracts-tool"), file_identity(signer, "packager")]
    model = {"formatVersion": 1, "buildType": "https://latent.dev/build/java-capsule/v1",
             "source": {"repository": REPOSITORY, "revision": item.source_digest[7:], "snapshotDigest": item.source_digest,
                        "repositoryTrust": "operator-asserted", "capture": "explicit-input-files"},
             "componentDigest": item.component_digest, "componentSize": len(read_file(output / "component.wasm")),
             "materials": sorted(materials, key=lambda row: row["name"]),
             "parameters": {"compiler": "teavm-c", "entryPoint": "dev.latent.app.Capsule", "target": "wasm32-wasip1",
                            "bindings": "lsf-java-wit-v1", "optimization": "O2", "javaHeapBytes": 4194304},
             "startedAt": 0, "finishedAt": 0, "reproducibility": "not-checked", "hermetic": False,
             "dependencyCompleteness": "declared-inputs-incomplete"}
    write_json(output / "fixture-provenance-input.json", {
        "schemaVersion": "latent.component.signing-fixture-input.v1", "evidenceKind": "synthetic-native-package-trust",
        "compilerSource": item.compiler_source, "compilerReportDigest": digest(read_file(output / "compiler-report.json")),
        "sourceArchiveDigest": digest(read_file(output / "source.tar.gz", 32*1024*1024)),
        "sourceSnapshotDigest": item.source_digest, "componentDigest": item.component_digest,
        "companionDigest": item.companion_digest, "requirementsDigest": item.requirements_digest,
        "compilerExecutedBySigner": False, "packagedDistributionQualified": False,
        "signedNodeExecutionQualified": False, "provenanceModel": model})


def package(portable: Path, output: Path, contracts_tool: Path, signer: Path, *, timeout=600, diagnostic=None) -> Path:
    require(type(timeout) is int and 0 < timeout <= 1800, "original-packaging-deadline")
    items = load(portable)
    if diagnostic is not None:
        from .diagnostic_inputs import NAME
        require(isinstance(diagnostic, ComponentInput) and diagnostic.name == NAME
                and diagnostic.component_digest not in {item.component_digest for item in items},
                "one-separate-diagnostic-component-required")
        items += (diagnostic,)
    return _package_items(items, output, contracts_tool, signer, timeout=timeout)


def package_current(selections, output: Path, contracts_tool: Path, signer: Path, *, timeout=600) -> Path:
    """Sign explicit current selections without accepting or rewriting historical r3."""
    from .current_inputs import CurrentSelection, load_current
    require(isinstance(selections, tuple) and 0 < len(selections) <= 6,
            "bounded-explicit-current-java-selection")
    require(all(isinstance(row, tuple) and len(row) == 2 and isinstance(row[0], Path)
                and isinstance(row[1], CurrentSelection) for row in selections),
            "current-java-directory-and-material-selection")
    items = tuple(load_current(directory, selected) for directory, selected in selections)
    require(len({item.name for item in items}) == len(items)
            and len({item.component_digest for item in items}) == len(items)
            and len({item.compiler_source for item in items}) == 1
            and {"aggregate", "forbidden-http"} <= {item.name for item in items},
            "distinct-current-java-original-and-negative-selection")
    return _package_items(items, output, contracts_tool, signer, timeout=timeout,
                          compiler_source=items[0].compiler_source)


def package_captured_event(directory: Path, selected, output: Path, contracts_tool: Path, signer: Path, *, timeout=600) -> Path:
    """Sign the independently pinned event capture with disposable fixture trust only."""
    from .current_inputs import CurrentSelection, load_current
    require(isinstance(directory, Path) and isinstance(selected, CurrentSelection)
            and type(timeout) is int and 0 < timeout <= 1800, "explicit-event-capture-and-deadline")
    captures = {
        '9a19b0239ae66f88ec2b2f51013f7b60c3d3c71f': ('java-current-event-capture-9a19-2026-11-08.json',
                                                      'fixture-sign-captured-event-java-input'),
        '49eaca04be33f71d993e093576343ee89afb0cf0': ('java-current-event-capture-49ea-2026-11-08.json',
                                                      'fixture-sign-live-event-java-input'),
        'e23f1f7b06f7efc104a1ab14b085641e7fe97b8b': ('java-current-event-capture-e23-2026-11-08.json',
                                                      'fixture-sign-recovery-event-java-input'),
    }
    require(selected.source_commit in captures, 'closed-event-capture-source')
    packet_name, signing_mode = captures[selected.source_commit]
    packet = decode(read_file(Path(__file__).resolve().parents[2] / 'docs/testing/evidence' / packet_name))['captures']
    pins = packet['variants']['aggregate']['materials']
    require(selected.variant == 'aggregate' and selected.source_commit == packet['sourceCommit']
            and selected.report_digest == pins['report']['sha256']
            and selected.component_digest == pins['component']['sha256']
            and selected.compiler_inputs_digest == pins['compilerInputs']['sha256'],
            'exact-independent-event-capture-selection')
    item = load_current(directory, selected)
    require(item.event_requirements_digest == pins['eventRequirements']['sha256']
            and item.requirements_digest is None, 'exact-original-event-requirements')
    output = fresh(output)
    command = Commands(output, output, build_environment(output), deadline_seconds=timeout,
                       command_seconds=min(timeout, 600))
    record = {'passed': False, 'input': item.observation(), 'compiledAgain': False,
              'signedNodeExecutionQualified': False, 'packagedDistributionQualified': False}
    try:
        prepare(item, output / 'aggregate', contracts_tool, signer, command)
        command.run('event-signing', signer, signing_mode,
                    output / 'signed', item.compiler_source, output / 'aggregate')
        releases = decode(read_file(output / 'signed/release-set.json'))
        require(releases['schemaVersion'] == 'latent.component.signing-fixture.v1'
                and releases['trust'] == 'ephemeral-native-package-test-only'
                and len(releases['releases']) == 1
                and releases['releases'][0]['componentDigest'] == item.component_digest
                and releases['releases'][0]['name'] == 'java718-aggregate', 'exact-event-signed-package')
        require(inventory(snapshot(item.directory / 'project')) == read_file(item.directory / 'source-inputs.json', 4*1024*1024)
                and digest(read_file(item.directory / 'component.wasm')) == item.component_digest,
                'preserved-event-input-recheck')
        record['passed'] = True
        return output / 'signed'
    finally:
        record['commands'] = command.records
        write_json(output / 'package-fixture-receipt.json', record)


def _package_items(items, output, contracts_tool, signer, *, timeout, compiler_source=None):
    require(type(timeout) is int and 0 < timeout <= 1800, "original-packaging-deadline")
    output = fresh(output)
    command = Commands(output, output, build_environment(output), deadline_seconds=timeout, command_seconds=min(timeout,600))
    record = {"schemaVersion": "latent.java-transaction-package-fixture.v1", "passed": False,
              "compiledAgain": False, "signedNodeExecutionQualified": False, "packagedDistributionQualified": False,
              "inputs": [item.observation() for item in items], "profileRejections": [],
              "tools": [file_identity(contracts_tool,"contracts-tool"), file_identity(signer,"signer")]}
    if compiler_source is not None:
        record['currentPreparationControls'] = []
        record['immediateHttpDenialQualified'] = False
    start = time.monotonic()
    try:
        for item in items:
            if item.name == "forbidden-http":
                if compiler_source is None:
                    _forbidden_profile(item, output, contracts_tool, signer, command, record)
                else:
                    _current_forbidden_preparation(item, output, contracts_tool, signer, command, record)
            else:
                prepare(item, output / item.name, contracts_tool, signer, command)
        accepted = [item for item in items if item.name != "forbidden-http"]
        mode = "fixture-sign-java-inputs" if compiler_source is None else current_signing_mode(accepted)
        arguments = [] if compiler_source is None else [compiler_source]
        command.run(mode, signer, mode, output / "signed", *arguments, *[output / item.name for item in accepted])
        signed = decode(read_file(output / "signed/release-set.json"))
        require(signed["schemaVersion"] == "latent.component.signing-fixture.v1"
                and signed["trust"] == "ephemeral-native-package-test-only", "explicit-fixture-trust-required")
        require({entry["componentDigest"] for entry in signed["releases"]} == {item.component_digest for item in accepted}, "signed-original-components")
        require(all(inventory(snapshot(item.directory / "project")) == read_file(item.directory / "source-inputs.json", 4*1024*1024)
                    and digest(read_file(item.directory / "component.wasm")) == item.component_digest for item in items),
                "preserved-input-recheck")
        require(record["tools"] == [file_identity(contracts_tool,"contracts-tool"), file_identity(signer,"signer")],
                "native-packaging-tool-recheck")
        record["passed"] = True
        return output / "signed"
    finally:
        record["commands"], record["seconds"] = command.records, round(time.monotonic()-start,6)
        write_json(output / "package-fixture-receipt.json", record)


def current_signing_mode(items):
    from . import installed_inputs
    if any(item.compiler_source == installed_inputs.SOURCE for item in items):
        return installed_inputs.signing_mode("schema", items)
    actual = {item.name: digest(read_file(item.directory / 'report.json', 262144)) for item in items}
    require(len(items) == 5 and len(actual) == len(items), 'five-distinct-current-capture-reports')
    current_465 = {
        'aggregate': 'sha256:9353965f0dc2189a0ae36b589b0a4ae52dccc0d826f26098fd13ccd78032533f',
        'put-once-legacy-v1': 'sha256:f1c442c80ca34647397a8c4b35bcfca374e120d9804ca5bb3aa5b745dbf66565',
        'put-once-compatible-v2': 'sha256:8187424efa780ea16023a074defb2547e536d2e787c9dc987eee298509b9352b',
        'put-once-writer-v2': 'sha256:57496c00a492f21b59c05f488934f7346f043a3d962d2cc89150e63f9fa6a0c3',
        'put-once-diagnostics': 'sha256:d0982b1063da03148a51985ba7e4c52028f93fb57c7e90e41ad74bee425a651b',
    }
    if actual == current_465:
        packet = decode(read_file(Path(__file__).resolve().parents[2] /
            'docs/testing/evidence/java-current-http-capture-465-2026-11-04.json'))['captures']
        require(packet['sourceCommit'] == '46597407903231d2914f54358cff94dfc598878b'
                and packet['nativeIdempotencyProfile'] ==
                    'qualified-http-v1:5337619eb24838242cf05797a246bba5e50547f3f12252ed9b81e138ca8a259b',
                'current-465-custody-source-and-profile')
        expected = {name: row['materials']['report']['sha256'] for name, row in packet['variants'].items()
                    if name != 'forbidden-http'}
        require(actual == expected and all(item.compiler_source == packet['sourceCommit']
                and item.component_digest == packet['variants'][item.name]['materials']['component']['sha256']
                for item in items), 'current-465-captured-report-component-and-source')
        return 'fixture-sign-current-465-java-inputs'
    november = {
        'aggregate': 'sha256:9a80526be0697feb6d42311805466579f93405b63cdd6505c34e13e326a3f58e',
        'put-once-legacy-v1': 'sha256:c63a7797f9bfa9f3d9f22bf614d5deb24f692fb082e8f052195cc2f59233509c',
        'put-once-compatible-v2': 'sha256:50a10adbe7ad6f1ca9eacc809e93e74cac7f0edf71cae2b6e3d1edac630082a0',
        'put-once-writer-v2': 'sha256:e71f39a0f8fec3eca968731dc63eec358ba78c3f46a15445cf9d6baecc480526',
        'put-once-diagnostics': 'sha256:3649f7b4aae727d98702697d7e838e43366f6e99797d6c0a574b322ad63dfece',
    }
    if actual == november:
        packet = decode(read_file(Path(__file__).resolve().parents[2] /
            'docs/testing/evidence/java-current-http-capture-2026-11-04.json'))['captures']
        require(packet['sourceCommit'] == 'fccc27dbc52f2dd0db137078f8e7e436a41ebe8a'
                and packet['nativeIdempotencyProfile'] ==
                    'qualified-http-v1:5337619eb24838242cf05797a246bba5e50547f3f12252ed9b81e138ca8a259b',
                'november-current-custody-source-and-profile')
        expected = {name: row['materials']['report']['sha256'] for name, row in packet['variants'].items()
                    if name != 'forbidden-http'}
        require(actual == expected and all(item.compiler_source == packet['sourceCommit']
                and item.component_digest == packet['variants'][item.name]['materials']['component']['sha256']
                for item in items), 'november-current-captured-report-component-and-source')
        return 'fixture-sign-november-current-java-inputs'
    refreshed = {
        'aggregate': 'sha256:57bfdd02d2c68837149b912695d42c623ae9f1e1418526e0f01a9ac68c3f180f',
        'put-once-legacy-v1': 'sha256:a820889c9dee457cb39819f468dcba572019a723babbf5864bd2b73ed73a0ebb',
        'put-once-compatible-v2': 'sha256:d8cb174b150e64f382b9e0cd05c0d86a38afc1d3b3ef9f03dd75f27fb39b9159',
        'put-once-writer-v2': 'sha256:5f0f0e61b528137b4707158e70813f53e87f3ccb24e1cc2542b6cdbda7c8fa77',
        'put-once-diagnostics': 'sha256:4739b167d4bb9f647e6f9b85086979680b2344383aa2cb9ce17ebcee8796226f',
    }
    if actual == refreshed:
        packet = decode(read_file(Path(__file__).resolve().parents[2] /
            'docs/testing/evidence/java-current-http-refreshed-capture-2026-10-16.json'))['captures']
        require(packet['sourceCommit'] == 'eba0d96e9439028aacd6c1f9a85d4ce0118a19bc'
                and packet['nativeIdempotencyProfile'] ==
                    'qualified-http-v1:bb85705ae221db0b883cf8253e00ef1091b7ea70e768299bb14a2175286c4391',
                'refreshed-current-custody-source-and-profile')
        expected = {name: row['materials']['report']['sha256'] for name, row in packet['variants'].items()
                    if name != 'forbidden-http'}
        require(actual == expected and all(item.compiler_source == packet['sourceCommit']
                and item.component_digest == packet['variants'][item.name]['materials']['component']['sha256']
                for item in items), 'refreshed-current-captured-report-component-and-source')
        return 'fixture-sign-refreshed-current-java-inputs'
    reconstructed = {
        'aggregate': 'sha256:e5cbc55017e1b833d231400cd80c9f9ccb49c285908f0a6cd9ec36e67fb864fd',
        'put-once-legacy-v1': 'sha256:f44162b5e510d4af32d0395e9ead6eef2f9eb9b358d1b6906b3434940202ba01',
        'put-once-compatible-v2': 'sha256:6aec64ed88abc403b080e7afa1a75ed62c2adf26db5e63e14ff2bc1203d47e62',
        'put-once-writer-v2': 'sha256:da0bcfa30741ac40ce71a1027f7e2d94b14e84fb88d23d8210871298090205bf',
        'put-once-diagnostics': 'sha256:c46e8e79f549422cbbd6142b44a3c831340d4b500f38ac984855007a92198479',
    }
    if actual == reconstructed:
        packet = decode(read_file(Path(__file__).resolve().parents[2] /
            'docs/testing/evidence/java-current-http-reconstructed-capture-2026-10-15.json'))['captures']
        require(packet['sourceCommit'] == 'eba0d96e9439028aacd6c1f9a85d4ce0118a19bc'
                and packet['nativeIdempotencyProfile'] ==
                    'qualified-http-v1:2da352e29a0c7981e96f4eb3678ce600a71717bb777b056de93d7365793b7a11',
                'reconstructed-current-custody-source-and-profile')
        expected = {name: row['materials']['report']['sha256'] for name, row in packet['variants'].items()
                    if name != 'forbidden-http'}
        require(actual == expected and all(item.compiler_source == packet['sourceCommit']
                and item.component_digest == packet['variants'][item.name]['materials']['component']['sha256']
                for item in items), 'reconstructed-current-captured-report-component-and-source')
        return 'fixture-sign-reconstructed-current-java-inputs'
    modes = (
        ('docs/development/phase4-handoffs/2026-10-12/pr970-current-post-evidence.json',
         'fixture-sign-current-java-inputs',
         'qualified-http-v1:96de426fb7aebd66c97033631e9aec1f85d4eac11f581637e67b7f25239bd161',
         '9bae83952d9513c965a88d375b2a533916a98473'),
        ('docs/testing/evidence/java-current-rebuilt-capture-2026-10-13.json',
         'fixture-sign-rebuilt-current-java-inputs',
         'qualified-http-v1:96de426fb7aebd66c97033631e9aec1f85d4eac11f581637e67b7f25239bd161',
         '9bae83952d9513c965a88d375b2a533916a98473'),
        ('docs/testing/evidence/java-current-fresh-http-capture-2026-10-13.json',
         'fixture-sign-fresh-http-current-java-inputs',
         'qualified-http-v1:74c19c60dccdecdca0b94eb8c88776516aa77c261b21dc978dab9793f9600cc5',
         '9bae83952d9513c965a88d375b2a533916a98473'),
        ('docs/testing/evidence/java-current-native-memory-capture-2026-10-14.json',
         'fixture-sign-native-memory-current-java-inputs',
         'qualified-http-v1:74c19c60dccdecdca0b94eb8c88776516aa77c261b21dc978dab9793f9600cc5',
         'eba0d96e9439028aacd6c1f9a85d4ce0118a19bc'),
    )
    matched = []
    for path, mode, profile, source in modes:
        packet = decode(read_file(Path(__file__).resolve().parents[2] / path))['captures']
        require(packet['nativeIdempotencyProfile'] == profile, 'closed-current-custody-profile')
        require(packet['sourceCommit'] == source, 'closed-current-custody-source')
        expected = {name: row['materials']['report']['sha256'] for name, row in packet['variants'].items()
                    if name != 'forbidden-http'}
        if actual == expected:
            require(all(item.compiler_source == packet['sourceCommit'] for item in items),
                    'closed-current-captured-source')
            matched.append(mode)
    require(len(matched) == 1, 'one-complete-closed-current-capture-report-set')
    return matched[0]


def _current_forbidden_preparation(item, output, contracts, signer, command, record):
    # Current metadata recognizes the supported HTTP signature. Only actual
    # strict execution can prove its immediate send was denied.
    prepare(item, output / item.name, contracts, signer, command)
    surface = decode(read_file(output / item.name / 'derived/surface.json'))
    require(set(surface) == {'world', 'imports', 'exports'} and surface['world'] == WORLD
            and surface['imports'] == sorted({
                'latent:state/key-value@0.2.0', 'latent:intents/staging@0.1.0',
                'latent:http/client@0.2.0', 'latent:clock/monotonic@0.1.0', 'latent:clock/wall@0.1.0'})
            and surface['exports'] == ['examples:transactional-aggregate/api@1.0.0'],
            'exact-current-forbidden-signature-preparation')
    observed = {'variant': item.name, 'componentDigest': item.component_digest,
                'stage': 'native-contract-preparation', 'surface': surface,
                'signed': False, 'executionAuthorized': False, 'requestDispatched': False,
                'immediateHttpDenialQualified': False, 'signedNodeExecutionQualified': False}
    record['currentPreparationControls'].append(observed)
    write_json(output / item.name / 'current-preparation-control.json', observed)


def _forbidden_profile(item, output, contracts, signer, command, record):
    ordinal = len(command.records)
    try:
        prepare(item, output / item.name, contracts, signer, command)
    except ValueError:
        require(len(command.records) == ordinal + 1, "expected-profile-rejection-at-contract-validation")
        observation = command.records[-1]
        stderr = read_file(output / "logs" / f"{ordinal:02d}-forbidden-http-contracts.stderr.txt", 256)
        require(observation["stage"] == "forbidden-http-contracts" and observation["exitCode"] == 1
                and stderr == b"capsule contract generation failed: unsupported-host-import\n",
                "concrete-strict-profile-refusal-required")
        rejected = {"variant": item.name, "componentDigest": item.component_digest,
                    "stage": "native-contract-validation", "reason": "unsupported-host-import",
                    "diagnosticDigest": digest(stderr), "signed": False,
                    "signedNodeExecutionQualified": False}
        record["profileRejections"].append(rejected)
        write_json(output / item.name / "profile-rejection.json", rejected)
        return
    raise ValueError("strict-profile-must-refuse-immediate-http-import")
