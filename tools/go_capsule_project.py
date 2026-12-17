"""Independent Go source projects, with captured runtime and authoritative WIT."""
from __future__ import annotations

import json
from pathlib import Path
import re
import tomllib

from tools.rust_capsule_project import (ROOT, AUTHORING_TEMPLATES, TEMPLATES, decode_json, digest,
    fresh, inventory, read_file, snapshot, template_source)

RUNTIME_IMPORTS = ("latent:clock/monotonic@0.1.0", "latent:clock/wall@0.1.0", "latent:random/random@0.1.0")


def sdk_inputs(root: Path) -> dict[str, bytes]:
    vendor = {}
    for folder in ("sdk/go-guest/runtime", "sdk/go-guest/runtime-deps", "sdk/go-guest/ownership",
                   "sdk/go-guest/capabilities", "wit/platform"):
        vendor.update({folder + "/" + path: data for path, data in snapshot(root / folder).items()})
    for path in ("Cargo.toml", "tools/toolchain.toml", "LICENSE", "NOTICE",
                 "sdk/go-guest/toolchain.lock.json"):
        vendor[path] = read_file(root / path)
    return vendor


def greeting_sources(root: Path) -> dict[str, bytes]:
    return snapshot(root / "sdk/go-guest/templates/greeting")


def authoring_inputs(root: Path) -> dict[str, bytes]:
    files = sdk_inputs(root)
    for template in AUTHORING_TEMPLATES:
        world = template_source(root, template).relative_to(root) / "world.wit"
        source = "sdk/go-guest/templates/" + template + ".go"
        files[world.as_posix()] = read_file(root / world)
        files[source] = read_file(root / source)
    files.update({"sdk/go-guest/templates/greeting/" + name: raw for name, raw in greeting_sources(root).items()})
    for path in ("sdk/profile/transaction-requirements-v1.json",
                 "examples/rust-capsules/transactional-aggregate/state-schema.json", "examples/echo-contract/capsule.json"):
        files[path] = read_file(root / path)
    return files


