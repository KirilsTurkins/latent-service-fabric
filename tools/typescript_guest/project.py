"""Editable outside-checkout TypeScript projects, with a captured SDK and WIT."""
from __future__ import annotations
import json
from pathlib import Path
import re
import tomllib
from tools.rust_capsule_project import (ROOT, AUTHORING_TEMPLATES, TEMPLATES, decode_json, digest,
    fresh, inventory, read_file, snapshot, template_source as common_template_source)


STREAM_REACHABILITY = "stream-reachability"
SOCKET_TEMPLATES = ("tcp-client", STREAM_REACHABILITY)
TYPESCRIPT_TEMPLATES = (*AUTHORING_TEMPLATES, *SOCKET_TEMPLATES)


def template_source(root: Path, template: str) -> Path:
    if template in SOCKET_TEMPLATES:
        return root / "sdk/typescript-guest/templates" / template
    return common_template_source(root, template)


def sdk_inputs(root: Path, *, activation: bool) -> dict[str, bytes]:
    vendor = {}
    for folder in ("sdk/typescript-guest/runtime", "sdk/typescript-guest/capabilities", "wit/platform"):
        vendor.update({folder + "/" + path: data for path, data in snapshot(root / folder).items()})
    if activation:
        folder = "sdk/typescript-guest/activation"
        vendor.update({folder + "/" + path: data for path, data in snapshot(root / folder).items()})
    for path in ("Cargo.toml", "tools/toolchain.toml", "LICENSE", "NOTICE",
                 "sdk/typescript-guest/tools/package.json", "sdk/typescript-guest/tools/package-lock.json"):
        vendor[path] = read_file(root / path)
    return vendor


def authoring_inputs(root: Path) -> dict[str, bytes]:
    files = sdk_inputs(root, activation=True)
    for template in TYPESCRIPT_TEMPLATES:
        world = template_source(root, template).relative_to(root) / 'world.wit'
        source = 'sdk/typescript-guest/templates/' + template + '.ts'
        files[world.as_posix()] = read_file(root / world)
        files[source] = read_file(root / source)
    for name in ('sdk/typescript-guest/templates/tls-client.ts', 'sdk/profile/transaction-requirements-v1.json',
                 'examples/rust-capsules/transactional-aggregate/state-schema.json',
                 'examples/echo-contract/capsule.json'):
        files[name] = read_file(root / name)
    return files


