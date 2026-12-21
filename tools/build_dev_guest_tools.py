#!/usr/bin/env python3
"""Build nonpublishing Linux tool candidates from maintained language recipes."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time
import tomllib
import urllib.error
import urllib.request

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import dev_tool_distribution as distribution, dev_managed_distribution as managed, native_runtime_build, rust_capsule_project
from tools import dev_go_distribution, dev_typescript_distribution
from tools.build_observation import build_environment, resolve_tools
from tools.build_process import BuildProcessError, run_bounded_result
from tools.dev_distribution import assemble, file_digest, project_notices
from tools.dev_guest_tools import ZIG_BYTES, ZIG_INDEX_SHA256, ZIG_SHA256, ZIG_VERSION
from tools.dev_workflow.common import GUEST_HOST_ABIS, HOST_ABI, PROTOCOL, TRANSACTION_HOST_ABI, encode, require
from tools.dev_workflow.project import LANGUAGES
from tools.install_guest_bindgen import URL as BINDGEN_URL

ROOT = Path(__file__).resolve().parents[1]
PYTHON_IMAGE = "python@sha256:e32be0e55814a08977501ca863271d9bd02443710db8f2afaf8372e2c4508530"
SOURCES = {
    # One explicit mirror listed by Zig for automation. The reviewed archive
    # bytes remain pinned below. Only opening timeouts may retry this same URL,
    # before a response or archive bytes, inside the original finite deadline.
    "zig": {"url": f"https://pkg.hexops.org/zig/zig-x86_64-linux-{ZIG_VERSION}.tar.xz?source=latent-sdk-ci",
            "sha256": "sha256:" + ZIG_SHA256, "maximum": ZIG_BYTES, "version": ZIG_VERSION,
            "timeoutSeconds": 600, "connectionAttempts": 3},
    "wasm-tools": {"url": f"https://github.com/bytecodealliance/wasm-tools/releases/download/v{distribution.WASM_VERSION}/"
                          f"wasm-tools-{distribution.WASM_VERSION}-x86_64-linux.tar.gz",
                   "sha256": "sha256:" + distribution.WASM_SHA256, "maximum": 5872407,
                   "version": distribution.WASM_VERSION, "connectionAttempts": 3},
    "wit-bindgen": {"url": BINDGEN_URL, "sha256": "sha256:" + distribution.ARCHIVE_SHA256,
                    "maximum": 32 * 1024 * 1024, "version": distribution.BINDGEN_VERSION},
}


# Large pinned archives (notably Zig) can legitimately take over 90 seconds.
# Keep one finite acceptance deadline, with no source substitution or body retry.
DOWNLOAD_TIMEOUT_SECONDS = 600
DOWNLOAD_SOCKET_TIMEOUT_SECONDS = 60
DOWNLOAD_CHUNK_BYTES = 64 * 1024


def download(destination: Path, source: dict, *, cache: Path | None = None) -> None:
    # A source may narrow the reviewed global budget, never exceed it.
    timeout = source.get("timeoutSeconds", DOWNLOAD_TIMEOUT_SECONDS)
    require(type(timeout) is int and 0 < timeout <= DOWNLOAD_TIMEOUT_SECONDS,
            "compiler-download-timeout-invalid")
    attempts = source.get("connectionAttempts", 1)
    require(type(attempts) is int and 1 <= attempts <= 3,
            "compiler-download-attempts-invalid")
    maximum = source["maximum"]
    require(type(maximum) is int and maximum > 0, "compiler-download-maximum-invalid")
    started, used = time.monotonic(), 0
    deadline = started + timeout
    created = False
    cache_created = False
    cached = None
    if cache is not None:
        digest = source["sha256"]
        require(isinstance(digest, str) and len(digest) == 71 and digest.startswith("sha256:")
                and all(c in "0123456789abcdef" for c in digest[7:]), "compiler-cache-digest-invalid")
        require(not cache.is_symlink(), "compiler-cache-directory-invalid")
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        require(cache.is_dir(), "compiler-cache-directory-invalid")
        cached = cache / (digest[7:] + ".archive")
        if cached.exists() or cached.is_symlink():
            require(not cached.is_symlink() and cached.is_file(), "compiler-cache-file-invalid")
            require(cached.stat().st_size <= maximum, "compiler-download-byte-limit")
            require(file_digest(cached)[0] == digest, "compiler-upstream-archive-digest")
            require(time.monotonic() < deadline, "compiler-download-deadline")
    try:
        # Never truncate or remove a pre-existing candidate. On any later error,
        # discard only this call's incomplete/unverified file.
        with destination.open("xb") as output:
            created = True
            hit = cached is not None and cached.exists()
            print(json.dumps({"compilerArchive": source["sha256"], "phase": "cache" if hit else "download"}),
                  file=sys.stderr, flush=True)
            if hit:
                incoming = cached.open("rb")
            else:
                for attempt in range(attempts):
                    remaining = deadline - time.monotonic()
                    require(remaining > 0, "compiler-download-deadline")
                    try:
                        incoming = urllib.request.urlopen(
                            source["url"], timeout=min(DOWNLOAD_SOCKET_TIMEOUT_SECONDS, remaining))
                        break
                    except urllib.error.HTTPError as error:
                        # An expired signed redirect can be cached by the release CDN.
                        # Refresh only the original release URL, before accepting a body.
                        url = source["url"]
                        if error.code != 618 or not url.startswith("https://github.com/") or "/releases/download/" not in url:
                            raise
                        error.close()
                        remaining = deadline - time.monotonic()
                        require(remaining > 0, "compiler-download-deadline")
                        separator = "&" if "?" in url else "?"
                        request = urllib.request.Request(f"{url}{separator}lsf_refresh={time.time_ns()}",
                                                         headers={"Cache-Control": "no-cache"})
                        incoming = urllib.request.urlopen(request, timeout=min(DOWNLOAD_SOCKET_TIMEOUT_SECONDS, remaining))
                        break
                    except (TimeoutError, urllib.error.URLError) as error:
                        timed_out = isinstance(error, TimeoutError) or isinstance(error.reason, TimeoutError)
                        if not timed_out or attempt + 1 == attempts:
                            raise
                        print(json.dumps({"compilerArchive": source["sha256"], "phase": "connection-timeout",
                                          "attempt": attempt + 1}), file=sys.stderr, flush=True)
            with incoming:
                while True:
                    require(time.monotonic() < deadline, "compiler-download-deadline")
                    # read1 returns after at most one underlying read, rather
                    # than filling a large buffer across many slow reads.
                    raw = incoming.read1(min(DOWNLOAD_CHUNK_BYTES, maximum - used + 1))
                    require(time.monotonic() < deadline, "compiler-download-deadline")
                    if not raw:
                        break
                    used += len(raw)
                    require(used <= maximum, "compiler-download-byte-limit")
                    output.write(raw)
        require(file_digest(destination)[0] == source["sha256"], "compiler-upstream-archive-digest")
        require(time.monotonic() < deadline, "compiler-download-deadline")
        if cached is not None and not cached.exists():
            # Publish only completely verified bytes. Cache restore is never a
            # trust decision: every later use rechecks the size and exact digest.
            with cached.open("xb") as output:
                cache_created = True
                with destination.open("rb") as incoming:
                    while raw := incoming.read(DOWNLOAD_CHUNK_BYTES):
                        require(time.monotonic() < deadline, "compiler-download-deadline")
                        output.write(raw)
            require(file_digest(cached)[0] == source["sha256"], "compiler-upstream-archive-digest")
            require(time.monotonic() < deadline, "compiler-download-deadline")
        print(json.dumps({"compilerArchive": source["sha256"], "phase": "verified", "bytes": used,
                          "elapsedSeconds": round(time.monotonic() - started, 3)}), file=sys.stderr, flush=True)
    except BaseException:
        print(json.dumps({"compilerArchive": source["sha256"], "phase": "failed", "bytes": used,
                          "elapsedSeconds": round(time.monotonic() - started, 3)}), file=sys.stderr, flush=True)
        if created:
            destination.unlink(missing_ok=True)
        if cache_created:
            cached.unlink(missing_ok=True)
        raise


def zig_index(archive: Path):
    """Bind the uncompressed files to the same pinned upstream archive."""
    import hashlib
    from tools.dev_workflow import paths
    files, seen, size = [], set(), 0
    prefix = "zig-x86_64-linux-" + ZIG_VERSION
    with tarfile.open(archive, "r|xz") as package:
        for i, member in enumerate(package):
            require(i < 24000 and (member.isfile() or member.isdir()), "guest-linker-entry-limit-or-type")
            if member.name == prefix:
                require(member.isdir(), "guest-linker-archive-root")
                continue
            require(member.name.startswith(prefix + "/"), "guest-linker-archive-root")
            name = paths.relative(member.name[len(prefix) + 1:].rstrip("/"))
            alias = paths.alias(name)
            require(alias not in seen, "guest-linker-entry-alias")
            seen.add(alias)
            entry = {"path": name}
            if member.isfile():
                size += member.size
                require(0 <= member.size <= 256 * 1024**2 and size <= 512 * 1024**2, "guest-linker-expanded-limit")
                with package.extractfile(member) as source:
                    entry.update(size=member.size, sha256="sha256:" + hashlib.file_digest(source, "sha256").hexdigest())
            files.append(entry)
    encoded = encode({"archive": "sha256:" + ZIG_SHA256, "files": files})
    require(hashlib.sha256(encoded).hexdigest() == ZIG_INDEX_SHA256, "guest-linker-index-mismatch")
    return encoded


def workspace_version() -> str:
    with (ROOT / "Cargo.toml").open("rb") as manifest:
        return tomllib.load(manifest)["workspace"]["package"]["version"]


def assemble_site(output, payload, *, commit, epoch, dirty, sbom, licenses, node):
    """Reuse the authenticated Node runtime, excluding every guest compiler and npm package."""
    import zipfile
    from tools.dev_workflow import candidate_inputs as inputs

    stage = output / "site" / "payload"
    stage.mkdir(mode=0o700, parents=True)
    for name in licenses:
        distribution.copy(payload / name, stage / name)
    project_notices(ROOT, stage / "licenses")
    license_file = "licenses/typescript/Node-LICENSE.txt"
    distribution.copy(payload / license_file, stage / license_file)
    signer = "sdk/bin/capsule-test-signer"
    distribution.copy(payload / signer, stage / signer)
    with zipfile.ZipFile(payload / "sdk/managed.zip") as archive:
        engine = archive.getinfo("node/bin/node")
        require(0 < engine.file_size <= 128 * 1024**2 and archive.namelist().count(engine.filename) == 1,
                "different-web-routing-tool")
        with archive.open(engine) as source, (stage / "sdk/bin/node").open("xb") as target:
            shutil.copyfileobj(source, target, 1048576)
    identity = distribution.compiler_inventory(stage, commit, "typescript")["identity"]
    record = dict(node, comment="Routing engine only. The original Node license is supplied.")
    document = {**sbom, "name": "LSF static site tools",
        "documentNamespace": "https://github.com/KirilsTurkins/latent-service-fabric/dev-site-sbom/" + commit,
        "documentComment": "Standalone test signer dependencies and the Node route reconciliation engine.",
        "packages": [*sbom["packages"], record],
        "relationships": [*sbom["relationships"], {"spdxElementId": "SPDXRef-DOCUMENT",
            "relationshipType": "DESCRIBES", "relatedSpdxElement": record["SPDXID"]}]}
    (stage / "sbom.spdx.json").write_bytes(encode(document))
    provenance = {"schemaVersion": "latent.dev.build-provenance.v1", "sourceCommit": commit, "sourceDirty": dirty,
        "target": "linux-x86_64", "protocol": PROTOCOL, "hostAbi": HOST_ABI, "toolInventory": identity,
        "upstreamArchives": dev_typescript_distribution.SOURCES, "language": "typescript",
        "ownerIssue": LANGUAGES["typescript"], "qualification": "assembly-only", "publicRelease": False}
    (stage / "build-provenance.json").write_bytes(encode(provenance))
    value = assemble(stage, output / "site" / "candidate", commit=commit, version=workspace_version(),
                     target=inputs.LINUX, epoch=epoch, executables=set(inputs.SITE_BINARIES),
                     archive_name="latent-dev-linux-x86_64-typescript-site-tools.zip")
    inputs.verify_role(inputs.selection("linux", "linux", "typescript", False, profile="site")[-1], value)
    return value


def assemble_profiles(output: Path, payload: Path, *, language: str, host_abi: str, provenance: dict,
                      transaction_projects: Path | None, epoch: int, executables: set[str]) -> dict:
    """Seal both opt-in selections with a single captured compiler and separate inventories."""
    commit = provenance["sourceCommit"]
    version = workspace_version()

    def capture(abi, destination, archive_suffix):
        inventory = distribution.compiler_inventory(payload, commit, language, host_abi=abi)
        distribution.templates(payload, commit, language, host_abi=abi)
        (payload / "build-provenance.json").write_bytes(encode(
            {**provenance, "hostAbi": abi, "toolInventory": inventory["identity"]}))
        return assemble(payload, destination, commit=commit, version=version, target="linux-x86_64", epoch=epoch,
                        executables=executables, host_abi=abi,
                        archive_name=f"latent-dev-linux-x86_64-{language}-{archive_suffix}.zip")

    if transaction_projects is not None:
        from tools.run_dev_guest_tools_tests import exercise
        require(host_abi == HOST_ABI, "transaction-companion-requires-default-primary")
        companion = output / "transaction"
        transaction = capture(TRANSACTION_HOST_ABI, companion / "candidate", "transaction-tools")
        receipt = exercise(payload, output / "latent-test", transaction_projects, language,
                           host_abi=TRANSACTION_HOST_ABI)
        require(receipt["passed"] and receipt["cleanup"] == "reaped", "transaction-compiler-probe-failed")
        # Save only the generated selectors. Keep the large immutable SDK, recipe
        # and licenses in place, without links or changing the first archive.
        selectors = companion / "selectors"
        selectors.mkdir(mode=0o700)
        for name in ("templates", "templates.json", "guest-tools.json", "build-provenance.json"):
            (payload / name).rename(selectors / name)
        (transaction_projects / "candidate-archive.json").write_bytes(encode(transaction["archive"]))
    return capture(host_abi, output / "candidate", "tools")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python-prefix", type=Path, required=True, help="/usr/local copied from the pinned Python OCI image")
    parser.add_argument("--allow-dirty", action="store_true", help="Unsigned local assembly testing only")
    parser.add_argument("--language", choices=sorted(LANGUAGES), required=True)
    parser.add_argument("--host-abi", choices=sorted(GUEST_HOST_ABIS), default=HOST_ABI,
                        help="Explicit captured guest profile; grants no node authority")
    parser.add_argument("--transaction-projects", type=Path,
                        help="Also seal and exercise the transaction profile in a new directory outside the checkout")
    parser.add_argument("--node-tests", action="store_true", help="Also stage source-built node executables for focused contributor tests")
    parser.add_argument("--compiler-cache", type=Path, default=os.environ.get("LSF_DEV_COMPILER_CACHE"),
                        help="Untrusted digest-addressed archives, reverified before use; defaults to LSF_DEV_COMPILER_CACHE")
    parser.add_argument('--typescript-runtime-inputs',type=Path,
                        help='Explicit source-bound candidate engine/splicer bundle; certifies no runtime API')
    parser.add_argument('--rust-http-runtime', type=Path,
                        help='Assembly-only capture of prepared standard WASI HTTP inputs; '
                             'no installed-build qualification or node authority')
    parser.add_argument('--rust-thread-source', type=Path,
                        help='Build thread, async, TCP, clock, logging and entropy libraries from pinned rust-src')
    sockets = parser.add_mutually_exclusive_group()
    sockets.add_argument('--rust-socket-runtime', type=Path, action='append', default=[],
                         help='Include a prepared Rust WASIp2 socket provider. Repeat for multiple profiles.')
    sockets.add_argument('--build-rust-socket-runtimes', action='store_true',
                        help='Build all pinned Rust WASIp2 socket providers and include their target C tools.')
    parser.add_argument('--rust-socket-wasi-sdk', type=Path,
                        help='Include pinned WASI SDK 29 target C tools for captured Cargo build scripts.')
    parser.add_argument('--java-guest-tls-source', type=Path,
                        help='Include the pinned Mbed TLS source release for offline Java SSLSocket builds')
    parser.add_argument('--dotnet-guest-tls-source', type=Path,
                        help='Include the pinned Mbed TLS source release for offline .NET SslStream builds')
    parser.add_argument('--typescript-guest-tls-source', type=Path,
                        help='Include the pinned Mbed TLS source, WASI SDK and WAC for offline node:tls builds')
    parser.add_argument('--java-compiler-input', type=Path, default=os.environ.get('LSF_DEV_JAVA_COMPILER_INPUT'),
                        help='Verified prepared compiler inputs for the normal Java bundle; not an application option')
    args = parser.parse_args()
    if args.transaction_projects is not None:
        path = args.transaction_projects
        require(args.host_abi == HOST_ABI and path.is_absolute() and not path.exists()
                and not path.resolve().is_relative_to(ROOT), "new-external-transaction-projects-required")
    require(args.dotnet_guest_tls_source is None or args.language == 'dotnet', 'guest-tls-source-requires-dotnet-builder')
    require(args.java_guest_tls_source is None or args.language == 'java', 'guest-tls-source-requires-java-builder')
    require(args.typescript_guest_tls_source is None or args.language == 'typescript' and args.typescript_runtime_inputs is not None,
            'typescript-tls-requires-the-installed-source-owned-runtime')
    require(args.typescript_runtime_inputs is None or args.language=='typescript',
            'typescript-runtime-inputs-require-typescript-builder')
    require(args.rust_http_runtime is None or args.language == 'rust',
            'rust-http-runtime-requires-rust-builder')
    require(args.rust_thread_source is None or args.language == 'rust',
            'rust-thread-runtime-requires-rust-builder')
    include_sockets = args.rust_socket_runtime or args.build_rust_socket_runtimes
    require(not include_sockets or args.language == 'rust',
            'rust-socket-runtime-requires-rust-builder')
    require(args.rust_socket_wasi_sdk is None or include_sockets,
            'rust-target-c-requires-socket-profile')
    socket_providers = {}
    if args.rust_socket_runtime:
        from tools import dev_rust_socket_runtime
        socket_providers = dev_rust_socket_runtime.sources(args.rust_socket_runtime)
    require(args.java_compiler_input is None or args.language == 'java',
            'java-compiler-input-requires-java-builder')
    java_profile = None
    if args.language == 'java':
        from tools.java_guest.compiler_profile import pin
        java_profile = pin()
        require(java_profile is not None or args.java_compiler_input is None,
                'unqualified-prepared-java-compiler')
        require(java_profile is None or args.java_compiler_input is not None,
                'prepared-java-compiler-required')
        if java_profile is not None:
            from tools.java_guest.compiler_profile_distribution import check_input
            args.java_compiler_input = args.java_compiler_input.absolute()
            check_input(args.java_compiler_input)  # Before any host/native compiler cost.
    if args.typescript_runtime_inputs is not None:
        from tools.typescript_guest.runtime_bundle import validate
        validate(args.typescript_runtime_inputs)
    def fetch_archive(destination: Path, source: dict) -> None:
        download(destination, source, cache=args.compiler_cache)
    require(sys.platform == "linux", "guest-candidate-linux-builder-required")
    output = args.output.absolute()
    require(output.is_relative_to(ROOT / "target") and not output.exists(), "new-owned-build-directory-required")
    dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT).strip())
    require(args.allow_dirty or not dirty, "clean-source-required-for-candidate")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    epoch = int(subprocess.check_output(["git", "show", "-s", "--format=%ct", "HEAD"], cwd=ROOT))
    output.mkdir(mode=0o700, parents=True)
    environment = build_environment(output)
    environment["RUSTUP_TOOLCHAIN"] = distribution.RUST_VERSION
    environment.setdefault("CARGO_HOME", str(Path.home() / ".cargo"))
    target = Path(environment.get("CARGO_TARGET_DIR", ROOT / "target")).resolve()
    if "CARGO_TARGET_DIR" in os.environ:
        target = Path(os.environ["CARGO_TARGET_DIR"]).resolve()
        environment["CARGO_TARGET_DIR"] = str(target)
    logs = output / "logs"
    logs.mkdir()
    def run(name: str, *command, maximum=16 * 1024 * 1024, timeout=600):
        result = run_bounded_result([str(item) for item in command], cwd=ROOT, env=environment,
                                    timeout_seconds=timeout, max_output_bytes=maximum)
        (logs / (name + ".stdout")).write_bytes(result.stdout)
        (logs / (name + ".stderr")).write_bytes(result.stderr)
        if result.returncode != 0:
            raise BuildProcessError("command-exit")
        return result.stdout
    pins = tomllib.loads((ROOT / "tools/toolchain.toml").read_text())
    tools, _ = resolve_tools(pins, ROOT, environment)
    if args.build_rust_socket_runtimes:
        from tools import dev_rust_socket_runtime
        if args.rust_socket_wasi_sdk is None:
            args.rust_socket_wasi_sdk = dev_rust_socket_runtime.fetch_target_c(output, fetch_archive)
        socket_providers = dev_rust_socket_runtime.build_sources(output / 'socket-providers', tools)
    if args.rust_http_runtime is not None:
        from tools.rust_wasi_http_inputs import Prepared
        Prepared(args.rust_http_runtime, tools['rustc'], tools['wasm-tools']).check()
    node_features = ["latentd/development-test-node"] if args.node_tests else []
    node_arguments = (["-p", "latentd", "--bin", "latentd", "-p", "latent-wasmtime",
                       "--bin", "latent-aot-compiler"] if args.node_tests else [])
    # Reuse the language owner's reviewed compiler-hot-path profile. A plain
    # unoptimized Cranelift build cannot prepare SpiderMonkey within the actual
    # activation deadline; the debug assertions and guest budgets remain intact.
    node_profile = ROOT / ".cargo/managed-guest.toml"
    configuration = ["--config", node_profile] if args.node_tests else []
    if args.rust_thread_source is not None:
        # Match build_worker_host. The verifier and the runtime must both
        # recognize the 64-bit generations used by this owned-thread std.
        node_features.append("latent-component-threading/rust-thread-worker-u64-catalogue")
        node_arguments.extend(["-p", "latent-component-threading"])
        configuration.extend(["--config", "profile.dev.package.latent-component-threading.opt-level=3"])
    if node_features:
        node_arguments.extend(["--features", ",".join(node_features)])
    # A cold build with the test node also compiles Wasmtime and the AOT
    # compiler. Give that one build its own budget on shared runners.
    run("host-tools", tools["cargo"], *configuration, "build", "--locked", "-p", "latent-packaging", "--example", "capsule_contracts",
        "-p", "latent-policy", "--example", "capsule_authoring",
        "-p", "latent", "--bin", "latent", *node_arguments, timeout=1200 if args.node_tests else 600)
    run("strip-operator", "strip", "-o", output / "latent-test", target / "debug/latent")
    if args.node_tests:
        from tools.build_dev_frontend import helper
        node = output / "source-node"
        node.mkdir(mode=0o700)
        (node / "bin").mkdir(mode=0o700)
        for name in ("latent", "latentd", "latent-aot-compiler"):
            run("strip-node-" + name, "strip", "-o", node / "bin" / name, target / "debug" / name)
            (node / "bin" / name).chmod(0o700)
        binaries = {name: file_digest(node / "bin" / name)[0] for name in ("latent", "latentd", "latent-aot-compiler")}
        record = {"purpose": "source-application-node-tests", "publisherAuthenticated": False,
            "sourceCommit": commit, "sourceDirty": dirty,
            "buildProfile": {"name": "dev", "overrides": ".cargo/managed-guest.toml", "sha256": file_digest(node_profile)[0],
                             "features": node_features},
            "version": workspace_version(),
            "binaries": binaries, "helperSha256": helper(node / "helper.pyz"),
            "engine": {"hostAbiProfile": HOST_ABI, "wasmtimeVersion": pins["rust"]["dependencies"]["wasmtime"],
                       "compilerSha256": binaries["latent-aot-compiler"][7:]}}
        (node / "source-node.json").write_bytes(encode(record))
    if args.language == "rust":
        fetch = rust_capsule_project.create(output / "dependency-inputs", "greeting")
        run("guest-dependencies", tools["cargo"], "fetch", "--locked", "--manifest-path", fetch / "Cargo.toml")
    payload = output / "payload"
    payload.mkdir(mode=0o700)
    executables = distribution.python(payload, args.python_prefix.resolve(strict=True))
    if args.language == "rust":
        executables.update(distribution.rust(payload, tools["rustc"].parents[3]))
    upstream = {name: source for name, source in SOURCES.items() if name != "zig" or args.language in {"rust", "c"}}
    for name, source in upstream.items():
        archive = output / (name + ".archive")
        fetch_archive(archive, source)
        if name == "zig":
            distribution.copy(archive, payload / "sdk/zig.tar.xz")
            (payload / "sdk/zig-inputs.json").write_bytes(zig_index(archive))
            if args.language == "c":
                from tools.c_guest import zig_reactor
                zig_reactor.prepare(payload / "sdk")
            with tarfile.open(archive, "r:xz") as source:
                member = source.getmember("zig-x86_64-linux-" + ZIG_VERSION + "/LICENSE")
                require(member.isfile() and member.size <= 65536, "zig-license-required")
                license_path = payload / "licenses/zig/LICENSE"
                license_path.parent.mkdir(parents=True)
                license_path.write_bytes(source.extractfile(member).read(65537))
        else:
            executables.update(distribution.binary_archive(archive, payload, name, source["sha256"][7:]))
    run("strip-contracts", "strip", "-o", payload / "sdk/bin/capsule-contracts", target / "debug/examples/capsule_contracts")
    executables.add("sdk/bin/capsule-contracts")
    run("strip-test-signer", "strip", "-o", payload / "sdk/bin/capsule-test-signer", target / "debug/examples/capsule_authoring")
    executables.add("sdk/bin/capsule-test-signer")
    # Managed dependency capture invokes these exact staged tools before final
    # bundle assembly. Archive extraction deliberately does not preserve modes.
    for name in executables:
        (payload / name).chmod(0o700)
    if args.language == "rust":
        additional = ()
        if args.rust_thread_source is not None:
            from tools import dev_rust_thread_runtime
            additional = dev_rust_thread_runtime.fetch_worker_registry(tools['cargo'], run)
        distribution.registry(payload, Path(environment["CARGO_HOME"]), additional=additional)
    compiler_sbom = None
    if args.language in {"java", "dotnet"}:
        options = ({'prepared_java_compiler': args.java_compiler_input}
                   if args.java_compiler_input is not None else {})
        managed.prepare(payload, output, args.language, fetch_archive, **options)
        upstream.update(managed.sources(args.language))
    elif args.language == "go":
        compiler_sbom = dev_go_distribution.prepare(payload, output, fetch_archive, epoch)
        upstream.update(dev_go_distribution.SOURCES)
    elif args.language == "typescript":
        dev_typescript_distribution.prepare(payload, output, fetch_archive,
            runtime_inputs=args.typescript_runtime_inputs)
        upstream.update(dev_typescript_distribution.SOURCES)
        if args.typescript_guest_tls_source is not None:
            upstream.update(dev_typescript_distribution.prepare_tls(
                payload, output, fetch_archive, args.typescript_guest_tls_source))
    if args.rust_http_runtime is not None:
        from tools.dev_rust_http_runtime import prepare
        executables.update(prepare(payload, args.rust_http_runtime))
    if socket_providers:
        executables.update(dev_rust_socket_runtime.prepare(payload, socket_providers, run))
    if args.rust_socket_wasi_sdk is not None:
        dev_rust_socket_runtime.prepare_target_c(payload, args.rust_socket_wasi_sdk)
        upstream['wasi-sdk'] = managed.SOURCES['wasi-sdk']
    if args.rust_http_runtime is not None or socket_providers:
        from tools.dotnet_guest.composer import selection
        composer = selection(ROOT / 'sdk/dotnet-guest')
        name = 'rust-http-composer' if args.rust_http_runtime is not None else 'rust-socket-composer'
        upstream[name] = {'url': composer['url'], 'version': composer['version'],
            'sha256': composer['digest'], 'maximum': composer['size']}
    tls_source = args.java_guest_tls_source or args.dotnet_guest_tls_source
    if tls_source is not None:
        from tools import guest_tls_library
        raw = rust_capsule_project.read_file(tls_source, 6 * 1024 * 1024)
        require(rust_capsule_project.digest(raw) == guest_tls_library.ARCHIVE, 'guest-tls-source-release-changed')
        target = payload / 'sdk' / guest_tls_library.BUNDLE_PATH
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        target.write_bytes(raw)
        upstream['mbedtls'] = {'url': guest_tls_library.URL, 'version': guest_tls_library.RELEASE,
                               'sha256': guest_tls_library.ARCHIVE, 'maximum': len(raw)}
    distribution.recipe(payload, args.language, rust_http_runtime=args.rust_http_runtime is not None,
                        rust_thread_runtime=args.rust_thread_source is not None,
                        rust_socket_profiles=tuple(socket_providers), rust_socket_target_c=args.rust_socket_wasi_sdk is not None)
    for name in executables:
        (payload / name).chmod(0o700)
    if args.rust_thread_source is not None:
        from tools import dev_rust_thread_runtime
        dev_rust_thread_runtime.prepare(payload, args.rust_thread_source)
    run("python-version", payload / "sdk/bin/python", "-I", "-B", "-c", "import sys; assert sys.version_info[:3] == (3, 13, 17)")
    metadata = json.loads(run("metadata", tools["cargo"], "metadata", "--locked", "--format-version", "1",
                              "--filter-platform", "x86_64-unknown-linux-gnu"))
    sbom, licenses = native_runtime_build.dependency_inventory(metadata,
        tomllib.loads((ROOT / "Cargo.lock").read_text()), commit, epoch,
        json.loads((ROOT / "packaging/linux/license-sources.json").read_bytes()), root_names=frozenset({"latent-packaging", "latent-policy"}))
    # Every retained .crate is redistributed, including inactive target entries
    # in the locked offline cache. Account for that complete source inventory.
    if args.language == "rust":
        guest_metadata = json.loads(run("guest-metadata", tools["cargo"], "metadata", "--locked", "--format-version", "1",
                                        "--manifest-path", fetch / "Cargo.toml"))
        guest_sbom, guest_licenses = native_runtime_build.dependency_inventory(guest_metadata,
            tomllib.loads((fetch / "Cargo.lock").read_text()), commit, epoch,
            json.loads((ROOT / "packaging/linux/license-sources.json").read_bytes()),
            root_names=frozenset(package["name"] for package in guest_metadata["packages"]))
        for name, source in guest_licenses.items():
            require(name not in licenses or file_digest(source) == file_digest(licenses[name]), "conflicting-distribution-license")
            licenses[name] = source
        known = {item["SPDXID"]: item for item in sbom["packages"]}
        for package in guest_sbom["packages"]:
            require(package["SPDXID"] not in known or known[package["SPDXID"]] == package, "conflicting-distribution-package")
            known[package["SPDXID"]] = package
        sbom["packages"] = list(known.values())
        relations = {encode(item): item for item in [*sbom["relationships"], *guest_sbom["relationships"]]}
        sbom["relationships"] = list(relations.values())
    for name, source in licenses.items():
        distribution.copy(source, payload / name)
    project_notices(ROOT, payload / "licenses")
    extra = [{"SPDXID": "SPDXRef-tool-" + name, "name": name, "versionInfo": source["version"],
        "downloadLocation": source["url"], "filesAnalyzed": False, "licenseDeclared": "NOASSERTION",
        "licenseConcluded": "NOASSERTION", "copyrightText": "NOASSERTION",
        "checksums": [{"algorithm": "SHA256", "checksumValue": source["sha256"][7:]}],
        "comment": "Upstream binary distribution; supplied license texts are retained. Zig includes its full archive and notices."}
        for name, source in upstream.items()]
    if args.language == "typescript" and args.host_abi == HOST_ABI:
        assemble_site(output, payload, commit=commit, epoch=epoch, dirty=dirty, sbom=sbom,
                      licenses=licenses, node=next(item for item in extra if item["name"] == "node"))
    if tls_source is not None or args.typescript_guest_tls_source is not None:
        entry = next(row for row in extra if row['SPDXID'] == 'SPDXRef-tool-mbedtls')
        entry.update(licenseDeclared='Apache-2.0 OR GPL-2.0-or-later', licenseConcluded='Apache-2.0',
                     comment='Verified upstream source archive and original notices included in the guest toolkit.')
    if args.language in {"java", "dotnet"}:
        extra.extend(managed.dependency_packages(args.language))
    elif args.language == "typescript":
        extra.extend(dev_typescript_distribution.dependency_packages())
    if compiler_sbom is not None:
        # Reuse the reviewed inventory owner for the generator's declared Rust
        # closure. Keep its exact upstream source identities and dependency edges.
        known = {item["SPDXID"]: item for item in sbom["packages"]}
        for package in compiler_sbom["packages"]:
            require(package["SPDXID"] not in known or known[package["SPDXID"]] == package,
                    "conflicting-generator-dependency")
            if package["SPDXID"] not in known:
                extra.append(package)
        sbom["relationships"].extend(compiler_sbom["relationships"])
    if java_profile is not None:
        extra.append({'SPDXID': 'SPDXRef-tool-java-compiler-prepared', 'name': 'wasi-sdk',
            'versionInfo': '29.0-' + java_profile['profile'], 'downloadLocation': 'NOASSERTION',
            'filesAnalyzed': False, 'licenseDeclared': 'NOASSERTION', 'licenseConcluded': 'NOASSERTION',
            'copyrightText': 'NOASSERTION', 'checksums': [{'algorithm': 'SHA256',
                'checksumValue': java_profile['carrier']['sha256']}],
            'comment': 'Authenticated prepared compiler/sysroot; Actions is an expiring build input, '
                       'not an evergreen upstream. All installed bytes and provenance are in '
                       'sdk/managed.zip and sdk/managed-inputs.json.'})
    for name, tool_version, location, comment in (
        ("rust", distribution.RUST_VERSION, "https://static.rust-lang.org/dist/channel-rust-" + distribution.RUST_VERSION + ".toml",
         "Official installed compiler and stdlib; copyright manifests and license texts in licenses/rust."),
        ("cpython", "3.13.17", "https://www.python.org/ftp/python/3.13.17/Python-3.13.17.tar.xz", "Binary prefix from " + PYTHON_IMAGE)):
        if name == "rust" and args.language != "rust":
            continue
        extra.append({"SPDXID": "SPDXRef-tool-" + name, "name": name, "versionInfo": tool_version, "downloadLocation": location,
            "filesAnalyzed": False, "licenseDeclared": "NOASSERTION", "licenseConcluded": "NOASSERTION",
            "copyrightText": "NOASSERTION", "comment": comment})
    sbom.update(name="LSF " + args.language + " developer tools", documentNamespace=
                "https://github.com/KirilsTurkins/latent-service-fabric/dev-" + args.language + "-sbom/" + commit)
    sbom["documentComment"] = ("Native contract tool dependencies and upstream compiler distributions. "
        "Rust bundles include the complete redistributed locked Cargo source cache. System libraries remain OS prerequisites.")
    sbom["packages"].extend(extra)
    sbom["relationships"].extend({"spdxElementId": "SPDXRef-DOCUMENT", "relationshipType": "DESCRIBES",
                                  "relatedSpdxElement": item["SPDXID"]} for item in extra)
    (payload / "sbom.spdx.json").write_bytes(encode(sbom))
    provenance = {"schemaVersion": "latent.dev.build-provenance.v1",
        "sourceCommit": commit, "sourceDirty": dirty, "target": "linux-x86_64", "protocol": PROTOCOL,
        "pythonImage": PYTHON_IMAGE, "upstreamArchives": upstream,
        "language": args.language, "ownerIssue": LANGUAGES[args.language], "qualification": "assembly-only", "publicRelease": False}
    if java_profile is not None:
        provenance['preparedJavaCompiler'] = java_profile
    value = assemble_profiles(output, payload, language=args.language, host_abi=args.host_abi, provenance=provenance,
                              transaction_projects=args.transaction_projects, epoch=epoch,
                              executables=executables)
    print(encode({"archive": value["archive"], "sourceCommit": commit, "publisherAuthenticated": False}).decode(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
