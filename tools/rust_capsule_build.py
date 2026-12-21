"""Bounded actual-source compiler recipe for standalone Rust capsules."""
from __future__ import annotations

from tools import guest_compatibility_context_build, guest_runtime_receipts
from tools.transaction_guest_project import packaging_arguments

import json
import math
import re
from pathlib import Path
import shutil
import tempfile
import time
import tomllib

from tools.build_observation import build_environment, file_identity, public_repository, resolve_tools
from tools.build_process import BuildProcessError, run_bounded_result
from tools.build_snapshot import MAX_SOURCE_LISTING_BYTES
from tools.rust_capsule_project import (COMPONENT_TARGET, ROOT, canonical, checked_path, digest, fresh,
                                        inventory, decode_json, read_file, read_json, snapshot, write_json,
                                        PROJECTION_RECIPE, host_projection_inputs)
from tools.stage_runtime_wit import copy_wit_tree, dependencies
from tools import guest_authoring_frontend, guest_compatibility_build, guest_resources

DEFAULT_DIAGNOSTIC_BYTES = 16 * 1024 * 1024
SOURCE_LISTING_DIAGNOSTIC_BYTES = DEFAULT_DIAGNOSTIC_BYTES + 2 * MAX_SOURCE_LISTING_BYTES

BUILD_TYPE = "https://latent.dev/build/rust-capsule/v1"
RECIPE = ("tools/rust_capsule.py", "tools/rust_capsule_project.py", "tools/rust_capsule_build.py",
          "tools/build_observation.py", "tools/build_process.py", "tools/build_process_linux.py",
          "tools/build_process_windows.py", "tools/build_process_signals.py", "tools/build_snapshot.py",
          "tools/stage_runtime_wit.py", "tools/transaction_guest_project.py",
          "tools/dev_workflow/common.py", "tools/dev_workflow/transaction_binding.py")
RECIPE += ("tools/application_dependencies.py", "tools/application_dependency_store.py", "tools/application_dependency_tools.py",
           "tools/application_dependency_approval.py", "tools/rust_application_dependencies.py", "tools/captured_compiler_isolation.py")
RECIPE += ("tools/rust_dependency_authoring.py", "tools/cargo_native_authoring.py", "tools/rust_capsule.lock",
           "tools/rust_worker_registry.lock") + guest_authoring_frontend.RECIPE
RECIPE += ("tools/guest_dependency_inputs.py", "tools/dev_workflow/__init__.py",
           "tools/dev_workflow/project.py", "tools/dev_workflow/dependencies.py",
           "tools/dev_workflow/resource_inputs.py",
           "tools/dev_workflow/snapshot.py", "tools/dev_workflow/paths.py", "tools/dev_workflow/state.py",
           "tools/dev_workflow/windows.py")
RECIPE += ("tools/transaction_guest_project.py", "tools/dev_workflow/transaction_binding.py")
RECIPE += (*guest_compatibility_build.RECIPE, guest_compatibility_build.RETENTION_SOURCE)
RECIPE += guest_compatibility_context_build.RECIPE
RECIPE += ('tools/guest_runtime_receipts.py', 'tools/rust_direct_bindings.py')
RECIPE += ('tools/dev_workflow/executable_approval.py', 'tools/rust_compiler_environment.py')
RECIPE += guest_resources.RECIPE
STANDARD_RECIPE = (
    'tools/rust_standard_logging_inputs.py',
    'tools/rust_standard_sysroot_source.py',
    'tools/rust_standard_clock_profile.py',
    'sdk/rust-standard-runtime/clock.rs',
    'wit/platform/clock/package.wit',
    'rust-toolchain.toml',
    'tools/rust_standard_tls_profile.py',
    'sdk/rust-standard-runtime/tls.rs',
    'sdk/rust-standard-runtime/activation-abi.json',
    'sdk/rust-standard-runtime/thread-abi.json',
    'wit/platform/activation-runtime/package.wit',
    'rust-toolchain.toml',
    'tools/host_codec_wasmtime.py',
    'crates/vendor/wasmtime/UPSTREAM.latent.json',
    'crates/vendor/wasmtime/latent-dynamic-memory.patch',
    'crates/vendor/wasmtime/README.latent.md',
    'tools/rust_standard_logging_profile.py',
    'sdk/rust-standard-runtime/stdio_closed.rs',
    'sdk/rust-standard-runtime/stdio_logging.rs',
    'wit/platform/log/package.wit',
    'sdk/rust-standard-stdio/Cargo.toml',
    'sdk/rust-standard-stdio/src/lib.rs',
    'tools/rust_standard_entropy_profile.py',
    'sdk/rust-standard-runtime/entropy_core.rs',
    'sdk/rust-standard-runtime/entropy_std.rs',
    'sdk/rust-standard-runtime/entropy_getrandom_03.rs',
    'sdk/rust-standard-runtime/entropy-getrandom-03.json',
    'wit/platform/random/package.wit',
    'tools/rust_standard_sysroot_build.py',
    'tools/rust_capsule_build.py',
    'tools/build_observation.py',
    'tools/build_process.py',
    'tools/build_process_linux.py',
    'tools/build_process_signals.py',
    'tools/captured_compiler_isolation.py',
)
RECIPE += STANDARD_RECIPE + PROJECTION_RECIPE
RECIPE += ("tools/application_dependencies.py", "tools/application_dependency_store.py", "tools/application_dependency_tools.py",
           "tools/application_dependency_approval.py", "tools/rust_application_dependencies.py", "tools/captured_compiler_isolation.py")


def selected_recipe(root: Path | None = None) -> tuple[str, ...]:
    """Resolve Rust-only host decision inputs at explicit Rust selection time.

    Other builders import Commands/package_inputs from this module without
    selecting Rust or needing a host Cargo manifest or bytes source closure.
    """
    return tuple(dict.fromkeys((*RECIPE, *host_projection_inputs(ROOT if root is None else root))))


