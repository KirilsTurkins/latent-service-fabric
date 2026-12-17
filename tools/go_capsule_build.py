"""Observe one actual Go source build; never sign, execute or grant authority."""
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
from tools import guest_authoring_frontend, guest_compatibility_build, guest_dependency_inputs, guest_resources
from tools.go_guest.compiler import Compiler
from tools.go_capsule_project import validate
from tools.application_dependencies import prepare
from tools.rust_capsule_build import Commands, package_inputs
from tools.rust_capsule_project import (ROOT, checked_path, digest, fresh, inventory,
                                        read_file, read_json, snapshot, write_json)

BUILD_TYPE = "https://latent.dev/build/go-capsule/v1"
RECIPE = ("tools/go_capsule.py", "tools/go_capsule_project.py", "tools/go_capsule_build.py",
          "tools/go_guest/compiler.py", "tools/go_guest/runtime.py", "tools/go_guest/activation.py", "tools/go_guest/checkpoints.py", "tools/go_guest/timers.py", "tools/go_guest/initializers.py", "tools/go_guest/http_context.py", "tools/go_guest/http.py", "tools/go_guest/network_context.py", "tools/go_guest/network.py", "tools/go_guest/sdk.py", "tools/rust_capsule_project.py",
          "tools/rust_capsule_build.py", "tools/build_observation.py", "tools/build_process.py",
          "tools/build_process_linux.py", "tools/build_process_windows.py", "tools/build_process_signals.py",
          "tools/build_snapshot.py", "tools/stage_runtime_wit.py", "examples/echo-contract/capsule.json",
          "examples/echo-contract/deployment.json", "tools/transaction_guest_project.py",
          "tools/dev_workflow/common.py", "tools/dev_workflow/transaction_binding.py")
RECIPE += ("tools/application_dependencies.py", "tools/application_dependency_store.py", "tools/application_dependency_tools.py",
           "tools/application_dependency_approval.py", "tools/go_application_dependencies.py",
           "tools/go_dependency_authoring.py", "tools/go_native_authoring.py", "tools/captured_compiler_isolation.py")
RECIPE += ("tools/go_generator_authoring.py",)
RECIPE += ('tools/go_proxy_tls.py', 'tools/go_guest/standard_log.py', 'tools/go_guest/managed_idle.py', 'tools/go_guest/queues.py', 'tools/go_guest/stacks.py', 'tools/go_guest/heap.py')
RECIPE += guest_compatibility_build.RECIPE
RECIPE += guest_compatibility_context_build.RECIPE
RECIPE += ('tools/guest_runtime_receipts.py',)
RECIPE += guest_resources.RECIPE
RECIPE += guest_dependency_inputs.RECIPE
RECIPE += guest_authoring_frontend.RECIPE


def runtime_transformations_material(output: Path) -> dict:
    # Compiler transformation inventories use the existing bounded source-file
    # domain; they are not the smaller controller/runtime-selection document.
    transformations = read_file(output / 'go-runtime-transformations.json')
    return {'name': 'go-runtime-transformations', 'digest': digest(transformations), 'size': len(transformations)}


