"""Observe actual TypeScript sources, generated bindings and compiler inputs."""
from __future__ import annotations

from tools import guest_compatibility_context_build, guest_runtime_receipts
from tools.transaction_guest_project import packaging_arguments
import json
import math
from pathlib import Path, PurePosixPath
import tempfile
import time
from tools.build_observation import build_environment, file_identity, public_repository
from tools.build_process import BuildProcessError
from tools import guest_authoring_frontend, guest_compatibility_build, guest_dependency_inputs, guest_resources
from tools.rust_capsule_build import Commands, package_inputs
from tools.rust_capsule_project import (ROOT, checked_path, digest, fresh, inventory,
    read_file, read_json, snapshot, write_json)
from tools.typescript_guest.compiler import Compiler
from tools.typescript_guest.project import validate
from tools.typescript_guest import buffer_profile, crypto_profile, fs_profile, net_profile, path_profile, stream_profile, standard_global_types, timer_promises_profile, url_profile, util_profile, zlib_profile, runtime_profile as runtime
from tools.application_dependencies import prepare
from tools.typescript_application_dependencies import source_snapshot, bundle_configuration

BUILD_TYPE = "https://latent.dev/build/typescript-capsule/v1"
# Shared limit for independently staged compiler sources and fallback qualification.
MAX_COMPILER_SOURCE_FILES = 320
RECIPE = ("tools/typescript_capsule.py", "tools/typescript_guest/project.py", "tools/typescript_guest/build.py",
    "tools/typescript_guest/compiler.py", "tools/typescript_guest/probe.py", "tools/typescript_guest/bundle.mjs",
    "tools/typescript_guest/componentize.mjs", "tools/typescript_guest/signed64.mjs", "tools/typescript_guest/resources.mjs",
    "tools/typescript_guest/source_splicer.mjs", "tools/typescript_guest/async_waiters.mjs",
    "tools/typescript_guest/import_cancellation.mjs", "tools/typescript_guest/optional_builtin_imports.mjs",
    "tools/rust_capsule_project.py", "tools/rust_capsule_build.py",
    "tools/build_observation.py", "tools/build_process.py", "tools/build_process_linux.py",
    "tools/build_process_windows.py", "tools/build_process_signals.py", "tools/build_snapshot.py", "tools/stage_runtime_wit.py",
    "tools/phase3_resource_identity.py", "tools/phase3_resource_profile.py", "tools/phase2_operator_process.py",
    "examples/echo-contract/capsule.json", "examples/echo-contract/deployment.json", "tools/transaction_guest_project.py",
    "tools/dev_workflow/common.py", "tools/dev_workflow/typescript_options.py", "tools/dev_workflow/transaction_binding.py")
RECIPE += ("tools/application_dependencies.py", "tools/application_dependency_store.py", "tools/application_dependency_tools.py",
           "tools/application_dependency_approval.py", "tools/typescript_application_dependencies.py",
           "tools/typescript_dependency_authoring.py", "tools/npm_lock_authoring.py", "tools/typescript_registry_tls.py", "tools/captured_compiler_isolation.py")
from tools.typescript_guest import borrow_probe_profile
RECIPE += borrow_probe_profile.RECIPE
RECIPE += guest_compatibility_build.RECIPE
RECIPE += guest_compatibility_context_build.RECIPE
RECIPE += ('tools/guest_runtime_receipts.py',)
from tools.typescript_guest import rollup_tool
RECIPE += rollup_tool.RECIPE
RECIPE += guest_resources.RECIPE
RECIPE += guest_dependency_inputs.RECIPE
RECIPE += guest_authoring_frontend.RECIPE
RECIPE += ('tools/typescript_guest/runtime_profile.py', 'tools/typescript_guest/activation_engine.py',
           'tools/typescript_guest/promise_engine.py', 'tools/typescript_guest/timer_engine.py', 'tools/typescript_guest/abort_engine.py',
           'tools/typescript_guest/event_engine.py', 'tools/typescript_guest/clock_engine.py',
           'sdk/typescript-guest/activation/runtime-globals.d.ts')