def environment_material(environment: dict, isolation) -> dict:
    """Observe only actual Rust child selections; never retain private values."""
    from tools.application_dependency_store import DependencyError, regular_path
    from tools.rust_compiler_environment import (RUST_ENVIRONMENT_PATHS, RUST_ENVIRONMENT_SCALARS, TARGET_C_DISTRIBUTION,
        TARGET_C_PATHS, TARGET_C_PROFILE, validate_environment_material)
    try:
        if (not isinstance(environment, dict) or isolation.receipt.get('profile') != 'linux-captured-compiler-namespaces-v1'
                or isolation.child_path is not None or isolation.loader_directories):
            raise ValueError()
        scalars, paths = {}, {}
        selected_paths = RUST_ENVIRONMENT_PATHS
        profile = 'rust-captured-environment-v1'
        if TARGET_C_DISTRIBUTION in isolation.distributions:
            selected_paths = {**selected_paths, **TARGET_C_PATHS}
            profile = TARGET_C_PROFILE
        for key in (*RUST_ENVIRONMENT_SCALARS, *selected_paths):
            if key not in environment:
                if key not in {'LANG', 'RUSTDOC'}:
                    raise ValueError()
                (scalars if key in RUST_ENVIRONMENT_SCALARS else paths)[key] = None
                continue
            value = environment[key]
            if (not isinstance(value, str) or len(value.encode('utf-8')) > 4096
                    or any(ord(char) < 32 or ord(char) == 127 for char in value)):
                raise ValueError()
            if key in RUST_ENVIRONMENT_SCALARS:
                scalars[key] = {'digest': digest(value.encode('utf-8')), 'size': len(value.encode('utf-8'))}
                continue
            path = Path(value)
            if not path.is_absolute():
                raise ValueError()
            selected = regular_path(path).resolve(strict=False)
            if owner := selected_paths[key]:
                if owner not in isolation.tools or selected != isolation.tools[owner] or not selected.is_file():
                    raise ValueError()
                paths[key] = {'tool': owner}
            else:
                if (selected == isolation.workspace or not selected.is_relative_to(isolation.workspace)
                        or selected.exists() and not selected.is_dir()):
                    raise ValueError()
                paths[key] = {'owner': 'owned-workspace',
                              'relativeDigest': digest(selected.relative_to(isolation.workspace).as_posix().encode('utf-8'))}
        return validate_environment_material({'formatVersion': 1, 'profile': profile,
                                              'scalars': scalars, 'paths': paths})
    except (OSError, TypeError, ValueError, AttributeError):
        raise DependencyError('cargo-execution-environment-invalid') from None


class RustEnvironment:
    def __init__(self, environment: dict, isolation):
        from tools.application_dependency_store import DependencyError
        if 'declaredEnvironment' in isolation.receipt:
            raise DependencyError('cargo-execution-environment-already-bound')
        self.isolation = isolation
        self.before = canonical(environment_material(environment, isolation))
        isolation.receipt['declaredEnvironment'] = json.loads(self.before)

    def check_unchanged(self, environment: dict):
        from tools.application_dependency_store import DependencyError
        try:
            if (canonical(environment_material(environment, self.isolation)) == self.before
                    and canonical(self.isolation.receipt.get('declaredEnvironment')) == self.before):
                return
        except (OSError, TypeError, ValueError, RecursionError, AttributeError):
            pass
        raise DependencyError('cargo-execution-environment-mutated')

    def compile(self, commands, tool: Path, arguments: list[str], work: Path) -> bytes:
        self.check_unchanged(commands.environment)
        wrapped = self.isolation.wrap(tool, arguments, work, commands.environment)
        self.check_unchanged(commands.environment)
        result = commands.run('compile', *wrapped)
        self.check_unchanged(commands.environment)
        return result


MAX_EXECUTABLE_OUTPUT_FILES = 8192
MAX_EXECUTABLE_OUTPUT_BYTES = 64 * 1024 * 1024


def executable_output_inventory(target: Path, component_target=COMPONENT_TARGET) -> dict:
    """One aggregate inventory for approved build-script and proc-macro outputs."""
    from tools.application_dependency_store import DependencyError
    try:
        return _observe_executable_outputs(target, component_target)
    except OSError:
        raise DependencyError('cargo-executable-outputs-unavailable') from None


def _observe_executable_outputs(target: Path, component_target: str) -> dict:
    from tools.application_dependency_store import DependencyError, directory_files, regular_path
    target = regular_path(target).resolve(strict=True)
    if not target.is_dir():
        raise DependencyError('cargo-executable-outputs-unavailable')
    outputs, total, directories = {}, 0, 0
    def limit(size):
        if len(outputs) >= MAX_EXECUTABLE_OUTPUT_FILES or total + size > MAX_EXECUTABLE_OUTPUT_BYTES:
            raise DependencyError('captured build-tool generated output limit exceeded')
    if component_target not in (COMPONENT_TARGET, 'wasm32-wasip2'):
        raise DependencyError('cargo-target-profile-not-maintained')
    for profile in ('release', f'{component_target}/release'):
        parent = regular_path(target / profile / 'build')
        for directory in parent.glob('*/out'):
            directories += 1
            if directories > MAX_EXECUTABLE_OUTPUT_FILES:
                raise DependencyError('captured build-tool generated output limit exceeded')
            for name, data in directory_files(directory).items():
                limit(len(data))
                total += len(data)
                outputs[directory.relative_to(target).as_posix() + '/' + name] = {
                    'digest': digest(data), 'size': len(data)}
    parent = regular_path(target / 'release/deps')
    for selected in parent.glob('*.so'):
        path = regular_path(selected)
        limit(path.stat().st_size)
        identity = file_identity(path, 'compiled-proc-macro', MAX_EXECUTABLE_OUTPUT_BYTES - total)
        total += identity['size']
        outputs[path.relative_to(target).as_posix()] = {'digest': identity['digest'], 'size': identity['size']}
    return dict(sorted(outputs.items()))


class RustExecutableOutputs:
    def __init__(self, target: Path, output: Path, approval_identity: str, component_target=COMPONENT_TARGET):
        self.component_target = component_target
        self.target, self.path = target, output / 'executable-input-outputs.json'
        self.before = canonical({'formatVersion': 1, 'approvalIdentity': approval_identity,
            'outputs': executable_output_inventory(target, component_target),
            'cleanup': 'namespace-and-owned-process-reaped', 'hermetic': False})
        write_json(self.path, json.loads(self.before))

    def check_unchanged(self):
        from tools.application_dependency_store import DependencyError
        try:
            before = json.loads(self.before)
            if (executable_output_inventory(self.target, self.component_target) == before['outputs']
                    and canonical(read_json(self.path, 8 * 1024 * 1024)) == self.before):
                return
        except (OSError, ValueError, TypeError, RecursionError):
            pass
        raise DependencyError('cargo-executable-outputs-mutated')


