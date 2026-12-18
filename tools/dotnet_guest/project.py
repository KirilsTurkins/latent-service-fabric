"""Independent C# sources and authoritative WIT, with an immutable SDK capture."""
from __future__ import annotations
import json
from pathlib import Path
import re
import tomllib
from tools.rust_capsule_project import (ROOT, AUTHORING_TEMPLATES, TEMPLATES, decode_json, digest,
    fresh, inventory, read_file, snapshot, template_source)
from tools import guest_tls_library
from tools.dotnet_guest import tls
from tools.dotnet_guest.runtime import (ACTIVATION, EXAMPLES, MANAGED_SOCKET_PROFILE, NONBLOCKING, RANDOM,
                                        SOCKET_PROFILES, STREAM, TASK_PROFILE, WALL)

CLOCK = "latent:clock/monotonic@0.1.0"


def public_host_name(value: str) -> str:
    # The configured DNS spelling is public capsule metadata. It is embedded in the
    # guest assembly and may be sent by ordinary protocols such as SMTP EHLO.
    label = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
    if (not isinstance(value, str) or not 1 <= len(value) <= 253 or
            re.fullmatch(label + r'(?:\.' + label + r')*', value, re.ASCII) is None or
            not any('a' <= ch <= 'z' for ch in value)):
        raise ValueError('guestHostName requires a canonical lower-case public DNS name')
    return value


def project_xml(template: bytes) -> bytes:
    value = template.decode().replace('World="probe"', 'World="service"')
    value = value.replace("<TargetFramework>net10.0</TargetFramework>",
        "<TargetFramework>net10.0</TargetFramework>\n    <Nullable>enable</Nullable>\n"
        "    <EnableDefaultCompileItems>false</EnableDefaultCompileItems>")
    value = value.replace("<ItemGroup>", '<ItemGroup>\n    <Compile Include="src/**/*.cs" />\n    <Compile Include="lsf/*.cs" />')
    return value.encode()


def declare_runtime(world: str, runtime_profile: str | None = None) -> str:
    if world.count("world service {") != 1:
        raise ValueError("C# template world drift")
    imports = [CLOCK]
    if runtime_profile in SOCKET_PROFILES:
        # The maintained templates define their public API before the world.
        # Only those entrypoints need a suspendable canonical call stack.
        api, service = world.split("world service {")
        if "interface api {" not in api or "export api;" not in service:
            raise ValueError("C# socket template export drift")
        world = api.replace(": func(", ": async func(") + "world service {" + service
        # Formatting a SocketException uses the CLR's noncryptographic object hash seed.
        imports.extend((STREAM, NONBLOCKING, RANDOM))
        if runtime_profile == MANAGED_SOCKET_PROFILE:
            imports.extend((ACTIVATION, WALL))
    return world.replace("world service {", "world service {" + "".join("\n    import " + name + ";" for name in imports))


def sdk_inputs(root: Path) -> dict[str, bytes]:
    vendor = {}
    for folder in ("sdk/dotnet-guest/runtime", "sdk/dotnet-guest/ownership", "sdk/dotnet-guest/tools",
                   "sdk/dotnet-guest/capabilities", "wit/platform"):
        vendor.update({folder + "/" + path: data for path, data in snapshot(root / folder).items()})
    for path in ("Cargo.toml", "Cargo.lock", "tools/toolchain.toml", "LICENSE", "NOTICE",
                 "tools/toolchain-smoke/Cargo.toml", *EXAMPLES, "tools/dotnet_guest_bindings.py",
                 "tools/dotnet_guest/async_exports.py",
                 "tools/dotnet_guest/closed_io.py", *guest_tls_library.RECIPE,
                 "sdk/dotnet-guest/component-composer.json",
                 "sdk/dotnet-guest/global.json", "sdk/dotnet-guest/nuget.config",
                 "sdk/dotnet-guest/probes/smoke/Smoke.csproj", "sdk/dotnet-guest/probes/smoke/packages.lock.json"):
        vendor[path] = read_file(root / path)
    return vendor


