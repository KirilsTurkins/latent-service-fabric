"""Capture, compile and package actual Java source; never sign or grant authority."""
from __future__ import annotations

from tools import guest_compatibility_context_build
from tools.transaction_guest_project import packaging_arguments
import json
import math
from pathlib import Path
import tempfile
import time

from tools.build_observation import build_environment, file_identity, public_repository
from tools.build_process import BuildProcessError
from tools import (guest_compatibility_build, guest_resources, guest_dependency_inputs,
                   guest_authoring_frontend, java_http_client, java_server_source, server_source)
from tools.java_capsule_project import (ACTIVATION_PROFILE, ACTIVATION_PROFILES, FIBER_IO_PROFILE,
                                        selected_runtime_profile, validate)
from tools.java_guest.compiler import Compiler, DEFAULT_HEAP_BYTES
from tools.java_guest import compiler_diagnostics, c_failure_context
from tools.java_guest import resources as java_resources
from tools.application_dependencies import prepare, verify_inputs
from tools.application_dependency_approval import request as execution_request, approve as approve_execution
from tools.application_dependency_store import DependencyError
from tools.build_snapshot import canonical
from tools import java_annotation_processors
from tools.java_application_dependencies import classpath
from tools.java_resource_artifacts import packaged_resources
from tools.rust_capsule_build import Commands, package_inputs
from tools.rust_capsule_project import (ROOT, checked_path, digest, fresh, inventory,
                                        read_file, read_json, snapshot, write_json)

BUILD_TYPE = "https://latent.dev/build/java-capsule/v1"
RECIPE = ("tools/java_capsule.py", "tools/java_capsule_project.py", "tools/java_capsule_build.py",
          "tools/application_dependencies.py", "tools/application_dependency_store.py",
          "tools/application_dependency_tools.py", "tools/java_application_dependencies.py", "tools/java_dependency_resolution.py",
          "tools/java_registry_tls.py",
          "tools/java_resource_artifacts.py", "tools/java_dependency_authoring.py", "tools/toolchain.toml",
          "tools/java_guest/compiler.py", "tools/java_guest/resources.py", "tools/java_guest/class_origin.py", "tools/java_guest/bindings.py", "tools/java_guest/model.py",
          "tools/java_guest/compiler_diagnostics.py", "tools/java_guest/c_failure_context.py", "tools/java_guest/coroutine_patch.py", "tools/java_guest/field_read_patch.py",
          "tools/java_guest/enum_guard.py", "tools/java_guest/enum_inventory.py",
          "tools/java_guest/exception_slots.py", "tools/java_guest/service_exceptions.py",
          "tools/java_guest/date_guard.py", "tools/java_guest/date_link_guard.py",
          "tools/c_application_dependencies.py", "tools/c_static_symbols.py",
          "tools/java_guest/reachability.py", "tools/java_guest/analysis_classes.py",
          "tools/dev_workflow/paths.py", "tools/dev_workflow/windows.py",
          "tools/java_guest/java.py", "tools/java_guest/c.py", "tools/java_guest/async_imports.py", "tools/java_guest/lock.py", "tools/java_guest/surface.py", "tools/rust_capsule_project.py",
          "tools/rust_capsule_build.py", "tools/build_observation.py", "tools/build_process.py",
          "tools/build_process_linux.py", "tools/build_process_windows.py", "tools/build_process_signals.py",
          "tools/build_snapshot.py", "tools/stage_runtime_wit.py", "examples/echo-contract/capsule.json",
          "examples/echo-contract/deployment.json", "tools/transaction_guest_project.py", "tools/java_guest/sdk.py",
          "tools/dev_workflow/common.py", "tools/dev_workflow/transaction_binding.py")
