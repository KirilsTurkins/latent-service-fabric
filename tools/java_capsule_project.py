"""Independent Java projects, with captured SDK sources and no implicit authority."""
from __future__ import annotations
import json
from pathlib import Path
import re
import tomllib

from tools.java_guest.compiler import MEBIBYTE, heap_mebibytes, sdk_snapshot
from tools.rust_capsule_project import (ROOT, AUTHORING_TEMPLATES, TEMPLATES, TUTORIALS, decode_json, digest,
    fresh, inventory, read_file, snapshot)


ACTIVATION_PROFILE = "teavm-activation-fibers-v1"
FIBER_IO_PROFILE = "teavm-activation-fibers-io-v1"
ACTIVATION_PROFILES = (ACTIVATION_PROFILE, FIBER_IO_PROFILE)
SOCKET_ADDRESSES = ("numeric-ipv4", "publication-scoped-named-ipv4")


EXCEPTION_RESERVATION = 4 * MEBIBYTE


def validate_managed_heap(project: dict) -> None:
    if "managedHeapBytes" in project:
        value = project["managedHeapBytes"]
        heap_mebibytes(value)
        if value > project["limits"]["memoryBytes"] - EXCEPTION_RESERVATION:
            raise ValueError("TeaVM managed heap and exception reservation exceed the invocation memory budget")



def selected_runtime_profile(project: dict, requested: str | None = None) -> str | None:
    declared = project.get("runtimeProfile")
    if ("runtimeProfile" in project and declared not in ACTIVATION_PROFILES
            or requested is not None and requested not in ACTIVATION_PROFILES):
        raise ValueError("unsupported Java runtime profile")
    if declared is not None and requested is not None and declared != requested:
        raise ValueError("requested Java runtime profile conflicts with capsule-project.json")
    return requested if requested is not None else declared


def sdk_inputs(root: Path) -> dict[str, bytes]:
    files = {"sdk/java-guest/" + path: data for path, data in sdk_snapshot(root / "sdk/java-guest").items()}
    files.update({"wit/platform/" + path: data for path, data in snapshot(root / "wit/platform").items()})
    for path in ("Cargo.toml", "tools/toolchain.toml", "LICENSE", "NOTICE"):
        files[path] = read_file(root / path)
    return files


def authoring_inputs(root: Path) -> dict[str, bytes]:
    """Exact source inputs used by the maintained independent-project creators."""
    files = sdk_inputs(root)
    for template in AUTHORING_TEMPLATES:
        path = ("tools/toolchain-smoke/examples/tutorial_" + template.replace("-", "_")
                if template in TUTORIALS else "examples/rust-capsules/" + template)
        files[path + "/world.wit"] = read_file(root / path / "world.wit")
    for path in ("examples/echo-contract/capsule.json", "sdk/profile/transaction-requirements-v1.json",
                 "examples/rust-capsules/transactional-aggregate/state-schema.json"):
        files[path] = read_file(root / path)
    return dict(sorted(files.items()))


def runtime_wit(source: bytes, world: str, *, additional_imports: tuple[str, ...] = ()) -> bytes:
    """Templates visibly declare the two real clock imports needed by TeaVM."""
    text = source.decode()
    pattern = r"\bworld\s+" + re.escape(world) + r"\s*\{"
    if len(re.findall(pattern, text)) != 1:
        raise ValueError("expected exactly one selected template world")
    clocks = "\n    import latent:clock/monotonic@0.1.0;\n    import latent:clock/wall@0.1.0;\n"
    imports = "".join("\n    import " + interface + ";" for interface in additional_imports)
    text = re.sub(pattern, lambda match: match[0] + imports + clocks, text)
    return (text + "\nworld runtime-support {" + clocks + "}\n").encode()


