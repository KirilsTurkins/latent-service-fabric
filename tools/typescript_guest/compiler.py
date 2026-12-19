"""Pinned maintained TypeScript/Jco/ComponentizeJS, without ambient guest WASI."""
from __future__ import annotations
from collections.abc import Callable
from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil
from tools.rust_capsule_project import ROOT, checked_path, digest, inventory, read_file, write_json
from tools.phase3_resource_identity import inventory as tree_identity
from tools.typescript_guest.probe import semantic, projection


def declaration_aliases(source: str) -> str:
    """Repair the exact pinned Jco reserved-word .d.ts declaration gap.

    Jco 1.34.0 emits an exported alias for WIT `delete`, followed by a bare
    function declaration. TypeScript 7 requires `declare` in a .d.ts file.
    Names, parameters, return type and wire metadata remain generated inputs.
    The finite exact match makes any different generator shape fail closed.
    """
    if "export { _delete as delete };" not in source:
        return source
    # Newer Jco already emits a valid ambient declaration, optionally with
    # generated JSDoc between the alias and the declaration.
    current = re.compile(
        r"export \{ _delete as delete \};\n(?:/\*\*(?:(?!\*/)[\s\S])*\*/\n)?"
        r"declare function _delete\(transaction: Transaction, key: Uint8Array\): (?:void|Promise<void>);"
    )
    if (source.count("export { _delete as delete };") == 1 and current.search(source)
            and "/** @module Interface latent:state/key-value@0.2.0 **/" in source):
        return source
    expected = ("export { _delete as delete };\n"
                "function _delete(transaction: Transaction, key: Uint8Array): void;")
    if (source.count(expected) != 1 or
            "/** @module Interface latent:state/key-value@0.2.0 **/" not in source):
        raise ValueError("unreviewed Jco reserved declaration alias shape")
    return source.replace(expected, expected.replace("\nfunction ", "\ndeclare function "))


def discovered_host_tool(name: str, search_path: str) -> Path:
    """Bind a trusted host executable alias to its physical input bytes."""
    selected = shutil.which(name, path=search_path)
    return Path(selected).resolve(strict=True) if selected else Path('missing-' + name)


def import_identities(graph: dict, selected: str) -> list[str]:
    def identity(package, name):
        base, separator, version = graph["packages"][package]["name"].rpartition("@")
        if not separator:
            raise ValueError("TypeScript contracts require explicit package versions")
        return base + "/" + name + "@" + version
    worlds = [world for world in graph["worlds"]
              if identity(world["package"], world["name"]) == selected]
    if len(worlds) != 1:
        raise ValueError("exact selected WIT world required")
    imports = []
    for name, item in worlds[0].get("imports", {}).items():
        if set(item) != {"interface"} or not name.startswith("interface-"):
            raise ValueError("unsupported named or freestanding WIT import; use a versioned interface")
        interface = graph["interfaces"][item["interface"]["id"]]
        imports.append(identity(interface["package"], interface["name"]))
    return sorted(imports)


def native_clock_configuration(configuration: dict, profile: str, graph: dict, world: str) -> dict:
    """Relay the verified native world, separately from application JS imports."""
    from tools.typescript_guest import runtime_profile as runtime
    from tools.typescript_guest.clock_engine import CLOCK_INTERFACES
    if {'standardClockProfile', 'standardClockBackendDigest', 'nativeClockInterfaces'} & configuration.keys():
        raise ValueError('application-cannot-override-standard-clock-backend')
    selected = []
    if profile in runtime.CLOCK_PROFILES:
        imports = runtime.public_graph(graph, world)['imports']
        if not set(CLOCK_INTERFACES) <= imports.keys():
            raise ValueError('standard-clock-requires-verified-native-clock-interfaces')
        selected = list(CLOCK_INTERFACES)
    return {**configuration, 'nativeClockInterfaces': selected}


