"""Observe one actual C source build; never sign, execute or grant authority."""
from __future__ import annotations

from tools import guest_compatibility_context_build, guest_runtime_receipts
from tools.transaction_guest_project import packaging_arguments

import json
import math
from pathlib import Path
import tempfile
import time

from tools.build_observation import build_environment, file_identity, public_repository
from tools.build_process import BuildProcessError
from tools.c_guest.compiler import Compiler
from tools.c_guest import closed_headers, standard_facilities
from tools.c_guest import language
from tools import c_resource_inputs
from tools.c_capsule_project import validate
from tools.application_dependencies import prepare
from tools.c_application_dependencies import selected
from tools.c_dependency_authoring import build_inputs
from tools.rust_capsule_build import Commands, package_inputs
from tools.rust_capsule_project import (ROOT, checked_path, digest, fresh, inventory,
                                        read_file, read_json, snapshot, write_json)
from tools.stage_runtime_wit import copy_wit_tree, dependencies
from tools import guest_authoring_frontend, guest_compatibility_build, guest_dependency_inputs, guest_resources

BUILD_TYPE = "https://latent.dev/build/c-guest/v1"
RECIPE = ("tools/c_guest/zig_reactor.py", "tools/c_capsule.py", "tools/c_capsule_project.py", "tools/c_capsule_build.py",
          "tools/application_dependencies.py", "tools/application_dependency_store.py", "tools/application_dependency_tools.py",
          "tools/c_application_dependencies.py", "tools/c_static_symbols.py", "tools/c_static_archive_build.py",
          "tools/c_dependency_authoring.py",
          "tools/dev_workflow/state.py", "tools/dev_workflow/project.py", "tools/dev_workflow/dependencies.py",
          "tools/dev_workflow/snapshot.py", "tools/dev_workflow/paths.py", "tools/dev_workflow/windows.py",
          "tools/captured_compiler_isolation.py",
          "tools/c_guest/compiler.py", "tools/c_guest/bindings.py", "tools/c_guest/closed_filesystem.py", "tools/rust_capsule_project.py",
          "tools/rust_capsule_build.py", "tools/build_observation.py", "tools/build_process.py",
          "tools/build_process_linux.py", "tools/build_process_windows.py", "tools/build_process_signals.py",
          "tools/build_snapshot.py", "tools/stage_runtime_wit.py", "examples/echo-contract/capsule.json",
          "examples/echo-contract/deployment.json", "tools/transaction_guest_project.py",
          "tools/dev_workflow/common.py", "tools/dev_workflow/transaction_binding.py")
RECIPE += guest_compatibility_build.RECIPE
RECIPE += guest_compatibility_context_build.RECIPE
RECIPE += ('tools/guest_runtime_receipts.py',)
RECIPE += guest_dependency_inputs.RECIPE
RECIPE += guest_authoring_frontend.RECIPE
RECIPE += guest_resources.RECIPE
RECIPE += ("tools/c_generator_authoring.py",)
RECIPE += standard_facilities.RECIPE
RECIPE += language.RECIPE + c_resource_inputs.RECIPE + closed_headers.RECIPE
RECIPE += ('tools/c_guest/feature_detection.py', 'tools/c_guest/feature_loader.cmake',
           'tools/c_guest/cooperative_toolchain.cmake', 'tools/c_guest/cooperative_feature_compile.cmake')


def observed_compiler_materials(compiler: Compiler, *, threaded: bool) -> list[dict]:
    """Select captured optional source ports before freezing observed materials."""
    if threaded:
        from tools.c_guest import threading
        runtime = compiler.sdk / 'runtime'
        if threading.captured_semaphore_port(runtime):
            compiler.select_threading_semaphore_inputs()
        if threading.captured_barrier_port(runtime):
            compiler.select_threading_barrier_inputs()
    return list(compiler.materials.values())