def authoring_inputs(root: Path) -> dict[str, bytes]:
    files = sdk_inputs(root)
    for template in AUTHORING_TEMPLATES:
        world = template_source(root, template).relative_to(root) / 'world.wit'
        source = 'sdk/dotnet-guest/templates/' + template + '.cs'
        files[world.as_posix()] = read_file(root / world)
        files[source] = read_file(root / source)
    for name in ('task-delay.cs', 'task-delay.wit', 'task-delay-fixtures.json'):
        path = 'sdk/dotnet-guest/templates/' + name
        files[path] = read_file(root / path)
    for name in ('sdk/profile/transaction-requirements-v1.json',
                 'examples/rust-capsules/transactional-aggregate/state-schema.json',
                 'examples/echo-contract/capsule.json'):
        files[name] = read_file(root / name)
    return files


def create(directory: Path, template: str, name: str | None = None, *, event_profile: str | None = None,
           runtime_profile: str | None = None, guest_host_name: str | None = None, tls_ca: Path | None = None) -> Path:
    if tls_ca is not None and runtime_profile not in SOCKET_PROFILES:
        raise ValueError('guest TLS requires a standard socket profile')
    if guest_host_name is not None:
        public_host_name(guest_host_name)
        if runtime_profile not in SOCKET_PROFILES:
            raise ValueError('guestHostName requires the standard socket runtime profile')
    task_delay = template == "task-delay" or runtime_profile == TASK_PROFILE
    if task_delay:
        if template not in {"task-delay", "greeting"} or runtime_profile not in (None, TASK_PROFILE):
            raise ValueError("the Task.Delay starter requires the managed tasks profile without TCP")
        template = "task-delay"
    elif runtime_profile is not None and (runtime_profile not in SOCKET_PROFILES or template == "transactional-aggregate"):
        raise ValueError("unsupported C# runtime profile for this template")
    if event_profile is not None and (template != "transactional-aggregate" or not isinstance(event_profile, str)
            or re.fullmatch(r"js-window-v1:[0-9a-f]{64}", event_profile) is None):
        raise ValueError("explicit .NET transaction event profile required")
    if not task_delay and template not in AUTHORING_TEMPLATES:
        raise ValueError("unknown C# capsule template")
    name = "my-" + template if name is None else name
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("use a lowercase kebab-case capsule name, at most 64 bytes")
    templates = ROOT / "sdk/dotnet-guest/templates"
    world = (read_file(templates / "task-delay.wit") if task_delay else
             declare_runtime(read_file(template_source(ROOT, template) / "world.wit").decode(), runtime_profile).encode())
    vendor = sdk_inputs(ROOT)
    files = {"vendor/lsf/" + path: data for path, data in vendor.items()}
    files.update({"src/Main.cs": read_file(templates / (template + ".cs")),
        "Capsule.csproj": project_xml(vendor["sdk/dotnet-guest/probes/smoke/Smoke.csproj"]),
        "global.json": vendor["sdk/dotnet-guest/global.json"],
        "wit/world.wit": world,
        ".gitignore": b"/target/\n"})
    packages = ["clock"]
    if task_delay:
        files["task-delay-fixtures.json"] = read_file(templates / "task-delay-fixtures.json")
        packages.extend(("activation-runtime", "random"))
    if template == "http-status":
        packages.append("http-v2")
    if runtime_profile in SOCKET_PROFILES:
        packages.extend(("network", "network-nonblocking", "random"))
        if runtime_profile == MANAGED_SOCKET_PROFILE:
            packages.append("activation-runtime")
    for package in packages:
        files.update({"wit/deps/" + package + "/" + path: data
                      for path, data in snapshot(ROOT / "wit/platform" / package).items()})
    limits = json.loads(read_file(ROOT / "examples/echo-contract/capsule.json"))["execution"]["limits"]
    limits.update(cpuFuel=1_000_000_000, memoryBytes=134_217_728, wallTimeLimitMillis=120000, logBytes=0)
    if template == "http-status" or runtime_profile in SOCKET_PROFILES:
        limits["outboundRequests"] = 1
    project = {"formatVersion": 1, "name": name, "version": "1.0.0", "tenant": "examples",
               "service": "examples/" + name, "world": f"examples:{template}/service@1.0.0", "limits": limits}
    if task_delay:
        limits["outboundRequests"] = 0
        project["runtimeProfile"] = TASK_PROFILE
    if tls_ca is not None:
        project['guestTls'] = tls.PROFILE
        files[tls.CA_PATH] = guest_tls_library.certificate(read_file(tls_ca, guest_tls_library.MAX_CA_BYTES))
        if WALL.encode() not in files['wit/world.wit']:
            files['wit/world.wit'] = files['wit/world.wit'].replace(b'world service {',
                b'world service {\n    import ' + WALL.encode() + b';', 1)
        limits['cpuFuel'] = 4_000_000_000
    if guest_host_name is not None:
        project['guestHostName'] = guest_host_name
    lock = {"formatVersion": 1, "language": "dotnet", "sdk": json.loads(inventory(vendor)),
            "template": {"name": template, "sourceDigest": digest(files["src/Main.cs"]),
                         "witDigest": digest(files["wit/world.wit"])}}
    files["capsule-project.json"] = json.dumps(project, indent=2).encode() + b"\n"
    if template == "transactional-aggregate":
        from tools.transaction_guest_project import augment
        augment(files, project)
        if event_profile is not None:
            from tools.transaction_guest_project import DOTNET_EVENT_PROFILE, EVENT_REQUIREMENTS, current_event_requirements
            marker = {"schemaVersion": "latent.dotnet.current-event-source-input.v1", "idempotencyProfile": event_profile}
            files[DOTNET_EVENT_PROFILE] = json.dumps(marker, indent=2).encode() + b"\n"
            requirements = current_event_requirements(project, files["transaction-binding.json"], event_profile)
            files[EVENT_REQUIREMENTS] = json.dumps(requirements, indent=2).encode() + b"\n"
    files["sdk-lock.json"] = json.dumps(lock, indent=2).encode() + b"\n"
    files["README.md"] = (f"# {name}\n\nEdit `src/Main.cs` and `wit/world.wit`. Keep `vendor/lsf` unchanged.\n"
        "`tools/dotnet_capsule.py build` creates the pinned NativeAOT project from these sources.\n"
        "The GC monotonic-clock import requires an explicit operator grant.\n"
        "No .NET process, thread pool, timer or event loop belongs to a deployed capsule.\n").encode()
    if task_delay:
        files["README.md"] += b"""
## Run the Task.Delay scenarios

The `run` operation accepts `wait` or `cancel`. The async WIT root lets the managed adapter
wait for an incomplete Task without a network capability. This example uses a bounded
`Task.Delay`, a cancellation token, `CancelAfter` and `GetAwaiter().GetResult()`.
Keep all work inside the invocation. Background services and durable timers are unsupported.

Review `task-delay-fixtures.json` first. It requests real runtime clocks, a bounded
random byte provider for CLR initialization and activation-owned tasks and timers.
No grants have been installed. Use a fresh stopped disposable test workspace.
For a frontend project, set `Project` to its root and `Workspace` to the test workspace.

```sh
dev trust --workspace "$Workspace" --project "$Project"
dev build --workspace "$Workspace" --project "$Project"
dev prepare-test --workspace "$Workspace" --consent-test-fixtures --admission signed-fixture --fixtures "$Project/app/task-delay-fixtures.json"
```

Run `dev up --workspace "$Workspace"` in a second terminal. Then run
`dev deploy --workspace "$Workspace"` and `dev test --workspace "$Workspace" --environment node`.
The scenarios check a completed delay, a declared cancellation and a fresh invocation.
Keep the outbound request budget at zero.
"""
    if runtime_profile in SOCKET_PROFILES:
        files["README.md"] += (
            f"\nThe `{runtime_profile}` profile runs synchronous IPv4 stream operations on the activation. "
            "Set an outbound request budget in capsule-project.json and grant the publication "
            "its exact TCP endpoint, monotonic clock and noncryptographic runtime entropy.\n"
        ).encode()
    if tls_ca is not None:
        files["README.md"] += (
            "\nUse SslStream with the public CA in tls/ca.der. Grant both clocks and random bytes and u64-value "
            "alongside the TCP endpoint. Supply the pinned Mbed TLS source with --guest-tls-source when building.\n"
        ).encode()
    if runtime_profile == MANAGED_SOCKET_PROFILE:
        files["README.md"] += (
            "The managed TCP profile also requires activation-runtime and wall-clock grants for CLR tasks and timers.\n"
        ).encode()
    directory = fresh(directory)
    for path, data in sorted(files.items()):
        target = directory / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as output:
            output.write(data)
    return directory