class Commands:
    def __init__(self, root: Path, output: Path, environment: dict[str, str], *,
                 deadline_seconds=900, command_seconds=600, max_retained_bytes=DEFAULT_DIAGNOSTIC_BYTES):
        if (type(max_retained_bytes) is not int or not 0 < max_retained_bytes <= SOURCE_LISTING_DIAGNOSTIC_BYTES):
            raise ValueError("finite diagnostic retention limit required")
        if (type(deadline_seconds) is not int or type(command_seconds) is not int
                or not 1 <= command_seconds <= min(deadline_seconds, 1800)
                or not 1 <= deadline_seconds <= 7200):
            raise ValueError("finite build command and overall deadlines required")
        self.root, self.output, self.environment = root, output, environment
        self.deadline = time.monotonic() + deadline_seconds
        self.command_seconds = command_seconds
        self.records = []
        self.retained = 0
        self.max_retained_bytes = max_retained_bytes
        (output / "logs").mkdir()

    def run(self, stage: str, *command: str, max_output_bytes=4 * 1024 * 1024, cwd: Path | None = None) -> bytes:
        if type(max_output_bytes) is not int or not 0 < max_output_bytes <= MAX_SOURCE_LISTING_BYTES:
            raise ValueError("invalid standalone command output limit")
        timeout = min(self.command_seconds, self.deadline - time.monotonic())
        if timeout <= 0:
            raise ValueError("standalone build deadline exceeded")
        start = time.monotonic()
        result = run_bounded_result([str(part) for part in command], cwd=self.root if cwd is None else cwd,
                                    env=self.environment,
                                    timeout_seconds=timeout, max_output_bytes=max_output_bytes)
        self.retained += len(result.stdout) + len(result.stderr)
        if self.retained > self.max_retained_bytes:
            raise ValueError("standalone diagnostic retention limit exceeded")
        ordinal = len(self.records)
        for stream in ("stdout", "stderr"):
            path = self.output / "logs" / f"{ordinal:02d}-{stage}.{stream}.txt"
            with path.open("xb") as file:
                file.write(getattr(result, stream))
        self.records.append({"stage": stage, "exitCode": result.returncode,
                             "seconds": round(time.monotonic() - start, 6)})
        if result.returncode:
            raise ValueError(f"{stage} failed; inspect the retained bounded compiler diagnostics")
        return result.stdout


def validate_sdk_inputs(files: dict[str, bytes]) -> tuple[dict, dict[str, bytes]]:
    """Check the immutable Rust SDK and toolchain without resolving application code."""
    pins = decode_json(files["sdk-lock.json"])
    if (not isinstance(pins, dict) or set(pins) != {"formatVersion", "toolchain", "sdk", "bindings", "template"}
            or type(pins["formatVersion"]) is not int or pins["formatVersion"] != 1):
        raise ValueError("unsupported SDK lock format")
    actual = {path.removeprefix("vendor/lsf/"): data for path, data in files.items() if path.startswith("vendor/lsf/")}
    if json.loads(inventory(actual)) != pins["sdk"]:
        raise ValueError("vendored SDK changed; review and regenerate the SDK source lock")
    if files["rust-toolchain.toml"] != actual.get("rust-toolchain.toml"):
        raise ValueError("Rust toolchain configuration differs from the vendored SDK")
    if pins["toolchain"]["rust"].get("component-target", COMPONENT_TARGET) != COMPONENT_TARGET:
        raise ValueError("rust-sdk-component-target-differs-from-maintained-target")
    return pins, actual