def dependency_materials(output: Path, has_closure: bool, runtime_profile: str) -> list[dict]:
    if has_closure:
        names = ('application-dependencies.json', 'c-libraries.json', 'c-resources.json')
    elif runtime_profile in standard_facilities.STREAM_PROFILES:
        names = ('c-libraries.json',)
    else:
        names = ()
    result = []
    for name in names:
        data = read_file(output / name, 8 * 1024 * 1024)
        result.append({'name': name.removesuffix('.json'), 'digest': digest(data), 'size': len(data)})
    return result


def binding_check(work: Path, lock: dict, commands: Commands, generator: Path) -> str:
    platform = work / "vendor/lsf/wit/platform"
    source, staged = platform / "runtime-phase3-blobs", work.parent / "binding-wit"
    copy_wit_tree(source, staged)
    for package in dependencies(source, platform):
        copy_wit_tree(package, staged / "deps" / package.name)
    output = work.parent / "sdk-bindings"
    commands.run("sdk-bindings", generator, "c", staged, "--out-dir", output)
    actual = {"c/" + path.name: digest(read_file(path)) for path in sorted(output.iterdir())}
    expected = {name: value for name, value in lock["bindings"]["outputs"].items() if name.startswith("c/")}
    if actual != expected or len(actual) != 3:
        raise ValueError("generated C SDK binding drift; review WIT and generator pins")
    return digest(inventory({path.name: read_file(path) for path in output.iterdir()}))


def source_profile(work, temporary, project, files, runtime_profile, defines):
    """One profile projection for compiler and language-service binding generation."""
    sources = []
    compile_wit = work / "wit"
    if runtime_profile in standard_facilities.PROFILE_IMPORTS:
        sources.extend(work / "vendor/lsf/sdk/c-guest/src" / adapter
                       for adapter in standard_facilities.captured_sources(runtime_profile, files))
        compile_wit = standard_facilities.stage(compile_wit, project["world"], temporary / "standard-wit",
                                               work / "vendor/lsf/wit/platform", profile=runtime_profile)
        profile_defines = ('_POSIX_C_SOURCE=200809L', '_DEFAULT_SOURCE')
        defines = (*defines, *(value for value in profile_defines if not any(
            item.split('=', 1)[0] == value.split('=', 1)[0] for item in defines)))
    if project.get("threadingProfile", "single-threaded") != "single-threaded":
        from tools.c_guest import threading
        compile_wit = threading.stage(compile_wit, project['world'], temporary / 'threaded-wit',
                                      work / 'vendor/lsf/wit/platform')
    return compile_wit, defines, sources