def create(directory: Path, template: str, name: str | None = None, *, runtime_profile: str | None = None,
           event_profile: str | None = None, tls_ca: Path | None = None) -> Path:
    if event_profile is not None and (template != "transactional-aggregate" or not isinstance(event_profile, str)
            or re.fullmatch(r"js-window-v1:[0-9a-f]{64}", event_profile) is None):
        raise ValueError("explicit TypeScript transaction event profile required")
    from tools.typescript_guest.runtime_profile import IMPORT_PROFILE, NATIVE_PROFILES, selected_profile
    if tls_ca is not None and template not in SOCKET_TEMPLATES:
        raise ValueError("the TLS client requires a TCP project")
    if template in SOCKET_TEMPLATES:
        if runtime_profile not in (None, IMPORT_PROFILE):
            raise ValueError("standard TCP requires the standard network import profile")
        runtime_profile = IMPORT_PROFILE
    profile = selected_profile({'runtimeProfile': runtime_profile} if runtime_profile is not None else {})
    if template not in TYPESCRIPT_TEMPLATES:
        raise ValueError("unknown TypeScript capsule template")
    name = name or "my-" + template
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("use a lowercase kebab-case capsule name, at most 64 bytes")
    source = template_source(ROOT, template)
    vendor = sdk_inputs(ROOT, activation=profile in NATIVE_PROFILES)
    files = {"vendor/lsf/" + path: data for path, data in vendor.items()}
    files.update({"src/main.ts": read_file(ROOT / "sdk/typescript-guest/templates" / (template + ".ts")),
                  "wit/world.wit": read_file(source / "world.wit"), ".gitignore": b"/target/\n"})
    if template in SOCKET_TEMPLATES:
        files["wit/deps/network/package.wit"] = read_file(ROOT / "wit/platform/network/package.wit")
    if template == "http-status":
        files["wit/deps/http/package.wit"] = read_file(ROOT / "wit/platform/http-v2/package.wit")
    limits = json.loads(read_file(ROOT / "examples/echo-contract/capsule.json"))["execution"]["limits"]
    # Includes cold compilation of the embedded engine, not just a warm call.
    # A caller can request a tighter deadline; no default node limit is raised.
    limits.update(cpuFuel=1_000_000_000, memoryBytes=134_217_728, wallTimeLimitMillis=120000, logBytes=0)
    if template == "http-status" or template in SOCKET_TEMPLATES:
        limits["outboundRequests"] = 1
    project = {"formatVersion": 1, "name": name, "version": "1.0.0", "tenant": "examples",
               "service": "examples/" + name, "world": f"examples:{template}/service@1.0.0", "limits": limits}
    if tls_ca is not None:
        from tools import guest_tls_library
        from tools.typescript_guest import tls_profile
        # The signed TLS 1.2 upgrade uses about 2.63 billion fuel here.
        # This is the project's requested ceiling, enforced by the admitting node.
        limits['cpuFuel'] = 4_000_000_000
        if template == 'tcp-client':
            files['src/main.ts'] = read_file(ROOT / 'sdk/typescript-guest/templates/tls-client.ts')
        files[tls_profile.CA_PATH] = guest_tls_library.certificate(read_file(tls_ca, guest_tls_library.MAX_CA_BYTES))
        files["wit/deps/random/package.wit"] = read_file(ROOT / "wit/platform/random/package.wit")
        files["wit/world.wit"] = files["wit/world.wit"].replace(b'    export api;',
            b'    import latent:random/random@0.1.0;\n    export api;')
        project["guestTls"] = tls_profile.PROFILE
    if runtime_profile is not None:
        project['runtimeProfile'] = profile
    lock = {"formatVersion": 1, "language": "typescript", "sdk": json.loads(inventory(vendor)),
            "template": {"name": template, "sourceDigest": digest(files["src/main.ts"]),
                         "witDigest": digest(files["wit/world.wit"])}}
    files["capsule-project.json"] = json.dumps(project, indent=2).encode() + b"\n"
    if template == "transactional-aggregate":
        from tools.transaction_guest_project import augment
        augment(files, project)
        if event_profile is not None:
            from tools.transaction_guest_project import TYPESCRIPT_EVENT_PROFILE, EVENT_REQUIREMENTS, current_event_requirements
            marker = {"schemaVersion": "latent.typescript.current-event-source-input.v1", "idempotencyProfile": event_profile}
            files[TYPESCRIPT_EVENT_PROFILE] = json.dumps(marker, indent=2).encode() + b"\n"
            requirements = current_event_requirements(project, files["transaction-binding.json"], event_profile)
            files[EVENT_REQUIREMENTS] = json.dumps(requirements, indent=2).encode() + b"\n"
    files["sdk-lock.json"] = json.dumps(lock, indent=2).encode() + b"\n"
    files["README.md"] = (f"# {name}\n\nEdit `src/main.ts` and `wit/world.wit`. Keep `vendor/lsf` unchanged.\n"
        "`tools/typescript_capsule.py build` generates authoritative typed bindings,\n"
        "typechecks all application sources, and compiles the actual application.\n"
        "No capability is granted by this project. The compiler is build-time only.\n").encode()
    directory = fresh(directory)
    for path, data in sorted(files.items()):
        target = directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            output.write(data)
    if template == STREAM_REACHABILITY:
        from tools.typescript_dependency_authoring import edit
        edit(directory, "add", identity="is-port-reachable", version="4.0.0")
    return directory


def validate_sdk_inputs(files: dict[str, bytes]) -> tuple[dict, dict[str, bytes], dict]:
    """Check immutable compiler/SDK inputs before reviewing application packages."""
    if "sdk-lock.json" not in files:
        raise ValueError("incomplete TypeScript capsule project")
    lock = decode_json(files["sdk-lock.json"])
    if (not isinstance(lock, dict) or set(lock) != {"formatVersion", "language", "sdk", "template"}
            or type(lock["formatVersion"]) is not int or lock["formatVersion"] != 1 or lock["language"] != "typescript"):
        raise ValueError("unsupported TypeScript SDK lock")
    vendor = {path.removeprefix("vendor/lsf/"): data for path, data in files.items() if path.startswith("vendor/lsf/")}
    if json.loads(inventory(vendor)) != lock["sdk"]:
        raise ValueError("vendored SDK changed; review and regenerate the SDK source lock")
    return lock, vendor, tomllib.loads(vendor["tools/toolchain.toml"].decode())