def validate_project(files: dict[str, bytes]) -> tuple[dict, dict]:
    from tools import rust_standard_logging_inputs as standard
    required = {"Cargo.toml", "Cargo.lock", "capsule-project.json", "sdk-lock.json", "src/lib.rs", "rust-toolchain.toml"}
    if not required <= files.keys():
        raise ValueError("incomplete standalone capsule project")
    project = decode_json(files["capsule-project.json"])
    required_project = {"formatVersion", "name", "version", "tenant", "service", "world", "limits"}
    if (not isinstance(project, dict) or not required_project <= set(project) <= required_project | {'runtimeProfile', 'target'}
            or type(project["formatVersion"]) is not int or project["formatVersion"] != 1):
        raise ValueError("unsupported capsule project format")
    runtime_profile = standard.selection(project)
    if project.get("target", COMPONENT_TARGET) != standard.component_target(runtime_profile):
        raise ValueError("cargo-target-profile-not-maintained")
    if not isinstance(project["name"], str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", project["name"]) or len(project["name"]) > 64:
        raise ValueError("invalid Cargo capsule name")
    if not all(isinstance(project[key], str) and 0 < len(project[key]) <= 512 for key in ("version", "tenant", "service", "world")):
        raise ValueError("invalid capsule identity")
    pins, actual = validate_sdk_inputs(files)
    if any(Path(path).name in {"config", "config.toml"} and ".cargo" in Path(path).parts for path in files):
        raise ValueError("project Cargo configuration overrides are not supported")
    cargo = tomllib.loads(files["Cargo.toml"].decode())
    vendor_cargo = tomllib.loads(actual["Cargo.toml"].decode())
    expected_workspace = {key: value for key, value in vendor_cargo["workspace"].items()
                          if key not in {"members", "resolver"}}
    if cargo.get("workspace") != expected_workspace:
        raise ValueError("SDK workspace inheritance must remain exactly pinned")
    if cargo.get("package", {}).get("name") != project["name"] or cargo.get("package", {}).get("version") != project["version"]:
        raise ValueError("Cargo and capsule project identities disagree")
    if cargo.get("lib") != {"crate-type": ["cdylib"]}:
        raise ValueError("the standalone recipe requires the default cdylib library target")
    captured = "latent.dependencies.json" in files
    if captured:
        from tools.application_dependencies import validate_manifest
        validate_manifest(decode_json(files["latent.dependencies.json"]), "rust")
    if (cargo.get("patch") or cargo.get("replace")) and not captured:
        raise ValueError("dependency patches and replacements cannot override the pinned SDK")
    expected = {"wit-bindgen": "=" + pins["toolchain"]["rust"]["dependencies"]["wit-bindgen"],
                "latent-guest": {"path": "vendor/lsf/sdk/rust-guest"}}
    maintained = cargo.get("target", {}).get('cfg(target_arch = "wasm32")', {}).get("dependencies", {})
    if not isinstance(maintained, dict):
        raise ValueError("guest SDK and binding generator dependencies must match the pinned authoring recipe")
    if pins["template"]["name"] == "transactional-aggregate":
        sdk = maintained.get("latent-guest")
        selected = sdk.get("features") if isinstance(sdk, dict) else None
        features = ["transaction"]
        if isinstance(selected, list) and "result-payload" in selected:
            features.append("result-payload")
        expected["latent-guest"]["features"] = features
    if standard.has_logging(runtime_profile):
        expected['latent-guest'].setdefault('features', []).append('standard-logging')
    if standard.has_tcp(runtime_profile):
        expected['latent-guest'].setdefault('features', []).append(standard.tcp_feature(runtime_profile))
    if (any(maintained.get(name) != value for name, value in expected.items())
            or not captured and maintained != expected):
        raise ValueError("guest SDK and binding generator dependencies must match the pinned authoring recipe")
    # Other registry dependencies are allowed with exact direct versions and a
    # committed transitive Cargo.lock. Git/path overrides would escape the
    # captured closure and cannot replace the maintained SDK here.
    groups = [cargo.get(group, {}) for group in ("dependencies", "build-dependencies", "dev-dependencies")]
    if captured:
        groups.extend(value.get(group, {}) for value in cargo.get("target", {}).values()
                      for group in ("dependencies", "build-dependencies", "dev-dependencies"))
    for group in groups:
        for name, specification in group.items():
            if name in {"latent-guest", "latent-component-bindings", "wit-bindgen"}:
                if captured and maintained.get(name) == specification and name in expected:
                    continue
                raise ValueError("SDK dependency overrides are not supported")
            version = specification if isinstance(specification, str) else specification.get("version") if isinstance(specification, dict) else None
            if not captured and (not isinstance(version, str) or not re.fullmatch(r"=[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?", version)):
                raise ValueError("additional dependencies require exact versions and a committed Cargo.lock")
            if isinstance(specification, dict) and not captured and not set(specification) <= {"version", "features", "default-features", "optional", "package"}:
                raise ValueError("uncaptured dependency source override")
    if not captured and set(cargo.get("target", {})) != {'cfg(target_arch = "wasm32")'}:
        raise ValueError("additional target dependency tables require an explicit source-capture extension")
    if not captured and set(cargo.get("target", {})['cfg(target_arch = "wasm32")']) != {"dependencies"}:
        raise ValueError("unsupported target dependency classes")
    script = cargo["package"].get("build", "build.rs" if "build.rs" in files else False)
    if script is not False and (not isinstance(script, str) or script not in files):
        raise ValueError("application build script must be inside the captured project")
    limits = project["limits"]
    expected_limits = set(read_json(ROOT / "examples/echo-contract/capsule.json")["execution"]["limits"])
    if not isinstance(limits, dict) or set(limits) != expected_limits:
        raise ValueError("explicit closed invocation budget required")
    for name, value in limits.items():
        if name == "wallTimeLimitMillis" and value is None:
            continue
        if type(value) is not int or not 0 <= value < 2**64:
            raise ValueError("invocation budgets require unsigned full-width integers")
    if limits["cpuFuel"] == 0 or limits["memoryBytes"] == 0:
        raise ValueError("positive fuel and memory budgets required")
    return project, pins


def binding_generator_version(toolchain: dict) -> str:
    # Published projects before the CLI pin split used the Rust dependency pin for both.
    return toolchain["contracts"].get("wit-bindgen-cli", toolchain["rust"]["dependencies"]["wit-bindgen"])


def binding_check(work: Path, pins: dict, command: Commands, bindgen: Path) -> str:
    platform = work / "vendor/lsf/wit/platform"
    source = platform / "runtime-phase3-blobs"
    staged = work.parent / "binding-wit"
    copy_wit_tree(source, staged)
    for package in dependencies(source, platform):
        copy_wit_tree(package, staged / "deps" / package.name)
    output = work.parent / "bindings"
    command.run("sdk-bindings", bindgen, "rust", staged, "--generate-all", "--out-dir", output)
    actual = digest(read_file(output / "capsule.rs"))
    if actual != pins["bindings"]["outputs"]["rust/capsule.rs"]:
        raise ValueError("generated SDK binding drift; review the WIT and generator pins")
    return actual


def package_inputs(output: Path, project: dict, surface: dict, files: dict[str, bytes], component: bytes,
                   *, additional_resources=(), additional_assets=(), threading_model='single-threaded') -> None:
    if threading_model not in ('single-threaded', 'cooperative'):
        raise ValueError('unsupported explicit package threading model')
    manifest = read_json(ROOT / "examples/echo-contract/capsule.json")
    manifest["metadata"] = {"name": project["service"], "tenant": project["tenant"]}
    if project["tenant"] is None:
        # The public manifest's optional field is absent, never JSON null.
        # This reusable capsule acquires an explicit tenant at admission.
        del manifest["metadata"]["tenant"]
    manifest["component"] = {"digest": digest(component), "version": project["version"], "world": project["world"]}
    manifest["exports"] = surface["exports"]
    manifest["imports"] = [{"contract": name, "optional": False} for name in surface["imports"]]
    manifest["execution"].update(limits=project["limits"], threading=threading_model, snapshotEligible=False, fusionEligible=False)
    manifest["compatibility"]["minimumFabricVersion"] = tomllib.loads(files["vendor/lsf/Cargo.toml"].decode())["workspace"]["package"]["version"]
    write_json(output / "capsule.json", manifest)
    layers = [("component.wasm", "component", "application/wasm"),
              ("capsule.json", "capsule-manifest", "application/vnd.latent.capsule.manifest.v1+json"),
              ("contracts.json", "contracts", "application/vnd.latent.contracts.v1+json"),
              ("wit-lock.json", "wit-lock", "application/vnd.latent.wit-lock.v1+json")]
    guest_compatibility_build.package_report(output, files, component)
    layers.append(("compatibility-report.json", "asset", "application/vnd.latent.guest.compatibility.v1+json"))
    layers.extend(guest_resources.assemble(output, files, component, additional_resources=additional_resources))
    if len(additional_assets) > 8: raise ValueError("additional compiler asset limit")
    for name, role, media in additional_assets:
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", name)
                or name in {layer[0] for layer in layers} or role != "asset"
                or not isinstance(media, str) or not re.fullmatch(r"application/[A-Za-z0-9.+-]{1,128}", media)):
            raise ValueError("invalid or conflicting compiler asset")
        read_file(output / name, 1024 * 1024)
        layers.append((name, role, media))
    for name, data in files.items():
        if name.startswith("wit/") and name.endswith(".wit"):
            path = output / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            layers.append((name, "asset", "text/plain"))
    from tools.transaction_guest_project import package_companion, package_effect_assets, package_schema_assets
    companion = package_companion(output, project, files)
    if companion is not None:
        layers.append(companion)
        layers.extend(package_schema_assets(output, files))
    layers.extend(package_effect_assets(output, project, files))
    write_json(output / "package-source.json", {
        "formatVersion": 1, "kind": "capsule", "name": project["name"], "version": project["version"],
        "entrypoint": "component.wasm", "annotations": {},
        "layers": [{"path": path, "source": path, "role": role, "mediaType": media} for path, role, media in layers],
    })
    deployment = read_json(ROOT / "examples/echo-contract/deployment.json")
    deployment["metadata"] = {"name": project["name"], "tenant": project["tenant"]}
    if project["tenant"] is None:
        del deployment["metadata"]["tenant"]
    deployment["spec"].update(service=project["service"], release=digest(component), grants=[], resources=project["limits"])
    write_json(output / "deployment.json", deployment)


def retain_raw_core(module: Path, output: Path, source_digest: str, *, maximum=64 * 1024 * 1024) -> bytes:
    raw = read_file(module, maximum)
    if not raw.startswith(b"\x00asm\x01\x00\x00\x00"):
        raise ValueError("original raw core unavailable")
    (output / "raw-core.wasm").write_bytes(raw)
    write_json(output / "raw-core-observation.json", {"formatVersion": 1,
        "stage": "component", "sourceDigest": source_digest,
        "coreDigest": digest(raw), "coreBytes": len(raw),
        "state": "retained-original-compiler-output", "authority": "none"})
    return raw