RECIPE += guest_compatibility_build.RECIPE
RECIPE += guest_compatibility_context_build.RECIPE
RECIPE += guest_resources.RECIPE
RECIPE += guest_dependency_inputs.RECIPE + ("tools/dev_workflow/executable_approval.py",)
RECIPE += guest_authoring_frontend.RECIPE
RECIPE += java_server_source.RECIPE
RECIPE += ("tools/java_generator_authoring.py",)
from tools.java_guest import tls as guest_tls
RECIPE += java_http_client.RECIPE + guest_tls.RECIPE
RECIPE += ("tools/application_dependency_approval.py", "tools/captured_compiler_isolation.py", "tools/java_annotation_processors.py")
RECIPE += ("tools/java_guest/facilities.py", "tools/java_guest/filesystem.py")
RECIPE += ("tools/java_guest/compiler_profile.py", "tools/data/java-compiler-profile.json")


def retain_logs(source: Path, output: Path) -> None:
    preparation = source / 'coroutine-compiler-preparation.json'
    if preparation.exists():
        # This fixed compiler-owned identity record must survive the private
        # build directory. Do not retain arbitrary neighbouring JSON files.
        (output / preparation.name).write_bytes(read_file(preparation, 262144))
    target = output / "compiler-logs"
    target.mkdir(exist_ok=True)
    total = 0
    for path in sorted((*source.glob("*.log"), *source.glob("*.command.json"))):
        data = read_file(path)
        total += len(data)
        if total > 16 * 1024 * 1024: raise ValueError("Java compiler log retention exceeded")
        with (target / path.name).open("xb") as retained: retained.write(data)


def write_completion(output: Path, marker: dict) -> None:
    """Keep the signer's 64 KiB marker bound while retaining full compiler commands."""
    def encoded(value):
        return json.dumps(value, indent=2, ensure_ascii=False).encode() + b'\n'

    data = encoded(marker)
    if len(data) > 65536:
        commands = []
        for index, row in enumerate(marker['commands']):
            if 'command' not in row:
                commands.append(row)
                continue
            path = Path('compiler-logs') / f"{index}-{row['stage']}.command.json"
            raw = read_file(output / path)
            if json.loads(raw) != row:
                raise ValueError('Java retained command differs from its build observation')
            summary = {key: value for key, value in row.items() if key != 'command'}
            summary['commandRecord'] = {'path': path.as_posix(), 'digest': digest(raw), 'size': len(raw)}
            commands.append(summary)
        data = encoded({**marker, 'commands': commands})
        if len(data) > 65536:
            raise ValueError('Java completion marker exceeds the native signer limit')
    with (output / 'BUILD-COMPLETE.json').open('xb') as target:
        target.write(data)