from tools.typescript_guest.activation_engine import NATIVE_SOURCES
RECIPE += tuple('sdk/typescript-guest/activation/'+name for name in NATIVE_SOURCES)
from tools.typescript_guest.clock_engine import CLOCK_NATIVE_SOURCES
RECIPE += tuple('sdk/typescript-guest/activation/'+name for name in CLOCK_NATIVE_SOURCES)
RECIPE += ('sdk/typescript-guest/activation/clock-globals.d.ts',)
from tools.typescript_guest.import_engine import NATIVE_IMPORT_SOURCES
RECIPE += tuple('sdk/typescript-guest/activation/'+name for name in NATIVE_IMPORT_SOURCES if 'sdk/typescript-guest/activation/'+name not in RECIPE)
RECIPE += ('tools/typescript_guest/import_engine.py','tools/typescript_guest/import_bindgen.py',
           'tools/typescript_guest/import_profile.py','tools/typescript_guest/splicer_input.py')
RECIPE += ('tools/typescript_guest/runtime_bundle.py',)
RECIPE += ('tools/typescript_guest/text_codec_engine.py',)
RECIPE += ('tools/typescript_guest/clock_app.mjs', 'tools/typescript_guest/node_immediate.mjs')
RECIPE += timer_promises_profile.RECIPE
RECIPE += ("tools/typescript_generator_authoring.py",)
RECIPE += ('tools/typescript_guest/entropy.mjs', 'tools/typescript_guest/entropy_profile.py')
RECIPE += ('tools/typescript_guest/fetch.mjs', 'tools/typescript_guest/fetch_profile.py',
           'sdk/typescript-guest/activation/fetch-globals.d.ts')
RECIPE += ('tools/typescript_guest/console.mjs', 'tools/typescript_guest/console_profile.py',
           'tools/typescript_guest/activation_module.mjs', 'sdk/typescript-guest/capabilities/console-globals.d.ts')
RECIPE += ('tools/typescript_guest/node_buffer.mjs', 'tools/typescript_guest/buffer_builtin.mjs',
           'tools/typescript_guest/buffer_profile.py', 'sdk/typescript-guest/runtime/buffer.d.ts')
RECIPE += ('tools/typescript_guest/standard_global_types.py',)
RECIPE += tuple(buffer_profile.GLOBAL_RECIPE.values())
RECIPE += net_profile.RECIPE + stream_profile.RECIPE + path_profile.RECIPE + url_profile.RECIPE + crypto_profile.RECIPE + zlib_profile.RECIPE + fs_profile.RECIPE + util_profile.RECIPE


def runtime_package_sources(original: dict[str, bytes], selected: dict,
                            *, selected_world: str = runtime.SELECTED_WORLD) -> dict[str, bytes]:
    """Keep selected lock sources separate from the immutable application capture."""
    if (not isinstance(selected, dict) or set(selected) != {'world', 'sources'}
            or selected['world'] != selected_world
            or not isinstance(selected['sources'], list) or not 1 <= len(selected['sources']) <= 256):
        raise ValueError('typescript-selected-package-source-envelope')
    sources = {}
    total = 0
    for row in selected['sources']:
        if not isinstance(row, dict) or set(row) != {'path', 'content'}:
            raise ValueError('typescript-selected-package-source-entry')
        name, content = row['path'], row['content']
        if (not isinstance(name, str) or not isinstance(content, str)
                or not name.startswith('wit/') or not name.endswith('.wit')
                or len(name) > 512 or PurePosixPath(name).as_posix() != name
                or any(part in ('', '.', '..') for part in name.split('/'))
                or ':' in name or '\\' in name or name in sources):
            raise ValueError('typescript-selected-package-source-path')
        raw = content.encode('utf-8')
        total += len(raw)
        if not raw or len(raw) > 256 * 1024 or total > 4 * 1024 * 1024:
            raise ValueError('typescript-selected-package-source-limit')
        sources[name] = raw
    return {**{name: raw for name, raw in original.items()
               if not (name.startswith('wit/') and name.endswith('.wit'))}, **sources}