def validate(files: dict[str, bytes]) -> tuple[dict, dict, dict]:
    if not {"capsule-project.json", "sdk-lock.json", "src/main.ts", "wit/world.wit"} <= files.keys():
        raise ValueError("incomplete TypeScript capsule project")
    project, lock = (decode_json(files[name]) for name in ("capsule-project.json", "sdk-lock.json"))
    if (not isinstance(project, dict) or set(project) - {'runtimeProfile', 'guestTls'} != {"formatVersion", "name", "version", "tenant", "service", "world", "limits"}
            or type(project["formatVersion"]) is not int or project["formatVersion"] != 1):
        raise ValueError("unsupported capsule project format")
    from tools.typescript_guest.runtime_profile import NATIVE_PROFILES, selected_profile
    profile = selected_profile(project)
    if 'guestTls' in project:
        from tools import guest_tls_library
        from tools.typescript_guest import tls_profile
        from tools.typescript_guest.runtime_profile import IMPORT_PROFILE
        if project['guestTls'] != tls_profile.PROFILE or profile != IMPORT_PROFILE:
            raise ValueError('unsupported TypeScript TLS client profile')
        guest_tls_library.certificate(files.get(tls_profile.CA_PATH, b''))
    if not isinstance(project["name"], str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", project["name"]) or len(project["name"]) > 64:
        raise ValueError("invalid TypeScript capsule name")
    if not all(isinstance(project[key], str) and 0 < len(project[key]) <= 512 for key in ("version", "service", "world")):
        raise ValueError("invalid capsule identity")
    if project["tenant"] is not None and not (isinstance(project["tenant"], str) and 0 < len(project["tenant"]) <= 512):
        raise ValueError("invalid optional tenant identity")
    lock, _vendor, pins = validate_sdk_inputs(files)
    if profile in NATIVE_PROFILES:
        from tools.typescript_guest.activation_engine import NATIVE_SOURCES
        from tools.typescript_guest.clock_engine import CLOCK_NATIVE_SOURCES
        from tools.typescript_guest.runtime_profile import CLOCK_PROFILES, IMPORT_PROFILE
        from tools.typescript_guest.import_engine import NATIVE_IMPORT_SOURCES
        selected_native = NATIVE_SOURCES + (CLOCK_NATIVE_SOURCES if profile in CLOCK_PROFILES else ()) + (NATIVE_IMPORT_SOURCES if profile == IMPORT_PROFILE else ())
        declarations = ('runtime-globals.d.ts',) + (('clock-globals.d.ts',) if profile in CLOCK_PROFILES else ())
        for name in (*selected_native, *declarations):
            path = 'sdk/typescript-guest/activation/'+name
            if _vendor.get(path) != read_file(ROOT/path):
                raise ValueError('captured TypeScript native runtime source differs from the maintained selection')
    from tools.typescript_generator_authoring import validate_generated_inputs
    validate_generated_inputs(files)
    captured = "latent.dependencies.json" in files
    if captured:
        from tools.application_dependencies import validate_manifest
        validate_manifest(decode_json(files["latent.dependencies.json"]), "typescript")
        if not {"package.json", "package-lock.json", "npm-resolved.lock.json"} <= files.keys():
            raise ValueError("captured npm graph requires native application declarations and locks")
    if not captured and "package.json" in files:
        step = "lock PROJECT" if "package-lock.json" not in files else "dependencies PROJECT"
        raise ValueError(f"npm packages need a reviewed dependency capture. Run typescript_capsule.py {step}.")
    for path in files:
        if path.startswith("vendor/lsf/"):
            continue
        if Path(path).name == "tsconfig.json" or not captured and Path(path).name in {"package.json", "package-lock.json"}:
            raise ValueError("application package/config overrides require a reviewed dependency capture extension")
    limits = project["limits"]
    required = set(json.loads(read_file(ROOT / "examples/echo-contract/capsule.json"))["execution"]["limits"])
    if not isinstance(limits, dict) or set(limits) != required:
        raise ValueError("explicit closed invocation budget required")
    if any(type(value) is not int or not 0 <= value < 2**64 for value in limits.values()):
        raise ValueError("invocation budgets require finite unsigned full-width integers")
    if not limits["cpuFuel"] or not limits["memoryBytes"] or not limits["wallTimeLimitMillis"]:
        raise ValueError("positive fuel, memory and wall-time budgets required")
    return project, lock, pins
