"""Independent, captured C projects using the maintained WIT and C SDK."""
from __future__ import annotations

import json
from pathlib import Path
import re
import tomllib

from tools.rust_capsule_project import (ROOT, AUTHORING_TEMPLATES, TEMPLATES, TUTORIALS, decode_json, digest,
    fresh, inventory, read_file, snapshot)


def sdk_inputs(root: Path, *, threading: bool = False, closed_headers: bool = False) -> dict[str, bytes]:
    vendor = {}
    for folder in ("sdk/c-guest/include", "sdk/c-guest/src", "wit/platform"):
        vendor.update({folder + "/" + path: data for path, data in snapshot(root / folder).items()})
    for path in ("Cargo.toml", "tools/toolchain.toml", "LICENSE", "NOTICE"):
        vendor[path] = read_file(root / path)
    if threading:
        from tools.c_guest.threading import INTEGER_ATOMIC_PORT, captured_optional_ports
        for path in ('thread-abi.h', 'thread-abi.json', 'threads.c', 'tls-keys.c', 'template-copy.c', 'synchronization.c', 'timed-symbols.rsp'):
            vendor['sdk/c-guest/runtime/' + path] = read_file(root / 'sdk/c-guest/runtime' / path)
        ports = captured_optional_ports(root / 'sdk/c-guest/runtime')
        if 'intAtomics' in ports:
            for path in ('atomics/stdatomic.h', 'atomics.c'):
                name = 'sdk/c-guest/runtime/' + path
                vendor[name] = read_file(root / name)
        if ports.get('intAtomics') == INTEGER_ATOMIC_PORT:
            name = 'sdk/c-guest/runtime/atomics/profile-types.h'
            vendor[name] = read_file(root / name)
        if 'spinlock' in ports:
            name = 'sdk/c-guest/runtime/spinlocks.c'
            vendor[name] = read_file(root / name)
    if closed_headers:
        if not threading:
            raise ValueError('c-closed-headers-require-cooperative-threading')
        from tools.c_guest.closed_headers import GUARD
        vendor['sdk/c-guest/' + GUARD] = read_file(root / 'sdk/c-guest' / GUARD)
    return vendor


def authoring_inputs(root: Path) -> dict[str, bytes]:
    # Ship the optional profile's sources in the installed SDK inventory. The
    # ordinary project still captures only sdk_inputs(..., threading=False).
    files = sdk_inputs(root, threading=True, closed_headers=True)
    for template in AUTHORING_TEMPLATES:
        path = ("tools/toolchain-smoke/examples/tutorial_" + template.replace("-", "_")
                if template in TUTORIALS else "examples/rust-capsules/" + template)
        files[path + "/world.wit"] = read_file(root / path / "world.wit")
        path = "sdk/c-guest/templates/" + template + ".c"
        files[path] = read_file(root / path)
    for path in ("examples/echo-contract/capsule.json", "tools/guest_bindings.lock.json",
                 "sdk/profile/transaction-requirements-v1.json",
                 "examples/rust-capsules/transactional-aggregate/state-schema.json"):
        files[path] = read_file(root / path)
    return dict(sorted(files.items()))