def build(project_path: Path, output: Path, contracts_tool: Path, packager: Path | None, repository: str,
          *, offline_cache: Path | None = None, sdk_module_proxy: Path | None = None, _deadline: float | None = None,
          _compiler_observer=None) -> Path:
    if _compiler_observer is not None and not callable(_compiler_observer):
        raise ValueError('Go-build-private-compiler-observer')
    if _deadline is not None and (type(_deadline) not in (int, float) or not math.isfinite(_deadline)
                                 or _deadline <= time.monotonic() + 5):
        raise ValueError('Go-build-original-owner-deadline')
    project_path = guest_dependency_inputs.application_root(checked_path(project_path), 'go')
    output = checked_path(output)
    if output == project_path or output in project_path.parents or (
            project_path in output.parents and project_path / "target" not in output.parents):
        raise ValueError("build output must be outside source or beneath its target directory")
    repository = public_repository(repository)
    output = fresh(output)
    commands, stage = None, "capture"
    started, start = int(time.time()), time.monotonic()
    try:
        observed = guest_dependency_inputs.capture_source(project_path, 'go')
        files = observed.files
        project, lock, pins = validate(files)
        source_inputs = inventory(files)
        recipe_files = {path: read_file(ROOT / path) for path in RECIPE}
        recipe_inputs = inventory(recipe_files)
        (output / "source-inputs.json").write_bytes(source_inputs)
        (output / "recipe-inputs.json").write_bytes(recipe_inputs)
        with tempfile.TemporaryDirectory(prefix="lsf-go-capsule-") as owned:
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
            closure = prepare(observed.dependency_root, work, output, "go")
            runtime_profile = project.get('runtimeProfile', 'go-component-async-v1')
            if closure is not None:
                selected = closure.lock['selection']['runtimeProfile']
                if 'runtimeProfile' in project and selected != runtime_profile:
                    raise ValueError('Go-project-and-captured-runtime-profile-disagree')
                runtime_profile = selected
            from tools.go_guest import heap
            heap_bytes = heap.budget(project, runtime_profile)
            from tools.go_guest.stacks import span_budget
            stack_limit = span_budget(project, runtime_profile)
            compiler = Compiler(temporary / "compiler", work / "vendor/lsf/sdk/go-guest", commands,
                                offline_cache=offline_cache, sdk_module_proxy=sdk_module_proxy,
                                source_root=project_path / "src", application_closure=closure,
                                runtime_profile=runtime_profile)
            from tools import guest_compiler_capture
            compiler.compiler_edges = guest_compiler_capture.Capture(files, 'go')
            materials = list(compiler.materials.values())
            paths = {"contracts-tool": checked_path(contracts_tool)}
            if packager is not None:
                paths["packager"] = checked_path(packager)
            materials.extend(file_identity(path, name) for name, path in paths.items())
            stage = "compile"
            component_path, generated = compiler.compile(work / "src", work / "wit", project["world"], temporary / "compiled",
                                                       runtime_profile=runtime_profile,
                                                       **({"managed_heap_bytes": heap_bytes} if heap_bytes is not None else {}),
                                                       **({"managed_stack_bytes": stack_limit} if stack_limit is not None else {}))
            binding_digest = digest(json.dumps(generated, sort_keys=True, separators=(",", ":")).encode())
            component = read_file(component_path, 64 * 1024 * 1024)
            (output / "component.wasm").write_bytes(component)
            write_json(output / "bindings.json", generated)
            stage = "contracts"
            wit_input = temporary / "wit-inputs.json"
            write_json(wit_input, {"world": project["world"], "sources": [
                {"path": path, "content": data.decode()} for path, data in files.items() if path.startswith("wit/") and path.endswith(".wit")]})
            derived = temporary / "derived"
            commands.run("contracts", paths["contracts-tool"], wit_input, derived)
            for name in ("contracts.json", "wit-lock.json", "surface.json"):
                (output / name).write_bytes(read_file(derived / name))
            surface = read_json(derived / "surface.json")
            recipe_inputs = guest_compatibility_build.capture_host_recipe(output, recipe_files, recipe_inputs, surface)
            stage = "compatibility"
            guest_compatibility_build.inspect(commands, compiler.paths["wasm-tools"], output, surface,
                host_abi_profile=guest_compatibility_build.declared_host_abi(surface))
            package_inputs(output, project, surface, files, component)
            if packager is not None:
                stage = "package"
                commands.run("package", paths["packager"], "build", output / "package-source.json", output, output / "package", *packaging_arguments(files))
                commands.run("inspect", paths["packager"], "inspect", output / "package", *packaging_arguments(files))
            stage = "recheck"
            observed.check_unchanged()
            if snapshot(work, exclude=("dependencies", "application-vendor") if closure else ()) != files:
                raise ValueError("project changed during the observed Go build")
            if inventory({path: read_file(ROOT / path) for path in recipe_files}) != recipe_inputs:
                raise ValueError("Go authoring recipe changed during the build")
            compiler.check_unchanged()
            if closure is not None:
                closure.check_unchanged()
            for name, path in paths.items():
                if file_identity(path, name) not in materials:
                    raise ValueError("packaging binary changed during the Go build")
            package_files = {"package-source.json": read_file(output / "package-source.json")}
            for layer in read_json(output / "package-source.json")["layers"]:
                package_files[layer["source"]] = read_file(output / layer["source"], 64 * 1024 * 1024)
            package_inventory = inventory(package_files)
            (output / "package-inputs.json").write_bytes(package_inventory)
            materials.extend({"name": name, "digest": digest(data), "size": len(data)} for name, data in (
                ("source-snapshot", source_inputs), ("build-recipe", recipe_inputs), ("package-inputs", package_inventory),
                ("toolchain-config", files["vendor/lsf/sdk/go-guest/toolchain.lock.json"]),
                ("dependency-lock", files["vendor/lsf/sdk/go-guest/runtime-deps/dependencies.lock.json"])))
            if 'go-generated-inputs.json' in files:
                materials.append({'name': 'go-generator-inputs',
                                  'digest': digest(files['go-generated-inputs.json']),
                                  'size': len(files['go-generated-inputs.json'])})
            if closure is not None:
                for name in ("application-dependencies.json", "compiler-containment.json", "go-module-build-inputs.json"):
                    data = read_file(output / name, 16 * 1024 * 1024)
                    materials.append({"name": name.removesuffix(".json"), "digest": digest(data), "size": len(data)})
            materials.append(runtime_transformations_material(output))
            materials.append(guest_compiler_capture.finish(compiler.compiler_edges, output, files, component,
                recipe_inputs, compiler.materials['go']['digest']))
            materials.append(guest_runtime_receipts.emit(output, 'go', runtime_profile, files,
                source_inputs, component, materials, graph=closure.lock if closure is not None else None,
                binding_digest=binding_digest, configuration={"profile": runtime_profile, "world": project['world'],
                    "target": "wasip1/wasm", "selection": closure.lock['selection'] if closure is not None else {},
                    **({"managedStackBytes": stack_limit} if stack_limit is not None else {}),
                    **({"managedHeapBytes": heap_bytes} if heap_bytes is not None else {})}))
            finished = int(time.time())
            if finished < started or finished - started > 900 or time.monotonic() - start > 900:
                raise ValueError("Go build clock or overall deadline invalid")
            write_json(output / "build-observation.json", {"formatVersion": 1, "buildType": BUILD_TYPE,
                "source": {"repository": repository, "revision": digest(source_inputs)[7:], "snapshotDigest": digest(source_inputs),
                           "repositoryTrust": "operator-asserted", "capture": "explicit-input-files"},
                "componentDigest": digest(component), "componentSize": len(component), "materials": sorted(materials, key=lambda row: row["name"]),
                "parameters": {"goPackage": project["name"], "compiler": "componentize-go", "target": "wasm32-wasip1",
                               "runtime": runtime_profile, "locked": True, "ambientWasi": False},
                "startedAt": started, "finishedAt": finished, "reproducibility": "not-checked", "hermetic": False,
                "dependencyCompleteness": "declared-inputs-incomplete"})
            guest_compatibility_context_build.finish(output, files, source_inputs, component, materials)
            write_json(output / "BUILD-COMPLETE.json", {"formatVersion": 1, "packageAssembled": packager is not None,
                "observationDigest": digest(read_file(output / "build-observation.json")), "sourceDigest": digest(source_inputs),
                "componentDigest": digest(component), "sdkBindingDigest": binding_digest,
                "buildSeconds": round(time.monotonic() - start, 6), "commands": commands.records})
            if _compiler_observer is not None:
                _compiler_observer(compiler.compiler_edges)
        return output
    except BaseException as error:
        write_json(output / "BUILD-FAILED.json", {"formatVersion": 1, "stage": stage,
            "reason": str(error) if isinstance(error, (ValueError, BuildProcessError)) else type(error).__name__,
            "commands": commands.records if commands else []})
        guest_compatibility_build.failure_report(output, "go", stage)
        raise