def componentize(commands, wasm_tools: Path, module: Path, output: Path, source_digest: str) -> None:
    """Retain bounded actual compiler bytes without replacing assembly failures."""
    try:
        commands.run("component", wasm_tools, "component", "new", module, "-o", output / "component.wasm")
    except BaseException:
        try:
            retain_raw_core(module, output, source_digest)
        except Exception:
            # Retention is supplementary diagnostics, never a replacement for
            # the original component assembly/cancellation outcome.
            pass
        raise


def compile_contracts(commands, contracts: Path, files: dict[str, bytes], world: str, destination: Path) -> dict:
    wit_input = destination.with_suffix('.json')
    write_json(wit_input, {'world': world, 'sources': [
        {'path': path, 'content': data.decode()} for path, data in files.items()
        if path.startswith('wit/') and path.endswith('.wit')]})
    commands.run('contracts', contracts, wit_input, destination)
    return read_json(destination / 'surface.json')


def build(project_path: Path, output: Path, contracts_tool: Path, packager: Path | None,
          repository: str, *, offline: bool = False, host_linker: Path | None = None,
          rust_bin: Path | None = None, executable_approval: str | None = None,
          direct_exports_only: bool = False,
          standard_runtime: Path | None = None, http_runtime: Path | None = None,
          timer_runtime: Path | None = None,
          wasi_sdk: Path | None = None, _deadline: float | None = None) -> Path:
    if _deadline is not None and (type(_deadline) not in (int, float) or not math.isfinite(_deadline)
                                 or _deadline <= time.monotonic() + 5):
        raise ValueError('Rust-build-original-owner-deadline')
    # Commands/package_inputs are shared by every language. Only this recipe
    # loads the Rust application graph and executable-input approval consumer.
    from tools import rust_standard_logging_inputs as standard
    if standard.RECIPE != STANDARD_RECIPE:
        raise ValueError('Rust standard recipe input catalogue drift')
    from tools.application_dependencies import prepare, verify_inputs
    from tools.application_dependency_approval import approve as approve_execution, request as execution_request
    from tools.rust_application_dependencies import configure as configure_application
    from tools.captured_compiler_isolation import Isolation
    from tools.guest_dependency_inputs import application_root, capture_source

    project_path, output = application_root(checked_path(project_path), 'rust'), checked_path(output)
    if output == project_path or output in project_path.parents:
        raise ValueError("build output overlaps source")
    if project_path in output.parents and project_path / "target" not in output.parents:
        raise ValueError("in-project build outputs must be inside target/")
    public_repository(repository)
    observed = capture_source(project_path, 'rust')
    files = observed.files
    project, pins = validate_project(files)
    runtime_profile = standard.selection(project)
    target = standard.component_target(runtime_profile)
    wasi_socket = runtime_profile in standard.WASI_SOCKETS
    if (standard_runtime is not None) != (runtime_profile in standard.PREPARED or wasi_socket):
        raise ValueError('explicit Rust logging profile requires its owned prepared standard runtime only')
    if wasi_socket and http_runtime is not None:
        raise ValueError('rust-wasi-socket-incompatible-http-runtime')
    if wasi_sdk is not None and (not wasi_socket or observed.dependency_root is None):
        raise ValueError('Rust target C compilation requires a captured WASI socket project')
    source_inputs = inventory(files)
    from tools import guest_compiler_capture
    compiler_edges = guest_compiler_capture.Capture(files, 'rust')
    recipe_files = {name: read_file(ROOT / name)
                    for name in dict.fromkeys((*selected_recipe(), *standard.source_build_inputs(runtime_profile)))}
    if wasi_sdk is not None:
        recipe_files['tools/rust_wasi_cc.py'] = read_file(ROOT / 'tools/rust_wasi_cc.py')
    if http_runtime is not None:
        from tools import rust_wasi_http_inputs as http_inputs
        recipe_files.update(http_inputs.consumer_files())
        if standard.has_threads(runtime_profile):
            for name in ('tools/rust_original_delta.py', 'tools/rust_wasi_http_worker_composer.py'):
                recipe_files[name] = read_file(ROOT / name)
    # The manifest/deployment seed is also an actual recipe input, not an
    # implicit dependency hidden outside the observation.
    for name in ("examples/echo-contract/capsule.json", "examples/echo-contract/deployment.json"):
        recipe_files[name] = read_file(ROOT / name)
    host_projection = host_projection_inputs()
    recipe_files.update(host_projection)
    recipe_inputs = inventory(recipe_files)
    output = fresh(output)
    commands = None
    stage = "prepare"
    started, start = int(time.time()), time.monotonic()
    try:
        (output / "source-inputs.json").write_bytes(source_inputs)
        (output / "recipe-inputs.json").write_bytes(recipe_inputs)
        with tempfile.TemporaryDirectory(prefix="lsf-rust-capsule-") as temporary:
            temporary = Path(temporary)
            work = temporary / "source"
            work.mkdir()
            for name, data in files.items():
                path = work / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            environment = build_environment(temporary)
            if offline:
                environment.update(CARGO_NET_OFFLINE="true", RUSTUP_AUTO_INSTALL="0")
            probe_deadline = {} if _deadline is None else {'_deadline': _deadline}
            paths, materials = resolve_tools(pins["toolchain"], work, environment, installed=rust_bin, **probe_deadline)
            thread_component = None
            prepared_http = http_inputs.Prepared(http_runtime, paths['rustc'], paths['wasm-tools']) if http_runtime is not None else None
            bindgen_path = shutil.which("wit-bindgen", path=environment.get("PATH"))
            if bindgen_path is None:
                raise ValueError("install the pinned wit-bindgen CLI")
            paths.update({"wit-bindgen": Path(bindgen_path).resolve(strict=True),
                          "contracts-tool": contracts_tool.resolve(strict=True)})
            if packager is not None:
                paths["packager"] = packager.resolve(strict=True)
            if host_linker is not None:
                paths["host-linker"] = host_linker.resolve(strict=True)
                environment["CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER"] = str(paths["host-linker"])
            materials.extend(file_identity(paths[name], name)
                             for name in ("wit-bindgen", "contracts-tool", "packager", "host-linker") if name in paths)
            environment.update(RUSTC=str(paths["rustc"]), RUSTUP_TOOLCHAIN=pins["toolchain"]["rust"]["toolchain"],
                               CARGO_INCREMENTAL="0", CARGO_TARGET_DIR=str(temporary / "target"))
            commands = Commands(work, output, environment)
            if _deadline is not None:
                if _deadline <= time.monotonic() + 5:
                    raise ValueError('compiler-setup-consumed-parent-cleanup-reserve')
                commands.deadline = min(commands.deadline, _deadline - 5)
            socket_runtime = None
            if wasi_socket:
                from tools.rust_wasi_socket_compose import Runtime
                socket_runtime = Runtime(standard_runtime, paths['rustc'], paths['wasm-tools'], commands, profile=runtime_profile)
            stage = "application-dependencies"
            verified = verify_inputs(observed.dependency_root, "rust")
            uses_timers = False
            if standard.has_threads(runtime_profile) and verified is not None:
                # Only a captured registry artifact can select the timer sysroot.
                # A path crate with the same name must retain the ordinary std.
                from tools import rust_standard_timer_profile as timer
                uses_timers = any(timer.runtime_package(row) for row in verified.lock['artifacts'])
                if uses_timers and timer_runtime is not None:
                    standard_runtime = timer_runtime
            prepared_runtime = (standard.Prepared(standard_runtime, paths['rustc'], runtime_profile)
                                if runtime_profile in standard.PREPARED else None)
            direct_exports = None
            linked_runtime = prepared_runtime
            if (standard.has_threads(runtime_profile) and prepared_http is None
                    and 'directAsyncMember' in prepared_runtime.value):
                from tools import rust_owned_direct_async
                original_contracts = temporary / 'original-contracts'
                original_surface = compile_contracts(commands, paths['contracts-tool'], files,
                                                     project['world'], original_contracts)
                direct_exports = rust_owned_direct_async.exported_functions(
                    original_surface, read_json(original_contracts / 'contracts.json'))
                if direct_exports is not None:
                    linked_runtime = prepared_runtime.single_root_member()
            if wasi_sdk is not None and verified is None:
                raise ValueError('Rust target C compilation requires reviewed dependency inputs')
            closure, approval, output_guard = None, None, None
            isolation, adapted_manifest, environment_guard = None, None, None
            if verified is not None:
                if verified.lock['selection']['runtimeProfile'] != runtime_profile:
                    raise ValueError('captured Rust runtime profile differs from the project')
                environment.update(CARGO_HOME=str(temporary / "cargo-home"), CARGO_NET_OFFLINE="true", RUSTUP_AUTO_INSTALL="0")
                sysroot = Path(commands.run("rust-sysroot", paths["rustc"], "--print", "sysroot").decode().strip()).resolve(strict=True)
                zig = shutil.which("zig", path=environment.get("PATH"))
                shell = shutil.which("sh", path=environment.get("PATH"))
                if not zig or not shell:
                    raise ValueError("captured Rust compilation requires pinned Zig and Linux shell host linker tools")
                zig, shell = Path(zig).resolve(strict=True), Path(shell).resolve(strict=True)
                reported = commands.run("zig-version", zig, "version").decode().strip()
                if reported != pins["toolchain"]["sdk"]["zig"]:
                    raise ValueError("Rust host linker Zig version differs from the pinned compiler profile")
                linker = temporary / "captured-host-linker"
                linker.write_text("#!" + str(shell) + '\nexec "$LSF_CAPTURED_ZIG" cc -target x86_64-linux-gnu.2.39 "$@"\n')
                linker.chmod(0o700)
                environment["CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER"] = str(linker)
                environment.update(ZIG_GLOBAL_CACHE_DIR=str(temporary / "zig-global"), ZIG_LOCAL_CACHE_DIR=str(temporary / "zig-local"),
                                   LSF_CAPTURED_ZIG=str(zig))
                selected_tools = {name: paths[name] for name in ("cargo", "rustc", "wasm-tools", "wit-bindgen")}
                selected_tools.update(zig=zig, shell=shell, linker=linker)
                distributions = {"rust-compiler-and-sysroot": sysroot, "zig-host-linker-and-sysroot": zig.parent}
                if prepared_runtime is not None:
                    distributions['rust-standard-stdio-sysroot'] = linked_runtime.root
                if wasi_sdk is not None:
                    from tools.rust_compiler_environment import TARGET_C_DISTRIBUTION, TARGET_C_PATHS
                    from tools.rust_wasi_cc import stage as stage_target_cc
                    cc_root = temporary / 'wasi-target-c'
                    target_tools = stage_target_cc(wasi_sdk, cc_root)
                    distributions[TARGET_C_DISTRIBUTION] = cc_root
                    selected_tools.update(target_tools)
                    environment.update({key: str(target_tools[name]) for key, name in TARGET_C_PATHS.items()})
                isolation = Isolation(temporary, selected_tools, distributions, **probe_deadline)
                environment_guard = RustEnvironment(environment, isolation)
                write_json(output / "rust-compiler-inputs.json", isolation.receipt)
                if verified.lock["executableInputs"]:
                    stage = "executable-input-approval"
                    executable_recipe = digest(canonical({"recipe": digest(recipe_inputs), "sourceSnapshot": digest(source_inputs)}))
                    requested = execution_request(verified, isolation, executable_recipe)
                    write_json(output / "executable-input-approval-request.json", {
                        "formatVersion": 1, "identity": digest(canonical(requested)), "specification": requested})
                    if executable_approval is None:
                        raise ValueError("captured Cargo build scripts/macros require the exact retained executable-input approval identity")
                    approval = approve_execution(verified, isolation, executable_recipe, executable_approval)
                from tools.rust_standard_entropy_profile import verify_capture
                verify_capture(verified, runtime_profile)
                if standard.has_threads(runtime_profile) or any(
                        'runtimeAtomicLoops' in item['selection'] for item in verified.lock['transformations']):
                    from tools import rust_atomic_loops
                    rust_atomic_loops.verify(verified, standard.has_threads(runtime_profile))
                if standard.has_threads(runtime_profile):
                    from tools.rust_standard_thread_capture import verify_capture as verify_thread_capture
                    verify_thread_capture(verified, runtime_profile)
                    if uses_timers and prepared_runtime.value.get('standardTimerSource') != timer.PROFILE:
                        raise ValueError('captured futures-timer requires a standard runtime prepared with --threads --timers')
                closure = prepare(observed.dependency_root, work, output, "rust", execution_approval=approval)
                adapted_manifest, cargo_inputs = configure_application(closure, work, Path(environment["CARGO_HOME"]))
                isolation.protect_inputs(work)
                write_json(output / "cargo-inputs.json", cargo_inputs)
            stage = "bindings"
            version = commands.run("bindgen-version", paths["wit-bindgen"], "--version").decode().strip().split()
            if version != ["wit-bindgen-cli", binding_generator_version(pins["toolchain"])]:
                raise ValueError("wit-bindgen CLI does not match the project pin")
            binding_digest = binding_check(work, pins, commands, paths["wit-bindgen"])
            export_inputs = None
            if (direct_exports_only and runtime_profile == standard.DEFAULT and closure is None
                    and offline and rust_bin is not None and executable_approval is None):
                from tools import rust_direct_bindings
                export_inputs = rust_direct_bindings.prepare(work, files, pins, commands, paths["wit-bindgen"])
            stage = "compile"
            diagnostics = ["--message-format=json"] if packager is None or uses_timers else []
            compile_arguments = ["rustc", "--locked", "--release", "--lib", "--target", target, *diagnostics]
            mir_output = temporary / 'compiler-edge.mir'
            if prepared_runtime is not None:
                prepared_runtime.check()
                if direct_exports is not None:
                    linked_runtime.check()
                compile_arguments.extend(linked_runtime.arguments(source_root=work)
                    if standard.has_threads(runtime_profile) else linked_runtime.arguments())
            if closure is not None:
                selection = closure.lock["selection"]
                if selection.get("features"):
                    compile_arguments.extend(["--features", ",".join(selection["features"])])
                if selection.get("allFeatures"):
                    compile_arguments.append("--all-features")
                if selection.get("noDefaultFeatures"):
                    compile_arguments.append("--no-default-features")
                compile_arguments.extend(['--', '--emit=mir=' + str(mir_output) + ',link'])
                cargo_output = environment_guard.compile(commands, paths["cargo"], compile_arguments, work)
                if approval is not None:
                    output_guard = RustExecutableOutputs(temporary / 'target', output, approval.identity, target)
            else:
                compile_arguments.extend(['--', '--emit=mir=' + str(mir_output) + ',link'])
                commands.run("compile", paths["cargo"], *compile_arguments)
            if compiler_edges.queries:
                try:
                    raw_mir = read_file(mir_output, 4 * 1024 * 1024)
                    for source in sorted({row['source'] for row in compiler_edges.queries}):
                        compiler_edges.retain_unit(source, raw_mir)
                except (OSError, ValueError):
                    for query in compiler_edges.queries: compiler_edges.failed(query['id'])
            if prepared_runtime is not None:
                prepared_runtime.check()
            module = temporary / "target" / target / "release" / (project["name"].replace("-", "_") + ".wasm")
            if uses_timers:
                from tools import rust_timer_object_origin
                rust_timer_object_origin.record(output, module, prepared_runtime, verified, cargo_output,
                                              work, temporary / 'target')
            stage = "component"
            if direct_exports is not None:
                try:
                    rust_owned_direct_async.verify_core(module, direct_exports)
                except ValueError as failure:
                    try:
                        raw = retain_raw_core(module, output, digest(source_inputs))
                        if isinstance(failure, rust_owned_direct_async.WorkerRequired):
                            write_json(output / 'rust-direct-async-required-operations.json',
                                       {'originalCore': digest(raw), 'operations': failure.operations})
                    except (OSError, ValueError):
                        pass  # The original compiler refusal takes precedence.
                    raise
            elif standard.has_threads(runtime_profile):
                from tools import rust_owned_thread_component
                thread_component = rust_owned_thread_component.select_linked(
                    prepared_runtime, paths['rustc'], module, output, digest(source_inputs),
                    digest(verified.lock_bytes) if verified is not None else None,
                    commands=commands, contracts=paths['contracts-tool'], worker_http=prepared_http is not None)
            if socket_runtime is not None:
                stage = 'standard-wasi-socket-composition'
                socket_runtime.compose(module, output)
            elif thread_component is not None:
                thread_component.componentize(commands, paths['wasm-tools'])
            else:
                componentize(commands, paths["wasm-tools"], module, output, digest(source_inputs))
            features = "cm-async,cm-async-stackful,cm-more-async-builtins"
            if thread_component is not None:
                features += ",cm-threading"
            commands.run("validate", paths["wasm-tools"], "validate", output / "component.wasm", "--features", features)
            component = read_file(output / "component.wasm", 64 * 1024 * 1024)
            stage = "contracts"
            if direct_exports is not None:
                rust_owned_direct_async.verify_component(commands, paths['wasm-tools'], output / 'component.wasm', direct_exports)
            packaged_files = (thread_component.project_wit(commands, paths['wasm-tools'], work, files, project['world'])
                              if thread_component is not None and not thread_component.worker_http else files)
            if direct_exports is not None:
                packaged_surface, surface = original_contracts, original_surface
            else:
                packaged_surface = temporary / 'packaged-contracts'
                surface = compile_contracts(commands, paths['contracts-tool'], packaged_files, project['world'], packaged_surface)
            if prepared_http is not None:
                from tools.rust_wasi_http_compose import compose as compose_http
                stage = 'standard-http-runtime-composition'
                compose_http(commands, paths, output/'component.wasm', surface, prepared_http,
                    work, isolation=isolation, environment_guard=environment_guard,
                    **({'worker_http': True} if thread_component is not None else {}))
                if thread_component is not None:
                    thread_component.bind_http(commands)
                    packaged_files = thread_component.project_wit(commands, paths['wasm-tools'], work, files, project['world'])
                    packaged_surface = temporary / 'worker-http-contracts'
                    surface = compile_contracts(commands, paths['contracts-tool'], packaged_files, project['world'], packaged_surface)
                component = read_file(output/'component.wasm', 64*1024*1024)
            if thread_component is not None:
                # Check the final bytes after every optional composition.
                thread_component.verify_final(component, surface)
            for name in ('contracts.json', 'wit-lock.json', 'surface.json'):
                (output / name).write_bytes(read_file(packaged_surface / name))
            if standard.has_entropy(runtime_profile) and 'latent:random/random@0.1.0' not in surface['imports']:
                raise ValueError('standard entropy requires explicit original-world RANDOM declaration')
            if standard.has_tcp(runtime_profile):
                from tools.rust_standard_tcp import CAPABILITY, NAMED, NONBLOCKING
                if runtime_profile == standard.TCP_NAMED and NAMED not in surface['imports']:
                    raise ValueError('standard named TCP requires the explicit address declaration')
                if runtime_profile != standard.TCP and NONBLOCKING not in surface['imports']:
                    raise ValueError('standard nonblocking TCP requires the explicit companion declaration')
                if CAPABILITY not in surface['imports']:
                    raise ValueError('standard TCP requires an explicit network streams declaration')
            if standard.has_logging(runtime_profile) and standard.LOG not in surface['imports']:
                raise ValueError('standard logging requires explicit original-world LOG declaration')
            native_threads = thread_component is not None
            recipe_inputs = guest_compatibility_build.capture_host_recipe(
                output, recipe_files, recipe_inputs, surface, authenticated_native_threads=native_threads)
            stage = "compatibility"
            guest_compatibility_build.inspect(commands, paths["wasm-tools"], output, surface,
                host_abi_profile=guest_compatibility_build.declared_host_abi(
                    surface, authenticated_native_threads=native_threads))
            package_inputs(output, project, surface, packaged_files, component,
                **({'threading_model': 'cooperative', 'additional_assets': thread_component.assets()}
                   if thread_component is not None else {}))
            if packager is not None:
                stage = "package"
                commands.run("package", paths["packager"], "build", output / "package-source.json", output, output / "package", *packaging_arguments(files))
                commands.run("inspect", paths["packager"], "inspect", output / "package", *packaging_arguments(files))
            stage = "recheck"
            captured_files = snapshot(work, exclude=("dependencies", "application-vendor"))
            if adapted_manifest is not None:
                if captured_files.get("Cargo.toml") != adapted_manifest:
                    raise ValueError("selected Cargo manifest changed during compilation")
                captured_files["Cargo.toml"] = files["Cargo.toml"]
                closure.check_unchanged()
                isolation.check_unchanged()
                environment_guard.check_unchanged(commands.environment)
                if output_guard is not None:
                    output_guard.check_unchanged()
            if export_inputs is not None:
                export_materials = rust_direct_bindings.recheck(captured_files, files, export_inputs)
            observed.check_unchanged()
            if captured_files != files:
                raise ValueError("project changed during the observed build")
            if (host_projection_inputs() != host_projection
                    or inventory({name: read_file(ROOT / name) for name in recipe_files}) != recipe_inputs):
                raise ValueError("authoring recipe changed during the build")
            for material in materials:
                if file_identity(paths[material["name"]], material["name"]) != material:
                    raise ValueError("tool binary changed during the build")
            if export_inputs is not None:
                materials.extend(export_materials)
            if prepared_runtime is not None:
                prepared_runtime.check()
                if thread_component is not None:
                    thread_component.check()
                if direct_exports is not None:
                    linked_runtime.check()
                    member_inputs = linked_runtime.material()
                    (output / 'rust-single-root-member.json').write_bytes(member_inputs)
                    materials.append({'name': 'rust-single-root-member', 'digest': digest(member_inputs),
                                      'size': len(member_inputs)})
                standard_inputs = prepared_runtime.material()
                (output / 'rust-standard-runtime.json').write_bytes(standard_inputs)
                materials.append({'name': 'rust-standard-runtime', 'digest': digest(standard_inputs), 'size': len(standard_inputs)})
                if thread_component is not None:
                    materials.extend(thread_component.materials())
            if socket_runtime is not None:
                socket_runtime.check()
                for key, name in (('component', 'rust-wasi-socket-provider'), ('composer', 'rust-wasi-socket-composer')):
                    materials.append({**socket_runtime.receipt[key], 'name': name})
                data = read_file(output / 'rust-wasi-socket-composition.json')
                materials.append({'name': 'rust-wasi-socket-composition', 'digest': digest(data), 'size': len(data)})
            if prepared_http is not None:
                prepared_http.check()
                for name in ('rust-http-runtime.json', 'rust-http-composition.json',
                        'rust-http-root-source.json', 'rust-http-composition.wac'):
                    data = read_file(output/name, 4*1024*1024)
                    materials.append({'name': name.removesuffix('.json'), 'digest': digest(data), 'size': len(data)})
            package_files = {"package-source.json": read_file(output / "package-source.json")}
            for layer in read_json(output / "package-source.json")["layers"]:
                package_files[layer["source"]] = read_file(output / layer["source"], 64 * 1024 * 1024)
            package_inventory = inventory(package_files)
            (output / "package-inputs.json").write_bytes(package_inventory)
            materials.extend({"name": name, "digest": digest(data), "size": len(data)} for name, data in (
                ("source-snapshot", source_inputs), ("build-recipe", recipe_inputs), ("package-inputs", package_inventory),
                ("toolchain-config", files["rust-toolchain.toml"]), ("dependency-lock", files["Cargo.lock"])))
            if closure is not None:
                for name in ("application-dependencies.json", "cargo-inputs.json", "rust-compiler-inputs.json"):
                    data = read_file(output / name, 8 * 1024 * 1024)
                    materials.append({"name": name.removesuffix(".json"), "digest": digest(data), "size": len(data)})
                if approval is not None:
                    for name in ("executable-input-approval-request.json", "executable-input-outputs.json"):
                        data = read_file(output / name, 8 * 1024 * 1024)
                        materials.append({"name": name.removesuffix(".json"), "digest": digest(data), "size": len(data)})
            materials.append(guest_compiler_capture.finish(compiler_edges, output, files, component,
                recipe_inputs, next(row['digest'] for row in materials if row['name'] == 'rustc')))
            materials.append(guest_runtime_receipts.emit(output, 'rust', runtime_profile, files,
                source_inputs, component, materials, graph=closure.lock if closure is not None else None,
                binding_digest=binding_digest, configuration={"profile": runtime_profile, "world": project['world'],
                    "target": target, "selection": closure.lock['selection'] if closure is not None else {}}))
            finished = int(time.time())
            if finished < started or time.monotonic() - start > 900 or finished - started > 900:
                raise ValueError("build clock or overall deadline invalid")
            build_type = BUILD_TYPE
            if socket_runtime is not None:
                build_type = socket_runtime.build_type
            observation = {"formatVersion": 1, "buildType": build_type,
                "source": {"repository": repository, "revision": digest(source_inputs)[7:],
                           "snapshotDigest": digest(source_inputs), "repositoryTrust": "operator-asserted", "capture": "explicit-input-files"},
                "componentDigest": digest(component), "componentSize": len(component), "materials": sorted(materials, key=lambda item: item["name"]),
                "parameters": {"cargoPackage": project["name"], "manifestPath": "Cargo.toml", "crateType": "cdylib", "target": target,
                               "profile": "release", "locked": True, "incremental": False},
                "startedAt": started, "finishedAt": finished, "reproducibility": "not-checked", "hermetic": False,
                "dependencyCompleteness": "declared-inputs-incomplete"}
            write_json(output / "build-observation.json", observation)
            guest_compatibility_context_build.finish(output, files, source_inputs, component, materials)
            write_json(output / "BUILD-COMPLETE.json", {"formatVersion": 1, "observationDigest": digest(read_file(output / "build-observation.json")),
                "packageAssembled": packager is not None,
                "sourceDigest": digest(source_inputs), "componentDigest": digest(component), "sdkBindingDigest": binding_digest,
                "buildSeconds": round(time.monotonic() - start, 6), "commands": commands.records})
        return output
    except BaseException as error:
        write_json(output / "BUILD-FAILED.json", {"formatVersion": 1, "stage": stage,
                   "reason": str(error) if isinstance(error, (ValueError, BuildProcessError)) else type(error).__name__,
                   "commands": commands.records if commands else []})
        guest_compatibility_build.failure_report(output, "rust", stage,
            cause=error if standard.has_threads(runtime_profile) else None)
        raise
