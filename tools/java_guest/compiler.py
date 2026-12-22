"""Compile actual Java sources using the current maintained TeaVM C backend."""
from __future__ import annotations
import json
import importlib.util
import hashlib
import math
import os
from pathlib import Path
import re
import shutil
import sys
import time
import tomllib

from tools.build_observation import build_environment, file_identity
from tools.build_process import BuildProcessError, run_bounded_result, run_bounded_input_result
from tools.java_guest.bindings import generate
from tools.java_guest.surface import surface as wit_surface, matches as matching_wit_surface
from tools.java_guest.sdk import install as install_sdk
from tools.java_guest import analysis_classes, c_failure_context, coroutine_patch, reachability
from tools.rust_capsule_project import ROOT, canonical, digest, inventory, read_file, snapshot, write_json
from tools.stage_runtime_wit import copy_wit_tree, dependencies


def source_module(path: Path):
    """Load this captured SDK helper, never a prior project's module cache.

    Use the standard file loader, with bytecode writes disabled, for an explicit
    captured path. Legacy diagnostic helpers may adjust sys.path; isolate it.
    """
    read_file(path)  # Bound and reject nonregular source before importing it.
    spec = importlib.util.spec_from_file_location("lsf_java_captured_" + path.stem, path)
    if spec is None or spec.loader is None: raise ValueError("invalid captured Java helper module")
    module = importlib.util.module_from_spec(spec)
    search, bytecode = list(sys.path), sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = search
        sys.dont_write_bytecode = bytecode
    return module


MEBIBYTE = 1024 * 1024
DEFAULT_HEAP_BYTES = 4 * MEBIBYTE
MAX_LINEAR_MEMORY = 64 * MEBIBYTE


def heap_mebibytes(value: int) -> int:
    if type(value) is not int or not MEBIBYTE <= value <= MAX_LINEAR_MEMORY or value % MEBIBYTE:
        raise ValueError("TeaVM managedHeapBytes must be a whole MiB between 1 and 64 MiB")
    return value // MEBIBYTE


def sdk_snapshot(root: Path) -> dict:
    # Exact production compiler inputs; never capture local feasibility build
    # output, Gradle caches, Python bytecode, or unreferenced diagnostic sources.
    files = {name: read_file(root / name) for name in (
        "compiler.gradle", "bindings.lock.json", "feasibility/settings.gradle", "feasibility/dependencies.lock.json",
        "feasibility/gradle/verification-metadata.xml", "feasibility/platform.c",
        "feasibility/closed-runtime.wat", "tools/feasibility.py", "tools/dependencies.py",
        "tools/teavm_platform.py", "tools/capture.py")}
    for folder in ("runtime", "templates", "wit", "fibers", "server", "resources", "processors", "facilities"):
        if folder in ("fibers", "server", "resources", "processors") and not (root / folder).is_dir(): continue
        files.update({folder + "/" + name: data for name, data in snapshot(root / folder).items()})
    if (root / "client").exists():
        files.update({"client/" + name: data for name, data in snapshot(root / "client").items()})
    if (root / "socket").is_dir():
        files.update({"socket/" + name: data for name, data in snapshot(root / "socket").items()})
    return dict(sorted(files.items()))


def stage_sdk_service(target: Path, name: str, data: bytes) -> None:
    """Merge explicit trusted SDK extensions without replacing another profile."""
    if (not name.startswith("META-INF/services/org.teavm.") or len(data) > 16384
            or target.is_symlink()):
        raise ValueError("invalid Java SDK compiler service")
    def entries(raw: bytes) -> list[str]:
        providers = []
        for line in raw.decode("utf-8").splitlines():
            provider = line.split("#", 1)[0].strip()
            if not provider: continue
            if (len(providers) >= 128 or not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*(?:\.[A-Za-z_$][A-Za-z0-9_$]*)+", provider)
                    or provider in providers):
                raise ValueError("invalid Java SDK compiler service provider")
            providers.append(provider)
        if not providers: raise ValueError("empty Java SDK compiler service")
        return providers
    previous = entries(read_file(target, 16384)) if target.exists() else []
    selected = entries(data)
    if set(previous) & set(selected): raise ValueError("duplicate Java SDK compiler service provider")
    providers = [*previous, *selected]
    payload = ("\n".join(providers) + "\n").encode("utf-8")
    if len(providers) > 128 or len(payload) > 16384:
        raise ValueError("Java SDK compiler service merge limit")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)


def tool_inventory(roots: dict[str, Path]) -> bytes:
    files, total = {}, 0
    for label, root in sorted(roots.items()):
        root = root.resolve(strict=True)
        for path in sorted(root.rglob("*")):
            if path.is_symlink() and path.is_dir(): raise ValueError("compiler directory symlinks are unsupported")
            if path.is_dir(): continue
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(root): raise ValueError("compiler input escapes its pinned distribution")
            name = label + "/" + path.relative_to(root).as_posix()
            item = (file_identity(resolved, name) if resolved.stat().st_size else
                    {"name": name, "digest": digest(b""), "size": 0})
            if path.is_symlink(): item["link"] = resolved.relative_to(root).as_posix()
            total += item["size"]
            if len(files) >= 32768 or total > 2 * 1024**3: raise ValueError("compiler closure exceeds its bound")
            files[name] = item
    return canonical(files)


