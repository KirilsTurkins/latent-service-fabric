"""Standalone Rust project creation from the maintained SDK and canonical examples.

No subprocesses, keys, grants, runtime changes or unpinned package resolution.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tomllib

ROOT = Path(__file__).resolve().parents[1]
COMPONENT_TARGET = "wasm32-unknown-unknown"
TUTORIALS = ("greeting", "word-count", "shipping")
TEMPLATES = (*TUTORIALS, "http-status", "recovery")
AUTHORING_TEMPLATES = (*TEMPLATES, "transactional-aggregate")
MAX_FILES = 4096
MAX_FILE = 4 * 1024 * 1024
MAX_SOURCE = 32 * 1024 * 1024
SDK_DIRECTORIES = ("sdk/rust-guest", "sdk/rust-standard-stdio", "sdk/rust-standard-network", "crates/latent-component-bindings",
                   "wit/platform", "examples/echo-contract/wit")


def digest(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def write_json(path: Path, value: object) -> None:
    with path.open("xb") as output:
        output.write(json.dumps(value, indent=2, ensure_ascii=False).encode() + b"\n")


def object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


def decode_json(data: bytes):
    depth, quoted, escaped = 0, False, False
    for byte in data:
        if quoted:
            if escaped:
                escaped = False
            elif byte == 92:
                escaped = True
            elif byte == 34:
                quoted = False
        elif byte == 34:
            quoted = True
        elif byte in (91, 123):
            depth += 1
            if depth > 64:
                raise ValueError("JSON nesting limit exceeded")
        elif byte in (93, 125):
            depth -= 1
    def nonfinite(_value):
        raise ValueError("non-finite JSON number")
    try:
        return json.loads(data, object_pairs_hook=object_pairs, parse_constant=nonfinite)
    except (RecursionError, UnicodeError) as error:
        raise ValueError("invalid or overly nested JSON document") from error


def read_json(path: Path, maximum: int = MAX_FILE):
    return decode_json(read_file(path, maximum))


def read_file(path: Path, maximum: int = MAX_FILE) -> bytes:
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
        raise ValueError("source must be a bounded regular file")
    # O_NOFOLLOW closes the final-segment link race. Parent directories are
    # caller-owned; this is not a hostile-filesystem or trusted-build sandbox.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as source:
        data = source.read(maximum + 1)
        after = os.fstat(source.fileno())
    if (len(data) > maximum or len(data) != before.st_size
            or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
            != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)):
        raise ValueError("source changed during capture")
    return data


def checked_path(path: Path) -> Path:
    path = path.absolute()
    for part in (*reversed(path.parents), path):
        if part.is_symlink():
            raise ValueError("symlink paths are not supported")
    return path.resolve(strict=False)


def snapshot(root: Path, *, exclude: tuple[str, ...] = ()) -> dict[str, bytes]:
    root = checked_path(root)
    if not root.is_dir():
        raise ValueError("project directory does not exist")
    files, total, visited = {}, 0, 0
    pending = [root]
    while pending:
        parent = pending.pop()
        for path in sorted(parent.iterdir()):
            if parent == root and path.name in {".git", "target", "dependency-inputs", *exclude}:
                continue
            visited += 1
            if visited > MAX_FILES:
                raise ValueError("project entry limit exceeded")
            relative = path.relative_to(root).as_posix()
            if any(not re.fullmatch(r"[A-Za-z0-9._-]+", part) or part in {".", ".."}
                   for part in Path(relative).parts):
                raise ValueError("nonportable project path")
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                pending.append(path)
                continue
            data = read_file(path)
            total += len(data)
            if total > MAX_SOURCE:
                raise ValueError("project source byte limit exceeded")
            files[relative] = data
    return dict(sorted(files.items()))


def inventory(files: dict[str, bytes]) -> bytes:
    return canonical({path: {"digest": digest(data), "size": len(data)}
                      for path, data in sorted(files.items())})


def fresh(directory: Path) -> Path:
    directory = checked_path(directory)
    if directory.exists():
        raise ValueError("choose a fresh output directory")
    directory.parent.mkdir(parents=True, exist_ok=True)
    directory.mkdir(mode=0o700)
    return directory


# Owned workers authenticate both WIT sections and the original executor objects.
# num_cpus links libc into the executor's dependency graph. Its version affects
# the order of object data. The matching rustix must permit that exact libc.
WORKER_BINDGEN = "0.63.0"
WORKER_RUSTIX = "1.1.6"
WORKER_GRAPH = {"0.64.1": WORKER_BINDGEN, "0.264.0": "0.262.0",
                "1.1.7": WORKER_RUSTIX, "0.2.192": "0.2.191"}


def binding_lock(*, worker=False) -> str:
    raw = (ROOT / "tools/rust_capsule.lock").read_text()
    if not worker:
        return raw
    registry = tomllib.loads((ROOT / "tools/rust_worker_registry.lock").read_text())
    digests = {(row["name"], row["version"], row.get("source")): row.get("checksum")
               for row in registry["package"]}
    for row in tomllib.loads(raw)["package"]:
        version = WORKER_GRAPH.get(row["version"])
        if version is not None:
            checksum = digests[(row["name"], version, row["source"])]
            raw = raw.replace(row["checksum"], checksum)
    for version, replacement in WORKER_GRAPH.items():
        raw = raw.replace(version + '"', replacement + '"')
    if f'name = "wit-bindgen"\nversion = "{WORKER_BINDGEN}"' not in raw:
        raise ValueError("unreviewed Rust worker binding graph")
    return raw


def locked_dependencies(name: str, *, worker=False) -> bytes:
    """Use a reviewed Cargo-generated lock, allowing only the root name to vary."""
    raw = binding_lock(worker=worker)
    reviewed = tomllib.loads(raw)
    authoritative = tomllib.loads((ROOT / "Cargo.lock").read_text())
    packages = {(p["name"], p["version"], p.get("source")): p
                for p in authoritative["package"]}
    if worker:
        registry = tomllib.loads((ROOT / "tools/rust_worker_registry.lock").read_text())
        packages.update({(p["name"], p["version"], p.get("source")): p for p in registry["package"]
                         if p["version"] in WORKER_GRAPH.values()})
    template = "latent-capsule-template"
    for package in reviewed["package"]:
        if package["name"] == template:
            continue
        if package["name"] == name:
            raise ValueError("project name collides with a dependency")
        original = packages.get((package["name"], package["version"], package.get("source")))
        if original is None and package["name"] == "wasmtime":
            from tools import host_codec_wasmtime as codec_wasmtime

            # Standalone guest projects keep the original registry lock bytes.
            # The host's maintained fork may stand for that exact upstream only
            # after its complete reviewed source and original archive authenticate.
            local = packages.get((codec_wasmtime.NAME, codec_wasmtime.VERSION, None))
            if (local is not None and "checksum" not in local
                    and package["version"] == codec_wasmtime.VERSION
                    and package.get("source") == "registry+https://github.com/rust-lang/crates.io-index"
                    and package.get("checksum") == codec_wasmtime.verify(ROOT)["upstreamSha256"]):
                continue
        if original is None or original.get("checksum") != package.get("checksum"):
            raise ValueError("standalone lock drift: regenerate and review tools/rust_capsule.lock")
    needle = f'name = "{template}"'
    if raw.count(needle) != 1:
        raise ValueError("standalone lock must contain one template root")
    return raw.replace(needle, f'name = "{name}"').encode()


PROJECTION_RECIPE = ("tools/result_owner_bytes.py", "tools/security_common.py")


def host_projection_inputs(root: Path | None = None) -> dict[str, bytes]:
    """Separate host-only decision materials; never copied into a guest SDK."""
    root = ROOT if root is None else root
    manifest = read_file(root / "Cargo.toml")
    if not tomllib.loads(manifest.decode()).get("patch"):
        return {}
    from tools import result_owner_bytes as host_bytes
    from tools.security_common import SecurityError

    try:
        verified = host_bytes.verify(root)
    except SecurityError as error:
        raise ValueError("host bytes source not maintained") from error
    names = (*PROJECTION_RECIPE, "Cargo.toml", "Cargo.lock",
             *(host_bytes.PROVIDER + "/" + name for name in verified["files"]))
    files = {name: read_file(root / name) for name in names}
    if files["Cargo.toml"] != manifest:
        raise ValueError("host bytes projection inputs changed")
    captured = tomllib.loads(manifest.decode())
    if (captured.get("patch") != {"crates-io": host_bytes.HOST_PATCH}
            or captured["workspace"]["dependencies"]["bytes"] != "=" + host_bytes.VERSION
            or host_bytes.PROVIDER not in captured["workspace"]["exclude"]):
        raise ValueError("host bytes projection selection changed")
    # Authenticate the actual captured bytes too, closing a verify/read race.
    for name, expected in verified["files"].items():
        raw = files[host_bytes.PROVIDER + "/" + name]
        if name == "UPSTREAM.json":
            raw = raw.replace(b"\r\n", b"\n")
        if {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()} != expected:
            raise ValueError("host bytes projection inputs changed")
    if [row for row in tomllib.loads(files["Cargo.lock"].decode())["package"]
            if row["name"] == "bytes"] != [{"name": "bytes", "version": host_bytes.VERSION}]:
        raise ValueError("host bytes projection lock changed")
    return files


def sdk_files() -> dict[str, bytes]:
    files = {}
    for directory in SDK_DIRECTORIES:
        files.update({directory + "/" + path: data for path, data in snapshot(ROOT / directory).items()})
    original = (ROOT / "Cargo.toml").read_text()
    root = tomllib.loads(original)
    # Keep inheritance byte-for-byte, except the named host-only forks:
    # standalone SDK metadata resolves every target, including the bindings'
    # native target. That target keeps the original authenticated registry crate.
    tables = original[original.index("[workspace.package]"):]
    selected = root["workspace"]["dependencies"].get("wasmtime")
    if isinstance(selected, dict) and "path" in selected:
        from tools import host_codec_wasmtime as codec_wasmtime

        if selected != codec_wasmtime.DEPENDENCY:
            raise ValueError("host Wasmtime selection not maintained")
        codec_wasmtime.verify(ROOT)
        prefix = 'wasmtime = { path = "crates/vendor/wasmtime", '
        if tables.count(prefix) != 1:
            raise ValueError("host Wasmtime registry projection drift")
        tables = tables.replace(prefix, "wasmtime = { ", 1)
        expected = {key: value for key, value in selected.items() if key != "path"}
        if tomllib.loads(tables)["workspace"]["dependencies"]["wasmtime"] != expected:
            raise ValueError("host Wasmtime registry projection drift")
    if root.get("patch"):
        from tools import result_owner_bytes as host_bytes
        from tools.security_common import SecurityError

        if root["patch"] != {"crates-io": host_bytes.HOST_PATCH}:
            raise ValueError("host bytes selection not maintained")
        try:
            host_bytes.verify(ROOT)
        except SecurityError as error:
            raise ValueError("host bytes source not maintained") from error
        # The standalone SDK uses the original registry bytes, not the host's
        # allocation-retirement extension or an uncaptured local patch path.
        block = '[patch.crates-io]\nbytes = { path = "crates/vendor/bytes" }\n\n'
        if tables.count(block) != 1:
            raise ValueError("host bytes registry projection drift")
        tables = tables.replace(block, "", 1)
    files["Cargo.toml"] = ("[workspace]\nresolver = \"2\"\nmembers = [\"sdk/rust-guest\", \"sdk/rust-standard-stdio\", \"sdk/rust-standard-network\", \"crates/latent-component-bindings\"]\n\n" + tables).encode()
    for name in ("rust-toolchain.toml", "LICENSE", "NOTICE"):
        files[name] = read_file(ROOT / name)
    if not root["workspace"]["dependencies"]["wit-bindgen"].startswith("="):
        raise ValueError("binding generator must be exactly pinned")
    return files


def template_source(root: Path, template: str) -> Path:
    if template in TUTORIALS:
        return root / "tools/toolchain-smoke/examples" / ("tutorial_" + template.replace("-", "_"))
    return root / "examples/rust-capsules" / template


def create(directory: Path, template: str, name: str | None = None, *, runtime_profile=None,
           event_profile: str | None = None, worker_bindings: bool = False) -> Path:
    if event_profile is not None and (template != "transactional-aggregate"
            or not isinstance(event_profile, str)
            or re.fullmatch(r"js-window-v1:[0-9a-f]{64}", event_profile) is None):
        raise ValueError("explicit Rust transaction event profile required")
    from tools import rust_standard_logging_inputs as standard
    selected_runtime = standard.selection({'runtimeProfile': runtime_profile} if runtime_profile is not None else {})
    if template not in AUTHORING_TEMPLATES:
        raise ValueError("unknown capsule template")
    name = name or "my-" + template
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name) or len(name) > 64:
        raise ValueError("use a lowercase kebab-case Cargo package name, at most 64 bytes")
    pins = tomllib.loads((ROOT / "tools/toolchain.toml").read_text())
    source = template_source(ROOT, template)
    if template in TUTORIALS:
        code = read_file(source / "component.rs").decode()
        old = f'path: "examples/tutorial_{template.replace("-", "_")}"'
        if code.count(old) != 1:
            raise ValueError("canonical tutorial binding location changed")
        code = code.replace(old, 'path: "wit"')
    else:
        code = read_file(source / "component.rs").decode()
    wit = read_file(source / "world.wit")
    host_tests = ""
    if template in TUTORIALS:
        host_tests = (
            "\n## Run trusted unit tests on the host\n\n"
            "On Linux x86-64 or inside WSL, set `RUST_TOOLS` to the verified Rust toolkit from "
            "`dev install-tools` and `RUST_PROJECT` to the directory containing `latent.project.json`.\n\n"
            "```sh\n"
            '"$RUST_TOOLS/sdk/bin/python" -I -B "$RUST_TOOLS/recipe/tools/rust_capsule.py" host-test "$RUST_PROJECT"\n'
            "```\n\n"
            "Append `--filter tests::` or a test name to select tests. This explicitly runs your code "
            "on the host with Cargo offline, locked and limited to the library. It uses a fresh "
            "target directory and the installed starter dependencies. Only run it for trusted code. "
            "A standalone checkout with a populated Cargo cache can use "
            "`cargo test --locked --offline --lib` here.\n\n"
            "Check the Wasm component and the deployment separately with `dev build` and `dev test`.\n")
    vendor = sdk_files()
    worker_bindings = worker_bindings or standard.has_threads(selected_runtime)
    if worker_bindings:
        dependencies = pins["rust"]["dependencies"]
        declaration = f'wit-bindgen = "={dependencies["wit-bindgen"]}"'.encode()
        if vendor["Cargo.toml"].count(declaration) != 1:
            raise ValueError("unexpected worker binding selection")
        vendor["Cargo.toml"] = vendor["Cargo.toml"].replace(
            declaration, f'wit-bindgen = "={WORKER_BINDGEN}"'.encode())
        dependencies["wit-bindgen"] = WORKER_BINDGEN
    files = {"src/lib.rs": code.encode(), "wit/world.wit": wit,
             "Cargo.lock": locked_dependencies(name, worker=worker_bindings),
             "rust-toolchain.toml": read_file(ROOT / "rust-toolchain.toml"),
             ".gitignore": b"/target/\n",
             "README.md": (f"# {name}\n\nEdit `src/lib.rs` and `wit/world.wit`. Keep `vendor/lsf` unchanged.\n"
                           "No provider or capability grant is installed by this project.\n" + host_tests).encode()}
    files.update({"vendor/lsf/" + path: data for path, data in vendor.items()})
    transaction_features = ', features = ["transaction"]' if template == "transactional-aggregate" else ""
    if standard.has_logging(selected_runtime):
        features = ['transaction', 'standard-logging'] if template == 'transactional-aggregate' else ['standard-logging']
        transaction_features = ', features = ' + json.dumps(features)
    if standard.has_tcp(selected_runtime):
        feature = standard.tcp_feature(selected_runtime)
        features = ['transaction', feature] if template == 'transactional-aggregate' else [feature]
        transaction_features = ', features = ' + json.dumps(features)
    files["Cargo.toml"] = f'''[package]
name = "{name}"
version = "1.0.0"
edition = "2021"
rust-version = "{pins['rust']['msrv']}"
license = "Elastic-2.0"
publish = false

[workspace]

[lib]
crate-type = ["cdylib"]

[target.'cfg(target_arch = "wasm32")'.dependencies]
wit-bindgen = "={pins['rust']['dependencies']['wit-bindgen']}"
latent-guest = {{ path = "vendor/lsf/sdk/rust-guest"{transaction_features} }}

[profile.release]
opt-level = "s"
lto = true
codegen-units = 1
panic = "abort"
'''.encode()
    # Cargo includes in-tree path dependencies in the author workspace. Keep
    # their inherited metadata/dependency/lint tables identical to the SDK.
    files["Cargo.toml"] += b"\n[workspace.package]" + vendor["Cargo.toml"].split(b"[workspace.package]", 1)[1]
    if template == "http-status":
        files["wit/deps/http/package.wit"] = read_file(ROOT / "wit/platform/http-v2/package.wit")
    limits = json.loads((ROOT / "examples/echo-contract/capsule.json").read_text())["execution"]["limits"]
    limits.update(cpuFuel=100_000_000, memoryBytes=4_194_304, wallTimeLimitMillis=1000, logBytes=0)
    if template == "http-status":
        limits.update(outboundRequests=1, memoryBytes=16_777_216, cpuFuel=1_000_000_000, wallTimeLimitMillis=5000)
    if standard.has_tcp(selected_runtime):
        limits['outboundRequests'] = 1
    project = {"formatVersion": 1, "name": name, "version": "1.0.0", "tenant": "examples",
               "service": "examples/" + name, "world": f"examples:{template}/service@1.0.0",
               "limits": limits}
    if selected_runtime != standard.DEFAULT:
        project['runtimeProfile'] = selected_runtime
    if standard.has_threads(selected_runtime) or selected_runtime in standard.WASI_SOCKETS:
        project['target'] = standard.component_target(selected_runtime)
    if standard.has_logging(selected_runtime):
        # Explicit creator selection declares a dependency; it grants nothing.
        marker = b'world service {'
        if wit.count(marker) != 1:
            raise ValueError('maintained logging template world shape changed')
        files['wit/world.wit'] = wit.replace(marker, marker + b'\n    import latent:log/log@0.1.0;', 1)
        files['wit/deps/log/package.wit'] = read_file(ROOT / 'wit/platform/log/package.wit')
        # Reuse the very same typed import as the fixed SDK stdio bridge.
        # Bindgen does not implicitly generate undeclared `with` mappings.
        opening = 'wit_bindgen::generate!({'
        binding_source = files['src/lib.rs'].decode()
        mapping = '"latent:log/log@0.1.0": latent_guest::bindings::log,'
        if binding_source.count(opening) != 1 or binding_source.count('with: {') > 1 or 'latent:log/log@' in binding_source:
            raise ValueError('maintained logging template binding shape changed')
        if 'with: {' in binding_source:
            binding_source = binding_source.replace('with: {', 'with: { ' + mapping, 1)
        else:
            binding_source = binding_source.replace(opening, opening + ' with: { ' + mapping + ' },', 1)
        files['src/lib.rs'] = binding_source.encode()
    if standard.has_tcp(selected_runtime):
        from tools.rust_standard_tcp import declare
        declare(files, nonblocking=selected_runtime != standard.TCP, named=selected_runtime == standard.TCP_NAMED,
                wasi=selected_runtime in standard.WASI_SOCKETS, wall=selected_runtime in standard.WASI_WITH_WALL)
        if selected_runtime in standard.WASI_WITH_TIMERS:
            files['wit/world.wit'] = files['wit/world.wit'].replace(
                b'world service {', b'world service {\n    import latent:runtime/activation@0.1.0;', 1)
            files['wit/deps/activation-runtime/package.wit'] = read_file(ROOT / 'wit/platform/activation-runtime/package.wit')
            files['src/lib.rs'] = files['src/lib.rs'].replace(
                b'wit_bindgen::generate!({', b'wit_bindgen::generate!({ generate_all,', 1)
    if standard.has_entropy(selected_runtime):
        marker = b'world service {'
        current_world = files['wit/world.wit']
        if current_world.count(marker) != 1:
            raise ValueError('maintained entropy template world shape changed')
        files['wit/world.wit'] = current_world.replace(marker, marker + b'\n    import latent:random/random@0.1.0;', 1)
        files['wit/deps/random/package.wit'] = read_file(ROOT / 'wit/platform/random/package.wit')
        opening = 'wit_bindgen::generate!({'
        binding_source = files['src/lib.rs'].decode()
        mapping = '"latent:random/random@0.1.0": latent_guest::bindings::random,'
        if binding_source.count(opening) != 1 or binding_source.count('with: {') > 1 or 'latent:random/random@' in binding_source:
            raise ValueError('maintained entropy template binding shape changed')
        if 'with: {' in binding_source:
            binding_source = binding_source.replace('with: {', 'with: { ' + mapping, 1)
        else:
            binding_source = binding_source.replace(opening, opening + ' with: { ' + mapping + ' },', 1)
        files['src/lib.rs'] = binding_source.encode()
    if standard.has_threads(selected_runtime):
        # Explicit compiler/runtime dependencies; no grant or limit changes.
        marker = b'world service {'
        current_world = files['wit/world.wit']
        if current_world.count(marker) != 1:
            raise ValueError('maintained thread template world shape changed')
        imports = ('latent:runtime/activation@0.1.0', 'latent:runtime-native/threads@0.1.0',
                   'latent:clock/monotonic@0.1.0', 'latent:clock/wall@0.1.0')
        additions = ''.join('\n    import ' + name + ';' for name in imports).encode()
        files['wit/world.wit'] = current_world.replace(marker, marker + additions, 1)
        for package in ('activation-runtime', 'native-runtime', 'clock'):
            files['wit/deps/' + package + '/package.wit'] = read_file(ROOT / 'wit/platform' / package / 'package.wit')
        # The ordinary bindings must include the interfaces declared by this
        # profile. This changes generator configuration, not the user's APIs.
        opening = 'wit_bindgen::generate!({'
        binding_source = files['src/lib.rs'].decode()
        if binding_source.count(opening) != 1 or 'generate_all' in binding_source:
            raise ValueError('maintained thread template binding shape changed')
        files['src/lib.rs'] = binding_source.replace(opening, opening + ' generate_all,', 1).encode()
    files["capsule-project.json"] = json.dumps(project, indent=2).encode() + b"\n"
    if template == "transactional-aggregate":
        # The Phase 4 codec reserves bounded host scratch in the activation's
        # memory budget, and cold isolated compilation shares its deadline.
        # These limits request capacity; they grant no state or effect access.
        project["limits"].update(memoryBytes=67_108_864, wallTimeLimitMillis=120_000)
        from tools.transaction_guest_project import augment
        augment(files, project)
        if event_profile is not None:
            from tools.transaction_guest_project import (EVENT_REQUIREMENTS, RUST_EVENT_PROFILE,
                                                          current_rust_event_requirements)
            marker = {"schemaVersion": "latent.rust.current-event-source-input.v1",
                      "idempotencyProfile": event_profile}
            files[RUST_EVENT_PROFILE] = json.dumps(marker, indent=2).encode() + b"\n"
            requirements = current_rust_event_requirements(project, files["transaction-binding.json"], event_profile)
            files[EVENT_REQUIREMENTS] = json.dumps(requirements, indent=2).encode() + b"\n"
    pin = {"formatVersion": 1, "toolchain": pins,
           "sdk": json.loads(inventory(vendor)),
           "bindings": read_json(ROOT / "tools/guest_bindings.lock.json"),
           "template": {"name": template, "source": source.relative_to(ROOT).as_posix(),
                        "componentDigest": digest(read_file(source / "component.rs")), "witDigest": digest(wit)}}
    files["sdk-lock.json"] = json.dumps(pin, indent=2).encode() + b"\n"
    directory = fresh(directory)
    for path, data in sorted(files.items()):
        output = directory / path
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as stream:
            stream.write(data)
    return directory