def build(project_path: Path, output: Path, contracts_tool: Path, packager: Path | None, repository: str,
          *, installed: dict[str, Path] | None = None, _deadline: float | None = None,
          kit_reactor: bool = False) -> Path:
    if _deadline is not None and (type(_deadline) not in (int, float) or not math.isfinite(_deadline)
                                 or _deadline <= time.monotonic() + 5):
        raise ValueError('C-build-original-owner-deadline')
    project_path, output = checked_path(project_path), checked_path(output)
    if output == project_path or output in project_path.parents or (
            project_path in output.parents and project_path / "target" not in output.parents):
        raise ValueError("build output must be outside source or beneath its target directory")
    repository = public_repository(repository)
    output = fresh(output)
    commands, stage = None, "capture"
    started, start = int(time.time()), time.monotonic()
    try:
        files, dependency_root = build_inputs(project_path)
        guest_resources.select(files)
        project, lock, pins = validate(files)
        threaded = project.get('threadingProfile', 'single-threaded') != 'single-threaded'
        use_closed_headers = closed_headers.selected(project)
        if threaded:
            from tools.c_guest import threading
            from tools.c_guest import threading_compatibility
        source_inputs = inventory(files)
        recipe_files = {path: read_file(ROOT / path) for path in (*RECIPE,
            *((*threading.RECIPE, *threading_compatibility.RECIPE) if threaded else ()))}
        recipe_inputs = inventory(recipe_files)
        (output / "source-inputs.json").write_bytes(source_inputs)
        (output / "recipe-inputs.json").write_bytes(recipe_inputs)
        with tempfile.TemporaryDirectory(prefix="lsf-c-capsule-") as owned:
            temporary = Path(owned)
            work = temporary / "project"
            for name, data in files.items():
                path = work / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            commands = Commands(work, output, build_environment(temporary))
            if _deadline is not None:
                if _deadline <= time.monotonic() + 5:
                    raise ValueError('compiler-setup-consumed-parent-cleanup-reserve')
                commands.deadline = min(commands.deadline, _deadline - 5)
                commands._parent_deadline = _deadline
            stage = "application-dependencies"
            closure = prepare(dependency_root, work, output, "c")
            runtime_profile = standard_facilities.selected_profile(project, closure.lock if closure is not None else None)
            if runtime_profile in standard_facilities.FETCH_PROFILES and not threaded:
                raise ValueError('c-libfetch-http-requires-cooperative-threading')
            if runtime_profile in standard_facilities.STREAM_PROFILES and not threaded:
                raise ValueError('c-stream-network-requires-cooperative-threading')
            language_standard = language.selected_standard(project, closure.lock if closure is not None else None)
            resources = c_resource_inputs.selected(closure, files)
            write_json(output / 'c-resources.json', resources.observation)
            if packager is None:
                write_json(output / "diagnostic-source.json", {"capturedSource": str(work), "requestedSource": str(project_path)})
            compiler = Compiler(temporary / "compiler", 900, sdk=work / "vendor/lsf/sdk/c-guest",
                                platform=None, config=pins, commands=commands, installed=installed,
                                **({'threading_tool': checked_path(contracts_tool)} if threaded else {}))
            from tools import guest_compiler_capture
            compiler.compiler_edges = guest_compiler_capture.Capture(files, 'c')
            compiler.compiler_edge_sources = {row['source']: work / row['source']
                                              for row in compiler.compiler_edges.queries}
            if closure is not None or threaded:
                stage = "captured-compiler-isolation"
                isolated_inputs = compiler.enable_captured_isolation(temporary)
            application = selected(closure, runtime_profile=runtime_profile,
                                   compiler_digest=compiler.materials["zig"]["digest"],
                                   runtime_digest=digest(inventory(snapshot(work / "vendor/lsf/sdk/c-guest"))),
                                   compiler_distribution_digest=digest(json.dumps(isolated_inputs["distributions"],
                                        sort_keys=True, separators=(",", ":")).encode()) if closure is not None else None)
            if use_closed_headers:
                application.receipt['headerProfile'] = closed_headers.PROFILE
            if runtime_profile in standard_facilities.STREAM_PROFILES:
                runtime_sources = standard_facilities.captured_sources(runtime_profile, files)
                application.receipt['runtimeSources'] = [
                    {'path': standard_facilities.SDK_SOURCE_PREFIX + name,
                     'digest': digest(files[standard_facilities.SDK_SOURCE_PREFIX + name])}
                    for name in runtime_sources]
            write_json(output / "c-libraries.json", application.receipt)
            if threaded and runtime_profile in {standard_facilities.PROFILE, standard_facilities.COMBINED_PROFILE,
                                                standard_facilities.FETCH_STANDARD_PROFILE,
                                                *standard_facilities.STREAM_PROFILES}:
                # Select before the observed materials snapshot. compile()
                # rechecks the same pins and cannot replace these identities.
                compiler.select_threading_clock_inputs()
            if use_closed_headers:
                compiler.select_closed_header_inputs()
            if (kit_reactor and installed is not None and not threaded and not use_closed_headers
                    and closure is None and runtime_profile == standard_facilities.DEFAULT):
                compiler.select_kit_reactor()
            materials = observed_compiler_materials(compiler, threaded=threaded)
            paths = {"contracts-tool": checked_path(contracts_tool)}
            if packager is not None:
                paths["packager"] = checked_path(packager)
            materials.extend(file_identity(path, name) for name, path in paths.items())
            stage = "binding-drift"
            binding_digest = binding_check(work, lock, commands, compiler.paths["wit-bindgen"])
            stage = "compile"
            sources = [work / name for name in files if name.startswith("src/") and name.endswith(".c")]
            sources.extend(application.sources)
            compile_wit, defines, adapters = source_profile(work, temporary, project, files, runtime_profile,
                                                           application.defines)
            sources.extend(adapters)
            component_path, generated = compiler.compile(sources, compile_wit, project["world"], temporary / "compiled",
                                                          memory_bytes=project['limits']['memoryBytes'] if threaded else 64 * 1024 * 1024,
                                                          include_directories=application.includes,
                                                          static_libraries=application.archives, defines=defines,
                                                          runtime_profile=runtime_profile, language_standard=language_standard,
                                                          embed_directories=resources.directories if language_standard == 'c23' else (),
                                                          **({'dependency_sources': application.sources} if application.sources else {}),
                                                          **({'threading_profile': project['threadingProfile']} if threaded else {}),
                                                          **({'header_profile': closed_headers.PROFILE} if use_closed_headers else {}))
            if closure is not None or threaded:
                write_json(output / "compiler-inputs.json", isolated_inputs)
            component = read_file(component_path, 64 * 1024 * 1024)
            (output / "component.wasm").write_bytes(component)
            write_json(output / "bindings.json", generated)
            stage = "contracts"
            wit_files = {"wit/" + path: data for path, data in snapshot(temporary / "compiled/wit").items()}
            package_files = {**files, **wit_files} if threaded or runtime_profile in standard_facilities.PROFILE_IMPORTS else files
            wit_input = temporary / "wit-inputs.json"
            write_json(wit_input, {"world": project["world"], "sources": [
                {"path": path, "content": data.decode()} for path, data in package_files.items() if path.startswith("wit/") and path.endswith(".wit")]})
            derived = temporary / "derived"
            commands.run("contracts", paths["contracts-tool"], wit_input, derived)
            for name in ("contracts.json", "wit-lock.json", "surface.json"):
                (output / name).write_bytes(read_file(derived / name))
            surface = read_json(derived / "surface.json")
            recipe_inputs = guest_compatibility_build.capture_host_recipe(output, recipe_files, recipe_inputs, surface)
            stage = "compatibility"
            if threaded:
                threading_compatibility.inspect(commands, compiler.paths['wasm-tools'], output, surface,
                    profile=project['threadingProfile'], proof=compiler.threading_result,
                    transformer=paths['contracts-tool'])
                data = read_file(output / threading_compatibility.NAME, 65536)
                materials.append({'name': 'c-threading-compatibility', 'digest': digest(data), 'size': len(data)})
            else:
                guest_compatibility_build.inspect(commands, compiler.paths["wasm-tools"], output, surface,
                    host_abi_profile=guest_compatibility_build.declared_host_abi(surface))
            package_inputs(output, project, surface, {**package_files, **resources.sources}, component,
                           additional_resources=resources.rows,
                           **({'threading_model': 'cooperative', 'additional_assets': (
                               (threading_compatibility.NAME, 'asset', threading_compatibility.MEDIA),
                               ('compatibility-inspection.json', 'asset', 'application/vnd.latent.guest.compatibility.inspection.v1+json'))}
                              if threaded else {}))
            if packager is not None:
                stage = "package"
                commands.run("package", paths["packager"], "build", output / "package-source.json", output, output / "package", *packaging_arguments(files))
                commands.run("inspect", paths["packager"], "inspect", output / "package", *packaging_arguments(files))
            stage = "recheck"
            if build_inputs(project_path) != (files, dependency_root) or snapshot(work, exclude=("dependencies", "application-vendor")) != files:
                raise ValueError("project changed during the observed C build")
            if closure is not None:
                closure.check_unchanged()
            if inventory({path: read_file(ROOT / path) for path in recipe_files}) != recipe_inputs:
                raise ValueError("C authoring recipe changed during the build")
            compiler.check_unchanged()
            for name, path in paths.items():
                if file_identity(path, name) not in materials:
                    raise ValueError("packaging binary changed during the C build")
            package_files = {"package-source.json": read_file(output / "package-source.json")}
            for layer in read_json(output / "package-source.json")["layers"]:
                package_files[layer["source"]] = read_file(output / layer["source"], 64 * 1024 * 1024)
            package_inventory = inventory(package_files)
            (output / "package-inputs.json").write_bytes(package_inventory)
            materials.extend({"name": name, "digest": digest(data), "size": len(data)} for name, data in (
                ("source-snapshot", source_inputs), ("build-recipe", recipe_inputs), ("package-inputs", package_inventory),
                ("toolchain-config", files["vendor/lsf/tools/toolchain.toml"])))
            materials.extend(dependency_materials(output, closure is not None, runtime_profile))
            if closure is not None or threaded:
                data = read_file(output / "compiler-inputs.json", 8 * 1024 * 1024)
                materials.append({"name": "c-compiler-sysroot-and-isolation", "digest": digest(data), "size": len(data)})
            if threaded:
                data = read_file(temporary / 'compiled/c-threading/derivation.json', 64 * 1024)
                (output / 'c-threading-derivation.json').write_bytes(data)
                materials.append({'name': 'c-threading-derivation', 'digest': digest(data), 'size': len(data)})
            if "c-generated-inputs.json" in files:
                data = files["c-generated-inputs.json"]
                materials.append({"name": "c-generator-inputs",
                                  "digest": digest(data), "size": len(data)})
            runtime_bindings = (digest(json.dumps({'sdkBindings': binding_digest, 'applicationBindings': generated},
                sort_keys=True, separators=(',', ':')).encode()) if runtime_profile in standard_facilities.PROFILE_IMPORTS else binding_digest)
            materials.append(guest_compiler_capture.finish(compiler.compiler_edges, output, files, component,
                recipe_inputs, compiler.materials['zig']['digest']))
            materials.append(guest_runtime_receipts.emit(output, 'c', runtime_profile, files,
                source_inputs, component, materials, graph=closure.lock if closure is not None else None,
                binding_digest=runtime_bindings, configuration={"profile": runtime_profile, "world": project['world'],
                    "target": "wasm32-wasi", "languageStandard": language_standard,
                    "selection": closure.lock['selection'] if closure is not None else {}}))
            finished = int(time.time())
            if finished < started or finished - started > 900 or time.monotonic() - start > 900:
                raise ValueError("C build clock or overall deadline invalid")
            write_json(output / "build-observation.json", {"formatVersion": 1, "buildType": BUILD_TYPE,
                "source": {"repository": repository, "revision": digest(source_inputs)[7:], "snapshotDigest": digest(source_inputs),
                           "repositoryTrust": "operator-asserted", "capture": "explicit-input-files"},
                "componentDigest": digest(component), "componentSize": len(component), "materials": sorted(materials, key=lambda row: row["name"]),
                "parameters": {"compiler": "zig-cc", "fixture": "application", "target": "wasm32-wasi", "optimization": "O2"},
                "startedAt": started, "finishedAt": finished, "reproducibility": "not-checked", "hermetic": False,
                "dependencyCompleteness": "declared-inputs-incomplete"})
            guest_compatibility_context_build.finish(output, files, source_inputs, component, materials)
            write_json(output / "BUILD-COMPLETE.json", {"formatVersion": 1,
                "observationDigest": digest(read_file(output / "build-observation.json")), "sourceDigest": digest(source_inputs),
                "componentDigest": digest(component), "sdkBindingDigest": binding_digest,
                "buildSeconds": round(time.monotonic() - start, 6), "packageAssembled": packager is not None, "commands": commands.records})
        return output
    except BaseException as error:
        write_json(output / "BUILD-FAILED.json", {"formatVersion": 1, "stage": stage,
            "reason": str(error) if isinstance(error, (ValueError, BuildProcessError)) else type(error).__name__,
            "commands": commands.records if commands else []})
        guest_compatibility_build.failure_report(output, "c", stage, cause=error)
        raise