def create(directory: Path, template: str, name: str | None = None, *, runtime_profile: str | None = None,
           event_profile: str | None = None, standard_net: bool = False) -> Path:
    if event_profile is not None and (template != "transactional-aggregate" or not isinstance(event_profile, str)
            or re.fullmatch(r"js-window-v1:[0-9a-f]{64}", event_profile) is None):
        raise ValueError("explicit Go transaction event profile required")
    from tools.go_guest import network_context
    from tools.go_guest.activation import PROFILES, STACK_PROFILE
    if standard_net:
        if template == "transactional-aggregate":
            raise ValueError("the strict transaction template does not admit outbound TCP")
        if runtime_profile is None:
            runtime_profile = STACK_PROFILE
        if runtime_profile not in network_context.RUNTIME_PROFILES:
            raise ValueError("go-network-requires-managed-v5-or-v7")
    if runtime_profile is not None and (not isinstance(runtime_profile, str)
            or runtime_profile not in {'go-component-async-v1', *PROFILES}):
        raise ValueError('go-runtime-profile-not-installed')
    activation = runtime_profile in PROFILES
    if template not in AUTHORING_TEMPLATES:
        raise ValueError("unknown Go capsule template")
    name = name or "my-" + template
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("use a lowercase kebab-case capsule name, at most 64 bytes")
    source = template_source(ROOT, template)
    vendor = sdk_inputs(ROOT)
    world = read_file(source / "world.wit").decode()
    if world.count("world service {") != 1:
        raise ValueError("Go template world drift")
    runtime_imports = (*RUNTIME_IMPORTS, 'latent:runtime/activation@0.1.0') if activation else RUNTIME_IMPORTS
    if standard_net:
        runtime_imports = (network_context.IDENTITY, *runtime_imports)
    world = world.replace("world service {", "world service {\n" +
                          "\n".join("    import " + value + ";" for value in runtime_imports))
    if activation:
        # This is an explicit async template choice, not a rewrite of arbitrary
        # application WIT. The generated project owns the resulting public ABI.
        world = re.sub(r'(:\s*)func(\s*\()', r'\1async func\2', world)
    files = {"vendor/lsf/" + path: data for path, data in vendor.items()}
    files.update({"src/main.go": read_file(ROOT / "sdk/go-guest/templates" / (template + ".go")),
                  "go.mod": vendor["sdk/go-guest/runtime-deps/go.mod"],
                  "go.sum": vendor["sdk/go-guest/runtime-deps/go.sum"],
                  "wit/world.wit": world.encode(), ".gitignore": b"/target/\n"})
    if template == "greeting":
        files.update({"src/greeting/" + name: raw for name, raw in greeting_sources(ROOT).items()})
    packages = ["clock", "random"]
    if activation:
        packages.append("activation-runtime")
    if template == "http-status":
        packages.append("http-v2")
    if standard_net:
        packages.append("network")
    for package in packages:
        files.update({"wit/deps/" + package + "/" + path: data
                      for path, data in snapshot(ROOT / "wit/platform" / package).items()})
    limits = json.loads(read_file(ROOT / "examples/echo-contract/capsule.json"))["execution"]["limits"]
    limits.update(cpuFuel=1_000_000_000, memoryBytes=67_108_864, wallTimeLimitMillis=120000, logBytes=0)
    if template == "http-status" or standard_net:
        limits["outboundRequests"] = int(template == "http-status") + int(standard_net)
    project = {"formatVersion": 1, "name": name, "version": "1.0.0", "tenant": "examples",
               "service": "examples/" + name, "world": f"examples:{template}/service@1.0.0", "limits": limits}
    if runtime_profile is not None:
        project['runtimeProfile'] = runtime_profile
    lock = {"formatVersion": 1, "language": "go", "sdk": json.loads(inventory(vendor)),
            "template": {"name": template, "sourceDigest": digest(files["src/main.go"]),
                         "witDigest": digest(files["wit/world.wit"])}}
    files["capsule-project.json"] = json.dumps(project, indent=2).encode() + b"\n"
    if template == "transactional-aggregate":
        from tools.transaction_guest_project import augment
        augment(files, project)
        if event_profile is not None:
            from tools.transaction_guest_project import GO_EVENT_PROFILE, EVENT_REQUIREMENTS, current_event_requirements
            marker = {"schemaVersion": "latent.go.current-event-source-input.v1", "idempotencyProfile": event_profile}
            files[GO_EVENT_PROFILE] = json.dumps(marker, indent=2).encode() + b"\n"
            requirements = current_event_requirements(project, files["transaction-binding.json"], event_profile)
            files[EVENT_REQUIREMENTS] = json.dumps(requirements, indent=2).encode() + b"\n"
    files["sdk-lock.json"] = json.dumps(lock, indent=2).encode() + b"\n"
    go_version = json.loads(vendor["sdk/go-guest/toolchain.lock.json"])["go"]["version"]
    helper = ""
    if template == "greeting":
        helper = (
            "## Test the greeting locally\n\n"
            "Edit the pure function and table in `src/greeting/`. The WIT adapter in `src/main.go` "
            "translates its result. Update that adapter when you rename a WIT operation. "
            f"From this directory with {go_version} on PATH, run the trusted host tests offline.\n\n"
            "```bash\n"
            "GOWORK=off GOENV=off GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off go test -mod=readonly ./src/greeting\n"
            "```\n\n"
            "The explicit package and module mode avoid treating the SDK snapshot in `vendor/lsf` as "
            "Go vendoring. No WIT generator or node is needed. This runs local test code on your host. "
            "Use the component scenarios separately to check the adapter. With the installed toolkit, "
            "use `go_sdk host-test \"$GO_PROJECT\" --installed-go` after defining the function below.\n\n")
    files["README.md"] = (f"# {name}\n\nEdit `src/main.go` and `wit/world.wit`. Keep `vendor/lsf` unchanged.\n"
        f"Generated export package names follow WIT. Keep the SDK requirements in `go.mod` and `go.sum`.\n\n{helper}"
        "For a Linux frontend project set `GO_TOOLS` to the verified directory from `dev install-tools` "
        "and `GO_PROJECT` to the directory containing `latent.project.json`. Use the installed recipe.\n\n"
        "```bash\n"
        'go_sdk() { "$GO_TOOLS/sdk/bin/python" -I -B "$GO_TOOLS/recipe/tools/go_capsule.py" "$@"; }\n'
        'go_sdk add "$GO_PROJECT" example.com/words --version v0.0.0 --path "$ModuleDir" --installed-go\n'
        'go_sdk lock "$GO_PROJECT" --installed-go\n'
        'go_sdk resolve "$GO_PROJECT" --installed-go --candidate "$Candidate"\n'
        "```\n\n"
        "Set `ModuleDir` to the external module and import it in your source before locking. "
        "Use a fresh candidate path. Review its modules and digest before accepting with `review-lock --expect`. "
        "Trust the reviewed capture, then build offline with `dev build`. "
        f"Standalone source projects can use `tools/go_capsule.py` with `--go PATH` to {go_version}.\n"
        "No capability is granted by this project. The Go runtime requires explicit clock and random grants.\n").encode()
    directory = fresh(directory)
    for name, data in sorted(files.items()):
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(data)
    return directory


