"""Stage language-owned SDK recipes, pinned tools and maintained templates."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import tarfile
import tomllib

from tools import c_capsule_build, c_capsule_project, java_capsule_build, java_capsule_project, rust_capsule_build, rust_capsule_project
from tools.dotnet_guest import build as dotnet_build, project as dotnet_project
from tools import go_capsule_build, go_capsule_project, guest_compatibility_build
from tools.typescript_guest import build as typescript_build, project as typescript_project
from tools.dev_distribution import file_digest
from tools.dev_workflow import paths, project, scenarios, snapshot, tool_inventory
from tools.dev_workflow.common import HOST_ABI, TRANSACTION_HOST_ABI, decode, digest, encode, guest_host_abi, require
from tools.install_guest_bindgen import ARCHIVE_SHA256, VERSION as BINDGEN_VERSION
from tools.rust_capsule_cases import TUTORIAL_CASES
from tools.guest_dependency_inputs import RECIPE as FRONTEND_DEPENDENCY_RECIPE
from tools.guest_authoring_frontend import RECIPE as AUTHORING_FRONTEND_RECIPE

ROOT = Path(__file__).resolve().parents[1]
WASM_VERSION = "1.256.0"
WASM_SHA256 = "0b488be25c9e8a74dfa09f7eac614a927ea197f389d8fa5a21ffb1c15deb469d"
RUST_VERSION = "1.97.1"


def copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(not destination.exists(), "tool-distribution-file-collision")
    shutil.copyfile(source, destination)


def binary_archive(archive: Path, payload: Path, name: str, checksum: str) -> set[str]:
    require(file_digest(archive)[0] == "sha256:" + checksum, "compiler-upstream-archive-digest")
    observed, binary = set(), False
    with tarfile.open(archive, "r:gz") as source:
        for ordinal, member in enumerate(source):
            require(ordinal < 32 and member.size <= 64 * 1024 * 1024, "compiler-upstream-archive-limit")
            if member.isdir():
                continue
            require(member.isfile(), "compiler-upstream-archive-type")
            filename = Path(member.name).name
            if filename == name:
                destination = payload / "sdk/bin" / name
                binary = True
            elif filename.startswith("LICENSE"):
                destination = payload / "licenses" / name / paths.relative(filename)
            else:
                continue
            require(destination not in observed, "compiler-upstream-archive-alias")
            observed.add(destination)
            destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with source.extractfile(member) as data, destination.open("xb") as output:
                shutil.copyfileobj(data, output, length=1024 * 1024)
    require(binary and len(observed) > 1, "compiler-upstream-binary-and-license-required")
    return {"sdk/bin/" + name}


def rust(payload: Path, rustup_home: Path) -> set[str]:
    name = RUST_VERSION + "-x86_64-unknown-linux-gnu"
    source, destination = rustup_home / "toolchains" / name, payload / "sdk/rust"
    shutil.copytree(source / "lib", destination / "lib")
    executables = set()
    for name in ("cargo", "rustc"):
        copy(source / "bin" / name, destination / "bin" / name)
        executables.add((destination / "bin" / name).relative_to(payload).as_posix())
    for path in (destination / "lib/rustlib").glob("*/bin/*"):
        if path.is_file() and os.access(path, os.X_OK):
            executables.add(path.relative_to(payload).as_posix())
    for name in ("COPYRIGHT.html", "COPYRIGHT-library.html"):
        copy(source / "share/doc/rust" / name, payload / "licenses/rust" / name)
    shutil.copytree(source / "share/doc/rust/licenses", payload / "licenses/rust/terms")
    return executables


def python(payload: Path, prefix: Path) -> set[str]:
    require((prefix / "lib/python3.13/os.py").is_file(), "cpython-prefix-required")
    copy(prefix / "bin/python3.13", payload / "sdk/python/bin/python3.13")
    for name in ("libpython3.so", "libpython3.13.so.1.0"):
        copy(prefix / "lib" / name, payload / "sdk/python/lib" / name)
    # The CLI omits Tk. Its native extension would still make a captured
    # compiler resolve desktop libraries when inventorying the delivered ELF files.
    shutil.copytree(prefix / "lib/python3.13", payload / "sdk/python/lib/python3.13",
        ignore=shutil.ignore_patterns("site-packages", "__pycache__", "test", "tests", "idlelib",
                                      "tkinter", "_tkinter.so", "_tkinter.*.so", "turtledemo", "ensurepip"))
    copy(prefix / "lib/python3.13/LICENSE.txt", payload / "licenses/CPython-3.13.17.txt")
    launcher = payload / "sdk/bin/python"
    launcher.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    launcher.write_text('#!/bin/sh\nbase="${0%/*}/../python"\nLD_LIBRARY_PATH="$base/lib" '
        'exec "$base/bin/python3.13" "$@"\n', encoding="utf-8")
    return {"sdk/bin/python", "sdk/python/bin/python3.13"}


def registry(payload: Path, cargo_home: Path, *, additional=()) -> None:
    packages = tomllib.loads((ROOT / "tools/rust_capsule.lock").read_text())["package"]
    indexes = list((cargo_home / "registry/index").glob("index.crates.io-*"))
    require(len(indexes) == 1, "one-explicit-cargo-registry-required")
    index = indexes[0]
    copy(index / "config.json", payload / "sdk/registry/index" / index.name / "config.json")
    recorded, archives = set(), set()
    for package in [*packages, *additional]:
        if "source" not in package:
            continue
        require(package["source"] == "registry+https://github.com/rust-lang/crates.io-index", "unreviewed-registry-source")
        name, version = package["name"], package["version"]
        source = cargo_home / "registry/cache" / index.name / (name + "-" + version + ".crate")
        require(file_digest(source)[0] == "sha256:" + package["checksum"], "compiler-dependency-lock-checksum")
        if source.name not in archives:
            copy(source, payload / "sdk/registry/cache" / index.name / source.name)
            archives.add(source.name)
        segment = name[:2] + "/" + name[2:4] if len(name) >= 4 else "3/" + name[0] if len(name) == 3 else str(len(name))
        relative = segment + "/" + name
        if name not in recorded:
            copy(index / ".cache" / relative, payload / "sdk/registry/index" / index.name / ".cache" / relative)
            recorded.add(name)


def recipe(payload: Path, language: str, *, rust_http_runtime: bool = False, rust_socket_profiles=(),
           rust_socket_target_c: bool = False, rust_thread_runtime: bool = False) -> None:
    require(type(rust_thread_runtime) is bool and (not rust_thread_runtime or language == 'rust'),
            'rust-thread-runtime-requires-rust-builder')
    require(type(rust_http_runtime) is bool and (not rust_http_runtime or language == 'rust'),
            'rust-http-runtime-requires-rust-builder')
    owner = {"rust": rust_capsule_build, "c": c_capsule_build, "java": java_capsule_build,
             "dotnet": dotnet_build, "go": go_capsule_build, "typescript": typescript_build}[language]
    selected_recipe = owner.selected_recipe(ROOT) if language == "rust" else owner.RECIPE
    names = {*selected_recipe, *FRONTEND_DEPENDENCY_RECIPE, *AUTHORING_FRONTEND_RECIPE,
             "tools/dev_guest_recipe.py", "tools/dev_guest_tools.py",
             "tools/dev_workflow/tool_inventory.py", "tools/dev_workflow/tool_manifest.py",
             "tools/dev_workflow/__init__.py", "tools/dev_workflow/common.py", "tools/dev_workflow/paths.py",
             "tools/dev_workflow/transaction_binding.py", "tools/dev_workflow/transaction_profile.py",
             "tools/dev_workflow/order_draft.py",
             "examples/echo-contract/capsule.json", "examples/echo-contract/deployment.json"}
    if language in {"c", "java", "dotnet", "typescript"}:
        names.update(("tools/guest_authoring_install.py", "tools/guest_editor.py", f"tools/{language}_guest/editor.py"))
    if language == "rust":
        names.update(("tools/guest_authoring_install.py", "tools/rust_host_tests.py", "tools/dev_workflow/diagnostics.py"))
    # The guest compiler selects a frozen manifest from the WIT imports. Its
    # compatibility report must work for each supported surface after install.
    names.update(guest_compatibility_build.HOST_MANIFESTS.values())
    if rust_http_runtime:
        from tools.rust_wasi_http_inputs import consumer_files
        names.update(consumer_files(ROOT))
        names.add('tools/dev_rust_http_runtime.py')
    if rust_thread_runtime:
        from tools import dev_rust_thread_runtime
        names.update(dev_rust_thread_runtime.recipe())
    if rust_socket_profiles:
        from tools.rust_standard_logging_inputs import WASI_SOCKETS, source_build_inputs
        require(language == 'rust' and set(rust_socket_profiles) <= WASI_SOCKETS,
                'rust-socket-runtime-requires-rust-builder')
        names.add('tools/dev_rust_socket_runtime.py')
        for profile in rust_socket_profiles:
            names.update(source_build_inputs(profile))
    if language == "rust":
        from tools import host_codec_wasmtime
        # Ship the author's original inputs so the installed "new" command
        # can generate a project with the same target, bindings and lock.
        names.update(('Cargo.toml', 'Cargo.lock', 'rust-toolchain.toml', 'LICENSE', 'NOTICE', 'tools/guest_bindings.lock.json',
                      'tools/toolchain.toml', 'wit/platform/native-runtime/package.wit', 'wit/platform/clock/package.wit',
                      'wit/platform/activation-runtime/package.wit',
                      'sdk/profile/transaction-requirements-v1.json',
                      'examples/rust-capsules/transactional-aggregate/state-schema.json'))
        directories = (*rust_capsule_project.SDK_DIRECTORIES, host_codec_wasmtime.PROVIDER,
                       host_codec_wasmtime.CACHE_PROVIDER)
        for directory in directories:
            names.update(directory + '/' + name for name in rust_capsule_project.snapshot(ROOT / directory))
        for template in rust_capsule_project.AUTHORING_TEMPLATES:
            source = rust_capsule_project.template_source(ROOT, template).relative_to(ROOT)
            names.update((source / name).as_posix() for name in ('component.rs', 'world.wit'))
    if rust_socket_target_c:
        require(rust_socket_profiles, 'rust-target-c-requires-socket-profile')
        names.update(('tools/rust_wasi_cc.py', 'tools/dev_managed_tools.py'))
    if language == "c":
        from tools.c_guest.threading import RECIPE as C_THREADING_RECIPE
        from tools.c_guest.threading_compatibility import RECIPE as C_THREADING_COMPATIBILITY_RECIPE
        names.add("tools/dev_workflow/diagnostics.py")
        names.update(C_THREADING_RECIPE)
        names.update(C_THREADING_COMPATIBILITY_RECIPE)
        names.update(c_capsule_project.authoring_inputs(ROOT))
    if language in {"java", "dotnet", "go", "typescript"}:
        names.add("tools/dev_managed_tools.py")
    if language == "go":
        names.update(go_capsule_project.authoring_inputs(ROOT))
    if language == "typescript":
        from tools.typescript_guest import runtime_profile, splicer_input
        from tools.typescript_guest.activation_engine import engine_input_paths
        from tools.typescript_guest import tls_profile
        names.update(typescript_project.authoring_inputs(ROOT))
        names.update(tls_profile.RECIPE)

        # The installed recipe revalidates the captured engine and splicer
        # against its own source tree before it runs the compiler.
        for profile in runtime_profile.NATIVE_PROFILES:
            names.update(engine_input_paths(profile))
        names.update(splicer_input.input_paths())
        names.update({"tools/dev_workflow/diagnostics.py", "wit/platform/activation-runtime/package.wit"})
    if language == "dotnet":
        names.update(dotnet_project.authoring_inputs(ROOT))
    if language == "java":
        names.update(java_capsule_project.authoring_inputs(ROOT))
        # Server builds already emit declarations. Ship their existing scoped
        # operator tool alongside the recipe, without putting it in guest code.
        names.update({"tools/server_capsule.py", "tools/server_routes.py",
                      "tools/dev_workflow/client.py", "tools/dev_workflow/process.py"})
    for name in sorted(names):
        copy(ROOT / name, payload / "recipe" / name)
    (payload / "recipe/tools/__init__.py").write_bytes(b"")


def compiler_inventory(payload: Path, commit: str, language: str, *, host_abi: str = HOST_ABI) -> dict:
    guest_host_abi(host_abi)
    files = []
    for directory in (payload / "sdk", payload / "recipe"):
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                sha, size = file_digest(path)
                files.append({"path": path.relative_to(payload).as_posix(), "sha256": sha, "size": size})
    value = {"schemaVersion": "latent.dev.guest-tools.v1", "language": language, "ownerIssue": project.LANGUAGES[language],
        "sourceCommit": commit, "hostAbi": host_abi, "host": "linux-x86_64", "files": files}
    value["identity"] = digest(encode(value))
    tool_inventory.validate(value, language, project.LANGUAGES[language], "linux-x86_64", host_abi=host_abi)
    (payload / "guest-tools.json").write_bytes(encode(value))
    return value


def command_scenarios(directory: Path, name: str, query: dict) -> list:
    """Only explicit selections can write. Both examples expect an untouched namespace."""
    draft = name == "order-draft"
    method = "edit" if draft else "update"
    keys = [b"drafts/demo/draft", b"drafts/demo/summary"] if draft else [b"aggregate/count"]
    command = {**query, "function": method, "required": False,
               "requires": ["transactional-state", "transactional-command"]}
    scope = command.pop("transactionQuery")
    cases = []
    for suffix, reject, category, effects in (
        (method, False, "success", 2 if draft else 1), ("reject", True, "declared-error", 0),
    ):
        input_path = f"tests/{suffix}-input.json"
        value = ({"draft-id": "demo", "expected-revision": "0", "units": 9, "reject": reject}
                 if draft else {"delta": 1, "reject": reject})
        (directory / input_path).write_bytes(encode([value]))
        cases.append({**command, "id": name + "-" + suffix, "input": input_path,
                      "expect": {"category": category},
                      "transactionCommand": {**scope,
                        "expectedVersions": [{"key": base64.b64encode(key).decode("ascii"),
                                              "absent": True} for key in keys],
                        "expectedEffectCount": effects}})
    return cases


def pool_sdk_sources(directory: Path, record: dict) -> None:
    """Store each SDK and platform WIT file once in this authenticated product.

    The per-template snapshot remains authoritative for membership and logical
    paths. Only generated files in the unpublished staging tree are moved.
    """
    for row in record["files"]:
        if not project.shared_source(row["path"]):
            continue
        target = project.shared_object(directory, row)
        target.parent.mkdir(exist_ok=True, mode=0o700)
        source = paths.filesystem_path(directory / row["path"])
        if target.exists():
            require(paths.digest_file(target.parent, target.name, paths.MAX_FILE)
                    == (row["sha256"], row["size"]), "sdk-object-collision")
            source.unlink()
        else:
            source.rename(target)


def templates(payload: Path, commit: str, language: str, *, host_abi: str = HOST_ABI) -> dict:
    guest_host_abi(host_abi)
    inventory = tool_inventory.validate(decode(paths.read(payload, "guest-tools.json", tool_inventory.MAX_DOCUMENT), tool_inventory.MAX_DOCUMENT),
        language, project.LANGUAGES[language], "linux-x86_64", host_abi=host_abi)
    require(inventory["sourceCommit"] == commit, "guest-template-tool-source-mismatch")
    creator = {"rust": rust_capsule_project, "c": c_capsule_project, "java": java_capsule_project,
               "dotnet": dotnet_project, "go": go_capsule_project, "typescript": typescript_project}[language]
    tools = [("python", "sdk/bin/python", "3.13.17"), ("recipe", "recipe/tools/dev_guest_recipe.py", "1"),
             ("contracts", "sdk/bin/capsule-contracts", commit),
             ("test-signer", "sdk/bin/capsule-test-signer", commit),
             ("wasm-tools", "sdk/bin/wasm-tools", WASM_VERSION), ("wit-bindgen", "sdk/bin/wit-bindgen", BINDGEN_VERSION)]
    if language == "rust":
        tools.extend([("cargo", "sdk/rust/bin/cargo", RUST_VERSION), ("rustc", "sdk/rust/bin/rustc", RUST_VERSION)])
    pins = [{"name": name, "path": path, "version": version, "sha256": file_digest(payload / path)[0]}
            for name, path, version in tools]
    selected = {"path": "guest-tools.json", "sha256": file_digest(payload / "guest-tools.json")[0]}
    result = {}
    examples = ({"transactional-aggregate": ("query", [([], None, 0)]),
                 "order-draft": ("query", [(["demo"], None, 0)])}
                if host_abi == TRANSACTION_HOST_ABI else TUTORIAL_CASES)
    if language == "dotnet" and host_abi == HOST_ABI:
        examples = {**examples, "task-delay": ("run", [
            (["wait"], [{"ok": "Delay completed."}], 0),
            (["cancel"], [{"err": "Delay cancelled."}], 3),
            (["wait"], [{"ok": "Delay completed."}], 0)])}
    for name, (function, cases) in examples.items():
        directory = payload / "templates" / language / name
        directory.mkdir(mode=0o700, parents=True)
        if name == "order-draft":
            from tools.stateful_reference_project import create
            app = create(directory / "app", language)
        else:
            app = creator.create(directory / "app", name)
        owner = json.loads((app / "capsule-project.json").read_bytes())
        (directory / "tests").mkdir(mode=0o700)
        entries = []
        for ordinal, (arguments, expected, code) in enumerate(cases):
            for kind, value in (("input", arguments), ("expected", expected)):
                (directory / "tests" / f"{ordinal}-{kind}.json").write_bytes(
                    json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())
            entries.append({"id": name + "-" + str(ordinal), "service": owner["service"],
                "contract": f"examples:{name}/api@1.0.0", "function": function,
                "input": f"tests/{ordinal}-input.json", "mediaType": "application/vnd.latent.wit-values.v1+json",
                "expect": {"category": "success" if code == 0 else "declared-error", "payload": f"tests/{ordinal}-expected.json"},
                "requires": [], "timeoutMillis": 5000, "required": True, "fixtures": []})
            if host_abi == TRANSACTION_HOST_ABI:
                binding = decode(paths.read(app, "transaction-binding.json"))
                entries[-1]["requires"].append("transactional-state")
                entries[-1]["transactionQuery"] = {"namespace": binding["namespace"], "incarnation": "1",
                                                    "route": binding["deployment"]}
                del entries[-1]["expect"]["payload"]
            if language in {"java", "dotnet", "go", "typescript"}:
                # A cold node charges compilation to the accepted activation.
                # Match the maintained language deployment's finite ceiling;
                # portable preparation has its own separate allowance.
                entries[-1]["nodeTimeoutMillis"] = 120000
            if host_abi != TRANSACTION_HOST_ABI and language in {"java", "dotnet", "go"}:
                # These capabilities are declared by the maintained language
                # runtime. A node still requires explicit operator policy.
                clocks = ["latent:clock/monotonic@0.1.0"]
                if language in {"java", "go"}:
                    clocks.append("latent:clock/wall@0.1.0")
                if language == "go":
                    clocks.append("latent:random/random@0.1.0")
                if name == "task-delay":
                    from tools.dotnet_guest.runtime import TASK_IMPORTS
                    clocks = sorted(TASK_IMPORTS)
                    entries[-1]["requires"].extend(("random", "activation-runtime", "fresh-state"))
                entries[-1]["requires"].append("clock")
                entries[-1]["execution"] = {"grants": clocks}
                if language == "go":
                    entries[-1]["requires"].append("random")
        if host_abi == TRANSACTION_HOST_ABI:
            entries.extend(command_scenarios(directory, name, entries[0]))
        if host_abi != TRANSACTION_HOST_ABI and language in {"java", "dotnet", "go"} and name != "task-delay":
            grants = entries[0]["execution"]["grants"]
            # The maintained runtimes cannot initialize when their required
            # clock/entropy providers explicitly deny access. Their component
            # initialization traps; this is distinct from a missing grant's
            # admission/binding failure and from a declared application error.
            entries.extend([{**entries[0], "id": name + "-runtime-denied",
                             "execution": {"grants": grants, "deniedCapabilities": grants},
                             "expect": {"category": "platform-failure", "platformCode": "guest-trap"}},
                            {**entries[0], "id": name + "-after-runtime-denial"}])
        document = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": entries}
        scenarios.validate(document, "node")
        (directory / "tests/scenarios.json").write_bytes(encode(document))
        record, _ = snapshot.observe(directory, ["app", "tests"])
        descriptor = {"schemaVersion": "latent.dev.project.v1", "name": owner["name"], "tenant": owner["tenant"],
            "service": owner["service"], "language": language, "hostAbi": host_abi,
            "template": {"ownerIssue": project.LANGUAGES[language], "revision": commit, "sha256": record["identity"]},
            "inputRoots": ["app", "tests"], "exclude": [],
            "build": {"argv": project.guest_recipe_arguments(language),
                "workingDirectory": "app", "outputRoot": "output", "target": "wasm-component",
                "hostTargets": ["linux-x86_64"], "timeoutSeconds": 900, "maximumOutputBytes": 262144,
                "tools": pins, "inventory": selected, "adapter": {"language": language, "ownerIssue": project.LANGUAGES[language], "version": "1"}},
            "artifacts": {"component": "output/component.wasm", "capsule": "output/capsule.json",
                "contracts": "output/contracts.json", "deployment": "output/deployment.json",
                "packageSource": "output/package-source.json", "packageRoot": "output/package",
                "evidence": "output/build-observation.json"}, "scenarios": ["tests/scenarios.json"]}
        if host_abi == TRANSACTION_HOST_ABI:
            descriptor["artifacts"]["transactionBinding"] = "output/transaction-binding.json"
        project.validate(descriptor)
        manifest = {"schemaVersion": "latent.dev.template.v1", "project": descriptor, "snapshot": record}
        (directory / "template.json").write_bytes(encode(manifest))
        pool_sdk_sources(directory, record)
        result[name] = {"path": directory.relative_to(payload).as_posix(), "identity": digest(encode(manifest))}
    (payload / "templates.json").write_bytes(encode({"schemaVersion": "latent.dev.templates.v1", "templates": result}))
    return result