def read_only_dependency_cache(path: Path) -> Path:
    """Select the completed pinned module cache without copying its artifacts.

    Gradle 9.1 reads this cache through GRADLE_RO_DEP_CACHE and keeps every lock,
    transformation and update in this compiler's private Gradle user home.
    """
    if path.name != "modules-2" or path.is_symlink():
        raise ValueError("invalid read-only Gradle module cache")
    path = path.resolve(strict=True)
    if not all((path / name).is_dir() and not (path / name).is_symlink()
               for name in ("files-2.1", "metadata-2.107")):
        raise ValueError("incomplete pinned read-only Gradle module cache")
    tool_inventory({"gradle-cache": path})
    return path


class Compiler:
    compiler_methods = False

    def _wasi_compiler_version(self) -> str:
        """Preserve official SDK29 and admit only a fully promoted fixed cohort."""
        self.wasi_compiler_profile = None
        if (self.wasi_sdk / "VERSION").read_text().splitlines() != [
            "29.0", "wasi-libc: ac020b86fd44", "llvm: 222fc11f2b8f", "llvm-version: 21.1.4", "config: f992bcc08219"]:
            from tools.java_guest.compiler_profile import admit
            selected = admit(self.wasi_sdk)
            if selected is not None:
                version, self.wasi_compiler_profile = selected
                return version
            raise ValueError("unreviewed WASI-SDK Java compiler")
        return "21.1.4-wasi-sdk"

    def __init__(self, directory: Path, wasi_sdk: Path, *, gradle="gradle", sdk: Path | None = None,
                 platform: Path | None = None, config: dict | None = None, timeout=900,
                 offline_cache: Path | None = None, read_only_cache: Path | None = None,
                 compiler_methods: bool = False, _deadline: float | None = None):
        if _deadline is not None and (type(_deadline) not in (int, float) or not math.isfinite(_deadline)
                                     or _deadline <= time.monotonic() + 5):
            raise ValueError('Java-build-original-owner-deadline')
        self._parent_deadline = _deadline
        if type(compiler_methods) is not bool:
            raise ValueError('Java compiler method observations require an explicit boolean')
        self.compiler_methods = compiler_methods
        self.private_cache = offline_cache is not None
        if offline_cache is not None and read_only_cache is not None:
            raise ValueError("Java dependency cache selections are mutually exclusive")
        selected_cache = read_only_dependency_cache(read_only_cache) if read_only_cache is not None else None
        self.directory, self.wasi_sdk = directory.resolve(), wasi_sdk.resolve()
        self.sdk = sdk or ROOT / "sdk/java-guest"
        self.platform = platform or ROOT / "wit/platform"
        self.directory.mkdir(parents=True, exist_ok=False)
        self.environment = build_environment(self.directory)
        # Native JVM launcher/agent paths must preserve non-ASCII workspace
        # names as well as Java source encoding.
        self.environment.update(LC_ALL="C.UTF-8", LANG="C.UTF-8")
        # An explicit JDK may be needed by Gradle's Java toolchain discovery.
        if "JAVA_HOME" in os.environ: self.environment["JAVA_HOME"] = os.environ["JAVA_HOME"]
        self.environment["GRADLE_USER_HOME"] = str(self.directory / "gradle-home")
        self.offline = offline_cache is not None or selected_cache is not None
        self.dependency_cache = self.directory / "gradle-home/caches/modules-2/files-2.1"
        if offline_cache is not None:
            # Only a captured, checksummed dependency cache is accepted. Gradle
            # locks and metadata updates belong to this private compilation.
            offline_cache = offline_cache.resolve(strict=True)
            tool_inventory({"gradle-cache": offline_cache})
            shutil.copytree(offline_cache, self.directory / "gradle-home/caches/modules-2")
        if selected_cache is not None:
            self.environment["GRADLE_RO_DEP_CACHE"] = str(selected_cache.parent)
            self.dependency_cache = selected_cache / "files-2.1"
        self.deadline = time.monotonic() + timeout
        if _deadline is not None:
            self.deadline = min(self.deadline, _deadline - 5)
        self.records = []
        self.wasi_compiler_profile = None
        self.retained_bytes = 0
        self.paths = {}
        self.materials = []
        self.reachability_observation = None
        config = config or tomllib.loads((ROOT / "tools/toolchain.toml").read_text())
        clang_version = self._wasi_compiler_version()
        clang_path = 'bin/clang-21' if self.wasi_compiler_profile is not None else 'bin/clang'
        verify_version = source_module(self.sdk / "tools/feasibility.py").verify_version
        for name, selected, version in [
            ("java", "java", config["sdk"]["java"]), ("gradle", gradle, config["sdk"]["gradle"]),
            ("clang", str(self.wasi_sdk / clang_path), clang_version),
            ("wit-bindgen", "wit-bindgen", config["contracts"]["wit-bindgen-cli"]),
            ("wasm-tools", "wasm-tools", config["contracts"]["wasm-tools"]),
        ]:
            located = shutil.which(selected, path=self.environment.get("PATH"))
            if not located: raise ValueError("missing Java tool: " + name)
            self.paths[name] = Path(located).resolve()
            if name == "java":
                jdk = self.paths[name].parent.parent
                selected = self.environment.get("JAVA_HOME")
                if selected is not None and Path(selected).resolve(strict=True) != jdk:
                    raise ValueError("JAVA_HOME and PATH must select the same pinned Java compiler")
                self.environment["JAVA_HOME"] = str(jdk)
            self.materials.append(file_identity(self.paths[name], name))
            log = self.run(name + "-version", name, "-version" if name == "java" else "--version")
            verify_version(name + "-version", log, version)
        self.original_sdk = sdk_snapshot(self.sdk)
        self.tool_roots = {"wasi-sdk": self.wasi_sdk, "jdk": self.paths["java"].parent.parent,
                           "gradle": self.paths["gradle"].parent.parent}
        if selected_cache is not None: self.tool_roots["gradle-cache"] = selected_cache
        self.compiler_inputs = tool_inventory(self.tool_roots)
        from tools.java_guest.lock import verify
        self.binding_digest = verify(self.run, self.sdk, self.platform, self.directory / "sdk-reference")

    def run(self, stage: str, tool: str, *arguments, cwd: Path | None = None,
            input_bytes: bytes | None = None) -> str:
        if getattr(self, '_parent_deadline', None) is not None:
            self.deadline = min(self.deadline, self._parent_deadline - 5)
        remaining = self.deadline - time.monotonic()
        if remaining <= 0: raise ValueError("Java build deadline exceeded")
        path = self.paths.get(tool, Path(tool))
        started = time.monotonic()
        argv = [str(path), *map(str, arguments)]
        exit_code = None
        failure = None
        try:
            timeout = min(remaining, 595 if getattr(self, '_parent_deadline', None) is not None else 600)
            if input_bytes is None:
                result = run_bounded_result(argv, cwd or self.directory, self.environment,
                                            timeout_seconds=timeout, max_output_bytes=4 * 1024 * 1024)
            else:
                from tools.java_guest.enum_guard import unit_limit
                result = run_bounded_input_result(argv, cwd or self.directory, self.environment,
                    timeout_seconds=timeout, max_output_bytes=4 * 1024 * 1024,
                    payload=input_bytes, max_input_bytes=unit_limit(getattr(self, '_managed_services', False)))
            exit_code = result.returncode
            log = result.stdout + b"\n" + result.stderr
            self.retained_bytes += len(log)
            if self.retained_bytes > 16 * 1024 * 1024:
                raise ValueError("Java build diagnostic retention exceeded 16 MiB")
            (self.directory / (str(len(self.records)) + "-" + stage + ".log")).write_bytes(log)
            if result.returncode:
                raise ValueError("Java compiler stage failed: " + stage + "; see retained log")
            return log.decode("utf-8")
        except BuildProcessError as error:
            failure = error.reason
            raise
        finally:
            record = {"stage": stage, "command": argv, "exitCode": exit_code,
                      "seconds": round(time.monotonic() - started, 6)}
            if input_bytes is not None:
                record['inputBytes'] = len(input_bytes)
                record['inputSha256'] = hashlib.sha256(input_bytes).hexdigest()
            if failure is not None: record["processFailure"] = failure
            self.records.append(record)
            # __init__ can fail before the caller receives the Compiler. Keep
            # each command's bounded exit/cleanup record beside its log anyway.
            write_json(self.directory / (str(len(self.records) - 1) + "-" + stage + ".command.json"), record)

    def capture_preprocessed(self, *arguments, cwd: Path | None = None) -> bytes:
        """Capture C preprocessor output as bounded source, not diagnostic log."""
        from tools.java_guest.enum_guard import unit_limit
        if getattr(self, '_parent_deadline', None) is not None:
            self.deadline = min(self.deadline, self._parent_deadline - 5)
        remaining = self.deadline - time.monotonic()
        if remaining <= 0: raise ValueError("Java build deadline exceeded")
        argv = [str(self.paths['clang']), *map(str, arguments)]
        started = time.monotonic()
        exit_code = None
        failure = None
        output = None
        try:
            result = run_bounded_result(argv, cwd or self.directory, self.environment,
                timeout_seconds=min(remaining, 595 if getattr(self, '_parent_deadline', None) is not None else 600),
                max_output_bytes=unit_limit(getattr(self, '_managed_services', False)))
            exit_code = result.returncode
            self.retained_bytes += len(result.stderr)
            if self.retained_bytes > 16 * 1024 * 1024:
                raise ValueError("Java build diagnostic retention exceeded 16 MiB")
            (self.directory / (str(len(self.records)) + "-c-preprocess.log")).write_bytes(result.stderr)
            if result.returncode:
                raise ValueError("Java compiler stage failed: c-preprocess; see retained log")
            output = result.stdout
            return output
        except BuildProcessError as error:
            failure = error.reason
            raise
        finally:
            record = {"stage": "c-preprocess", "command": argv, "exitCode": exit_code,
                      "seconds": round(time.monotonic() - started, 6)}
            if output is not None:
                record['sourceBytes'] = len(output)
                record['sourceSha256'] = hashlib.sha256(output).hexdigest()
            if failure is not None: record["processFailure"] = failure
            self.records.append(record)
            write_json(self.directory / (str(len(self.records) - 1) + "-c-preprocess.command.json"), record)

    def prepare_method_analysis(self, project, destination, origin_sources, application_source_names, *,
                                required, passive_args=None):
        """Original strict activation inputs; passive-only failures stay unknown.

        This catches expected failures of these TWO diagnostic preparatory
        commands only. The original TeaVM/C/component commands remain outside.
        No application initializer is executed by the passive metadata readers.
        """
        try:
            origins = json.loads(self.run("java-source-origins", "java",
                self.sdk / "fibers/analysis/SourceOrigins.java", origin_sources))
            if (not isinstance(origins, dict) or set(origins) != {"schemaVersion", "sources"}
                    or origins["schemaVersion"] != "lsf.java.source-origins.v1"
                    or not isinstance(origins["sources"], list)):
                raise ValueError("invalid Java source origin analysis")
            source_packages = {}
            for row in origins["sources"]:
                if (not isinstance(row, dict) or set(row) != {"source", "package"}
                        or not isinstance(row["source"], str)
                        or row["source"] not in application_source_names or row["source"] in source_packages
                        or not isinstance(row["package"], str)
                        or any(char in row["package"] for char in "/\\\x00\r\n")):
                    raise ValueError("invalid Java captured source origin")
                source_packages[row["source"]] = row["package"]
            if set(source_packages) != application_source_names:
                raise ValueError("incomplete Java captured source origins")
            write_json(destination / "source-origins.json", origins)
            if required:
                coroutine_patch.record_original_classpath(project)
            if not required and passive_args:
                self.run("java-owned-classes", "java", *passive_args, cwd=project)
            else:
                self.run("java-owned-classes", "gradle", "--no-daemon",
                         *(["--offline"] if self.offline else []), "classes", cwd=project)
            return origins, source_packages
        except BuildProcessError as error:
            if required or error.reason not in {'command-output-limit', 'command-deadline'}:
                raise  # Cancellation/cleanup/owner failures are never swallowed.
            return None
        except (ValueError, OSError):
            if required:
                raise  # The ORIGINAL activation attribution/checkpoint gate.
            return None  # No dynamic error strings or unsupported-source verdict.

    def compile(self, sources: Path, wit: Path, world: str, destination: Path, *,
                application_classpath: tuple[Path, ...] = (), application_resources: Path | None = None,
                activation_profile: bool = False, server_profile: bool = False, fiber_io_profile: bool = False,
                server_bridge: bytes | None = None, http_client_profile: bool = False,
                http_client_phase_profile: bool = False, managed_services: bool = False,
                processor_stage=None, failure_contexts: tuple[str, ...] = (),
                managed_heap_bytes: int | None = None, guest_tls: tuple[Path, bytes] | None = None) -> tuple[Path, dict]:
        self._managed_services = managed_services
        c_failure_context.selection(failure_contexts)
        if type(activation_profile) is not bool:
            raise ValueError("Java activation profile requires an explicit boolean selection")
        if activation_profile and type(self) is not Compiler:
            # The separately frozen diagnostic compiler variants authenticate
            # the original all.c command and are not qualified for sealed C.
            raise ValueError("guarded Java enum lowering is not qualified for diagnostic compiler variants")
        if type(fiber_io_profile) is not bool or fiber_io_profile and not activation_profile:
            raise ValueError("Java fiber I/O requires an explicit activation profile")
        if type(server_profile) is not bool or server_bridge is not None and not server_profile:
            raise ValueError("automatic server bridge requires an explicitly selected profile")
        if type(http_client_profile) is not bool:
            raise ValueError("Java standard HTTP requires an explicitly selected profile")
        if (type(http_client_phase_profile) is not bool
                or http_client_phase_profile and not (http_client_profile and fiber_io_profile)):
            raise ValueError("Java HTTP phase adapter requires an explicit fiber I/O profile")
        destination.mkdir(parents=True, exist_ok=False)
        staged = destination / "wit"
        copy_wit_tree(wit, staged)
        for package in dependencies(wit, self.platform): copy_wit_tree(package, staged / "deps" / package.name)
        standard_socket = None
        named_socket = False
        if activation_profile:
            declared = wit_surface(json.loads(self.run("activation-profile-wit", "wasm-tools",
                "component", "wit", staged, "--json")), world)
            required_imports = {"latent:runtime/activation@0.1.0", "latent:clock/monotonic@0.1.0"}
            if not required_imports <= set(declared["imports"]):
                raise ValueError("Java activation profile requires explicit runtime and monotonic clock WIT imports")
            if http_client_phase_profile and "latent:http/phase-timing@0.4.0" not in declared['imports']:
                raise ValueError('Java HTTP phase profile requires explicit phase-timing@0.4.0 WIT')
            if fiber_io_profile and "latent:network/streams@0.1.0" in declared["imports"]:
                interface = declared["imports"]["latent:network/streams@0.1.0"]
                encoded = json.dumps(interface, sort_keys=True, separators=(",", ":")).encode()
                if hashlib.sha256(encoded).hexdigest() != "50417c915e7177d962a6792d98dc655a1c040c779d2ab53dd4728f73f6013d70":
                    raise ValueError("Java standard Socket requires the exact outbound-stream contract")
                standard_socket = {"profile": "java-net-socket-tcp-v1", "transport": "tcp",
                    "interface": "latent:network/streams@0.1.0", "maximumTransferBytes": 16384,
                    "simultaneousOperationsPerSocket": 2, "operationsPerDirection": 1, "implicitGrant": False,
                    "streamContention": "activation-owned-monitor", "readTimeoutIncludesContention": True,
                    "stringHostConstructor": "publication-scoped-endpoint", "resolvedSocketAddress": "numeric-ipv4"}
                named_socket = "latent:network-named-ipv4/addresses@0.1.0" in declared["imports"]
                if named_socket:
                    for contract, expected in {
                        "latent:network-nonblocking/streams@0.2.0": "a8eda58383c9ff86bbc9d4c3a310f553d0e03ff394afdab76c4141e14596f491",
                        "latent:network-named-ipv4/addresses@0.1.0": "c22daf5164f9fd2d610a1e46744e8671e5355062317f52f0f1596e1d6c27d39e",
                    }.items():
                        surface = declared["imports"].get(contract)
                        if hashlib.sha256(canonical(surface)).hexdigest() != expected:
                            raise ValueError("Java named Socket requires the exact " + contract + " contract")
                    standard_socket["resolvedSocketAddress"] = "publication-scoped-named-ipv4"
        if guest_tls is not None and (standard_socket is None or
                'latent:random/random@0.1.0' not in declared['imports']):
            raise ValueError("Java guest TLS requires selected fiber TCP sockets, entropy and runtime clocks")
        binding_selection = {"activation_profile": True} if activation_profile else {}
        if fiber_io_profile: binding_selection['fiber_io_profile'] = True
        bindings = generate(self.run, staged, world, destination / "bindings", **binding_selection)
        second = generate(self.run, staged, world, destination / "bindings-check", **binding_selection)
        if second != bindings: raise ValueError("nondeterministic Java WIT bindings")
        project = destination / "project"
        project.mkdir()
        for name in ("settings.gradle", "dependencies.lock.json", "gradle/verification-metadata.xml"):
            path = project / name; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(read_file(self.sdk / "feasibility" / name))
        # Build script is owned by the SDK; applications supply Java and WIT,
        # never arbitrary Gradle plugins or unrecorded repository dependencies.
        gradle_source = read_file(self.sdk / "compiler.gradle")
        if managed_services:
            # Limit inlining before the coroutine transform. Each copied wait
            # point otherwise expands into another save/restore sequence.
            gradle_source += b"\nteavm { c { optimization = org.teavm.gradle.api.OptimizationLevel.BALANCED } }\n"
        if managed_heap_bytes is not None:
            maximum = heap_mebibytes(managed_heap_bytes)
            gradle_source += f"\nteavm {{ c {{ maxHeapSize = {maximum} }} }}\n".encode("ascii")
        (project / "build.gradle").write_bytes(gradle_source)
        # Only already captured, selected JAR bytes enter this owned file-based
        # classpath. No application repository, plugin or processor is installed.
        for index, jar in enumerate(application_classpath):
            target = project / "captured-application/jars" / f"{index:04d}.jar"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(read_file(jar, 64 * 1024 * 1024))
        if processor_stage is not None:
            for index, jar in enumerate(processor_stage[1]):
                target = project / 'captured-processor-api/jars' / f'{index:04d}.jar'
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(read_file(jar, 64 * 1024 * 1024))
        # Never let Gradle silently select or provision an unobserved JDK. This
        # generated private property file is part of this source-bound recipe.
        (project / "gradle.properties").write_text(
            "org.gradle.java.installations.auto-detect=false\n"
            "org.gradle.java.installations.auto-download=false\n"
            "org.gradle.java.installations.fromEnv=JAVA_HOME\n"
            + ("org.gradle.jvmargs=-Xmx1024m -XX:MaxMetaspaceSize=384m\n" if managed_services else ""),
            encoding="utf-8")
        java_root = project / "src/main/java"
        shutil.copytree(self.sdk / "runtime/dev", java_root / "dev")
        for folder in ('facilities/dev', 'facilities/compiler/dev'):
            for name, data in snapshot(self.sdk / folder).items():
                target = java_root / 'dev' / name
                if target.exists(): raise ValueError('Java facilities source collision')
                target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(data)
        for name, data in snapshot(self.sdk / 'facilities/services').items():
            stage_sdk_service(project / 'src/main/resources' / name, name, data)
        from tools.java_guest import facilities
        write_json(destination / 'standard-entropy-profile.json', facilities.stage(
            self.sdk, destination / 'bindings', java_root))
        write_json(destination / 'standard-logging-profile.json', facilities.stage_logging(
            self.sdk, destination / 'bindings', java_root))
        from tools.java_guest import filesystem
        filesystem_profile = filesystem.stage(self.sdk)
        write_json(destination / 'closed-filesystem-profile.json', filesystem_profile)
        with (project / 'build.gradle').open('a', encoding='utf-8') as build:
            build.write("\ndependencies { compileOnly 'org.teavm:teavm-core:0.15.0' }\n")
        resource_profile = None
        if application_resources is not None:
            from tools.java_guest import resources
            resource_profile = resources.stage(self.sdk, application_resources, project)
            write_json(destination / "resource-profile.json", resource_profile)
        for selected, profile in ((server_profile, "server"), (activation_profile, "fibers")):
            if not selected: continue
            # Both extensions are SDK-owned; application compiler services stay
            # separate. Source collisions fail instead of replacing either port.
            for folder in (profile + "/dev", profile + "/compiler/dev"):
                for name, data in snapshot(self.sdk / folder).items():
                    target = java_root / "dev" / name
                    if target.exists(): raise ValueError("Java runtime source collision")
                    target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(data)
            for name, data in snapshot(self.sdk / (profile + "/services")).items():
                target = project / "src/main/resources" / name
                stage_sdk_service(target, name, data)
        overrides = []
        coroutine_profile = None
        if fiber_io_profile:
            original = self.sdk / 'fibers/dev/latent/guest/runtime/HostCalls.java'
            replacement = self.sdk / 'fibers/io/dev/latent/guest/runtime/HostCalls.java'
            target = java_root / 'dev/latent/guest/runtime/HostCalls.java'
            if read_file(target) != read_file(original):
                raise ValueError('Java fiber I/O override must replace only the captured default SDK source')
            overrides.append({'original': original.relative_to(self.sdk).as_posix(), 'originalDigest': digest(read_file(original)),
                              'replacement': replacement.relative_to(self.sdk).as_posix(), 'replacementDigest': digest(read_file(replacement))})
            target.write_bytes(read_file(replacement))
        if activation_profile or server_profile:
            with (project / "build.gradle").open("a", encoding="utf-8") as build:
                if activation_profile:
                    build.write("dependencies { compileOnly 'org.teavm:teavm-platform:0.15.0' }\n")
        http_phase_record = None
        if http_client_profile:
            for folder in ("client/dev", "client/compiler/dev"):
                for relative, data in snapshot(self.sdk / folder).items():
                    if standard_socket is not None and relative == "latent/guest/client/net/InetSocketAddress.java":
                        continue  # The selected TCP module supplies the shared address value.
                    target = java_root / "dev" / relative
                    if target.exists(): raise ValueError("standard HTTP SDK overrides runtime source")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
            # The same selected project can contain both server and client
            # profiles. Append distinct SDK providers rather than replacing
            # either service list or accepting an application-owned plugin.
            for relative, data in snapshot(self.sdk / "client/services").items():
                stage_sdk_service(project / "src/main/resources" / relative, relative, data)
            if http_client_phase_profile:
                from tools.java_http_client import stage_phase
                http_phase_record = stage_phase(self.sdk, java_root)
                write_json(destination / 'http-phase-source-profile.json', http_phase_record)
        if standard_socket is not None:
            socket_sources = snapshot(self.sdk / "socket/dev")
            if guest_tls is not None:
                socket_sources.update(snapshot(self.sdk / "socket/tls/dev"))
            if named_socket:
                socket_sources["latent/guest/socket/HostnameLookup.java"] = read_file(self.sdk / "socket/named/HostnameLookup.java")
            for name, data in socket_sources.items():
                target = java_root / "dev" / name
                if target.exists(): raise ValueError("Java standard Socket source collision")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            policy = "META-INF/services/org.teavm.extension.spi.substitution.SubstitutionPolicy"
            providers = read_file(self.sdk / "socket/services" / policy)
            if guest_tls is not None:
                providers += b"dev.latent.guest.tls.compiler.TlsSubstitution\n"
            if not http_client_profile:
                # The HTTP client and raw TCP profiles share these JDK identities.
                for name in ("SocketTimeoutException", "SocketAddress", "Proxy"):
                    relative = Path("dev/latent/guest/client/net") / (name + ".java")
                    target = java_root / relative
                    data = read_file(self.sdk / "client" / relative)
                    if target.exists(): raise ValueError("Java socket source collision")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                    socket_sources[relative.as_posix()] = data
                providers += b"dev.latent.guest.socket.compiler.SocketTimeoutSubstitution\n"
                if not server_profile:
                    providers += b"dev.latent.guest.socket.compiler.SocketAddressSubstitution\n"
            stage_sdk_service(project / "src/main/resources" / policy, policy, providers)
            standard_socket["sourceDigest"] = digest(inventory(socket_sources))
            standard_socket["substitutionDigest"] = digest(providers)
        if managed_services:
            if not (activation_profile and guest_tls is not None and application_classpath
                    and application_resources is not None and (application_resources / "META-INF/services").is_dir()):
                raise ValueError("managed services require captured Java service providers and guest TLS")
            markers = java_root / "dev/latent/guest/runtime/ServiceMarkers.java"
            initializers = project / "service-initializers"
            if markers.exists():
                raise ValueError("Java service marker source collision")
            self.run("java-service-markers", "java", self.sdk / "fibers/analysis/ServiceAnnotations.java",
                     project / "captured-application/jars", application_resources / "META-INF/services", markers, initializers)
            standard_socket["teaVMOptimization"] = "BALANCED"
            standard_socket["serviceMarkersDigest"] = digest(read_file(markers))
            standard_socket["serviceInitializersDigest"] = digest(read_file(initializers))
        application_source_names = set()
        for path in sorted(sources.rglob("*.java")):
            if path.is_symlink(): raise ValueError("Java sources cannot be symlinks")
            target = java_root / path.relative_to(sources)
            if target.exists(): raise ValueError("application overrides Java SDK source")
            target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(read_file(path))
            application_source_names.add(path.relative_to(sources).as_posix())
        if server_bridge is not None:
            target = java_root / "dev/latent/app/Capsule.java"
            if target.exists(): raise ValueError("application overrides the automatic server invocation bridge")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(server_bridge)
        target = java_root / "dev/latent/generated/Bindings.java"
        target.parent.mkdir(parents=True); target.write_bytes(read_file(destination / "bindings/Bindings.java"))
        install_sdk(self.sdk, destination / "bindings", java_root)
        processor_profile = None
        origin_sources = sources
        if processor_stage is not None:
            from tools.java_annotation_processors import process
            processor_profile = process(self, java_root, tuple(sorted(application_source_names)),
                                        project, processor_stage, application_classpath)
            origin_sources = destination / "processed-application"
            shutil.copytree(sources, origin_sources)
            for name in processor_profile["generated"]:
                selected = origin_sources / name
                selected.parent.mkdir(parents=True, exist_ok=True)
                selected.write_bytes(read_file(java_root / name))
                application_source_names.add(name)
        from tools.java_guest.class_origin import checkpoint_index
        origins, source_packages = None, None
        primary_classes = project / "build/classes/java/main"
        diagnostic = project / "analysis-classes"
        passive_args = None
        if (self.compiler_methods and self.private_cache and not activation_profile and not server_profile
                and not managed_services and not http_client_profile and not application_classpath
                and application_resources is None and processor_stage is None and guest_tls is None):
            passive_args = analysis_classes.arguments(self.sdk, self.dependency_cache, project, diagnostic)
        if activation_profile or self.compiler_methods:
            selected_analysis = self.prepare_method_analysis(project, destination, origin_sources,
                application_source_names, required=activation_profile, passive_args=passive_args)
            if selected_analysis is not None:
                origins, source_packages = selected_analysis
        method_queries = None
        if self.compiler_methods and source_packages is not None:
            try:
                classes = diagnostic if passive_args else primary_classes
                owned_classes = set(checkpoint_index(classes, source_packages, application_classpath).decode().splitlines())
                payload, method_queries = reachability.queries(classes, application_classpath,
                                                               application_classes=owned_classes)
                query_resource = project / 'src/main/resources' / reachability.RESOURCE
                query_resource.parent.mkdir(parents=True, exist_ok=True)
                query_resource.write_bytes(payload)
            except Exception:
                pass  # Missing/overbound analysis is unknown, never a compiler gate.
        if activation_profile:
            index = checkpoint_index(project / "build/classes/java/main", source_packages, application_classpath)
            target = project / "src/main/resources/META-INF/latent/runtime-checkpoints.classes"
            target.parent.mkdir(parents=True, exist_ok=True)
            manifest = index
            if managed_services:
                # Only the owned checkpoint manifest can select managed service initialization.
                manifest = b"!managed-services-v1\n" + index
                target.with_name("service-initializers").write_bytes(read_file(initializers))
            target.write_bytes(manifest)
            write_json(destination / "runtime-profile.json", {
                "profile": "teavm-activation-fibers-io-v1" if fiber_io_profile else "teavm-activation-fibers-v1", "qualification": "pending",
                "sourceOverrides": overrides,
                "sourceOriginDigest": digest(canonical(origins)),
                "checkpointClassIndexDigest": digest(manifest), "checkpointClasses": index.decode("utf-8").splitlines(),
            })
            self._guarded_enum_compile = True
            coroutine_profile = coroutine_patch.stage(self, project, destination)
        compiler_log = c_failure_context.teavm(self, project, failure_contexts)
        if method_queries is not None:
            try:
                # The Gradle build always compiles its own classes. Only use
                # observations for that exact set of class files.
                if (not passive_args or analysis_classes.fingerprints(diagnostic)
                        == analysis_classes.fingerprints(primary_classes)):
                    self.reachability_observation = reachability.observation(compiler_log, method_queries)
            except Exception:
                pass  # An absent/interrupted projection cannot certify elimination.
        if coroutine_profile is not None:
            coroutine_profile = coroutine_patch.loaded(project, coroutine_profile, compiler=self)
            write_json(destination / 'coroutine-compiler-profile.json', coroutine_profile)
        retain = source_module(self.sdk / "tools/dependencies.py").retain
        retained = retain(self.dependency_cache, project, destination, False)
        generated = project / "build/teavm-c/c"
        adapt = source_module(self.sdk / "tools/teavm_platform.py").adapt
        adaptation = adapt(generated)
        core, component = destination / "core.wasm", destination / "component.wasm"
        enum_guard_receipt = None
        if activation_profile:
            from tools.java_guest.enum_guard import run as guarded_c_run
            tls_inputs = {}
            if guest_tls is not None:
                from tools.java_guest import tls
                obj, standard_socket["tls"] = tls.compile_client(self, destination, *guest_tls)
                tls_inputs['tls_object'] = obj
            enum_guard_receipt = guarded_c_run(self, generated, failure_contexts, destination, core, **tls_inputs)
        else:
            c_failure_context.run(self, generated, failure_contexts, "-target", "wasm32-wasip1", "-std=c11", "-O2",
                 *(["-DLSF_JAVA_ACTIVATION_PROFILE=1"] if activation_profile else []),
                 "-DLSF_TEAVM_WASM=1", "-DTEAVM_CUSTOM_LOG=1", "-mllvm", "-wasm-enable-sjlj", "-lsetjmp",
                 "-mllvm", "-wasm-use-legacy-eh=false", "-mexec-model=reactor", "-Wl,--no-entry",
                 "-Wl,--export-memory", "-Wl,-z,stack-size=65536", "-Wl,--max-memory=67108864",
                 "-include", self.sdk / "runtime/native.h",
                 "-I", destination / "bindings", "-I", self.sdk / "runtime", "-iquote", generated,
                 generated / "all.c", destination / "bindings/bridge.c", self.sdk / "feasibility/platform.c",
                 destination / "bindings/probe.c", destination / "bindings/probe_component_type.o", "-o", core)
        adapter = destination / "closed-runtime.wasm"
        self.run("closed-runtime", "wasm-tools", "component", "embed", staged, self.sdk / "feasibility/closed-runtime.wat",
                 "--world", "runtime-support", "-o", adapter)
        self.run("component-new", "wasm-tools", "component", "new", core, "--adapt", "wasi_snapshot_preview1=" + str(adapter), "-o", component)
        validation_features = ["--features", "cm-more-async-builtins"] if fiber_io_profile else []
        self.run("component-validate", "wasm-tools", "validate", *validation_features, component)
        surface = self.run("component-surface", "wasm-tools", "component", "wit", component)
        if "import wasi:" in surface: raise ValueError("ambient WASI survived the closed Java runtime")
        expected = wit_surface(json.loads(self.run("expected-wit", "wasm-tools", "component", "wit", staged, "--json")), world)
        actual = wit_surface(json.loads(self.run("compiled-wit", "wasm-tools", "component", "wit", component, "--json")))
        if not matching_wit_surface(expected, actual, phase_profile=http_client_phase_profile):
            raise ValueError("compiled Java component changed authoritative WIT semantics")
        details = {"bindings": bindings, "dependencies": retained, "platform": adaptation,
                   "semanticSurfaceDigest": digest(canonical(actual)), "closedFilesystem": filesystem_profile}
        if getattr(self, 'wasi_compiler_profile', None) is not None:
            details['wasiCompilerProfile'] = json.loads(self.wasi_compiler_profile)
        if coroutine_profile is not None:
            details['coroutineCompiler'] = coroutine_profile
        if enum_guard_receipt is not None:
            details['enumGuard'] = enum_guard_receipt
        if standard_socket is not None:
            details['standardSocket'] = standard_socket
        if http_phase_record is not None:
            details['httpPhaseAdapter'] = http_phase_record
        if resource_profile is not None:
            resources.recheck(application_resources, resource_profile)
            details["immutableResources"] = resource_profile
        if processor_profile is not None:
            details['annotationProcessors'] = processor_profile
        return component, details

    def check_unchanged(self):
        if getattr(self, 'wasi_compiler_profile', None) is not None:
            from tools.java_guest.compiler_profile import recheck
            recheck(self.wasi_compiler_profile)
        if self.original_sdk != sdk_snapshot(self.sdk): raise ValueError("Java SDK changed during build")
        if self.compiler_inputs != tool_inventory(self.tool_roots): raise ValueError("Java compiler distribution changed during build")
        for item in self.materials:
            if file_identity(self.paths[item["name"]], item["name"]) != item: raise ValueError("Java compiler changed during build")
