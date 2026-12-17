"""A clangd database using the installed C compiler's headers and profile."""
from __future__ import annotations

import json
from pathlib import Path
import shutil

from tools import c_application_dependencies, c_resource_inputs
from tools.build_observation import file_identity
from tools.c_capsule_build import source_profile
from tools.c_capsule_project import validate
from tools.c_guest import bindings, closed_headers, compiler, language, standard_facilities, threading
from tools.captured_compiler_isolation import distribution
from tools.dev_guest_tools import unpack_zig
from tools.dev_workflow.common import require
from tools.rust_capsule_project import digest, inventory, snapshot


def reviewed_inputs(workspace, zig, sdk, profile):
    closure = workspace.closure
    if not closure:
        return c_application_dependencies.selected(None, runtime_profile=profile,
            compiler_digest=None, runtime_digest=None)
    distribution_digest = None
    if any("archiveProfile" in item["metadata"] for item in closure.lock["artifacts"]):
        observed = {"zig-compiler-and-sysroot": distribution(zig.parent)}
        distribution_digest = digest(json.dumps(observed, sort_keys=True, separators=(",", ":")).encode())
    selected = c_application_dependencies.selected(closure, runtime_profile=profile,
        compiler_digest=file_identity(zig, "zig")["digest"], runtime_digest=digest(inventory(snapshot(sdk))),
        compiler_distribution_digest=distribution_digest)
    # Copy the reviewed mounts, preserving relative includes and sibling headers.
    # No search path ever refers back to the original external source.
    for row in closure.lock["artifacts"]:
        if row["role"] not in {"application", "resource"}:
            continue
        source, target = workspace.work / row["mount"], workspace.data / "inputs" / row["mount"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copyfile(source, target)
    return selected


def prepare(workspace):
    files, work = workspace.inputs.files, workspace.work
    project, _, _ = validate(files)
    graph = workspace.closure.lock if workspace.closure else None
    standard = language.selected_standard(project, graph)
    profile = standard_facilities.selected_profile(project, graph)
    threads = project.get("threadingProfile", "single-threaded")
    threaded = threads != "single-threaded"
    require(threaded or profile not in (*standard_facilities.FETCH_PROFILES, *standard_facilities.STREAM_PROFILES),
            "c-network-profile-requires-cooperative-threading")
    sdk = work / "vendor/lsf/sdk/c-guest"
    zig = unpack_zig(workspace.sdk / "zig.tar.xz", workspace.scratch / "zig", lambda: None)
    selected = reviewed_inputs(workspace, zig, sdk, profile)
    wit, defines, adapters = source_profile(work, workspace.scratch, project, files, profile, selected.defines)
    generated, _ = bindings.generate(
        lambda tool, *args: workspace.generate("bindings", tool, *args).decode(),
        wit, project["world"], workspace.scratch / "compiled", None, sync_core_abi=threaded)
    output = workspace.destination
    (workspace.data / "bindings").mkdir()
    for name in ("probe.h", "probe_aliases.h"):
        shutil.copyfile(generated / name, workspace.data / "bindings" / name)

    def published(path):
        if path.is_relative_to(sdk):
            return workspace.application / path.relative_to(work)
        return output / "inputs" / path.relative_to(work)

    flags = ["clang", *compiler.target_options(standard), "-O2", "-Wall", "-Wextra", "-Werror",
             "-nostdinc"]
    if closed_headers.selected(project):
        closed_headers.check_defines(defines)
        closed_headers.prepare(zig, sdk).stage(workspace.data / "closed")
        flags.extend(["-I", str(output / "closed")])
    flags.extend(["-I", str(output / "bindings"), "-I", str(published(sdk / "include"))])
    if profile in standard_facilities.STREAM_PROFILES:
        flags.extend(["-include", str(published(sdk / standard_facilities.STREAM_HEADER))])
    if profile == standard_facilities.NAMED_IPV4_PROFILE:
        flags.append("-fno-unroll-loops")
    includes, response = selected.includes, None
    if threaded:
        timed = compiler.timed_threads(profile)
        if timed:
            response = threading.timed_alias_response(sdk)
        includes, defines, _ = compiler.thread_options(
            sdk / "runtime", threads, includes, defines, timed=timed,
            time_alias_digest=digest(response.read_bytes()) if response else None)
    resolver = profile in standard_facilities.STREAM_PROFILES and sdk / "src" / standard_facilities.RESOLVER_SOURCE in adapters
    defines = standard_facilities.compiler_defines(profile, defines, numeric_resolver=resolver, linked_trap=threaded)
    resources = c_resource_inputs.selected(workspace.closure, files)
    embeds = resources.directories if standard == "c23" else ()
    flags.extend(compiler.source_options(map(published, includes), map(published, embeds), defines))
    if response:
        flags.extend(response.read_text(encoding="ascii").splitlines())
    for directory in ("lib/include", "lib/libc/include/wasm-wasi-musl", "lib/libc/include/generic-musl"):
        shutil.copytree(zig.parent / directory, workspace.data / "zig" / directory)
        if not threaded or directory == "lib/include":
            flags.extend(["-isystem", str(output / "zig" / directory)])
    if threaded:
        flags.extend(compiler.threaded_flags(output / "zig"))

    sources = [*workspace.sources(".c"), *map(published, selected.sources)]
    require(0 < len(sources) <= compiler.MAX_SOURCE_UNITS, "c-editor-source-count")
    commands = [{"directory": str(workspace.application), "file": str(source),
                 "arguments": [*flags, "-c", str(source)]} for source in sources]
    entry = "compile_commands.json"
    (workspace.data / entry).write_text(json.dumps(commands, indent=2) + "\n", encoding="utf-8")
    return entry, None