def create(directory: Path, template: str, name: str | None = None, *,
           event_profile: str | None = None, runtime_profile: str | None = None,
           socket_addresses: str | None = None, managed_heap_bytes: int | None = None,
           tls_ca: Path | None = None) -> Path:
    if template not in AUTHORING_TEMPLATES:
        raise ValueError("unknown Java capsule template")
    if event_profile is not None and (template != "transactional-aggregate"
            or not isinstance(event_profile, str)
            or re.fullmatch(r"js-window-v1:[0-9a-f]{64}", event_profile) is None):
        raise ValueError("explicit Java transaction event profile required")
    from tools.java_guest import tls
    ca = tls.certificate(read_file(tls_ca, tls.MAX_CA_BYTES)) if tls_ca is not None else None
    if ca is not None and socket_addresses is None:
        socket_addresses = "publication-scoped-named-ipv4"
    runtime_profile = selected_runtime_profile({}, runtime_profile)
    if socket_addresses is not None:
        if socket_addresses not in SOCKET_ADDRESSES:
            raise ValueError("unsupported Java socket address profile")
        if runtime_profile not in (None, FIBER_IO_PROFILE):
            raise ValueError("Java standard sockets require the fiber I/O runtime profile")
        runtime_profile = FIBER_IO_PROFILE
    name = name or "my-" + template
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("use a lowercase kebab-case capsule name, at most 64 bytes")
    source = (ROOT / "tools/toolchain-smoke/examples" / ("tutorial_" + template.replace("-", "_"))
              if template in TUTORIALS else ROOT / "examples/rust-capsules" / template)
    vendor = sdk_inputs(ROOT)
    files = {"vendor/lsf/" + path: data for path, data in vendor.items()}
    authored_world = read_file(source / "world.wit")
    imports = {}
    if runtime_profile is not None:
        # These SDK templates declare local API exports and import external
        # interfaces by name. Existing authored projects keep their own WIT.
        authored_world = authored_world.replace(b": func(", b": async func(")
        imports["activation-runtime"] = "latent:runtime/activation@0.1.0"
    if socket_addresses is not None:
        imports["network"] = "latent:network/streams@0.1.0"
        if socket_addresses == "publication-scoped-named-ipv4":
            imports["network-nonblocking"] = "latent:network-nonblocking/streams@0.2.0"
            imports["network-named-ipv4"] = "latent:network-named-ipv4/addresses@0.1.0"
    if ca is not None:
        imports["random"] = "latent:random/random@0.1.0"
        files[tls.CA_PATH] = ca
    for package in imports:
        files["wit/deps/" + package + "/package.wit"] = vendor["wit/platform/" + package + "/package.wit"]
    files.update({"src/dev/latent/app/Capsule.java": read_file(ROOT / "sdk/java-guest/templates" / (template + ".java")),
                  "wit/world.wit": runtime_wit(authored_world, "service", additional_imports=tuple(imports.values())),
                  ".gitignore": b"/target/\n"})
    # The declared TeaVM clocks must resolve in the captured authored world,
    # before a compiler adds its generated runtime-support world. Carry the
    # same captured bytes; this declaration supplies no runtime capability.
    files["wit/deps/clock/package.wit"] = vendor["wit/platform/clock/package.wit"]
    limits = json.loads(read_file(ROOT / "examples/echo-contract/capsule.json"))["execution"]["limits"]
    limits.update(cpuFuel=1_000_000_000, memoryBytes=67_108_864, wallTimeLimitMillis=120000, logBytes=0)
    if template == "http-status": limits.update(outboundRequests=1)
    if socket_addresses is not None:
        limits["outboundRequests"] = 2 if socket_addresses == "publication-scoped-named-ipv4" else 1
    project = {"formatVersion": 1, "name": name, "version": "1.0.0", "tenant": "examples",
               "service": "examples/" + name, "world": f"examples:{template}/service@1.0.0", "limits": limits}
    if ca is not None:
        project["guestTls"] = tls.PROFILE
    if managed_heap_bytes is not None:
        project["managedHeapBytes"] = managed_heap_bytes
        validate_managed_heap(project)
    if runtime_profile is not None:
        project["runtimeProfile"] = runtime_profile
    lock = {"formatVersion": 1, "language": "java", "sdk": json.loads(inventory(vendor)),
            "bindings": "lsf-java-wit-v1+wit-bindgen-0.62.0",
            "template": {"name": template, "sourceDigest": digest(files["src/dev/latent/app/Capsule.java"]),
                         "witDigest": digest(files["wit/world.wit"])}}
    files["capsule-project.json"] = json.dumps(project, indent=2).encode() + b"\n"
    if template == "transactional-aggregate":
        from tools.transaction_guest_project import augment
        augment(files, project)
        # The authored world explicitly imports TeaVM's runtime clocks. Carry
        # their captured definition so the project is a closed WIT input even
        # before the compiler stages its separate runtime-support world.
        files["wit/deps/clock/package.wit"] = vendor["wit/platform/clock/package.wit"]
        if event_profile is not None:
            from tools.transaction_guest_project import (
                CURRENT_EVENT_PROFILE, EVENT_REQUIREMENTS, current_java_event_requirements,
            )
            marker = {"schemaVersion": "latent.java.current-event-source-input.v1",
                      "idempotencyProfile": event_profile}
            requirements = current_java_event_requirements(
                project, files["transaction-binding.json"], event_profile)
            files[CURRENT_EVENT_PROFILE] = json.dumps(marker, indent=2).encode() + b"\n"
            files[EVENT_REQUIREMENTS] = json.dumps(requirements, indent=2).encode() + b"\n"
    files["sdk-lock.json"] = json.dumps(lock, indent=2).encode() + b"\n"
    files["README.md"] = (f"# {name}\n\nEdit `src/dev/latent/app/Capsule.java` and `wit/world.wit`.\n"
        "Keep `vendor/lsf` unchanged. Build with `tools/java_capsule.py` from the SDK checkout.\n"
        "The complete guide is `docs/component-development/java-authoring.md`.\n"
        "WIT declares the runtime clocks; only an operator can grant them. No JVM is deployed.\n").encode()
    directory = fresh(directory)
    for relative, data in sorted(files.items()):
        path = directory / relative
        if path.drive:
            from tools.dev_workflow.paths import filesystem_path
            path = filesystem_path(path.absolute())
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output: output.write(data)
    return directory