@dataclass
class TypeGenerator:
    """The application WIT projection and strict configuration shared with editors."""
    run: Callable
    wasm: Path
    node: Path
    jco: Path
    runtime_profile: str
    standard_global_provider: dict | None
    diagnostics: Path
    standard_global_types_receipt: dict | None = None

    def generate(self, work: Path, output: Path, application_world: str,
                 application_canonical: str, application_graph: dict, *,
                 application_modules=None, guest_tls=False, borrow_probe=False, packaged_files=None):
        from tools.typescript_guest import runtime_profile as runtime, borrow_probe_profile
        # The engine may add private imports. Only project the original application contract.
        binding_canonical, binding_graph, binding_world = application_canonical, application_graph, application_world
        wasm = self.wasm
        tls_decl = None
        declaration_world = binding_world
        if guest_tls:
            from tools.typescript_guest import tls_profile
            if (self.runtime_profile != runtime.IMPORT_PROFILE or borrow_probe or
                    not {'latent:random/random@0.1.0', 'latent:network/streams@0.1.0'} <=
                    runtime.public_graph(application_graph, application_world)['imports'].keys()):
                raise ValueError('TypeScript TLS requires declared random and standard streams')
            private_wit, binding_world = tls_profile.internal_world(
                work / 'wit', application_world, output / 'tls-bindings-wit', 'application')
            binding_canonical = self.run('tls-binding-wit', wasm, 'component', 'wit',
                                            private_wit, '--no-docs').decode()
            binding_graph = semantic(json.loads(self.run('tls-binding-types', wasm, 'component', 'wit',
                                                            private_wit, '--json')))
        projected = output / "stackful.wit"
        projected.write_text(binding_canonical if self.runtime_profile == runtime.IMPORT_PROFILE else re.sub(r"\basync\s+func\b", "func", binding_canonical), encoding="utf-8")
        actual = semantic(json.loads(self.run("projected-types", wasm, "component", "wit", projected, "--json")))
        if actual != (binding_graph if self.runtime_profile == runtime.IMPORT_PROFILE else projection(binding_graph)):
            raise ValueError("stackful projection changed the authoritative type graph")
        generated = work / "generated"
        # The selected engine genuinely returns ordinary Promises. Generate
        # source declarations from the original async contract; only the
        # compiler's core binding ABI uses the established projection.
        declaration_wit = work / 'wit' if self.runtime_profile in runtime.NATIVE_PROFILES else projected
        self.run("generate-types", self.node, self.jco, "types", declaration_wit, "--world-name", declaration_world, "--name", "capsule", "--out-dir", generated)
        second = output / "generated-check"
        self.run("regenerate-types", self.node, self.jco, "types", declaration_wit, "--world-name", declaration_world, "--name", "capsule", "--out-dir", second)
        # Preserve raw generated declarations separately from the reviewed
        # compiler spelling projection and compare both independent outputs.
        write_json(output / "raw-generated-bindings.json", tree_identity(generated))
        runtime_declaration = clock_declaration = None
        if self.runtime_profile in runtime.NATIVE_PROFILES:
            from tools.typescript_guest import standard_global_types
            runtime_declaration = read_file(ROOT/standard_global_types.RUNTIME)
            if self.runtime_profile in runtime.CLOCK_PROFILES:
                clock_declaration = read_file(ROOT/standard_global_types.CLOCK)
            runtime_declaration, clock_declaration, self.standard_global_types_receipt = standard_global_types.compose(
                self.standard_global_provider, runtime_declaration, clock_declaration)
            if self.standard_global_types_receipt is not None:
                write_json(output/standard_global_types.RECEIPT, self.standard_global_types_receipt)
                # Retain attempted declarations even when the strict TSC stage
                # fails. This unknown selection is never successful build proof.
                if self.diagnostics != output:
                    write_json(self.diagnostics/standard_global_types.RECEIPT, self.standard_global_types_receipt)
        for directory in (generated, second):
            for path in sorted(directory.rglob("*.d.ts")):
                original = path.read_text(encoding="utf-8")
                adapted = declaration_aliases(original)
                if adapted != original:
                    path.write_text(adapted, encoding="utf-8")
            if self.runtime_profile in runtime.NATIVE_PROFILES:
                (directory/'activation-runtime-globals.d.ts').write_bytes(runtime_declaration)
                if self.runtime_profile in runtime.CLOCK_PROFILES:
                    (directory/'clock-runtime-globals.d.ts').write_bytes(clock_declaration)
        imports = (import_identities(application_graph, application_world) if guest_tls else
                   import_identities(binding_graph, binding_world))
        if borrow_probe:
            if set(imports) != {borrow_probe_profile.ORIGINAL, borrow_probe_profile.GATE, borrow_probe_profile.DIAGNOSTIC}:
                raise ValueError('compiler-owned-borrow-probe-import-graph')
            for directory in (generated, second):
                borrow_probe_profile.declarations(directory)
        from tools.typescript_guest import fetch_profile
        from tools.typescript_guest import console_profile
        if fetch_profile.selected(self.runtime_profile, imports):
            declaration = read_file(ROOT/'sdk/typescript-guest/activation/fetch-globals.d.ts')
            if read_file(work/'vendor/lsf/sdk/typescript-guest/activation/fetch-globals.d.ts') != declaration:
                raise ValueError('captured TypeScript fetch declarations differ from the selected backend')
            for directory in (generated, second):
                (directory/'fetch-runtime-globals.d.ts').write_bytes(declaration)
        console_configuration = None
        if console_profile.selected(imports):
            declaration = read_file(ROOT/'sdk/typescript-guest/capabilities/console-globals.d.ts')
            if read_file(work/'vendor/lsf/sdk/typescript-guest/capabilities/console-globals.d.ts') != declaration:
                raise ValueError('captured TypeScript console declarations differ from the selected backend')
            if read_file(work/'vendor/lsf/wit/platform/log/package.wit') != read_file(ROOT/'wit/platform/log/package.wit'):
                raise ValueError('captured TypeScript log interface differs from the selected backend')
            standard = semantic(json.loads(self.run('standard-console-types', wasm, 'component', 'wit',
                work/'vendor/lsf/wit/platform/log', '--json')))
            console_configuration = console_profile.configuration({}, application_graph, application_world, standard)
            for directory in (generated, second):
                (directory/'console-runtime-globals.d.ts').write_bytes(declaration)
        from tools.typescript_guest import buffer_profile, crypto_profile, fs_profile, net_profile, path_profile, stream_profile, timer_promises_profile, url_profile, util_profile, zlib_profile
        buffer_declaration = read_file(ROOT/buffer_profile.DECLARATION)
        for directory in (generated, second):
            (directory/'buffer-runtime.d.ts').write_bytes(buffer_declaration)
        from tools.typescript_guest.rollup_tool import declaration as library_type
        def captured_type(path):
            source = work / 'vendor/lsf' / path
            return library_type(ROOT, path, read_file(source) if source.is_file() else None)

        net_declaration = captured_type(net_profile.DECLARATION)
        for directory in (generated, second):
            (directory/'net-runtime.d.ts').write_bytes(net_declaration)
        paths = {}
        if self.runtime_profile == runtime.IMPORT_PROFILE:
            stream_profile.declarations((generated, second), paths, ROOT, work / "vendor/lsf")
            crypto_profile.declarations((generated, second), paths, ROOT, captured_type(crypto_profile.DECLARATION))
            zlib_profile.declarations((generated, second), paths, ROOT)
            util_profile.declarations((generated, second), paths, ROOT)
            timer_promises_profile.declarations((generated, second), paths, ROOT)
            if packaged_files is not None and (work / "vendor/lsf" / fs_profile.DECLARATION).is_file():
                fs_profile.declarations((generated, second), paths, ROOT)
        path_profile.declarations((generated, second), paths, ROOT)
        url_profile.declarations((generated, second), paths, ROOT)
        if self.runtime_profile == runtime.IMPORT_PROFILE and application_modules and self.standard_global_provider is None:
            from tools.typescript_guest.rollup_tool import DECLARATIONS
            captured_types = work / 'vendor/lsf' / DECLARATIONS
            if captured_types.is_file():
                types = read_file(captured_types)
                if types != library_type(ROOT, DECLARATIONS, types):
                    raise ValueError('typescript-captured-library-types')
                for directory in (generated, second):
                    (directory / 'node-library-types.d.ts').write_bytes(types)
        if guest_tls:
            tls_decl = captured_type(tls_profile.DECLARATION)
            if read_file(work / 'vendor/lsf' / tls_profile.DECLARATION) != tls_decl:
                raise ValueError('captured TypeScript TLS declaration changed')
            for directory in (generated, second):
                (directory / 'tls-runtime.d.ts').write_bytes(tls_decl)
            paths['tls'] = paths['node:tls'] = ['./generated/tls-runtime.d.ts']
        first_identity = tree_identity(generated)
        if first_identity != tree_identity(second):
            raise ValueError("generated binding drift between identical inputs")
        for path in sorted(generated.rglob("*.d.ts")):
            match = re.search(r"@module Interface ([^ ]+)", path.read_text())
            if match:
                paths[match[1]] = ["./" + path.relative_to(work).as_posix()]
        missing = [name for name in imports if name not in paths]
        if missing:
            raise ValueError("unsupported or colliding generated WIT import identities: " + ", ".join(missing))
        paths['buffer'] = paths['node:buffer'] = ['./generated/buffer-runtime.d.ts']
        paths['net'] = paths['node:net'] = ['./generated/net-runtime.d.ts']
        # Compiler-generated wrappers use stackful calls: asynchronous host WIT
        # still suspends in Wasmtime, never a hidden JavaScript event loop.
        from tools.dev_workflow import typescript_options as checks
        options = {}
        if (work / checks.FILE).exists():
            from tools.dev_workflow.common import decode
            options = checks.verified(decode(read_file(work / checks.FILE, 65536)))
        config = {"compilerOptions": {**checks.FIXED, **options, "paths": paths},
                  "include": ["src/**/*.ts", "generated/**/*.d.ts"]}
        if application_modules is not None:
            config["compilerOptions"]["customConditions"] = application_modules["conditions"]
        write_json(work / "tsconfig.json", config)
        return Declarations(config, binding_world, imports, first_identity, console_configuration,
                            buffer_declaration, net_declaration, tls_decl)