def create(directory: Path, template: str, name: str | None = None, *, threading_profile: str | None = None,
           event_profile: str | None = None, header_profile: str | None = None,
           runtime_profile: str | None = None) -> Path:
    if event_profile is not None and (template != "transactional-aggregate" or not isinstance(event_profile, str)
            or re.fullmatch(r"js-window-v1:[0-9a-f]{64}", event_profile) is None):
        raise ValueError("explicit C transaction event profile required")
    if template not in AUTHORING_TEMPLATES:
        raise ValueError("unknown C capsule template")
    name = name or "my-" + template
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("use a lowercase kebab-case capsule name, at most 64 bytes")
    source = (ROOT / "tools/toolchain-smoke/examples" / ("tutorial_" + template.replace("-", "_"))
              if template in TUTORIALS else ROOT / "examples/rust-capsules" / template)
    selected_threading = False
    if threading_profile is not None:
        from tools.c_guest import threading
        selected_threading = threading.selected({'threadingProfile': threading_profile})
    if runtime_profile is not None:
        from tools.c_guest import standard_facilities
        selected_runtime = standard_facilities.selected_profile({'runtimeProfile': runtime_profile})
        if selected_runtime in standard_facilities.STREAM_PROFILES and not selected_threading:
            raise ValueError('c-stream-network-requires-cooperative-threading')
        if selected_runtime in standard_facilities.STREAM_PROFILES and template != 'greeting':
            raise ValueError('c-stream-network-template-requires-greeting')
    from tools.c_guest import closed_headers
    header_selection = {'threadingProfile': threading_profile or 'single-threaded'}
    if header_profile is not None:
        header_selection['headerProfile'] = header_profile
    selected_headers = closed_headers.selected(header_selection)
    vendor = sdk_inputs(ROOT, threading=selected_threading, closed_headers=selected_headers)
    files = {"vendor/lsf/" + path: data for path, data in vendor.items()}
    files.update({"src/main.c": read_file(ROOT / "sdk/c-guest/templates" / (template + ".c")),
                  "wit/world.wit": read_file(source / "world.wit"), ".gitignore": b"/target/\n"})
    if runtime_profile is not None and selected_runtime in standard_facilities.STREAM_PROFILES:
        original = b'greet: func(name: string) -> result<string, string>;'
        if files['wit/world.wit'].count(original) != 1:
            raise ValueError('c-stream-network-greeting-world-preimage')
        files['wit/world.wit'] = files['wit/world.wit'].replace(original,
            b'greet: async func(name: string) -> result<string, string>;')
    if template == "http-status":
        files["wit/deps/http/package.wit"] = read_file(ROOT / "wit/platform/http-v2/package.wit")
    limits = json.loads(read_file(ROOT / "examples/echo-contract/capsule.json"))["execution"]["limits"]
    limits.update(cpuFuel=100_000_000, memoryBytes=4_194_304, wallTimeLimitMillis=1000, logBytes=0)
    if template == "http-status":
        limits.update(cpuFuel=1_000_000_000, memoryBytes=16_777_216, wallTimeLimitMillis=5000, outboundRequests=1)
    if runtime_profile is not None and runtime_profile in standard_facilities.STREAM_PROFILES:
        limits['outboundRequests'] = 2 if runtime_profile == standard_facilities.NAMED_IPV4_PROFILE else 1
    project = {"formatVersion": 1, "name": name, "version": "1.0.0", "tenant": "examples",
               "service": "examples/" + name, "world": f"examples:{template}/service@1.0.0", "limits": limits}
    if selected_threading:
        project['threadingProfile'] = threading_profile
    if selected_headers:
        project['headerProfile'] = closed_headers.PROFILE
    if runtime_profile is not None:
        project['runtimeProfile'] = runtime_profile
    lock = {"formatVersion": 1, "language": "c", "sdk": json.loads(inventory(vendor)),
            "bindings": json.loads(read_file(ROOT / "tools/guest_bindings.lock.json")),
            "template": {"name": template, "sourceDigest": digest(files["src/main.c"]),
                         "witDigest": digest(files["wit/world.wit"])}}
    files["capsule-project.json"] = json.dumps(project, indent=2).encode() + b"\n"
    if template == "transactional-aggregate":
        # Transaction input canonicalization reserves host scratch in the same
        # bounded activation budget, and cold compilation shares its deadline.
        project["limits"].update(memoryBytes=67_108_864, wallTimeLimitMillis=120_000)
        from tools.transaction_guest_project import augment
        augment(files, project)
        if event_profile is not None:
            from tools.transaction_guest_project import C_EVENT_PROFILE, EVENT_REQUIREMENTS, current_event_requirements
            marker = {"schemaVersion": "latent.c.current-event-source-input.v1", "idempotencyProfile": event_profile}
            files[C_EVENT_PROFILE] = json.dumps(marker, indent=2).encode() + b"\n"
            requirements = current_event_requirements(project, files["transaction-binding.json"], event_profile)
            files[EVENT_REQUIREMENTS] = json.dumps(requirements, indent=2).encode() + b"\n"
    files["sdk-lock.json"] = json.dumps(lock, indent=2).encode() + b"\n"
    files["README.md"] = (f"# {name}\n\nEdit `src/main.c` and `wit/world.wit`. Keep `vendor/lsf` unchanged.\n"
        "Build with `tools/c_capsule.py` from the SDK checkout. The complete guide is\n"
        "`docs/component-development/c-authoring.md`. No capability is granted by this project.\n").encode()
    directory = fresh(directory)
    for name, data in sorted(files.items()):
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as output:
            output.write(data)
    return directory


