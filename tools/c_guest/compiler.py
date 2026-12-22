"""Pinned, bounded C-to-component compilation; never executes a guest."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import time
import tomllib

from tools.c_application_dependencies import MAX_SOURCE_UNITS
from tools.build_process import run_bounded
from tools.build_observation import build_environment, file_identity
from tools.c_guest.bindings import digest, generate
from tools.c_guest import closed_filesystem, closed_headers, standard_facilities
from tools.c_guest.language import DEFAULT as C_STANDARD, selected_standard

ROOT = Path(__file__).resolve().parents[2]
SDK = ROOT / "sdk/c-guest"
CAPABILITIES = ("blob", "callee", "events", "http", "metrics", "random", "secrets", "service", "streaming")

MAX_LINK_RESPONSE_BYTES = 1024 * 1024
MAX_DEPENDENCY_SOURCE_BYTES = 512 * 1024


def _link_response_bytes(paths: list[Path]) -> bytes:
    """Encode owned paths using the pinned Zig response-file tokenizer."""
    if not 1 <= len(paths) <= MAX_SOURCE_UNITS:
        raise ValueError("C dependency link response count exceeded")
    parts, used = [], 0
    for path in paths:
        value = str(path)
        # Zig's response iterator accepts single quotes as delimiters too;
        # reject them rather than permitting a differently tokenized object.
        if (not path.is_absolute() or "'" in value
                or any(ord(char) < 32 or ord(char) == 127 for char in value)):
            raise ValueError("invalid C dependency object response path")
        try:
            if len(value.encode('utf-8')) > 32768:
                raise ValueError("invalid C dependency object response path")
            encoded, backslashes = ['"'], 0
            for char in value:
                if char == '\\':
                    backslashes += 1
                    continue
                if char == '"':
                    encoded.append('\\' * (2 * backslashes + 1))
                else:
                    encoded.append('\\' * backslashes)
                encoded.append(char)
                backslashes = 0
            encoded.append('\\' * (2 * backslashes))
            encoded.append('"\n')
            token = ''.join(encoded).encode('utf-8')
        except UnicodeError as error:
            raise ValueError("invalid C dependency object response path") from error
        used += len(token)
        if used > MAX_LINK_RESPONSE_BYTES:
            raise ValueError("C dependency link response byte limit exceeded")
        parts.append(token)
    return b''.join(parts)


def timed_threads(profile):
    return profile in {standard_facilities.PROFILE, standard_facilities.COMBINED_PROFILE,
                       standard_facilities.FETCH_STANDARD_PROFILE, *standard_facilities.STREAM_PROFILES}


def thread_options(runtime, profile, includes, defines, *, timed, time_alias_digest):
    from tools.c_guest import threading
    includes = (*includes, runtime)
    if timed:
        previous = time_alias_digest == digest(threading.SELECT_TIME_RESPONSE)
        symbols = threading.SELECT_TIME_SYMBOLS if previous else threading.TIME_SYMBOLS
        defines = threading.linked_defines(defines, timed_clock=True,
                                           time_response=time_alias_digest is not None, time_symbols=symbols)
    else:
        defines = threading.linked_defines(defines)
    if threading.captured_rwlock_port(runtime):
        defines = threading.rwlock_defines(defines)
    if threading.captured_semaphore_port(runtime):
        defines = threading.semaphore_defines(defines)
    if threading.captured_barrier_port(runtime):
        defines = threading.barrier_defines(defines)
    ports = threading.captured_optional_ports(runtime)
    if any(value.split('=', 1)[0] == 'LSF_C_SOURCE_CHECKPOINTS' for value in defines):
        raise ValueError('c-threading-reserved-checkpoint-define')
    if profile == threading.SOURCE_CHECKPOINT_PROFILE:
        if ports.get('sourceCheckpoints') != threading.SOURCE_CHECKPOINTS:
            raise ValueError('c-source-checkpoints-require-captured-runtime-and-isolation')
        defines = (*defines, 'LSF_C_SOURCE_CHECKPOINTS=1')
    if 'intAtomics' in ports:
        if any(value.split('=', 1)[0] == 'LSF_C11_INT_ATOMICS' for value in defines):
            raise ValueError('c-threading-compiler-owned-atomic-profile')
        includes = (runtime / 'atomics', *includes)
        defines = (*defines, 'LSF_C11_INT_ATOMICS=1')
    if 'spinlock' in ports:
        defines = threading.spin_defines(defines)
    return includes, defines, ports


def target_options(standard):
    return ["-std=" + standard, "-target", "wasm32-wasi"]


def source_options(includes, embed_directories, defines):
    flags = []
    for directory in includes:
        flags.extend(["-I", str(directory)])
    flags.extend("--embed-dir=" + str(directory) for directory in embed_directories)
    flags.extend("-D" + define for define in defines)
    return flags


def threaded_flags(zig_root):
    flags = ["-matomics", "-mbulk-memory", "-pthread", "-fno-lto"]
    for family in ("wasm-wasi-musl", "generic-musl"):
        flags.extend(["-isystem", str(zig_root / "lib/libc/include" / family)])
    return flags


class Compiler:
    """One caller-owned finite build. No shell, guest execution or download."""

    reactor_flags: tuple[str, ...] = ()

    def __init__(self, temporary: Path, timeout: int = 300, *, sdk: Path = SDK,
                 platform: Path | None = ROOT / "wit/platform", config: dict | None = None,
                 commands=None, installed: dict[str, Path] | None = None,
                 threading_tool: Path | None = None):
        if not 1 <= timeout <= 900:
            raise ValueError("C build deadline must be between 1 and 900 seconds")
        temporary.mkdir(parents=True, exist_ok=True)
        self.environment = build_environment(temporary)
        caches = {"ZIG_GLOBAL_CACHE_DIR": str(temporary / "zig-global"), "ZIG_LOCAL_CACHE_DIR": str(temporary / "zig-local")}
        self.environment.update(caches)
        if commands is not None:
            commands.environment.update(caches)
        self.deadline = time.monotonic() + timeout
        self.sdk, self.platform, self.commands = sdk, platform, commands
        self.isolation = None
        self.paths: dict[str, Path] = {}
        self.materials: dict[str, dict] = {}
        self.compiler_edges = None
        self.compiler_edge_sources = {}
        config = config or tomllib.loads((ROOT / "tools/toolchain.toml").read_text())
        versions = {"zig": config["sdk"]["zig"],
                    "wit-bindgen": config["contracts"]["wit-bindgen-cli"],
                    "wasm-tools": config["contracts"]["wasm-tools"]}
        if installed is not None and set(installed) != set(versions):
            raise ValueError("explicit C compiler selection must name exactly the required tools")
        for tool, version in versions.items():
            located = shutil.which(tool, path=self.environment.get("PATH")) if installed is None else installed[tool]
            if not located:
                raise ValueError(f"missing pinned C guest tool: {tool} {version}")
            path = Path(located).resolve(strict=True)
            if installed is not None and (not Path(located).is_absolute() or Path(located).is_symlink()):
                raise ValueError("explicit C compiler paths must be absolute ordinary files")
            self.paths[tool] = path
            self.materials[tool] = file_identity(path, tool)
            actual = self.run(tool, "version" if tool == "zig" else "--version").strip()
            if version not in actual.split():
                raise ValueError(f"{tool}: expected {version}, found {actual}")
        self.closed_filesystem = closed_filesystem.prepare(self.paths['zig'], self.sdk)
        self.materials.update(self.closed_filesystem.materials)
        self.threading_inputs = {}
        self.threading_clock_inputs = {}
        self.threading_poll_inputs = {}
        self.threading_semaphore_inputs = {}
        self.threading_barrier_inputs = {}
        self.threading_time_alias_checked = False
        self.threading_time_alias = None
        self.threading_time_alias_identity = None
        self.closed_header_boundary = None
        self.closed_header_stage = None
        if threading_tool is not None:
            from tools.c_guest import threading
            if not threading_tool.is_absolute() or threading_tool.is_symlink() or not threading_tool.is_file():
                raise ValueError('c-threading-transformer-requires-owned-tool')
            self.paths['c-threading-transformer'] = threading_tool.resolve(strict=True)
            self.materials['c-threading-transformer'] = file_identity(threading_tool, 'c-threading-transformer')
            self.threading_inputs = threading.libc_inputs(self.paths['zig'])
            self.materials.update({name: file_identity(path, threading.libc_material_name(name), 32768)
                                   for name, path in self.threading_inputs.items()})

    def run(self, tool: str, *arguments: str) -> str:
        if tool == 'zig' and getattr(self, 'closed_header_boundary', None) is not None:
            self.closed_header_boundary.check_unchanged()
            if getattr(self, 'closed_header_stage', None) is not None:
                self.closed_header_stage.check_unchanged()
        response = getattr(self, 'threading_time_alias', None)
        if tool == 'zig' and response is not None and '@' + str(response) in map(str, arguments):
            from tools.c_guest import threading
            if (threading.timed_alias_response(self.sdk) != response
                    or file_identity(response, 'c-threading-time-alias-response', 256)
                    != self.threading_time_alias_identity):
                raise ValueError('c-threading-timed-symbol-response-changed')
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("C build deadline exceeded")
        if self.isolation is not None:
            cwd = self.commands.root if self.commands is not None else self.isolation.workspace
            environment = self.commands.environment if self.commands is not None else self.environment
            command = self.isolation.wrap(self.paths[tool], list(map(str, arguments)), cwd, environment)
            if self.commands is not None:
                return self.commands.run(tool, command[0], *command[1:]).decode("utf-8")
            return run_bounded(command, cwd, environment, timeout_seconds=min(remaining, 300),
                               max_output_bytes=4 * 1024 * 1024).stdout.decode("utf-8")
        if self.commands is not None:
            return self.commands.run(tool, self.paths[tool], *arguments).decode("utf-8")
        result = run_bounded((str(self.paths[tool]), *map(str, arguments)), ROOT,
                             self.environment, timeout_seconds=min(remaining, 300),
                             max_output_bytes=4 * 1024 * 1024)
        return result.stdout.decode("utf-8")

    def select_threading_barrier_inputs(self) -> None:
        from tools.c_guest import threading
        inputs = threading.barrier_libc_inputs(self.paths['zig'])
        identities = {name: file_identity(path, threading.barrier_libc_material_name(name), 32768)
                      for name, path in inputs.items()}
        if self.threading_barrier_inputs:
            if inputs != self.threading_barrier_inputs or any(
                    self.materials[name] != identity for name, identity in identities.items()):
                raise ValueError('c-threading-libc-barrier-input-changed')
        else:
            self.threading_barrier_inputs = inputs
            self.materials.update(identities)

    def select_threading_semaphore_inputs(self) -> None:
        from tools.c_guest import threading
        inputs = threading.semaphore_libc_inputs(self.paths['zig'])
        identities = {name: file_identity(path, threading.semaphore_libc_material_name(name), 32768)
                      for name, path in inputs.items()}
        if self.threading_semaphore_inputs:
            if inputs != self.threading_semaphore_inputs or any(
                    self.materials[name] != identity for name, identity in identities.items()):
                raise ValueError('c-threading-libc-semaphore-input-changed')
        else:
            self.threading_semaphore_inputs = inputs
            self.materials.update(identities)

    def select_threading_clock_inputs(self) -> None:
        from tools.c_guest import threading
        inputs = threading.clock_libc_inputs(self.paths['zig'])
        identities = {name: file_identity(path, threading.clock_libc_material_name(name), 32768)
                      for name, path in inputs.items()}
        if self.threading_clock_inputs:
            if inputs != self.threading_clock_inputs or any(
                    self.materials[name] != identity for name, identity in identities.items()):
                raise ValueError('c-threading-libc-clock-input-changed')
        else:
            self.threading_clock_inputs = inputs
            self.materials.update(identities)

        poll_inputs = threading.poll_libc_inputs(self.paths['zig'])
        poll_identities = {name: file_identity(path, threading.poll_libc_material_name(name),
                                               threading.POLL_LIBC_MAX_BYTES)
                           for name, path in poll_inputs.items()}
        if self.threading_poll_inputs:
            if poll_inputs != self.threading_poll_inputs or any(
                    self.materials[name] != identity for name, identity in poll_identities.items()):
                raise ValueError('c-threading-libc-poll-input-changed')
        else:
            self.threading_poll_inputs = poll_inputs
            self.materials.update(poll_identities)

        response = threading.timed_alias_response(self.sdk)
        identity = (file_identity(response, 'c-threading-time-alias-response', 256)
                    if response is not None else None)
        if getattr(self, 'threading_time_alias_checked', False):
            if response != self.threading_time_alias or identity != self.threading_time_alias_identity:
                raise ValueError('c-threading-timed-symbol-response-changed')
        else:
            self.threading_time_alias_checked = True
            self.threading_time_alias = response
            self.threading_time_alias_identity = identity
            if identity is not None:
                self.materials['c-threading-time-alias-response'] = identity
        if getattr(self, 'isolation', None) is not None:
            self.isolation.receipt['cTimedSourceMapping'] = {
                'mode': 'fixed-sdk-response-v1' if response is not None else 'legacy-sleep-defines',
                'response': identity, 'selectPrecisionQualified': False}

    def select_closed_header_inputs(self) -> None:
        boundary = closed_headers.prepare(self.paths['zig'], self.sdk)
        previous = getattr(self, 'closed_header_boundary', None)
        if previous is not None:
            if boundary != previous:
                raise ValueError('c-closed-headers-original-input-changed')
        else:
            self.closed_header_boundary = boundary
            self.materials.update(boundary.materials)

    def stage_closed_headers(self, destination: Path):
        if self.isolation is None or self.closed_header_boundary is None:
            raise ValueError('c-closed-headers-require-captured-isolation')
        if getattr(self, 'closed_header_stage', None) is not None:
            raise ValueError('c-closed-headers-require-fresh-stage')
        stage = self.closed_header_boundary.stage(destination / 'closed-headers')
        self.closed_header_stage = stage
        guard = self.sdk / closed_headers.GUARD
        guard_object = stage.directory / 'guard.o'
        flags = ['cc', '-std=c11', '-target', 'wasm32-wasi', '-O2', '-Wall', '-Wextra', '-Werror',
                 '-matomics', '-mbulk-memory', '-pthread', '-fno-lto', '-D_GNU_SOURCE=1',
                 '-I', str(stage.directory)]
        depfile = destination / 'closed-header-guard.d'
        self.run('zig', *flags, '-M', '-MT', 'lsf-inputs', '-MF', str(depfile), str(guard))
        observed = self.isolation.observe_inputs(depfile)
        self.run('zig', *flags, '-c', str(guard), '-o', str(guard_object))
        stage.accept_guard()
        self.isolation.protect_inputs(stage.directory)
        self.isolation.receipt['cClosedHeaderDeclarations'] = {
            'profile': closed_headers.PROFILE, 'signalOperations': 'unavailable',
            'nonlocalJumps': 'unavailable', 'guardObject': stage.guard_object,
            'signedQualification': False}
        return guard_object, observed

    def compile_private_atomics(self, destination: Path):
        source = self.sdk / 'runtime/atomics.c'
        target = destination / 'c11-atomics.o'
        # This translation unit uses Clang atomic operations on
        # private Store memory. Scheduling and TLS stay in the regular PAL.
        flags = ['cc', '-std=c11', '-target', 'wasm32-wasi', '-O2', '-Wall', '-Wextra', '-Werror',
                 '-mno-atomics', '-fno-lto']
        observed = []
        if self.isolation is not None:
            depfile = destination / 'c11-atomics.d'
            self.run('zig', *flags, '-M', '-MT', 'lsf-inputs', '-MF', str(depfile), str(source))
            observed = self.isolation.observe_inputs(depfile)
        self.run('zig', *flags, '-c', str(source), '-o', str(target))
        self.run('wasm-tools', 'validate', '--features=-threads,-memory64', str(target))
        if self.isolation is not None:
            self.isolation.receipt['c11PrivateIntAtomics'] = file_identity(target, target.name)
        return target, observed

    def select_kit_reactor(self) -> None:
        from tools.c_guest import zig_reactor
        if self.isolation is not None or self.reactor_flags:
            raise ValueError("unexpected installed C reactor selection")
        inputs, flags = zig_reactor.installed(self.paths)
        # Bind and subsequently recheck the same inputs as the rest of the
        # compiler distribution. They cannot be supplied by a project.
        materials = {name: file_identity(path, name, zig_reactor.MAXIMUM) for name, path in inputs.items()}
        self.paths.update(inputs)
        self.materials.update(materials)
        self.reactor_flags = tuple(flags)

    def check_unchanged(self) -> None:
        self.closed_filesystem.check_unchanged()
        if getattr(self, 'closed_header_boundary', None) is not None:
            self.closed_header_boundary.check_unchanged()
        if getattr(self, 'closed_header_stage', None) is not None:
            self.closed_header_stage.check_unchanged()
        if self.threading_inputs:
            from tools.c_guest import threading
            if threading.libc_inputs(self.paths['zig']) != self.threading_inputs:
                raise ValueError('c-threading-libc-input-changed')
        for name, path in self.threading_inputs.items():
            if file_identity(path, threading.libc_material_name(name), 32768) != self.materials[name]:
                raise ValueError('c-threading-libc-input-changed')
        if getattr(self, 'threading_semaphore_inputs', None):
            from tools.c_guest import threading
            if threading.semaphore_libc_inputs(self.paths['zig']) != self.threading_semaphore_inputs:
                raise ValueError('c-threading-libc-semaphore-input-changed')
            for name, path in self.threading_semaphore_inputs.items():
                if file_identity(path, threading.semaphore_libc_material_name(name), 32768) != self.materials[name]:
                    raise ValueError('c-threading-libc-semaphore-input-changed')
        if getattr(self, 'threading_barrier_inputs', None):
            from tools.c_guest import threading
            if threading.barrier_libc_inputs(self.paths['zig']) != self.threading_barrier_inputs:
                raise ValueError('c-threading-libc-barrier-input-changed')
            for name, path in self.threading_barrier_inputs.items():
                if file_identity(path, threading.barrier_libc_material_name(name), 32768) != self.materials[name]:
                    raise ValueError('c-threading-libc-barrier-input-changed')
        if getattr(self, 'threading_clock_inputs', None):
            from tools.c_guest import threading
            if threading.clock_libc_inputs(self.paths['zig']) != self.threading_clock_inputs:
                raise ValueError('c-threading-libc-clock-input-changed')
            for name, path in self.threading_clock_inputs.items():
                if file_identity(path, threading.clock_libc_material_name(name), 32768) != self.materials[name]:
                    raise ValueError('c-threading-libc-clock-input-changed')
        if getattr(self, 'threading_poll_inputs', None):
            from tools.c_guest import threading
            if threading.poll_libc_inputs(self.paths['zig']) != self.threading_poll_inputs:
                raise ValueError('c-threading-libc-poll-input-changed')
            for name, path in self.threading_poll_inputs.items():
                if file_identity(path, threading.poll_libc_material_name(name),
                                 threading.POLL_LIBC_MAX_BYTES) != self.materials[name]:
                    raise ValueError('c-threading-libc-poll-input-changed')
        if getattr(self, 'threading_time_alias_checked', False):
            from tools.c_guest import threading
            response = threading.timed_alias_response(self.sdk)
            if (response != self.threading_time_alias or
                    (response is not None and file_identity(response, 'c-threading-time-alias-response', 256)
                     != self.threading_time_alias_identity)):
                raise ValueError('c-threading-timed-symbol-response-changed')
        for name, path in self.paths.items():
            if file_identity(path, name) != self.materials[name]:
                raise ValueError("C compiler tool changed during build")
        if self.isolation is not None:
            self.isolation.check_unchanged()

    def enable_captured_isolation(self, workspace: Path) -> dict:
        from tools.captured_compiler_isolation import Isolation
        deadline = getattr(self.commands, '_parent_deadline', None)
        options = {} if deadline is None else {'_deadline': deadline}
        self.isolation = Isolation(workspace, self.paths, {"zig-compiler-and-sysroot": self.paths["zig"].parent}, **options)
        if self.commands is not None:
            self.isolation.protect_inputs(self.commands.root)
        return self.isolation.receipt

    def validate_static_libraries(self, libraries: tuple[Path, ...], destination: Path) -> None:
        """Validate every core object, including members the linker will not extract."""
        from tools.application_dependency_store import read_bytes
        from tools.c_application_dependencies import archive_members
        if len(libraries) > 32:
            raise ValueError("C static archive count exceeds 32")
        receipts = []
        for ordinal, library in enumerate(libraries):
            owned = destination / f"archive-{ordinal:04}"
            owned.mkdir(mode=0o700)
            def validate_member(name, payload):
                path = owned / name
                with path.open("xb") as output:
                    output.write(payload)
                self.run("wasm-tools", "validate", "--features=-threads,-memory64", str(path))
            members = archive_members(read_bytes(library), validator=validate_member)
            receipts.append({"digest": digest(read_bytes(library)), "members": members,
                             "validator": self.materials["wasm-tools"], "threads": False, "memory64": False})
        if self.isolation is not None:
            self.isolation.receipt["staticArchiveValidation"] = receipts

    def compile_static_archive(self, sources: tuple[Path, ...], destination: Path, *,
                               include_directories: tuple[Path, ...] = (), defines: tuple[str, ...] = ()) -> tuple[Path, dict]:
        """The finite captured source recipe; this does not execute or qualify a guest."""
        from tools.c_application_dependencies import archive_members
        from tools.application_dependency_store import read_bytes
        from tools.rust_capsule_project import inventory, snapshot
        if self.isolation is None:
            raise ValueError("C static source recipe requires captured compiler isolation")
        if not 1 <= len(sources) <= 64 or len(include_directories) > 64 or len(defines) > 64:
            raise ValueError("C static source recipe exceeds maintained limits")
        if any(path.is_symlink() or not path.is_file() or path.stat().st_size > 262144 for path in sources):
            raise ValueError("invalid or oversized C source")
        destination.mkdir(mode=0o700)
        options = ["cc", "-std=c11", "-target", "wasm32-wasi", "-O2", "-Wall", "-Wextra", "-Werror",
                   "-I", str(self.sdk / "include")]
        for directory in include_directories:
            options.extend(["-I", str(directory)])
        options.extend("-D" + value for value in defines)
        objects, observed = [], []
        for ordinal, source in enumerate(sources):
            target, depfile = destination / f"source-{ordinal:04}.o", destination / f"inputs-{ordinal:04}.d"
            self.run("zig", *options, "-M", "-MT", "lsf-inputs", "-MF", str(depfile), str(source))
            observed.extend(self.isolation.observe_inputs(depfile))
            self.run("zig", *options, "-c", str(source), "-o", str(target))
            self.run("wasm-tools", "validate", "--features=-threads,-memory64", str(target))
            objects.append(target)
        self.isolation.receipt["preprocessorInputs"] = sorted(
            {row["path"]: row for row in observed}.values(), key=lambda row: row["path"])
        archive = destination / "library.a"
        self.run("zig", "ar", "rcs", str(archive), *map(str, objects))
        profile = {"formatVersion": 1, "target": "wasm32-wasi", "compilerDigest": self.materials["zig"]["digest"],
            "compilerDistributionDigest": digest(json.dumps(self.isolation.receipt["distributions"],
                sort_keys=True, separators=(",", ":")).encode()),
            "runtimeDigest": digest(inventory(snapshot(self.sdk))), "checkpointProfile": "closed-synchronous-v1",
            "members": archive_members(read_bytes(archive))}
        self.check_unchanged()
        return archive, profile

    def compile(self, sources: list[Path], wit_source: Path, world: str,
                destination: Path, *, memory_bytes: int = 16 * 1024 * 1024,
                trap: bool = True, include_directories: tuple[Path, ...] = (),
                static_libraries: tuple[Path, ...] = (), defines: tuple[str, ...] = (),
                runtime_profile: str = standard_facilities.DEFAULT, language_standard: str = C_STANDARD,
                embed_directories: tuple[Path, ...] = (),
                dependency_sources: tuple[Path, ...] = (),
                threading_profile: str = 'single-threaded',
                header_profile: str = closed_headers.DEFAULT) -> tuple[Path, dict]:
        standard_facilities.selected_profile({'runtimeProfile': runtime_profile})
        selected_standard({'languageStandard': language_standard})
        threaded = threading_profile != 'single-threaded'
        checkpoint_sources = ()
        use_closed_headers = closed_headers.selected({'headerProfile': header_profile,
                                                       'threadingProfile': threading_profile})
        if use_closed_headers:
            if self.isolation is None:
                raise ValueError('c-closed-headers-require-captured-isolation')
            closed_headers.check_defines(defines)
            self.select_closed_header_inputs()
        if threaded:
            from tools.c_guest import threading
            threading.selected({'threadingProfile': threading_profile})
        if runtime_profile in standard_facilities.FETCH_PROFILES and not threaded:
            raise ValueError('c-libfetch-http-requires-cooperative-threading')
        if runtime_profile in standard_facilities.STREAM_PROFILES and not threaded:
            raise ValueError('c-stream-network-requires-cooperative-threading')
        if threaded and ('c-threading-transformer' not in self.paths or static_libraries):
            raise ValueError('c-threading-requires-transformer-and-no-static-archives')
        if embed_directories and (language_standard != 'c23' or len(embed_directories) > 64):
            raise ValueError('c-embed-directories-require-bounded-c23-selection')
        if not sources or len(sources) > MAX_SOURCE_UNITS:
            raise ValueError(f"C source count must be between 1 and {MAX_SOURCE_UNITS}")
        if (not isinstance(dependency_sources, tuple) or len(set(dependency_sources)) != len(dependency_sources)
                or any(path not in sources or path.resolve().is_relative_to(self.sdk.resolve())
                       for path in dependency_sources)
                or (dependency_sources and self.isolation is None)):
            raise ValueError('C dependency sources require a distinct captured non-SDK source selection')
        captured = set(dependency_sources)
        for path in sources:
            limit = MAX_DEPENDENCY_SOURCE_BYTES if path in captured else 256 * 1024
            if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
                raise ValueError("invalid or oversized C source")
        if isinstance(memory_bytes, bool) or memory_bytes < 2 * 1024 * 1024 or memory_bytes > 64 * 1024 * 1024 or memory_bytes % 65536:
            raise ValueError("C memory ceiling must be page-aligned and between 2 and 64 MiB")
        generated, lock = generate(self.run, wit_source, world, destination, self.platform,
                                   sync_core_abi=threaded)
        public = None
        time_response = None
        header_object, header_observed = None, []
        atomic_object, atomic_observed = None, []
        if use_closed_headers:
            header_object, header_observed = self.stage_closed_headers(destination)
        if threaded:
            graph = json.loads(self.run('wasm-tools', 'component', 'wit', '--json', str(destination / 'wit')))
            public = threading.public_export(graph, world)
            runtime = self.sdk / 'runtime'
            sources = [*sources, runtime / 'threads.c', runtime / 'tls-keys.c', runtime / 'template-copy.c']
            timed_clock = timed_threads(runtime_profile)
            if timed_clock:
                self.select_threading_clock_inputs()
                time_response = self.threading_time_alias
            include_directories, defines, ports = thread_options(
                runtime, threading_profile, include_directories, defines, timed=timed_clock,
                time_alias_digest=self.threading_time_alias_identity['digest'] if time_response else None)
            if 'semaphore' in ports:
                self.select_threading_semaphore_inputs()
            if 'barrier' in ports:
                self.select_threading_barrier_inputs()
            if threading_profile == threading.SOURCE_CHECKPOINT_PROFILE:
                if self.isolation is None:
                    raise ValueError('c-source-checkpoints-require-captured-runtime-and-isolation')
                # Generated bindings, libc and the SDK PAL finish their internal operations atomically.
                # All other C here comes from the authenticated application or its dependency roots.
                checkpoint_sources = tuple(path for path in sources if not path.is_relative_to(self.sdk))
            if 'intAtomics' in ports:
                atomic_object, atomic_observed = self.compile_private_atomics(destination)
        numeric_resolver = (runtime_profile in standard_facilities.STREAM_PROFILES and
                            self.sdk / 'src' / standard_facilities.RESOLVER_SOURCE in sources)
        defines = standard_facilities.compiler_defines(runtime_profile, defines, numeric_resolver=numeric_resolver,
                                                      linked_trap=threaded and trap)
        self.validate_static_libraries(static_libraries, destination)
        core, component = destination / "core.wasm", destination / "component.wasm"
        command = ["cc", *target_options(language_standard), "-O2",
                   "-Wall", "-Wextra", "-Werror", "-mexec-model=reactor",
                   "-Wl,--no-entry", "-Wl,--export-memory", "-Wl,-z,stack-size=65536",
                   f"-Wl,--max-memory={memory_bytes}", "-I", str(generated),
                   "-I", str(self.sdk / "include"), *map(str, sources)]
        if self.reactor_flags:
            if (threaded or self.isolation is not None or static_libraries or dependency_sources
                    or use_closed_headers or runtime_profile != standard_facilities.DEFAULT):
                raise ValueError("installed C reactor is limited to the closed single-threaded target")
            offset = command.index(str(sources[0]))
            command[offset:offset] = self.reactor_flags
        if atomic_object is not None:
            command.insert(command.index(str(sources[0])), str(atomic_object))
        if use_closed_headers:
            command[command.index('-I'):command.index('-I')] = ['-I', str(self.closed_header_stage.directory)]
            command.insert(command.index(str(sources[0])), str(header_object))
        if runtime_profile in standard_facilities.STREAM_PROFILES:
            command.extend(['-include', str(self.sdk / standard_facilities.STREAM_HEADER)])
        if (runtime_profile in standard_facilities.FETCH_PROFILES or
                runtime_profile in standard_facilities.STREAM_STDIO_PROFILES or
                (threaded and runtime_profile == standard_facilities.PROFILE)):
            # Exclude DWARF/name metadata from these original linked images.
            # The cooperative verifier still checks the full code and data
            # within its existing 1 MiB preimage envelope.
            command.append('-Wl,--strip-debug')
        if runtime_profile == standard_facilities.NAMED_IPV4_PROFILE:
            # Keep loops in the emitted client under the cooperative verifier's
            # instruction bound. Preserve the ordinary optimizer and inlining.
            command.append('-fno-unroll-loops')
        thread_flags = []
        if threaded:
            # The post-link template-copy body is deliberately opaque to its
            # callers; LTO could propagate its temporary refusal into them.
            thread_flags = threaded_flags(self.paths['zig'].parent)
            # One authenticated original-memory reservation: 4KiB guard,
            # 64KiB private root stack, then 64KiB canonical System stack.
            # Canonical realloc clears context slots and cannot borrow a
            # root/child frame suspended during host result lowering.
            command[command.index('-Wl,-z,stack-size=65536')] = '-Wl,-z,stack-size=135168'
            command.extend([*thread_flags, *('-Wl,--export=' + name for name in threading.EXPORTS)])
        command.extend(source_options(include_directories, embed_directories, defines))
        if time_response is not None:
            command.append('@' + str(time_response))
        command.extend(map(str, static_libraries))
        if trap:
            command.append(str(self.sdk / "src/trap.c"))
        command.extend([str(generated / "probe.c"), str(generated / "probe_component_type.o"),
                        "-o", str(core)])
        if self.isolation is not None:
            preprocessor = ["cc", *target_options(language_standard), "-I", str(generated),
                            "-I", str(self.sdk / "include")]
            if use_closed_headers:
                preprocessor[preprocessor.index('-I'):preprocessor.index('-I')] = [
                    '-I', str(self.closed_header_stage.directory)]
            if runtime_profile in standard_facilities.STREAM_PROFILES:
                preprocessor.extend(['-include', str(self.sdk / standard_facilities.STREAM_HEADER)])
            preprocessor.extend(source_options(include_directories, embed_directories, defines))
            if time_response is not None:
                preprocessor.append('@' + str(time_response))
            preprocessor.extend(thread_flags)
            selected_sources = [*sources, generated / "probe.c"]
            if trap:
                selected_sources.append(self.sdk / "src/trap.c")
            observed = [*header_observed, *atomic_observed]
            for index, source in enumerate(selected_sources):
                depfile = destination / f"inputs-{index:04}.d"
                self.run("zig", *preprocessor, "-M", "-MT", "lsf-inputs", "-MF", str(depfile), str(source))
                observed.extend(self.isolation.observe_inputs(depfile))
            self.isolation.receipt["preprocessorInputs"] = sorted(
                {row["path"]: row for row in observed}.values(), key=lambda row: row["path"])
        dependency_objects, application_objects = [], []
        application_checkpoints = tuple(path for path in checkpoint_sources if path not in captured)
        if dependency_sources or application_checkpoints:
            # Captured third-party source keeps visible warnings, without
            # imposing the SDK/application's warning-as-error policy on it.
            # Fresh objects use the same target, optimization, headers and thread ABI;
            # this does not admit opaque archives or caller-provided flags.
            link_inputs = [*(p for p in (header_object, atomic_object) if p is not None),
                           *sources, *static_libraries, generated / 'probe.c', generated / 'probe_component_type.o']
            if trap:
                link_inputs.append(self.sdk / 'src/trap.c')
            options = self.translation_options(command, link_inputs)
            if checkpoint_sources:
                options.append(threading.SOURCE_CHECKPOINT_FLAG)
            application_options = options
            dependency_options = [option for option in options if option != '-Werror']
            rows, application_rows, replacements, total = [], [], {}, 0
            object_budget = (8 if len(dependency_sources) > 256 else 4) * 1024 * 1024
            for ordinal, source in enumerate((*dependency_sources, *application_checkpoints)):
                dependency = source in captured
                target = destination / (f'dependency-{ordinal:04}.o' if dependency else f'application-{ordinal:04}.o')
                if target.exists() or target.is_symlink():
                    raise ValueError('C dependency object output must be fresh')
                flags = dependency_options if dependency else application_options
                self.run('zig', *flags, '-c', str(source), '-o', str(target))
                identity = file_identity(target, target.name, 4 * 1024 * 1024)
                total += identity['size']
                if total > object_budget:
                    raise ValueError('C dependency object byte limit exceeded')
                observed_row = {'source': file_identity(source, source.name, MAX_DEPENDENCY_SOURCE_BYTES), 'object': identity}
                replacements[str(source)] = str(target)
                if dependency:
                    rows.append(observed_row)
                    dependency_objects.append(target)
                else:
                    application_rows.append(observed_row)
                    application_objects.append(target)
            command = [replacements.get(value, value) for value in command]
            if rows:
                self.isolation.receipt['dependencyCompilation'] = {
                    'warningPolicy': 'visible-warnings-without-werror', 'objects': rows}
            if checkpoint_sources:
                self.isolation.receipt['sourceCheckpoints'] = {
                    'profile': threading.SOURCE_CHECKPOINTS, 'flag': threading.SOURCE_CHECKPOINT_FLAG,
                    'applicationObjects': application_rows, 'dependencyObjects': [row['object']['digest'] for row in rows]}
        # Preserve the global 256-argument subprocess bound. Only the new
        # larger captured-source path uses response files; existing inputs
        # retain their original direct linker argv and ordering.
        link_command, responses = command, []
        if len(dependency_objects) > 64:
            link_command, responses = self._dependency_link_responses(command, dependency_objects, destination)
            if responses:
                self.isolation.receipt['dependencyCompilation']['linkResponseFiles'] = [
                    {'digest': identity['digest'], 'size': identity['size'], 'objectOrdinals': ordinals}
                    for _path, identity, ordinals in responses]
        self.run("zig", *link_command)
        for response_path, identity, _ordinals in responses:
            if file_identity(response_path, 'c-dependency-link-response', MAX_LINK_RESPONSE_BYTES) != identity:
                raise ValueError('C dependency link response changed during compilation')
        if runtime_profile in standard_facilities.FETCH_PROFILES and self.commands is not None:
            from tools.rust_capsule_project import read_file
            payload = read_file(core, 64 * 1024 * 1024)
            observation = {'formatVersion': 1, 'size': len(payload), 'digest': digest(payload),
                           'headerHex': payload[:8].hex(),
                           'originalEnvelopeBytes': 20 + len(public.encode('utf-8')) + len(payload),
                           'maximumEnvelopeBytes': 1024 * 1024,
                           'linkerFlags': ['-Wl,--strip-debug']}
            (self.commands.output / 'c-original-core.json').write_text(
                json.dumps(observation, indent=2, sort_keys=True) + '\n', encoding='utf-8')
            (self.commands.output / 'c-original-core.wasm').write_bytes(payload)
        encoded_core = core
        if threaded:
            derived = destination / 'c-threading'
            self.run('c-threading-transformer', '--c-thread-derive-v1', str(core), public, str(derived))
            encoded_core = derived / 'derived.wasm'
        try:
            component_command = ["component", "new", str(encoded_core), "-o", str(component)]
            if runtime_profile in standard_facilities.STDIO_ADAPTER_PROFILES:
                adapter = destination / "standard-stdio-adapter.wasm"
                self.run("wasm-tools", "parse", str(self.sdk / "src/standard-stdio.wat"), "-o", str(adapter))
                component_command.extend(["--adapt", "wasi_snapshot_preview1=" + str(adapter)])
            self.run("wasm-tools", *component_command)
        except BaseException:
            if self.commands is not None:
                try:
                    from tools.rust_capsule_project import read_file
                    payload = read_file(core, 64 * 1024 * 1024)
                    if payload.startswith(b'\0asm'):
                        (self.commands.output / 'core-componentization-failed.wasm').write_bytes(payload)
                except (OSError, ValueError):
                    pass
            raise
        if threaded:
            bound = destination / 'c-threading-component.wasm'
            self.run('c-threading-transformer', threading.bind_command(threading_profile), str(core), str(component), public, str(bound))
            component = bound
            self.run('wasm-tools', 'validate', '--features', 'cm-threading,cm-async-stackful', str(component))
        else:
            self.run("wasm-tools", "validate", str(component))
        actual = self.run("wasm-tools", "component", "wit", str(component))
        if "wasi:" in actual or "wasi_snapshot_preview1" in actual:
            raise ValueError("ambient WASI is outside the C capsule authoring profile")
        if threaded:
            final = json.loads(self.run('wasm-tools', 'component', 'wit', '--json', str(component)))
            if threading.public_export(final) != public:
                raise ValueError('c-threading-final-public-contract-changed')
            lock['threadingProfile'] = threading_profile
            self.threading_result = {'originalCore': core,
                'derivedCore': destination / 'c-threading/derived.wasm',
                'unboundComponent': destination / 'component.wasm',
                'derivation': destination / 'c-threading/derivation.json',
                'publicExport': public, 'finalComponent': component}
        self.check_unchanged()
        if self.compiler_edges is not None:
            link_inputs = [*(p for p in (header_object, atomic_object) if p is not None),
                           *sources, *dependency_objects, *application_objects, *static_libraries,
                           generated / 'probe.c', generated / 'probe_component_type.o']
            if trap:
                link_inputs.append(self.sdk / 'src/trap.c')
            self.observe_compiler_edges(command, destination, link_inputs, dependency_sources=dependency_sources,
                                        checkpoint_sources=checkpoint_sources)
        return component, lock

    def _dependency_link_responses(self, command, objects, destination):
        """Replace consecutive owned-object runs in place, without reordering."""
        if not 1 <= len(objects) <= MAX_SOURCE_UNITS or self.isolation is None:
            raise ValueError('C dependency link response requires bounded owned objects')
        indexes = {}
        for ordinal, path in enumerate(objects):
            if (not path.is_absolute() or path.parent != destination
                    or path.name != f'dependency-{ordinal:04}.o' or str(path) in indexes):
                raise ValueError('C dependency link response requires bounded owned objects')
            indexes[str(path)] = ordinal
        compacted, responses, seen, used = [], [], [], 0
        index = 0
        while index < len(command):
            if command[index] not in indexes:
                compacted.append(command[index])
                index += 1
                continue
            end = index
            while end < len(command) and command[end] in indexes:
                end += 1
            run = command[index:end]
            ordinals = [indexes[value] for value in run]
            seen.extend(ordinals)
            if len(run) == 1:
                compacted.extend(run)
            else:
                payload = _link_response_bytes([Path(value) for value in run])
                used += len(payload)
                if used > MAX_LINK_RESPONSE_BYTES:
                    raise ValueError('C dependency link response byte limit exceeded')
                path = destination / f'dependency-link-{len(responses):04}.rsp'
                with path.open('xb') as output:
                    output.write(payload)
                identity = file_identity(path, 'c-dependency-link-response', MAX_LINK_RESPONSE_BYTES)
                self.isolation.protect_inputs(path)
                compacted.append('@' + str(path))
                responses.append((path, identity, ordinals))
            index = end
        if sorted(seen) != list(range(len(objects))):
            raise ValueError('C dependency link response objects changed')
        return compacted, responses

    @staticmethod
    def translation_options(original, link_inputs):
        """The original compile flags, without source/object inputs or link output."""
        paths = {str(path) for path in link_inputs}
        options, at = [], 0
        while at < len(original):
            value = str(original[at])
            if value == '-o': at += 2; continue
            if value in paths or value.startswith('-Wl,'):
                at += 1; continue
            options.append(value); at += 1
        return options

    def observe_compiler_edges(self, original, destination, link_inputs, *, dependency_sources=(), checkpoint_sources=()):
        """Passive per-TU O2 metadata under this original finite compiler owner.

        Keep each TU's original compile options and warning policy. Remove its
        link inputs/output and linker-only options; component argv is untouched.
        A missing/large/unmapped witness is unavailable, never support.
        """
        from tools.rust_capsule_project import read_file
        selected = sorted({row['source'] for row in self.compiler_edges.queries})
        options = self.translation_options(original, link_inputs)
        for index, name in enumerate(selected):
            try:
                source = self.compiler_edge_sources[name]
                unit_options = [value for value in options
                                if value != '-Werror' or source not in dependency_sources]
                if source in checkpoint_sources:
                    from tools.c_guest.threading import SOURCE_CHECKPOINT_FLAG
                    unit_options.append(SOURCE_CHECKPOINT_FLAG)
                witness = destination / ('compiler-edge-%04d.ll' % index)
                # Zig's IR-only driver adds an otherwise unused -c internally.
                # Keep that bounded warning visible without making it fatal;
                # normal component argv and every other -Werror stay unchanged.
                self.run('zig', *unit_options, '-S', '-emit-llvm',
                    '-Wno-error=unused-command-line-argument', str(source), '-o', str(witness))
                self.compiler_edges.retain_unit(name, read_file(witness, 4 * 1024 * 1024))
            except Exception:
                self.compiler_edges.fail_unit(name)
        self.check_unchanged()


def safe_output(output: Path) -> Path:
    original = output.absolute()
    if any(path.is_symlink() for path in (original, *original.parents)):
        raise ValueError("C output cannot traverse a symlink")
    output = original.resolve()
    if (output.exists() or output == ROOT or output in ROOT.parents or
            (ROOT in output.parents and ROOT / "target" not in output.parents)):
        raise ValueError("choose a new output under target or outside the repository")
    return output


def build_capabilities(compiler: Compiler, output: Path) -> dict:
    profiles = ROOT / "tools/toolchain-smoke/examples"
    actual = {path.stem for path in (SDK / "examples").glob("*.c")}
    if actual != set(CAPABILITIES) - {"blob"}:
        raise ValueError("missing or unregistered C capability example")
    observations = {}
    for name in CAPABILITIES:
        profile_path = profiles / ("guest_" + name) / "profile.json"
        profile = json.loads(profile_path.read_text())
        source = SDK / "blob.c" if name == "blob" else SDK / "examples" / (name + ".c")
        print(f"C guest compile: {name}", flush=True)
        component, lock = compiler.compile([source], profile_path.parent, profile["world"],
                                          output / name, trap=name != "blob")
        observations[name] = {"componentDigest": digest(component.read_bytes()),
                              "componentBytes": component.stat().st_size, "bindings": lock}
        print(json.dumps({"name": name, **observations[name]}), flush=True)
    return observations


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = safe_output(args.output)
    output.mkdir(parents=True)
    compiler = Compiler(output / "tmp", 900)
    build_capabilities(compiler, output)


if __name__ == "__main__":
    main()