def validate_sdk_inputs(files: dict[str, bytes]) -> tuple[dict, dict, dict]:
    if 'sdk-lock.json' not in files:
        raise ValueError('incomplete Java capsule SDK inputs')
    lock = decode_json(files['sdk-lock.json'])
    if (not isinstance(lock, dict) or set(lock) != {'formatVersion', 'language', 'sdk', 'bindings', 'template'}
            or type(lock['formatVersion']) is not int or lock['formatVersion'] != 1 or lock['language'] != 'java'
            or lock['bindings'] != 'lsf-java-wit-v1+wit-bindgen-0.62.0'):
        raise ValueError('unsupported Java SDK lock')
    vendor = {path.removeprefix('vendor/lsf/'): data for path, data in files.items() if path.startswith('vendor/lsf/')}
    if json.loads(inventory(vendor)) != lock['sdk']:
        raise ValueError('vendored SDK changed; review and regenerate the SDK source lock')
    return lock, vendor, tomllib.loads(vendor['tools/toolchain.toml'].decode())


def reviewed_local_jars(files: dict[str, bytes]) -> dict[str, str]:
    from tools.application_dependencies import LOCK, MANIFEST
    from tools.java_dependency_resolution import DECLARATIONS, declarations
    if not {DECLARATIONS, MANIFEST, LOCK} <= files.keys():
        return {}
    config = declarations(decode_json(files[DECLARATIONS]))
    lock = decode_json(files[LOCK])
    if lock.get('language') != 'java' or lock.get('manifestDigest') != digest(files[MANIFEST]):
        raise ValueError('Java reviewed local JAR lock drift')
    selected = {row['id']: row for row in lock['artifacts']
                if row['metadata'].get('ecosystem') == 'captured-local-jar'
                and (row['role'] == 'application' or row['role'] == 'build-tool'
                     and row['metadata'].get('executableKind') == 'java-annotation-processor')}
    allowed = {}
    for row in config['localJars']:
        path = Path(row['path'])
        # Explicit external originals are capture inputs, never compiler sources.
        if path.is_absolute() or '..' in path.parts:
            continue
        name = path.as_posix()
        item = selected.get(row['id'])
        if (item is None or item['metadata'].get('originalLocalPath') != row['path']
                or name in allowed):
            raise ValueError('Java local JAR declaration drift')
        allowed[name] = item['original']['digest']
    return allowed