@dataclass(frozen=True)
class Declarations:
    config: dict
    world: str
    imports: list
    identity: dict
    console: dict | None
    buffer: bytes
    net: bytes
    tls: bytes | None


class Compiler:
    def __init__(self, tools: Path, commands, expected: dict[str, bytes], *, isolated_workspace: Path | None = None,
                 runtime_profile: str = 'spidermonkey-public-sync-v1', engine: Path | None = None,
                 engine_receipt: Path | None = None, splicer: Path | None = None,
                 splicer_receipt: Path | None = None, guest_tls_tools: Path | None = None):
        from tools.typescript_guest.runtime_profile import NATIVE_PROFILES, SYNC_PROFILE, IMPORT_PROFILE, selection, validate_engine
        from tools.typescript_guest.activation_engine import engine_input_paths
        selection(runtime_profile)
        self.runtime_profile = runtime_profile
        self.application_modules = None
        self.standard_global_provider = self.standard_global_types_receipt = None
        self.engine, self.engine_original, self.engine_before = None, None, None
        self.engine_metadata = None
        self.runtime_observation = None
        self.source_splicer = self.source_splicer_metadata = self.source_splicer_original = None
        if runtime_profile == IMPORT_PROFILE:
            if splicer is None or splicer_receipt is None or isolated_workspace is None:
                raise ValueError('selected TypeScript import candidate requires actual source-bound compiler inputs')
            from tools.typescript_guest.import_profile import splicer_files, validate_splicer
            splicer, splicer_receipt = map(checked_path, (splicer, splicer_receipt))
            captured = splicer_files(splicer)
            raw = read_file(splicer_receipt,65536)
            self.source_splicer_metadata = validate_splicer(json.loads(raw),captured,ROOT)
            self.source_splicer_original = (splicer,splicer_receipt,captured,raw)
        elif splicer is not None or splicer_receipt is not None:
            raise ValueError('source-built splicer requires the explicit TypeScript import candidate')
        if runtime_profile == SYNC_PROFILE and (engine is not None or engine_receipt is not None):
            raise ValueError('native engine input requires an explicit TypeScript runtime selection')
        if runtime_profile in NATIVE_PROFILES:
            if engine is None or engine_receipt is None:
                raise ValueError('selected TypeScript Promise candidate requires actual source-bound engine inputs')
            engine, engine_receipt = map(checked_path, (engine, engine_receipt))
            core, envelope = read_file(engine, 64*1024*1024), read_file(engine_receipt, 65536)
            sdk = {name: read_file(ROOT/name) for name in engine_input_paths(runtime_profile)}
            self.engine_metadata = validate_engine(json.loads(envelope), core, sdk,
                read_file(ROOT/'wit/platform/activation-runtime/package.wit'), profile=runtime_profile)
            if runtime_profile == IMPORT_PROFILE and self.engine_metadata['compilerSplicerInputDigest'] != digest(self.source_splicer_original[3]):
                raise ValueError('typescript-engine-and-compiler-splicer-input-mismatch')
            self.engine_original = (engine, engine_receipt)
            self.engine_before = (core, envelope)
            self.engine = engine
            if isolated_workspace is not None:
                prefix = isolated_workspace/'selected-runtime-engine'
                prefix.mkdir()
                self.engine = prefix/'engine.wasm'
                self.engine.write_bytes(core)
                (prefix/'engine-input.json').write_bytes(envelope)
        self.tools, self.commands = tools.resolve(), commands
        self.isolation = None
        self.rollup = None
        self.recipe = ROOT / "tools/typescript_guest"
        self.original_tools, self.original_before = None, None
        self.expected = expected
        self.node = discovered_host_tool("node", commands.environment["PATH"])
        self.wasm = discovered_host_tool("wasm-tools", commands.environment["PATH"])
        if commands.run("node-version", self.node, "--version").strip() != b"v24.22.3":
            raise ValueError("unreviewed Node compiler host")
        if commands.run("wasm-tools-version", self.wasm, "--version").split()[:2] != [b"wasm-tools", b"1.256.0"]:
            raise ValueError("unreviewed component validator")
        if isolated_workspace is not None:
            self.original_tools, self.original_before = self.tools, self.identity()
            staged = isolated_workspace / "compiler"
            staged.mkdir()
            for name in expected:
                (staged / name).write_bytes(read_file(self.tools / name))
            for row in self.original_before["files"]:
                source, destination = self.tools / row["path"], staged / row["path"]
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
                destination.chmod(source.stat().st_mode & 0o777)
            self.tools = staged
            self.recipe = isolated_workspace / "compiler-recipe"
            self.recipe.mkdir()
            for name in ("node_immediate.mjs", "node_timer_promises.mjs", "node_timers.mjs", "node_path.mjs", "url_builtin.mjs", "node_url.mjs", "node_querystring.mjs", "url_codec.mjs",
                         "url_punycode.mjs", "node_fs.mjs", "node-inspect-3.3.6.mjs", "node_zlib.mjs", "pako-3.0.3.mjs", "node_crypto.mjs", "crypto_builtin.mjs", "crypto-sources.json",
                         "stream_builtin.mjs", "optional_builtin_imports.mjs", "optimize_optional_builtins.mjs", "stream_ticks.mjs", "byte_transforms.mjs", "stream-sources.json", "bundle.mjs", "componentize.mjs", "signed64.mjs", "resources.mjs", "source_splicer.mjs", "async_waiters.mjs", "import_cancellation.mjs", "borrow_probe.mjs", "fetch.mjs", "console.mjs", "activation_module.mjs", "entropy.mjs", "clock_app.mjs", "node_buffer.mjs", "buffer_builtin.mjs", "buffer_globals.mjs", "buffer_global_initializer.mjs", "node_net.mjs", "node_net_transport.mjs", "node_net_bindings.mjs", "net_builtin.mjs"):
                (self.recipe / name).write_bytes(read_file(ROOT / "tools/typescript_guest" / name))
            if runtime_profile == IMPORT_PROFILE:
                from tools.typescript_guest.rollup_tool import stage
                self.rollup = stage(ROOT, self.recipe / 'rollup')
        modules = self.tools / "node_modules"
        self.jco = modules / "@bytecodealliance/jco/dist/jco.js"
        self.tsc = modules / "typescript/bin/tsc"
        self.compiler = modules / "@bytecodealliance/componentize-js/src/componentize.js"
        self.esbuild = modules / "esbuild/lib/main.js"
        if self.source_splicer_original is not None:
            self.source_splicer = modules/'@bytecodealliance/componentize-js/lsf-source-splicer'
            self.source_splicer.mkdir()
            for name,data in self.source_splicer_original[2].items():
                path=self.source_splicer/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
            # A generated package-local module uses the same reviewed shim
            # closure, without a link or application-provided host module.
        package = json.loads(expected["package.json"])
        for name, version in package["dependencies"].items():
            actual = json.loads(read_file(modules / name / "package.json"))
            if actual["version"] != version:
                raise ValueError("compiler dependency pin mismatch:" + name)
        for name, data in expected.items():
            if read_file(self.tools / name) != data:
                raise ValueError("compiler lock differs from captured project")
        commands.run("prepare-compiler-adapter", self.node, self.recipe / "componentize.mjs", self.compiler,
                     *(["--source-import-adapter"] if runtime_profile == IMPORT_PROFILE else []))
        self.before = self.identity()
        if isolated_workspace is not None:
            from tools.captured_compiler_isolation import Isolation
            selected_tools = {"node": self.node, "wasm-tools": self.wasm}
            if guest_tls_tools is not None:
                from tools.typescript_guest import tls_profile
                wac = guest_tls_tools / 'bin/wac'
                tls_profile.composer_identity(wac)
                selected_tools['tls-composer'] = wac
            # Native helpers are SDK compiler inputs. Application .node files
            # are never loaded into this host Node process.
            for path in sorted((self.tools / "node_modules").rglob("*")):
                if path.is_file():
                    with path.open("rb") as source:
                        if source.read(4) == b"\x7fELF":
                            selected_tools["sdk-native/" + path.relative_to(self.tools).as_posix()] = path
            inputs = {"typescript-compiler": self.tools}
            if self.engine is not None:
                inputs['typescript-runtime-engine'] = self.engine.parent
            deadline = getattr(commands, '_parent_deadline', None)
            options = {} if deadline is None else {'_deadline': deadline}
            self.isolation = Isolation(isolated_workspace, selected_tools, inputs, **options)
            self.isolation.protect_inputs(self.recipe)

    def run(self, stage, tool, *arguments):
        if self.isolation is None:
            return self.commands.run(stage, tool, *arguments)
        if stage == 'typecheck' and self.application_modules is not None:
            return self.commands.run(stage, *self.isolation.wrap(Path(tool), [str(value) for value in arguments],
                self.commands.root, self.commands.environment, typecheck_node_modules=True))
        return self.commands.run(stage, *self.isolation.wrap(Path(tool), [str(value) for value in arguments],
                                                           self.commands.root, self.commands.environment))

    def prepare_application_modules(self, closure):
        from tools.typescript_application_dependencies import bundle_configuration
        if self.isolation is None or self.application_modules is not None:
            raise ValueError('captured-typescript-module-layout-requires-fresh-isolation')
        if closure.work.resolve(strict=True) != self.commands.root.resolve(strict=True):
            raise ValueError('captured-typescript-module-layout-project-mismatch')
        self.isolation.select_typecheck_node_modules(closure)
        self.application_modules = bundle_configuration(closure)
        from tools.typescript_guest.runtime_profile import NATIVE_PROFILES
        if self.runtime_profile in NATIVE_PROFILES:
            from tools.typescript_guest import standard_global_types
            self.standard_global_provider = standard_global_types.select(closure)

    def identity(self, tools=None):
        # npm's .bin links are launch conveniences, never compiler inputs: use
        # exact JS entrypoints above. All actual package content is hashed.
        rows = []
        from tools.build_observation import file_identity
        total = 0
        tools = tools or self.tools
        for path in sorted((tools / "node_modules").rglob("*")):
            if ".bin" in path.relative_to(tools).parts:
                continue
            if path.is_symlink():
                raise ValueError("compiler dependency symlink")
            if path.is_dir():
                continue
            row = (file_identity(path, "compiler-file") if path.stat().st_size else
                   {"digest": digest(read_file(path)), "size": 0})
            total += row["size"]
            rows.append({"path": path.relative_to(tools).as_posix(), "digest": row["digest"], "size": row["size"]})
            if len(rows) > 32768 or total > 1024 * 1024 * 1024:
                raise ValueError("compiler dependency closure limit")
        return {"files": rows, "bytes": total}

    def compile(self, work: Path, world: str, output: Path, *, application_modules: dict | None = None,
                diagnostic_profile: str | None = None, guest_tls=None, packaged_files=None):
        from tools.typescript_guest import runtime_profile as runtime
        from tools.typescript_guest import borrow_probe_profile
        borrow_probe = borrow_probe_profile.validate(diagnostic_profile, work, world,
                                                     self.runtime_profile, application_modules)
        if application_modules is not None and 'borrowProbeProfile' in application_modules:
            raise ValueError('application-cannot-select-private-borrow-probe')
        output.mkdir()
        command, wasm = self, self.wasm
        source = work / "wit"
        canonical = command.run("canonical-wit", wasm, "component", "wit", source, "--no-docs").decode()
        graph = semantic(json.loads(command.run("authoritative-types", wasm, "component", "wit", source, "--json")))
        application_graph, application_world = graph, world
        application_canonical = canonical
        if self.runtime_profile in runtime.NATIVE_PROFILES:
            selected_world = runtime.scoped_selected_world(world)
            runtime.check_application_bindings(application_graph, application_world, profile=self.runtime_profile)
            from tools.typescript_guest.activation_engine import NATIVE_SOURCES
            from tools.typescript_guest.clock_engine import CLOCK_NATIVE_SOURCES
            from tools.typescript_guest.import_engine import NATIVE_IMPORT_SOURCES
            selected_native = NATIVE_SOURCES + (CLOCK_NATIVE_SOURCES if self.runtime_profile in runtime.CLOCK_PROFILES else ()) + (NATIVE_IMPORT_SOURCES if self.runtime_profile == runtime.IMPORT_PROFILE else ())
            declarations = ('runtime-globals.d.ts',) + (('clock-globals.d.ts',) if self.runtime_profile in runtime.CLOCK_PROFILES else ())
            for name in (*selected_native, *declarations):
                path = 'sdk/typescript-guest/activation/'+name
                if read_file(work/'vendor/lsf'/path) != read_file(ROOT/path):
                    raise ValueError('captured TypeScript native runtime differs from the selected engine')
            # The actual maintained parser proves every original public type and
            # import survives. SDK runtime imports add no application authority.
            captured = work/'vendor/lsf/wit/platform/activation-runtime/package.wit'
            runtime_wit = read_file(captured)
            if runtime_wit != read_file(ROOT/'wit/platform/activation-runtime/package.wit'):
                raise ValueError('captured TypeScript activation interface differs from the selected engine')
            selected = output/'selected-wit'
            selected.mkdir()
            if self.runtime_profile in runtime.CLOCK_PROFILES:
                from tools.typescript_guest.clock_engine import derive_clock_world
                clock_wit = read_file(work/'vendor/lsf/wit/platform/clock/package.wit')
                if clock_wit != read_file(ROOT/'wit/platform/clock/package.wit'):
                    raise ValueError('captured TypeScript clock interface differs from the selected engine')
                files = derive_clock_world(canonical.encode(), graph, world, runtime_wit, clock_wit)
            else:
                files = runtime.derive_world(canonical.encode(), graph, world, runtime_wit)
            original_sources = {path.relative_to(work/'wit').as_posix(): read_file(path, 256 * 1024)
                                for path in sorted((work/'wit').rglob('*.wit'))}
            files = runtime.original_world_sources(files, original_sources)
            for name, raw in files.items():
                target = selected/name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
            activation = output/'activation-wit'
            (activation/'deps/activation').mkdir(parents=True)
            (activation/'deps/activation/package.wit').write_bytes(runtime_wit)
            (activation/'world.wit').write_text('package lsf:typescript-abi@1.0.0;\nworld abi { import latent:runtime/activation@0.1.0; }\n', encoding='utf-8')
            actual = semantic(json.loads(command.run('selected-runtime-types', wasm, 'component', 'wit', selected, '--json')))
            abi = semantic(json.loads(command.run('selected-activation-types', wasm, 'component', 'wit', activation, '--json')))
            if self.runtime_profile in runtime.CLOCK_PROFILES:
                clocks = output/'clock-wit'
                (clocks/'deps/clock').mkdir(parents=True)
                (clocks/'deps/clock/package.wit').write_bytes(clock_wit)
                (clocks/'world.wit').write_text('package lsf:clock-abi@1.0.0;\nworld abi { import latent:clock/monotonic@0.1.0; import latent:clock/wall@0.1.0; }\n',encoding='utf-8')
                clock_graph = semantic(json.loads(command.run('selected-clock-types', wasm, 'component', 'wit', clocks, '--json')))
                self.runtime_observation = runtime.check_derived_world(
                    graph, actual, abi, world, selected_world=selected_world, clock=clock_graph)
            else:
                self.runtime_observation = runtime.check_derived_world(
                    graph, actual, abi, world, selected_world=selected_world)
            self.runtime_observation['engineInput'] = self.engine_metadata
            # The full clock type comparison is reused by both profiles. Its
            # default clock-only label must not erase the explicit source-owned
            # import compiler selection validated by this constructor.
            self.runtime_observation['profile'] = self.runtime_profile
            if self.source_splicer_metadata is not None:
                self.runtime_observation['compilerSplicerInput'] = self.source_splicer_metadata
            write_json(output/'typescript-runtime-selection.json', self.runtime_observation)
            write_json(output/'selected-wit-inputs.json', {'world': selected_world, 'sources': [
                {'path': 'wit/'+name, 'content': raw.decode('utf-8')} for name, raw in sorted(files.items())]})
            source, graph, world = selected, actual, selected_world
            canonical = command.run('selected-runtime-wit', wasm, 'component', 'wit', selected, '--no-docs').decode()
        from tools.typescript_guest import (buffer_profile, crypto_profile, fetch_profile, fs_profile,
            net_profile, path_profile, stream_profile, timer_promises_profile, url_profile, util_profile, zlib_profile)
        if application_modules != self.application_modules:
            raise ValueError('captured-typescript-module-layout-not-prepared')
        if guest_tls:
            from tools.typescript_guest import tls_profile
            owned_backend = self.recipe / 'node_tls.mjs'
            if not owned_backend.exists():
                owned_backend.write_bytes(read_file(ROOT / tls_profile.BACKEND))
        generator = TypeGenerator(self.run, wasm, self.node, self.jco, self.runtime_profile,
                                  self.standard_global_provider, self.commands.output)
        declarations = generator.generate(work, output, application_world, application_canonical, application_graph,
            application_modules=application_modules, guest_tls=guest_tls, borrow_probe=borrow_probe,
            packaged_files=packaged_files)
        self.standard_global_types_receipt = generator.standard_global_types_receipt
        generated, second = work / "generated", output / "generated-check"
        projected, binding_world = output / "stackful.wit", declarations.world
        imports = declarations.imports
        allowed = output / "imports.json"
        write_json(allowed, imports)
        bundle = output / "application.mjs"
        bundle_configuration = output / "bundle-configuration.json"
        configured = fetch_profile.bundle_configuration(application_modules or {}, self.runtime_profile, imports)
        configured = native_clock_configuration(configured, self.runtime_profile, graph, world)
        if {'standardConsoleProfile', 'activationExports'} & configured.keys():
            raise ValueError('application-cannot-override-standard-console-backend')
        from tools.typescript_guest import entropy_profile
        standard_random = None
        if entropy_profile.selected(imports):
            contract = output / 'standard-random-wit'
            (contract / 'deps/random').mkdir(parents=True)
            raw = read_file(work / 'vendor/lsf/wit/platform/random/package.wit')
            if raw != read_file(ROOT / 'wit/platform/random/package.wit'):
                raise ValueError('captured TypeScript random interface differs from the maintained profile')
            (contract / 'deps/random/package.wit').write_bytes(raw)
            (contract / 'world.wit').write_bytes(b'package lsf:typescript-random-abi@1.0.0;\nworld abi { import latent:random/random@0.1.0; }\n')
            standard_random = semantic(json.loads(command.run('standard-random-types', wasm,
                                                              'component', 'wit', contract, '--json')))
        entropy_configuration = entropy_profile.configuration(
            {**configured, **(declarations.console or {})}, application_graph, application_world, standard_random)
        standard_net = None
        if self.runtime_profile == runtime.IMPORT_PROFILE and net_profile.INTERFACE in runtime.public_graph(application_graph, application_world)['imports']:
            if read_file(work/'vendor/lsf'/net_profile.WIT) != read_file(ROOT/net_profile.WIT):
                raise ValueError('captured TypeScript stream interface differs from the maintained profile')
            standard_net = semantic(json.loads(command.run('standard-net-types', wasm, 'component', 'wit',
                work/'vendor/lsf/wit/platform/network', '--json')))
        entropy_configuration = net_profile.configuration(entropy_configuration, application_graph, application_world,
            standard_net, runtime_profile=self.runtime_profile)
        if 'standardNetProfile' in entropy_configuration:
            entropy_configuration['standardNetIdentities'] = net_profile.identities(ROOT, declarations.net)
        if 'standardTlsProfile' in entropy_configuration:
            raise ValueError('application-cannot-override-standard-tls-backend')
        if guest_tls:
            entropy_configuration['standardTlsProfile'] = tls_profile.PROFILE
        if borrow_probe:
            entropy_configuration['borrowProbeProfile'] = borrow_probe_profile.PROFILE
        if 'standardFsResources' in entropy_configuration:
            raise ValueError('application-cannot-override-packaged-fs')
        fs_selection = None
        if packaged_files is not None:
            fs_selection = fs_profile.install(packaged_files, output)
            entropy_configuration['standardFsResources'] = fs_selection
        write_json(bundle_configuration, entropy_configuration)
        if self.isolation is not None:
            self.isolation.protect_inputs(work)
        command.run("bundle", self.node, self.recipe / "bundle.mjs", self.esbuild,
                    work, work / "src/main.ts", bundle, allowed, bundle_configuration,
                    self.tools / "node_modules/acorn/dist/acorn.mjs", *([self.rollup] if self.rollup else []))
        bundled = json.loads(read_file(output / 'application.mjs.inputs.json', 8 * 1024 * 1024))
        buffer_selection = buffer_profile.check_selection(bundled, digest(read_file(ROOT/buffer_profile.BACKEND)),
            buffer_profile.global_identities(ROOT))
        buffer_profile.verify_captured_declaration(buffer_selection, declarations.buffer,
            lambda: read_file(work/'vendor/lsf'/buffer_profile.DECLARATION))
        if buffer_selection is not None:
            write_json(output/'typescript-buffer-selection.json', buffer_selection)
        if buffer_selection is not None and buffer_selection['globalBufferInstalled']:
            global_path = buffer_profile.GLOBAL_RECIPE['declaration']
            declaration = read_file(ROOT/global_path)
            buffer_profile.prepare_global_declarations(buffer_selection, declaration,
                lambda: read_file(work/'vendor/lsf'/global_path), (generated, second),
                provided_node=self.standard_global_provider is not None)
            if tree_identity(generated) != tree_identity(second):
                raise ValueError('selected global Buffer declarations changed between identical inputs')
        # The bounded bundler prepass only selects declarations/owned modules.
        # Strict typechecking still precedes all componentization and admission.
        command.run("typecheck", self.node, self.tsc, "--project", work / "tsconfig.json")
        stream_profile.save(bundled, ROOT, work, output)
        path_profile.save(bundled, ROOT, work, output)
        url_profile.save(bundled, ROOT, work, output)
        crypto_profile.save(bundled, ROOT, work, output, entropy_configuration)
        zlib_profile.save(bundled, ROOT, work, output)
        util_profile.save(bundled, ROOT, work, output)
        timer_promises_profile.save(bundled, ROOT, work, output)
        fs_profile.save(bundled, fs_selection, ROOT, work, output)
        net_selection = net_profile.selected(bundled, net_profile.identities(ROOT, declarations.net))
        if net_selection is not None:
            if borrow_probe or read_file(work/'vendor/lsf'/net_profile.DECLARATION) != declarations.net:
                raise ValueError('captured TypeScript net declarations or private probe profile differ')
            write_json(output/'typescript-net-selection.json', net_selection)
        if bundled['standardEntropyProfile'] != entropy_configuration['standardEntropyProfile']:
            raise ValueError('typescript-standard-entropy-selection-drift')
        write_json(output / 'typescript-entropy-selection.json', {
            'schemaVersion': 'latent.typescript.standard-entropy-selection.v1',
            'profile': bundled['standardEntropyProfile'], 'api': 'Math.random',
            'requiredCapability': entropy_profile.INTERFACE if standard_random is not None else None,
            'backendDigest': bundled['standardEntropyBackendDigest'], 'snapshotGuardDigest': bundled['snapshotGuardDigest'],
            'cryptographicAPI': False, 'authority': 'none', 'qualification': 'unknown',
            'sourceInterfaceDigest': digest(raw) if standard_random is not None else None,
            'engineInputRebound': False,
            'engineBootstrap': 'unchanged-before-application-banner',
            'applicationSnapshotDraw': 'throws-before-host-draw',
            'activationInitialization': 'existing-log-profile-deferral-only'})
        arguments = [self.compiler, projected, bundle, output, binding_world]
        if self.engine is not None:
            arguments.extend((self.engine, output/'typescript-runtime-selection.json'))
        if self.source_splicer is not None:
            arguments.extend((self.source_splicer/'spidermonkey-embedding-splicer.js',
                              self.tools/'node_modules/acorn/dist/acorn.mjs'))
        if borrow_probe:
            arguments.append(borrow_probe_profile.PROFILE)
        if net_selection is not None:
            arguments.append("--node-net-selection=" + str(output/'typescript-net-selection.json'))
        command.run("componentize", self.node, self.recipe / "componentize.mjs", *arguments)
        bare, embedded, component = (output / name for name in ("bare.wasm", "embedded.wasm", "component.wasm"))
        command.run("strip-projection", wasm, "strip", "--delete", "^component-type", output / "core.wasm", "-o", bare)
        embedding_wit, embedding_world, application_component = source, world, component
        if guest_tls:
            embedding_wit, embedding_world = tls_profile.internal_world(source, world, output / 'tls-runtime-wit', 'runtime')
            application_component = output / 'application-with-tls-import.wasm'
        command.run("restore-authoritative-contract", wasm, "component", "embed", embedding_wit, bare,
                    "--world", embedding_world, "-o", embedded)
        command.run("compose", wasm, "component", "new", embedded, "-o", application_component)
        if guest_tls:
            tls_profile.compose(self, *guest_tls, application_component, component, declaration=declarations.tls)
        command.run("validate", wasm, "validate", "--features", "all", component)
        surface = command.run("surface", wasm, "component", "wit", component).decode()
        if "import wasi:" in surface:
            raise ValueError("ambient WASI import survived compilation")
        (output / "component.wit").write_text(surface, encoding="utf-8")
        if self.runtime_profile in runtime.NATIVE_PROFILES:
            # Bind an independently decoded final component, not just generated
            # metadata. The existing projection path remains the sync contract.
            final = semantic(json.loads(command.run('final-runtime-types', wasm, 'component', 'wit', component, '--json')))
            if not runtime.compiled_world_matches(graph, final, world, profile=self.runtime_profile,
                    engine_input=self.engine_metadata,
                    source_splicer_digest=(digest(self.source_splicer_original[3])
                        if self.source_splicer_original is not None else None)):
                raise ValueError('compiled TypeScript selected-world type graph changed')
        return component, declarations.identity

    def check_unchanged(self):
        if self.source_splicer_original is not None:
            from tools.typescript_guest.import_profile import splicer_files
            original,receipt,captured,raw = self.source_splicer_original
            if splicer_files(original) != captured or read_file(receipt,65536) != raw or splicer_files(self.source_splicer) != captured:
                raise ValueError('selected TypeScript source-built splicer inputs changed')
        if self.engine_original is not None:
            if tuple(read_file(path, 64*1024*1024 if index == 0 else 65536)
                     for index, path in enumerate(self.engine_original)) != self.engine_before:
                raise ValueError('original selected TypeScript engine inputs changed')
            if read_file(self.engine, 64*1024*1024) != self.engine_before[0]:
                raise ValueError('staged selected TypeScript engine changed')
        if self.identity() != self.before:
            raise ValueError("installed compiler inputs changed during build")
        if self.original_tools is not None and self.identity(self.original_tools) != self.original_before:
            raise ValueError("original compiler installation changed during isolated build")
        if self.original_tools is not None and any(read_file(self.original_tools / name) != data for name, data in self.expected.items()):
            raise ValueError("original compiler declarations changed during isolated build")
        if self.isolation is not None:
            self.isolation.check_unchanged()

    def runtime_materials(self) -> list[dict]:
        """Name the actual selected inputs after their normal immutable recheck."""
        rows = []
        if self.engine_before is not None:
            for name, raw in zip(('typescript-native-engine', 'typescript-native-engine-input'),
                                 self.engine_before, strict=True):
                rows.append({'name': name, 'digest': digest(raw), 'size': len(raw)})
        if self.source_splicer_original is not None:
            _root, _receipt, captured, raw = self.source_splicer_original
            identity = inventory(captured)
            rows.extend((
                {'name': 'typescript-source-splicer-input', 'digest': digest(raw), 'size': len(raw)},
                {'name': 'typescript-source-splicer-files', 'digest': digest(identity), 'size': len(identity)},
            ))
        return rows