def validate(files: dict[str, bytes]) -> tuple[dict, dict, dict]:
    if not {"capsule-project.json", "sdk-lock.json", "src/main.go", "wit/world.wit", "go.mod", "go.sum"} <= files.keys():
        raise ValueError("incomplete Go capsule project")
    project, lock = (decode_json(files[name]) for name in ("capsule-project.json", "sdk-lock.json"))
    if (not isinstance(project, dict) or set(project) - {"runtimeProfile", "managedHeapBytes", "managedStackBytes"} != {"formatVersion", "name", "version", "tenant", "service", "world", "limits"}
            or type(project["formatVersion"]) is not int or project["formatVersion"] != 1):
        raise ValueError("unsupported capsule project format")
    profile = project.get('runtimeProfile', 'go-component-async-v1')
    if (not isinstance(profile, str)
            or profile not in {'go-component-async-v1', 'go-component-activation-v1', 'go-component-activation-v2', 'go-component-activation-v3', 'go-component-activation-v4', 'go-component-activation-v5', 'go-component-activation-v6', 'go-component-activation-v7'}):
        raise ValueError('go-runtime-profile-not-installed')
    if not isinstance(project["name"], str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", project["name"]) or len(project["name"]) > 64:
        raise ValueError("invalid Go capsule name")
    if not all(isinstance(project[key], str) and 0 < len(project[key]) <= 512 for key in ("version", "service", "world")):
        raise ValueError("invalid capsule identity")
    if project["tenant"] is not None and (not isinstance(project["tenant"], str) or not 0 < len(project["tenant"]) <= 512):
        raise ValueError("invalid capsule tenant scope")
    lock, vendor, pins = validate_sdk_inputs(files)
    from tools.go_generator_authoring import validate_generated_inputs
    validate_generated_inputs(files)
    captured = "latent.dependencies.json" in files
    if captured:
        from tools.application_dependencies import validate_manifest
        manifest = validate_manifest(decode_json(files["latent.dependencies.json"]), "go")
        if "managedHeapBytes" in project or "managedStackBytes" in project:
            from tools.go_application_dependencies import selection
            selected = selection(manifest["selection"])["runtimeProfile"]
            if "runtimeProfile" in project and selected != profile:
                raise ValueError("Go-project-and-captured-runtime-profile-disagree")
            profile = selected
        if "go-resolved.lock.json" not in files:
            raise ValueError("captured Go modules require the native resolved graph")
    if not captured and any(files[name] != vendor["sdk/go-guest/runtime-deps/" + name] for name in ("go.mod", "go.sum")):
        raise ValueError("unreviewed Go module inputs; retain the pinned SDK dependency graph")
    limits = project["limits"]
    required = set(json.loads(read_file(ROOT / "examples/echo-contract/capsule.json"))["execution"]["limits"])
    if not isinstance(limits, dict) or set(limits) != required:
        raise ValueError("explicit closed invocation budget required")
    if any(type(value) is not int or not 0 <= value < 2**64 for value in limits.values()):
        raise ValueError("Go invocation budgets require finite unsigned full-width integers")
    if not limits["cpuFuel"] or not limits["memoryBytes"] or not limits["wallTimeLimitMillis"]:
        raise ValueError("positive fuel, memory and wall-time budgets required")
    if "managedHeapBytes" in project:
        from tools.go_guest import heap
        heap.budget(project, profile)
    if "managedStackBytes" in project:
        from tools.go_guest.stacks import span_budget
        span_budget(project, profile)
    return project, lock, pins


def validate_sdk_inputs(files: dict[str, bytes]) -> tuple[dict, dict[str, bytes], dict]:
    """Validate the exact immutable SDK independently from application resolution."""
    if "sdk-lock.json" not in files:
        raise ValueError("incomplete Go capsule SDK")
    lock = decode_json(files["sdk-lock.json"])
    if (not isinstance(lock, dict) or set(lock) != {"formatVersion", "language", "sdk", "template"}
            or type(lock["formatVersion"]) is not int or lock["formatVersion"] != 1 or lock["language"] != "go"):
        raise ValueError("unsupported Go SDK lock")
    vendor = {path.removeprefix("vendor/lsf/"): data for path, data in files.items() if path.startswith("vendor/lsf/")}
    if json.loads(inventory(vendor)) != lock["sdk"]:
        raise ValueError("vendored SDK changed; review and regenerate the SDK source lock")
    return lock, vendor, tomllib.loads(vendor["tools/toolchain.toml"].decode())