def validate(files: dict[str, bytes]) -> tuple[dict, dict, dict]:
    if not {"capsule-project.json", "sdk-lock.json", "wit/world.wit"} <= files.keys():
        raise ValueError("incomplete Java capsule project")
    project, lock = (decode_json(files[name]) for name in ("capsule-project.json", "sdk-lock.json"))
    required = {"formatVersion", "name", "version", "tenant", "service", "world", "limits"}
    if (not isinstance(project, dict) or not required <= project.keys() <= required | {
            "server", "httpClient", "runtimeProfile", "managedHeapBytes", "guestTls", "libraryInitialization"}
            or type(project["formatVersion"]) is not int or project["formatVersion"] != 1):
        raise ValueError("unsupported Java capsule project format")
    selected_runtime_profile(project)
    from tools.java_guest import tls
    tls.selection(project, files)
    if "libraryInitialization" in project and (project["libraryInitialization"] != "managed-services-v1"
                                                or "guestTls" not in project):
        raise ValueError("managed Java service initialization requires the guest TLS profile")
    if "httpClient" in project:
        from tools.java_http_client import selection
        selection(project["httpClient"])
    if "server" in project:
        from tools.java_server_source import selection
        selected = selection(project["server"])
        if (project["world"] != f"examples:{project['name']}/service@1.0.0"
                or "src/" + selected["entryPoint"].replace(".", "/") + ".java" not in files
                or "src/dev/latent/app/Capsule.java" in files):
            raise ValueError("server source requires its original main and authoritative web world")
    elif "src/dev/latent/app/Capsule.java" not in files:
        raise ValueError("incomplete Java capsule project")
    if not isinstance(project["name"], str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", project["name"]) or len(project["name"]) > 64:
        raise ValueError("invalid Java capsule name")
    if (not all(isinstance(project[key], str) and 0 < len(project[key]) <= 512 for key in ("version", "service", "world"))
            or project["tenant"] is not None and (not isinstance(project["tenant"], str) or not 0 < len(project["tenant"]) <= 128)):
        raise ValueError("invalid capsule identity")
    lock, vendor, pins = validate_sdk_inputs(files)
    from tools.java_generator_authoring import validate_generated_inputs
    validate_generated_inputs(files)
    allowed_jars = reviewed_local_jars(files)
    # Captured application JARs enter through the separately reviewed closure.
    # Arbitrary application Gradle/Maven executable build recipes remain denied.
    for path in files:
        if path.startswith("vendor/lsf/"): continue
        if path.endswith('.jar') and allowed_jars.get(path) == digest(files[path]):
            continue
        if path.endswith((".jar", ".class", ".gradle", ".gradle.kts")) or Path(path).name == "pom.xml":
            raise ValueError("uncaptured Java binary dependencies or executable application build scripts")
        if path.startswith("src/") and not path.endswith(".java"):
            raise ValueError("Java application sources must be Java files")
    limits = project["limits"]
    required = set(json.loads(read_file(ROOT / "examples/echo-contract/capsule.json"))["execution"]["limits"])
    if not isinstance(limits, dict) or set(limits) != required:
        raise ValueError("explicit closed invocation budget required")
    if any(type(value) is not int or not 0 <= value < 2**64 for value in limits.values()):
        raise ValueError("Java invocation budgets require finite unsigned full-width integers")
    if not limits["cpuFuel"] or limits["memoryBytes"] <= EXCEPTION_RESERVATION or not limits["wallTimeLimitMillis"]:
        raise ValueError("positive fuel, wall-time and memory above the charged exception reservation required")
    validate_managed_heap(project)
    return project, lock, pins