def build(project_path: Path, output: Path, contracts_tool: Path, packager: Path | None, repository: str, *, tools: Path,
          runtime_engine: Path | None = None, runtime_engine_receipt: Path | None = None,
          guest_tls_tools: Path | None = None,
          runtime_splicer: Path | None = None, runtime_splicer_receipt: Path | None = None,
          _deadline: float | None = None):
    if _deadline is not None and (type(_deadline) not in (int, float) or not math.isfinite(_deadline)
                                 or _deadline <= time.monotonic() + 5):
        raise ValueError('typescript-build-original-owner-deadline')
    project_path, output, tools = map(checked_path, (project_path, output, tools))
    project_path = guest_dependency_inputs.application_root(project_path, 'typescript')
    if output == project_path or output in project_path.parents or (
            project_path in output.parents and project_path / "target" not in output.parents):
        raise ValueError("build output must be outside source or beneath its target directory")
    if tools == project_path or tools in project_path.parents or project_path in tools.parents:
        raise ValueError("compiler installation must be separate from captured application sources")
    repository, output = public_repository(repository), fresh(output)
    commands, stage = None, "capture"
    started, start = int(time.time()), time.monotonic()
    try:
        observed = guest_dependency_inputs.capture_source(project_path, 'typescript',
                                                         exclude_when_captured=('node_modules',))
        files = observed.files
        project, lock, pins = validate(files)
        selected_resources = guest_resources.select(files)
        source_inputs = inventory(files)
        guest_tls = None
        extra_recipe = ()
        if 'guestTls' in project:
            from tools.typescript_guest import tls_profile
            if guest_tls_tools is None:
                raise ValueError('selected TypeScript TLS project requires --guest-tls-tools')
            guest_tls = (checked_path(guest_tls_tools), files[tls_profile.CA_PATH])
            extra_recipe = tls_profile.RECIPE
        elif guest_tls_tools is not None:
            raise ValueError('TLS tools require a selected TypeScript TLS project')
        recipe_files = {name: read_file(ROOT / name) for name in (*RECIPE, *extra_recipe)}
        recipe = inventory(recipe_files)
        (output / "source-inputs.json").write_bytes(source_inputs)
        (output / "recipe-inputs.json").write_bytes(recipe)
        with tempfile.TemporaryDirectory(prefix="lsf-typescript-capsule-") as owned:
            temporary, work = Path(owned), Path(owned) / "project"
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
            closure = prepare(observed.dependency_root, work, output, "typescript")
            application_modules = bundle_configuration(closure) if closure is not None else None
            runtime_profile = runtime.selected_profile(project, closure.lock if closure is not None else None)
            if closure is not None:
                write_json(output / "npm-inputs.json", application_modules)
            write_json(output / "diagnostic-source.json", {"capturedSource": str(work / "src"),
                       "requestedSource": str(project_path / "src")})
            paths = {"contracts-tool": checked_path(contracts_tool)}
            if packager is not None:
                paths["packager"] = checked_path(packager)
            materials = [file_identity(path, name) for name, path in paths.items()]
            # Check the production public-value profile before compiling the
            # embedded engine. Host resource imports remain legal, but public
            # RPC signatures cannot transfer owned/borrowed resource handles.
            stage = "contracts"
            wit_input = temporary / "wit-inputs.json"
            write_json(wit_input, {"world": project["world"], "sources": [
                {"path": name, "content": data.decode()} for name, data in files.items() if name.startswith("wit/") and name.endswith(".wit")]})
            derived = temporary / "derived"
            commands.run("contracts", paths["contracts-tool"], wit_input, derived)
            for name in ("contracts.json", "wit-lock.json", "surface.json"):
                (output / name).write_bytes(read_file(derived / name))
            surface = read_json(derived / "surface.json")
            recipe = guest_compatibility_build.capture_host_recipe(output, recipe_files, recipe, surface)
            stage = "compiler-inputs"
            options = {'isolated_workspace': temporary if closure is not None else None}
            if guest_tls:
                options['guest_tls_tools'] = guest_tls[0]
            if runtime_profile in runtime.NATIVE_PROFILES:
                options.update(isolated_workspace=temporary, runtime_profile=runtime_profile,
                               engine=runtime_engine, engine_receipt=runtime_engine_receipt)
                if runtime_profile == runtime.IMPORT_PROFILE:
                    options.update(splicer=runtime_splicer,splicer_receipt=runtime_splicer_receipt)
                elif runtime_splicer is not None or runtime_splicer_receipt is not None:
                    raise ValueError('source-built splicer requires the explicit TypeScript import candidate')
            elif any(value is not None for value in (runtime_engine,runtime_engine_receipt,runtime_splicer,runtime_splicer_receipt)):
                raise ValueError('native engine input requires the explicit TypeScript Promise candidate')
            compiler = Compiler(tools, commands, {name: files["vendor/lsf/sdk/typescript-guest/tools/" + name]
                                                 for name in ("package.json", "package-lock.json")}, **options)
            write_json(output / "compiler-inputs.json", compiler.before)
            compiler_paths = {"node": compiler.node, "wasm-tools": compiler.wasm}
            materials.extend(file_identity(path, name) for name, path in compiler_paths.items())
            paths.update(compiler_paths)
            if closure is not None:
                compiler.prepare_application_modules(closure)
            if compiler.isolation is not None:
                write_json(output / "compiler-containment.json", compiler.isolation.receipt)
            stage = "compile"
            component_path, generated = compiler.compile(work, project["world"], temporary / "compiled",
                application_modules=application_modules, **({'guest_tls': guest_tls} if guest_tls else {}),
                **({'packaged_files': selected_resources} if selected_resources is not None and runtime_profile == runtime.IMPORT_PROFILE else {}))
            package_project = project
            package_sources = files
            runtime_assets = ()
            runtime_materials = []
            if runtime_profile in runtime.NATIVE_PROFILES:
                for name in ('contracts.json', 'wit-lock.json', 'surface.json'):
                    (output/('original-'+name)).write_bytes(read_file(output/name))
                selected_contracts = temporary/'selected-contracts'
                selected_input = temporary/'compiled/selected-wit-inputs.json'
                selected_world = runtime.scoped_selected_world(project['world'])
                package_sources = runtime_package_sources(files, read_json(selected_input),
                                                          selected_world=selected_world)
                commands.run('selected-runtime-contracts', paths['contracts-tool'],
                             selected_input, selected_contracts)
                for name in ('contracts.json', 'wit-lock.json', 'surface.json'):
                    (output/name).write_bytes(read_file(selected_contracts/name))
                if read_json(output/'surface.json')['exports'] != read_json(output/'original-surface.json')['exports']:
                    raise ValueError('selected TypeScript runtime changed public contract exports')
                package_project = dict(project, world=selected_world)
                (output/'typescript-runtime-selection.json').write_bytes(
                    read_file(temporary/'compiled/typescript-runtime-selection.json', 65536))
                runtime_assets = (('typescript-runtime-selection.json', 'asset',
                                  'application/vnd.latent.typescript.runtime-selection.v1+json'),)
                raw = read_file(output/'typescript-runtime-selection.json', 65536)
                runtime_materials.append({'name': 'typescript-runtime-selection', 'digest': digest(raw), 'size': len(raw)})
            if guest_tls:
                for name, media in (('typescript-tls-selection.json', 'application/json'),
                                    ('mbedtls-LICENSE.txt', 'application/octet-stream')):
                    raw = read_file(temporary / 'compiled' / name, 262144)
                    (output / name).write_bytes(raw)
                    runtime_assets += ((name, 'asset', media),)
                    runtime_materials.append({'name': name, 'digest': digest(raw), 'size': len(raw)})
            component = read_file(component_path, 64 * 1024 * 1024)
            (output / "component.wasm").write_bytes(component)
            (output / "generated-bindings.js").write_bytes(read_file(temporary / "compiled/generated-bindings.js", 8 * 1024 * 1024))
            write_json(output / "bindings.json", generated)
            entropy_selection = read_file(temporary / 'compiled/typescript-entropy-selection.json', 65536)
            (output / 'typescript-entropy-selection.json').write_bytes(entropy_selection)
            runtime_materials.append({'name': 'typescript-standard-entropy',
                                      'digest': digest(entropy_selection), 'size': len(entropy_selection)})
            runtime_assets += (('typescript-entropy-selection.json', 'asset',
                                'application/vnd.latent.typescript.entropy-selection.v1+json'),)
            buffer_assets, buffer_materials = buffer_profile.retain_selection(
                temporary/'compiled', output, digest(read_file(ROOT/buffer_profile.BACKEND)),
                buffer_profile.global_identities(ROOT))
            runtime_assets += buffer_assets
            runtime_materials.extend(buffer_materials)
            net_assets, net_materials = net_profile.retain_selection(
                temporary/'compiled', output, net_profile.identities(ROOT, files.get('vendor/lsf/' + net_profile.DECLARATION)))
            runtime_assets += net_assets
            runtime_materials.extend(net_materials)
            stream_assets, stream_materials = stream_profile.retain(temporary/'compiled', output, ROOT)
            runtime_assets += stream_assets
            runtime_materials.extend(stream_materials)
            path_assets, path_materials = path_profile.retain(temporary/'compiled', output, ROOT)
            runtime_assets += path_assets
            runtime_materials.extend(path_materials)
            url_assets, url_materials = url_profile.retain(temporary/'compiled', output, ROOT)
            runtime_assets += url_assets
            runtime_materials.extend(url_materials)
            crypto_assets, crypto_materials = crypto_profile.retain(
                temporary/'compiled', output, ROOT, files.get('vendor/lsf/' + crypto_profile.DECLARATION))
            runtime_assets += crypto_assets
            runtime_materials.extend(crypto_materials)
            zlib_assets, zlib_materials = zlib_profile.retain(temporary/'compiled', output, ROOT)
            runtime_assets += zlib_assets
            runtime_materials.extend(zlib_materials)
            type_assets, type_materials = standard_global_types.retain(
                temporary/'compiled', output, compiler.standard_global_types_receipt)
            runtime_assets += type_assets
            runtime_materials.extend(type_materials)
            fs_assets, fs_materials = fs_profile.retain(temporary/'compiled', output, ROOT, selected_resources)
            runtime_assets += fs_assets
            runtime_materials.extend(fs_materials)
            util_assets, util_materials = util_profile.retain(temporary/'compiled', output, ROOT)
            runtime_assets += util_assets
            runtime_materials.extend(util_materials)
            timer_assets, timer_materials = timer_promises_profile.retain(temporary/'compiled', output, ROOT)
            runtime_materials.extend(timer_materials)
            if crypto_assets or zlib_assets or fs_assets or util_assets or timer_assets:
                # A profile with crypto, streams and TLS can exceed the compiler's
                # eight additional layers. Keep the module receipts in one signed
                # asset and their individual identities in the build provenance.
                grouped = (*stream_assets, *path_assets, *url_assets, *crypto_assets, *zlib_assets, *fs_assets, *util_assets, *timer_assets)
                group_name = 'typescript-node-module-selections.json'
                write_json(output / group_name, {'schemaVersion': 'latent.typescript.node-module-selections.v1',
                    'selections': {name: read_json(output / name) for name, _, _ in grouped}})
                runtime_assets = tuple(asset for asset in runtime_assets if asset not in grouped)
                runtime_assets += ((group_name, 'asset', 'application/vnd.latent.typescript.module-selections.v1+json'),)
                raw = read_file(output / group_name, 1024 * 1024)
                runtime_materials.append({'name': group_name, 'digest': digest(raw), 'size': len(raw)})
            if closure is not None:
                (output / "bundle-selected-inputs.json").write_bytes(read_file(temporary / "compiled/application.mjs.inputs.json", 8 * 1024 * 1024))
                (output / "application.mjs.map").write_bytes(read_file(temporary / "compiled/application.mjs.map", 32 * 1024 * 1024))
            # The selected runtime derives an authoritative surface with its
            # activation import. Use those same bytes for compatibility and
            # manifest admission; the original surface remains retained above.
            surface = read_json(output / "surface.json")
            stage = "compatibility"
            recipe = guest_compatibility_build.capture_host_recipe(output, recipe_files, recipe, surface)
            guest_compatibility_build.inspect(commands, compiler.wasm, output, surface,
                host_abi_profile=guest_compatibility_build.declared_host_abi(surface))
            if runtime_assets:
                package_inputs(output, package_project, surface, package_sources, component, additional_assets=runtime_assets)
            else:
                package_inputs(output, project, surface, files, component)
            if packager is not None:
                stage = "package"
                commands.run("package", paths["packager"], "build", output / "package-source.json", output, output / "package", *packaging_arguments(files))
                commands.run("inspect", paths["packager"], "inspect", output / "package", *packaging_arguments(files))
            stage = "recheck"
            captured_after = {name: data for name, data in snapshot(work, exclude=("dependencies", "application-vendor")).items()
                              if not name.startswith("generated/") and name != "tsconfig.json"}
            observed.check_unchanged()
            if captured_after != files:
                raise ValueError("captured project changed during compilation")
            if inventory({name: read_file(ROOT / name) for name in recipe_files}) != recipe:
                raise ValueError("authoring recipe changed during compilation")
            compiler.check_unchanged()
            runtime_materials.extend(compiler.runtime_materials())
            if closure is not None:
                closure.check_unchanged()
            if [file_identity(path, name) for name, path in paths.items()] != materials:
                raise ValueError("compiler or packaging binary changed")
            materials.extend(runtime_materials)
            package_files = {"package-source.json": read_file(output / "package-source.json")}
            for layer in read_json(output / "package-source.json")["layers"]:
                package_files[layer["source"]] = read_file(output / layer["source"], 64 * 1024 * 1024)
            package_inventory = inventory(package_files)
            (output / "package-inputs.json").write_bytes(package_inventory)
            materials.extend({"name": name, "digest": digest(data), "size": len(data)} for name, data in (
                ("source-snapshot", source_inputs), ("build-recipe", recipe), ("package-inputs", package_inventory),
                ("compiler-inputs", read_file(output / "compiler-inputs.json", 8 * 1024 * 1024)),
                ("dependency-lock", files["vendor/lsf/sdk/typescript-guest/tools/package-lock.json"]),
                ("toolchain-config", files["vendor/lsf/tools/toolchain.toml"])))
            if 'typescript-generated-inputs.json' in files:
                data = files['typescript-generated-inputs.json']
                materials.append({"name": "typescript-generator-inputs",
                                  "digest": digest(data), "size": len(data)})
            if closure is not None:
                for name in ("application-dependencies.json", "npm-inputs.json", "compiler-containment.json", "bundle-selected-inputs.json", "application.mjs.map"):
                    data = read_file(output / name, 32 * 1024 * 1024)
                    materials.append({"name": name.removesuffix(".json"), "digest": digest(data), "size": len(data)})
            materials.append(guest_runtime_receipts.emit(output, 'typescript', runtime_profile, files,
                source_inputs, component, materials, graph=closure.lock if closure is not None else None,
                binding_digest=generated['filesDigest'], configuration={"profile": runtime_profile, "world": project['world'],
                    "target": "wasm32-component", "selection": closure.lock['selection'] if closure is not None else {}}))
            finished = int(time.time())
            if finished < started or finished - started > 900 or time.monotonic() - start > 900:
                raise ValueError("compiler observation deadline or clock invalid")
            write_json(output / "build-observation.json", {"formatVersion": 1, "buildType": BUILD_TYPE,
                "source": {"repository": repository, "revision": digest(source_inputs)[7:], "snapshotDigest": digest(source_inputs),
                           "repositoryTrust": "operator-asserted", "capture": "explicit-input-files"},
                "componentDigest": digest(component), "componentSize": len(component), "materials": sorted(materials, key=lambda row: row["name"]),
                "parameters": {"compiler": "componentize-js", "bindings": "jco", "language": "typescript",
                               "target": "wasm32-component", "runtime": "spidermonkey", "ambientWasi": False},
                "startedAt": started, "finishedAt": finished, "reproducibility": "not-checked", "hermetic": False,
                "dependencyCompleteness": "declared-inputs-incomplete"})
            guest_compatibility_context_build.finish(output, files, source_inputs, component, materials)
            write_json(output / "BUILD-COMPLETE.json", {"formatVersion": 1, "packageAssembled": packager is not None,
                "observationDigest": digest(read_file(output / "build-observation.json")), "sourceDigest": digest(source_inputs),
                "componentDigest": digest(component), "sdkBindingDigest": generated["filesDigest"],
                "buildSeconds": round(time.monotonic() - start, 6), "commands": commands.records})
        return output
    except BaseException as error:
        write_json(output / "BUILD-FAILED.json", {"formatVersion": 1, "stage": stage,
            "reason": str(error) if isinstance(error, (ValueError, BuildProcessError)) else type(error).__name__,
            "commands": commands.records if commands else []})
        guest_compatibility_build.failure_report(output, "typescript", stage)
        raise