def validate_sdk_inputs(files: dict[str, bytes]) -> tuple[dict, dict, dict]:
    lock = decode_json(files["sdk-lock.json"])
    if (not isinstance(lock, dict) or set(lock) != {"formatVersion", "language", "sdk", "template"}
            or type(lock["formatVersion"]) is not int or lock["formatVersion"] != 1 or lock["language"] != "dotnet"):
        raise ValueError("unsupported C# SDK lock")
    vendor = {path.removeprefix("vendor/lsf/"): data for path, data in files.items() if path.startswith("vendor/lsf/")}
    if json.loads(inventory(vendor)) != lock["sdk"]:
        raise ValueError("vendored SDK changed; review and regenerate the SDK source lock")
    if files.get("global.json") != vendor["sdk/dotnet-guest/global.json"]:
        raise ValueError("application .NET SDK version differs from its pinned template")
    return lock, vendor, tomllib.loads(vendor["tools/toolchain.toml"].decode())


def validate(files: dict[str, bytes]) -> tuple[dict, dict, dict]:
    if not {"capsule-project.json", "sdk-lock.json", "src/Main.cs", "wit/world.wit"} <= files.keys():
        raise ValueError("incomplete C# capsule project")
    project, lock = (decode_json(files[name]) for name in ("capsule-project.json", "sdk-lock.json"))
    if (not isinstance(project, dict) or set(project) - {"guestHostName", "guestTls", "runtimeProfile"} != {"formatVersion", "name", "version", "tenant", "service", "world", "limits"}
            or type(project["formatVersion"]) is not int or project["formatVersion"] != 1):
        raise ValueError("unsupported capsule project format")
    if "runtimeProfile" in project and (project["runtimeProfile"] != TASK_PROFILE
                                       or "guestTls" in project or "guestHostName" in project):
        raise ValueError("unsupported C# runtime profile")
    if "guestTls" in project:
        if project["guestTls"] != tls.PROFILE:
            raise ValueError("unsupported C# guest TLS profile")
        guest_tls_library.certificate(files.get(tls.CA_PATH, b""))
    if "guestHostName" in project:
        public_host_name(project["guestHostName"])
    if not isinstance(project["name"], str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", project["name"]) or len(project["name"]) > 64:
        raise ValueError("invalid C# capsule name")
    if not all(isinstance(project[key], str) and 0 < len(project[key]) <= 512 for key in ("version", "service", "world")):
        raise ValueError("invalid capsule identity")
    if project["tenant"] is not None and not (isinstance(project["tenant"], str) and 0 < len(project["tenant"]) <= 512):
        raise ValueError("invalid optional tenant identity")
    lock, vendor, _pins = validate_sdk_inputs(files)
    captured = "latent.dependencies.json" in files
    if captured:
        from tools.application_dependencies import validate_manifest
        from tools.dotnet_application_dependencies import declarations
        validate_manifest(decode_json(files['latent.dependencies.json']), 'dotnet')
        declarations(files)
        if not {'packages.lock.json', 'nuget-resolved.lock.json'} <= files.keys():
            raise ValueError('captured NuGet inputs require native restore lock and asset metadata')
    for path in files:
        if path.startswith("vendor/lsf/") or path in {"Capsule.csproj", "global.json"} or captured and path == 'packages.lock.json':
            continue
        if Path(path).suffix.lower() in {".csproj", ".props", ".targets", ".sln", ".config"} or Path(path).name in {"global.json", "packages.lock.json"}:
            raise ValueError("application MSBuild/package overrides require a reviewed capture extension")
    if not captured and files.get("Capsule.csproj") != project_xml(vendor["sdk/dotnet-guest/probes/smoke/Smoke.csproj"]):
        raise ValueError("application project compiler configuration differs from its reviewed SDK template")
    if files.get("global.json") != vendor["sdk/dotnet-guest/global.json"]:
        raise ValueError("application .NET SDK version differs from its pinned template")
    if not re.fullmatch(r"[a-z][a-z0-9-]*:[a-z][a-z0-9-]*/service@[0-9]+\.[0-9]+\.[0-9]+", project["world"]):
        raise ValueError("the supported C# profile requires a versioned service world")
    limits = project["limits"]
    required = set(json.loads(read_file(ROOT / "examples/echo-contract/capsule.json"))["execution"]["limits"])
    if not isinstance(limits, dict) or set(limits) != required:
        raise ValueError("explicit closed invocation budget required")
    if any(type(value) is not int or not 0 <= value < 2**64 for value in limits.values()):
        raise ValueError("invocation budgets require finite unsigned full-width integers")
    if not limits["cpuFuel"] or not limits["memoryBytes"] or not limits["wallTimeLimitMillis"]:
        raise ValueError("positive fuel, memory and wall-time budgets required")
    return project, lock, tomllib.loads(vendor["tools/toolchain.toml"].decode())