def validate(files: dict[str, bytes]) -> tuple[dict, dict, dict]:
    if not {"capsule-project.json", "sdk-lock.json", "src/main.c", "wit/world.wit"} <= files.keys():
        raise ValueError("incomplete C capsule project")
    project, lock = (decode_json(files[name]) for name in ("capsule-project.json", "sdk-lock.json"))
    if (not isinstance(project, dict) or set(project) - {"runtimeProfile", "languageStandard", "threadingProfile", "headerProfile"} != {"formatVersion", "name", "version", "tenant", "service", "world", "limits"}
            or type(project["formatVersion"]) is not int or project["formatVersion"] != 1):
        raise ValueError("unsupported capsule project format")
    from tools.c_guest.standard_facilities import selected_profile, STREAM_PROFILES, STREAM_STDIO_PROFILES, NONBLOCKING_PROFILES
    from tools.c_guest.standard_facilities import NAMED_IPV4_HEADER, NAMED_IPV4_PROFILE
    from tools.c_guest import threading
    runtime = selected_profile(project)
    if runtime in STREAM_PROFILES:
        if not threading.selected(project):
            raise ValueError('c-stream-network-requires-cooperative-threading')
        required = ('vendor/lsf/sdk/c-guest/src/standard-streams.c',
                    'vendor/lsf/sdk/c-guest/include/lsf/standard-streams.h',
                    'vendor/lsf/wit/platform/network/package.wit')
        if not all(path in files for path in required):
            raise ValueError('c-stream-network-requires-captured-runtime')
        if runtime in NONBLOCKING_PROFILES and not all(path in files for path in (
                'vendor/lsf/wit/platform/network-nonblocking/package.wit',
                'vendor/lsf/sdk/c-guest/src/standard-stream-poll.h')):
            raise ValueError('c-nonblocking-streams-require-captured-companion')
        if runtime == NAMED_IPV4_PROFILE and not all(path in files for path in (
                'vendor/lsf/sdk/c-guest/' + NAMED_IPV4_HEADER,
                'vendor/lsf/sdk/c-guest/src/standard-resolver.c',
                'vendor/lsf/wit/platform/network-named-ipv4/package.wit')):
            raise ValueError('c-named-ipv4-requires-captured-source-abi')
        if runtime in STREAM_STDIO_PROFILES and not all(path in files for path in (
                'vendor/lsf/sdk/c-guest/src/standard-stdio.c',
                'vendor/lsf/wit/platform/log/package.wit')):
            raise ValueError('c-stream-stdio-requires-captured-runtime')
    from tools.c_guest.language import selected_standard
    selected_standard(project)
    from tools.c_guest import closed_headers
    if closed_headers.selected(project) and 'vendor/lsf/sdk/c-guest/' + closed_headers.GUARD not in files:
        raise ValueError('c-closed-headers-require-captured-guard')
    if project.get('threadingProfile', 'single-threaded') != 'single-threaded':
        if threading.selected(project) and not all('vendor/lsf/sdk/c-guest/runtime/' + name in files
                                                 for name in ('thread-abi.h', 'thread-abi.json', 'threads.c', 'tls-keys.c', 'template-copy.c', 'synchronization.c')):
            raise ValueError('c-threading-profile-requires-captured-runtime')
    if not isinstance(project["name"], str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", project["name"]) or len(project["name"]) > 64:
        raise ValueError("invalid C capsule name")
    if not all(isinstance(project[key], str) and 0 < len(project[key]) <= 512 for key in ("version", "tenant", "service", "world")):
        raise ValueError("invalid capsule identity")
    if (not isinstance(lock, dict) or set(lock) != {"formatVersion", "language", "sdk", "bindings", "template"}
            or type(lock["formatVersion"]) is not int or lock["formatVersion"] != 1 or lock["language"] != "c"):
        raise ValueError("unsupported C SDK lock")
    vendor = {path.removeprefix("vendor/lsf/"): data for path, data in files.items() if path.startswith("vendor/lsf/")}
    if json.loads(inventory(vendor)) != lock["sdk"]:
        raise ValueError("vendored SDK changed; review and regenerate the SDK source lock")
    limits = project["limits"]
    required = set(json.loads(read_file(ROOT / "examples/echo-contract/capsule.json"))["execution"]["limits"])
    if not isinstance(limits, dict) or set(limits) != required:
        raise ValueError("explicit closed invocation budget required")
    if any(type(value) is not int or not 0 <= value < 2**64 for value in limits.values()):
        raise ValueError("C invocation budgets require finite unsigned full-width integers")
    if not limits["cpuFuel"] or not limits["memoryBytes"] or not limits["wallTimeLimitMillis"]:
        raise ValueError("positive fuel, memory and wall-time budgets required")
    from tools.c_generator_authoring import validate_generated_inputs
    validate_generated_inputs(files)
    return project, lock, tomllib.loads(vendor["tools/toolchain.toml"].decode())