def build(project_path: Path, output: Path, contracts_tool: Path, packager: Path | None,
          repository: str, wasi_sdk: Path, *, gradle="gradle", timeout=900,
          offline_cache: Path | None = None, read_only_cache: Path | None = None,
          runtime_profile: str | None = None, executable_approval: str | None = None,
          failure_contexts: tuple[str, ...] = (), compiler_methods: bool = False,
          guest_tls_source: Path | None = None, _deadline: float | None = None) -> Path:
    if _deadline is not None and (type(_deadline) not in (int, float) or not math.isfinite(_deadline)
                                 or _deadline <= time.monotonic() + 5):
        raise ValueError('Java-build-original-owner-deadline')
    from tools.java_guest.c_failure_context import selection
    selection(failure_contexts)
    if type(compiler_methods) is not bool:
        raise ValueError('Java compiler method observations require an explicit boolean')
    if type(timeout) not in {int, float} or not 0 < timeout <= 900:
        raise ValueError("Java build deadline must be positive and at most 900 seconds")
    if runtime_profile is not None and (type(runtime_profile) is not str or runtime_profile not in ACTIVATION_PROFILES):
        raise ValueError("unsupported Java runtime profile")
    if offline_cache is not None and read_only_cache is not None:
        raise ValueError("Java dependency cache selections are mutually exclusive")
    project_path = guest_dependency_inputs.application_root(checked_path(project_path), 'java')
    output = checked_path(output)
    if output == project_path or output in project_path.parents or (
            project_path in output.parents and project_path / "target" not in output.parents):
        raise ValueError("build output must be outside source or beneath its target directory")
    repository = public_repository(repository)
    output = fresh(output)
    commands, compiler, stage, files = None, None, "capture", None
    started, start = int(time.time()), time.monotonic()
    try:
        observed = guest_dependency_inputs.capture_source(project_path, 'java')
        files = observed.files
        project, _lock, pins = validate(files)
        if ("guestTls" in project) != (guest_tls_source is not None):
            raise ValueError("the Java guest TLS project and pinned TLS source must be selected together")
        runtime_profile = selected_runtime_profile(project, runtime_profile)
        http_phase_selected = project.get('httpClient', {}).get('profile') == java_http_client.PHASE_PROFILE_ID
        if http_phase_selected and runtime_profile != FIBER_IO_PROFILE:
            raise ValueError('Java HTTP phase profile requires explicit fiber I/O runtime selection')
        source_inputs = inventory(files)
        recipe_files = {path: read_file(ROOT / path) for path in RECIPE}
        recipe_inputs = inventory(recipe_files)
        (output / "source-inputs.json").write_bytes(source_inputs)
        (output / "recipe-inputs.json").write_bytes(recipe_inputs)
        with tempfile.TemporaryDirectory(prefix="lsf-java-capsule-") as owned:
            temporary, compiler_dir = Path(owned), Path(owned) / "compiler"
            try:
                verified = verify_inputs(observed.dependency_root, 'java')
                has_processors = verified is not None and bool(verified.lock['executableInputs'])
                processor_workspace = temporary / 'processor-workspace'
                if has_processors:
                    processor_workspace.mkdir()
                work = processor_workspace / 'inputs/project' if has_processors else temporary / "project"
                for name, data in files.items():
                    path = work / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(data)
                commands = Commands(work, output, build_environment(temporary))
                commands.deadline = start + timeout
                if _deadline is not None:
                    if _deadline <= time.monotonic() + 5:
                        raise ValueError('compiler-setup-consumed-parent-cleanup-reserve')
                    commands.deadline = min(commands.deadline, _deadline - 5)
                stage = "application-dependencies"
                approval, processor_stage = None, None
                cache_selection = {"read_only_cache": read_only_cache} if read_only_cache is not None else {}
                # Bounded compiler-owned queries are part of ordinary authoring.
                # The existing flag remains accepted for CLI compatibility; it
                # cannot disable default unknown/omitted-root diagnostics.
                cache_selection['compiler_methods'] = True
                if _deadline is not None:
                    cache_selection['_deadline'] = _deadline
                if has_processors:
                    if offline_cache is None and read_only_cache is None:
                        raise DependencyError('java-annotation-processors-require-captured-compiler-cache')
                    stage = 'processor-compiler-inputs'
                    compiler = Compiler(compiler_dir, checked_path(wasi_sdk), gradle=gradle,
                        sdk=work / "vendor/lsf/sdk/java-guest", platform=work / "vendor/lsf/wit/platform",
                        config=pins, timeout=timeout - (time.monotonic() - start), offline_cache=offline_cache,
                        **cache_selection)
                    isolated = java_annotation_processors.isolation(compiler, processor_workspace)
                    compiler_jars = java_annotation_processors.compiler_classpath(compiler)
                    recipe_identity = digest(canonical({'recipe': digest(recipe_inputs), 'sourceSnapshot': digest(source_inputs)}))
                    requested = execution_request(verified, isolated, recipe_identity)
                    write_json(output / 'executable-input-approval-request.json', {
                        'formatVersion': 1, 'identity': digest(canonical(requested)), 'specification': requested})
                    stage = 'executable-input-approval'
                    if executable_approval is None:
                        raise DependencyError('java-annotation-processors-require-exact-executable-approval')
                    approval = approve_execution(verified, isolated, recipe_identity, executable_approval)
                closure = prepare(observed.dependency_root, work, output, "java", execution_approval=approval)
                if closure is not None and offline_cache is None and read_only_cache is None:
                    raise ValueError("captured Java builds require the verified offline compiler cache")
                input_root = processor_workspace / 'inputs' if has_processors else temporary
                application_jars, application_inventory = classpath(closure, input_root / "selected-application-jars")
                if has_processors:
                    processor_jars, processor_names, processor_inventory = java_annotation_processors.classpath(
                        closure, input_root / 'selected-processor-jars')
                    write_json(output / 'java-processor-classpath.json', processor_inventory)
                    processor_stage = (isolated, processor_jars, processor_names, processor_workspace / 'outputs', compiler_jars)
                write_json(output / "java-classpath.json", application_inventory)
                additional_resources, resource_sources = packaged_resources(closure, application_inventory, files)
                application_resources = java_resources.materialize({**files, **resource_sources}, source_inputs,
                    additional_resources, temporary / "selected-application-resources")
                stage = "compiler-inputs"
                if compiler is None:
                    compiler = Compiler(compiler_dir, checked_path(wasi_sdk), gradle=gradle,
                        sdk=work / "vendor/lsf/sdk/java-guest", platform=work / "vendor/lsf/wit/platform",
                        config=pins, timeout=timeout - (time.monotonic() - start), offline_cache=offline_cache,
                        **cache_selection)
                (output / "compiler-inputs.json").write_bytes(compiler.compiler_inputs)
                compiler_profile = getattr(compiler, 'wasi_compiler_profile', None)
                if compiler_profile is not None:
                    (output / 'java-compiler-profile.json').write_bytes(compiler_profile)
                server_plan, automatic_bridge = None, None
                if "server" in project:
                    stage = "server-source-analysis"
                    server_plan = java_server_source.analyze(compiler, work / "src", project["server"], application_jars, output)
                    automatic_bridge = java_server_source.bridge(compiler.sdk, project["server"], server_plan)
                    (output / "server-profile.json").write_bytes(java_server_source.profile(compiler, recipe_inputs))
                materials = list(compiler.materials)
                paths = {"contracts-tool": checked_path(contracts_tool)}
                if packager is not None:
                    paths["packager"] = checked_path(packager)
                materials.extend(file_identity(path, name) for name, path in paths.items())
                stage = "compile"
                write_json(output / "diagnostic-source.json", {
                    "capturedSource": str(temporary / "compiled/project/src/main/java"),
                    "requestedSource": str(project_path / "src")})
                profile_selection = {"activation_profile": True} if runtime_profile in ACTIVATION_PROFILES else {}
                if guest_tls_source is not None:
                    profile_selection["guest_tls"] = (guest_tls_source, files[guest_tls.CA_PATH])
                if "libraryInitialization" in project:
                    profile_selection["managed_services"] = True
                if "managedHeapBytes" in project:
                    profile_selection["managed_heap_bytes"] = project["managedHeapBytes"]
                if failure_contexts: profile_selection['failure_contexts'] = failure_contexts
                if runtime_profile == FIBER_IO_PROFILE: profile_selection['fiber_io_profile'] = True
                if server_plan is not None:
                    profile_selection.update(server_profile=True, server_bridge=automatic_bridge)
                if application_resources is not None:
                    profile_selection["application_resources"] = application_resources
                if "httpClient" in project:
                    profile_selection["http_client_profile"] = True
                    if http_phase_selected: profile_selection['http_client_phase_profile'] = True
                if processor_stage is not None:
                    profile_selection["processor_stage"] = processor_stage
                component_path, generated = compiler.compile(work / "src", work / "wit", project["world"], temporary / "compiled",
                    application_classpath=application_jars, **profile_selection)
                component = read_file(component_path, 64 * 1024 * 1024)
                (output / "component.wasm").write_bytes(component)
                write_json(output / "bindings.json", generated)
                bindings_dir = output / "generated-bindings"
                bindings_dir.mkdir()
                for path in sorted((temporary / "compiled/bindings").iterdir()):
                    (bindings_dir / path.name).write_bytes(read_file(path))
                if runtime_profile in ACTIVATION_PROFILES:
                    for name in ("runtime-profile.json", "source-origins.json"):
                        (output / name).write_bytes(read_file(temporary / "compiled" / name))
                    recorded_profile = read_json(output / "runtime-profile.json")
                    if recorded_profile.get("profile") != runtime_profile:
                        raise ValueError("Java compiler runtime profile mismatch")
                stage = "contracts"
                # Include the selected world, closed adapter world and the exact
                # staged dependency sources used by the compiler/ABI generator.
                wit_files = snapshot(temporary / "compiled/wit")
                wit_input = temporary / "wit-inputs.json"
                write_json(wit_input, {"world": project["world"], "sources": [
                    {"path": "wit/" + path, "content": data.decode()} for path, data in wit_files.items() if path.endswith(".wit")]})
                derived = temporary / "derived"
                commands.run("contracts", paths["contracts-tool"], wit_input, derived)
                for name in ("contracts.json", "wit-lock.json", "surface.json"):
                    (output / name).write_bytes(read_file(derived / name))
                package_files = dict(files)
                package_files.update(resource_sources)
                package_files.update({"wit/" + path: data for path, data in wit_files.items()})
                if has_processors:
                    from tools.application_dependency_store import directory_files
                    processor_sources = directory_files(processor_workspace / 'outputs/generated')
                    package_files.update({'derived/annotation-processors/' + name: data for name, data in processor_sources.items()})
                    write_json(output / 'java-annotation-processors.json', generated['annotationProcessors'])
                surface = read_json(derived / "surface.json")
                recipe_inputs = guest_compatibility_build.capture_host_recipe(output, recipe_files, recipe_inputs, surface)
                stage = "compatibility"
                guest_compatibility_build.inspect(commands, compiler.paths["wasm-tools"], output, surface,
                    host_abi_profile=guest_compatibility_build.declared_host_abi(surface), files=files)
                additional_assets = []
                if compiler_profile is not None:
                    additional_assets.append(('java-compiler-profile.json', 'asset',
                                              'application/vnd.latent.java.compiler.profile.v1+json'))
                if "httpClient" in project:
                    selected_http = {'phase_timing': True} if http_phase_selected else {}
                    (output / "http-client-profile.json").write_bytes(java_http_client.profile(
                        compiler.sdk, recipe_inputs, source_inputs, component, **selected_http))
                    additional_assets.append(("http-client-profile.json", "asset", "application/vnd.latent.java.http.profile.v1+json"))
                if 'standardSocket' in generated:
                    write_json(output / 'java-socket-profile.json', generated['standardSocket'])
                    additional_assets.append(('java-socket-profile.json', 'asset',
                                              'application/vnd.latent.java.socket.profile.v1+json'))
                if guest_tls_source is not None:
                    metadata = generated['standardSocket']['tls']
                    license_name = 'mbedtls-LICENSE.txt'
                    (output / license_name).write_bytes(read_file(temporary / 'compiled' / license_name))
                    additional_assets.append((license_name, 'asset', 'application/octet-stream'))
                    materials.append({'name': 'guest-tls-source', 'digest': metadata['archive'],
                                      'size': metadata['archiveBytes']})
                if server_plan is not None:
                    actual_web = server_source.inspect(commands, compiler.paths["wasm-tools"], component_path,
                                                       temporary / "compiled/wit", world=project["world"])
                    declaration = server_source.emit(files, component, read_file(output / "server-profile.json"), server_plan,
                                                     actual_web, source_inputs=source_inputs)
                    additional_assets.extend([server_source.package(output, declaration),
                        ("server-profile.json", "asset", "application/vnd.latent.server.source.profile.v1+json")])
                package_inputs(output, project, surface, package_files, component,
                               additional_resources=additional_resources, additional_assets=additional_assets)
                if packager is not None:
                    stage = "package"
                    commands.run("package", paths["packager"], "build", output / "package-source.json", output, output / "package", *packaging_arguments(files))
                    commands.run("inspect", paths["packager"], "inspect", output / "package", *packaging_arguments(files))
                stage = "recheck"
                observed.check_unchanged()
                if snapshot(work, exclude=("dependencies", "application-vendor")) != files:
                    raise ValueError("project changed during the observed Java build")
                if closure is not None:
                    closure.check_unchanged()
                    for path, item in zip(application_jars, application_inventory["artifacts"]):
                        if digest(read_file(path, 64 * 1024 * 1024)) != item["selectedDigest"]:
                            raise ValueError("selected Java classpath changed during compilation")
                if inventory({path: read_file(ROOT / path) for path in recipe_files}) != recipe_inputs:
                    raise ValueError("Java authoring recipe changed during the build")
                compiler.check_unchanged()
                for name, path in paths.items():
                    if file_identity(path, name) not in materials:
                        raise ValueError("packaging binary changed during the Java build")
                package_files = {"package-source.json": read_file(output / "package-source.json")}
                for layer in read_json(output / "package-source.json")["layers"]:
                    package_files[layer["source"]] = read_file(output / layer["source"], 64 * 1024 * 1024)
                package_inventory = inventory(package_files)
                (output / "package-inputs.json").write_bytes(package_inventory)
                materials.extend({"name": name, "digest": digest(data), "size": len(data)} for name, data in (
                    ("source-snapshot", source_inputs), ("build-recipe", recipe_inputs), ("package-inputs", package_inventory),
                    ("toolchain-config", files["vendor/lsf/tools/toolchain.toml"]), ("compiler-closure", compiler.compiler_inputs),
                    ("dependency-lock", files["vendor/lsf/sdk/java-guest/feasibility/dependencies.lock.json"]),
                    ("generated-bindings", read_file(output / "bindings.json"))))
                if compiler_profile is not None:
                    data = read_file(output / 'java-compiler-profile.json')
                    if data != compiler_profile:
                        raise ValueError('Java compiler profile changed during the build')
                    materials.append({'name': 'java-compiler-profile', 'digest': digest(data), 'size': len(data)})
                if 'standardSocket' in generated:
                    data = read_file(output / 'java-socket-profile.json')
                    materials.append({'name': 'java-standard-socket', 'digest': digest(data), 'size': len(data)})
                if 'java-generated-inputs.json' in files:
                    data = files['java-generated-inputs.json']
                    materials.append({"name": "java-generator-inputs",
                                      "digest": digest(data), "size": len(data)})
                if runtime_profile in ACTIVATION_PROFILES:
                    materials.extend({"name": name, "digest": digest(data), "size": len(data)} for name, data in (
                        ("java-runtime-profile", read_file(output / "runtime-profile.json")),
                        ("java-source-origins", read_file(output / "source-origins.json"))))
                if closure is not None:
                    data = read_file(output / "application-dependencies.json", 8 * 1024 * 1024)
                    materials.extend([{"name": "application-dependency-closure", "digest": digest(data), "size": len(data)},
                                      {"name": "java-classpath-selection", "digest": digest(read_file(output / "java-classpath.json", 8 * 1024 * 1024)),
                                       "size": (output / "java-classpath.json").stat().st_size}])
                if has_processors:
                    for name in ('java-processor-classpath', 'java-annotation-processors'):
                        data = read_file(output / (name + '.json'), 8 * 1024 * 1024)
                        materials.append({"name": name, "digest": digest(data), "size": len(data)})
                methods_material = None
                if getattr(compiler, 'reachability_observation', None) is not None:
                    from tools.java_guest import reachability
                    from tools import guest_runtime_receipts
                    graph = guest_runtime_receipts.captured_graph(files)
                    try:
                        observed_methods = reachability.bind(compiler.reachability_observation,
                            source=digest(source_inputs), component=digest(component),
                            compiler=digest(compiler.compiler_inputs), recipe=digest(recipe_inputs),
                            graph=digest(canonical(graph)) if graph is not None else None)
                        write_json(output / 'compatibility-compiler-methods.json', observed_methods)
                        data = read_file(output / 'compatibility-compiler-methods.json', reachability.MAX_INDEX)
                        methods_material = {'name': 'compiler-method-reachability', 'digest': digest(data), 'size': len(data)}
                        materials.append(methods_material)
                    except Exception:
                        # This observation cannot turn diagnostics into a new
                        # build gate or change the original compatibility report.
                        write_json(output / 'compatibility-compiler-methods-unavailable.json', {
                            'schemaVersion': 'lsf.guest.compatibility.failure.v1', 'status': 'unavailable',
                            'authority': 'none', 'reason': 'compiler-method-observation-unavailable-or-stale'})
                else:
                    write_json(output / 'compatibility-compiler-methods-unavailable.json', {
                        'schemaVersion': 'lsf.guest.compatibility.failure.v1', 'status': 'unavailable',
                        'authority': 'none', 'reason': 'compiler-method-observation-unavailable-or-stale'})
                if compiler.compiler_methods:
                    # Optional collection is a signed material, not a new
                    # field in the native signer's closed build recipe.
                    selected = canonical({'schemaVersion': 'lsf.guest.compiler-method-selection.v1',
                        'language': 'java', 'selected': True,
                        'status': 'observed' if methods_material is not None else 'unavailable',
                        'observation': methods_material}) + b'\n'
                    with (output / 'compiler-method-observation-selection.json').open('xb') as stream:
                        stream.write(selected)
                    materials.append({'name': 'compiler-method-observation-selection',
                        'digest': digest(selected), 'size': len(selected)})
                finished = int(time.time())
                if finished < started or finished - started > 900 or time.monotonic() - start > timeout:
                    raise ValueError("Java build clock or overall deadline invalid")
                write_json(output / "build-observation.json", {"formatVersion": 1, "buildType": BUILD_TYPE,
                    "source": {"repository": repository, "revision": digest(source_inputs)[7:], "snapshotDigest": digest(source_inputs),
                               "repositoryTrust": "operator-asserted", "capture": "explicit-input-files"},
                    "componentDigest": digest(component), "componentSize": len(component), "materials": sorted(materials, key=lambda row: row["name"]),
                    "parameters": {"compiler": "teavm-c", "entryPoint": "dev.latent.app.Capsule", "target": "wasm32-wasip1",
                                   "bindings": "lsf-java-wit-v1", "optimization": "O2", "javaHeapBytes": project.get("managedHeapBytes", DEFAULT_HEAP_BYTES)},
                    "startedAt": started, "finishedAt": finished, "reproducibility": "not-checked", "hermetic": False,
                    "dependencyCompleteness": "declared-inputs-incomplete"})
                guest_compatibility_context_build.finish(output, files, source_inputs, component, materials)
                marker = {"formatVersion": 1,
                    "packageAssembled": packager is not None,
                    "observationDigest": digest(read_file(output / "build-observation.json")), "sourceDigest": digest(source_inputs),
                    "componentDigest": digest(component), "sdkBindingDigest": generated["bindings"]["digest"],
                    "buildSeconds": round(time.monotonic() - start, 6), "commands": compiler.records + commands.records}
                if runtime_profile in ACTIVATION_PROFILES:
                    marker["javaRuntimeProfile"] = runtime_profile
            finally:
                if compiler_dir.is_dir():
                    retain_logs(compiler_dir, output)
                    c_failure_context.retain_component_inputs(compiler, temporary / 'compiled', output, failure_contexts)
            write_completion(output, marker)
        return output
    except BaseException as error:
        write_json(output / "BUILD-FAILED.json", {"formatVersion": 1, "stage": stage,
            "reason": str(error) if isinstance(error, (ValueError, BuildProcessError)) else type(error).__name__,
            "commands": (compiler.records if compiler else []) + (commands.records if commands else [])})
        guest_compatibility_build.failure_report(output, "java", stage, files=files)
        compiler_diagnostics.emit(output, stage,
            expected_source=source_inputs if stage == 'compile' else None,
            expected_compiler=compiler.compiler_inputs if compiler is not None else None,
            expected_classpath=application_inventory if stage == 'compile' else None)
        raise
