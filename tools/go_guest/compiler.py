"""Pinned, activation-only Go Component Model compiler; no signing or grants."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import sys

from tools.build_observation import file_identity
from tools.go_guest.runtime import PREIMAGES, checked_sources, overlay
from tools.go_guest.sdk import export_declarations, install
from tools.rust_capsule_project import digest, inventory, read_file, snapshot, write_json


def check_export_names(stub: str, package: Path, directories: dict, sources: dict) -> None:
    implementations = {path: raw for path, raw in sources.items()
                       if path.endswith(".go") and not path.endswith("_test.go")
                       and directories.get(Path(path).parent.as_posix()) == package}
    for name in re.findall(r'(?m)^func ([A-Z]\w*)\(.*\{\n\tpanic\("not implemented"\)', stub):
        # Only diagnose certainly absent names. Leave signature, build tags
        # and syntax to Go, including comments between func and its name.
        if not any(re.search(rb'\b' + name.encode() + rb'\b', raw) for raw in implementations.values()):
            adapter, raw = next(iter(implementations.items()))
            line = next((i for i, row in enumerate(raw.splitlines(), 1) if row.startswith(b"func ")), 1)
            message = f"WIT requires func {name} in {package.name}. Update the Go adapter after editing wit/world.wit."
            print(f"src/{adapter}:{line}:1: error: {message}", file=sys.stderr)
            raise ValueError(f"src/{adapter}: {message}")


class Compiler:
    def __init__(self, root: Path, sdk: Path, commands, *, offline_cache: Path | None = None,
                 source_root: Path | None = None, application_closure=None, runtime_profile='go-component-async-v1',
                 sdk_module_proxy: Path | None = None):
        self.root, self.sdk, self.commands = root, sdk, commands
        self.source_root = source_root
        self.application_closure, self.isolation = application_closure, None
        self.compiler_edges = None
        self.pins = json.loads(read_file(sdk / "toolchain.lock.json"))
        self.paths = {}
        for name in ("go", "componentize-go", "wasm-tools"):
            path = shutil.which(name, path=commands.environment["PATH"])
            if path is None:
                raise ValueError("missing-pinned-go-compiler-tool:" + name)
            self.paths[name] = Path(path).resolve(strict=True)
        self.materials = {name: file_identity(path, name) for name, path in self.paths.items()}
        self.root.mkdir()
        environment = commands.environment
        environment.update(GOTOOLCHAIN="local", GOWORK="off", GOFLAGS="-mod=readonly",
                           GOCACHE=str(root / "cache"), GOMODCACHE=str(root / "modules"))
        if sdk_module_proxy is not None:
            if application_closure is not None or offline_cache is not None or not sdk_module_proxy.is_dir():
                raise ValueError("Go-SDK-module-proxy-requires-standalone-project")
            # Go verifies the proxy's .mod and .zip against the SDK's go.sum
            # when it imports them into this build's empty private module cache.
            environment.update(GOPROXY=sdk_module_proxy.resolve(strict=True).as_uri(), GOSUMDB="off",
                               GONOPROXY="none", GOPRIVATE="", GOVCS="*:off", GOENV="off")
        if application_closure is not None:
            if offline_cache is not None:
                raise ValueError("captured-Go-build-cannot-use-an-additional-cache")
            from tools.go_application_dependencies import selection
            selection(application_closure.lock["selection"])
            roots = [row for row in application_closure.lock["artifacts"]
                     if row["metadata"].get("assetType") == "selected-module-downloads"]
            if len(roots) != 1:
                raise ValueError("captured-Go-module-download-closure-missing")
            offline_cache = application_closure.work / roots[0]["mount"]
            environment.update(GOENV="off", CGO_ENABLED="0", GOOS="wasip1", GOARCH="wasm")
        if offline_cache is not None:
            # Only module download records are copied. Go verifies their locked
            # sums when expanding them into this fresh private module cache.
            files, total = [], 0
            for path in sorted(offline_cache.rglob("*")):
                if path.is_symlink():
                    raise ValueError("offline-Go-cache-link")
                if path.is_dir():
                    continue
                raw = read_file(path, 32 * 1024 * 1024)
                total += len(raw)
                if len(files) >= (32768 if application_closure else 2048) or total > (256 if application_closure else 64) * 1024 * 1024:
                    raise ValueError("offline-Go-cache-bound")
                files.append((path.relative_to(offline_cache), raw))
            for relative, raw in files:
                target = root / "modules/cache/download" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(raw)
            environment.update(GOPROXY="off", GOSUMDB="off")
        version = self.run("go-version", "go", "version").split()
        if len(version) < 3 or version[2] != self.pins["go"]["version"]:
            raise ValueError("unreviewed-go-toolchain")
        if self.run("generator-version", "componentize-go", "--version").strip() != "componentize-go " + self.pins["componentizeGo"]["version"]:
            raise ValueError("unreviewed-componentize-go")
        if self.run("validator-version", "wasm-tools", "--version").split()[:2] != ["wasm-tools", "1.256.0"]:
            raise ValueError("unreviewed-go-component-validator")
        self.goroot = Path(self.run("go-root", "go", "env", "GOROOT").strip())
        checked_sources(self.goroot, PREIMAGES)
        from tools.go_guest.activation import CHECKPOINT_PROFILES
        if runtime_profile in CHECKPOINT_PROFILES:
            from tools.go_guest.checkpoints import prepare
            prepare(self)
        if application_closure is not None:
            from tools.captured_compiler_isolation import Isolation
            selected_tools = dict(self.paths)
            selected_tools["gofmt"] = self.goroot / "bin/gofmt"
            for path in sorted((self.goroot / "pkg/tool").rglob("*")):
                if path.is_file():
                    with path.open("rb") as source:
                        if source.read(4) == b"\x7fELF":
                            selected_tools["go-helper/" + path.relative_to(self.goroot).as_posix()] = path
            deadline = getattr(commands, '_parent_deadline', None)
            options = {} if deadline is None else {'_deadline': deadline}
            self.isolation = Isolation(root.parent, selected_tools, {"go-compiler-and-runtime": self.goroot}, **options)
            self.isolation.enable_children(self.goroot / "bin")
            environment["GOROOT"] = str(self.goroot)
            self.isolation.protect_inputs(commands.root)
            write_json(commands.output / "compiler-containment.json", self.isolation.receipt)

    def run(self, label: str, tool: str, *arguments) -> str:
        command = (self.isolation.wrap(self.paths[tool], list(map(str, arguments)), self.commands.root, self.commands.environment)
                   if self.isolation is not None else [self.paths[tool], *arguments])
        return self.commands.run(label, *command).decode("utf-8")

    def compile(self, source: Path, wit: Path, world: str, output: Path,
                *, runtime_profile: str = 'go-component-async-v1', managed_heap_bytes: int | None = None,
                managed_stack_bytes: int | None = None) -> tuple[Path, dict]:
        from tools.go_guest.activation import PROFILES, CHECKPOINT_PROFILES, TIMER_PROFILES, INITIALIZER_PROFILE, exports
        if runtime_profile not in {'go-component-async-v1', *PROFILES}:
            raise ValueError('go-runtime-profile-not-installed')
        activation = runtime_profile in PROFILES
        checkpoints = runtime_profile in CHECKPOINT_PROFILES
        timers = runtime_profile in TIMER_PROFILES
        from tools.go_guest.activation import INITIALIZER_PROFILES, MANAGED_PROFILES, QUEUE_PROFILES, STACK_PROFILE
        initializers = runtime_profile in INITIALIZER_PROFILES
        managed_idle = runtime_profile in MANAGED_PROFILES
        queued_work = runtime_profile in QUEUE_PROFILES
        bounded_stacks = runtime_profile == STACK_PROFILE
        if checkpoints and 'go-checkpoints' not in self.paths:
            raise ValueError('go-checkpoint-parser-not-prepared-before-compiler-containment')
        output.mkdir()
        generated = output / "module"
        comparison = output / "independent-bindings"
        arguments = ["--ignore-toml-files", "-d", wit, "-w", world]
        for directory in (generated, comparison):
            self.run("typed-bindings", "componentize-go", *arguments, "bindings", "--generate-stubs", "--format", "-o", directory)
        originals = snapshot(generated)
        if originals != snapshot(comparison):
            raise ValueError("non-reproducible-go-binding-generation")
        entry_transform = []
        if activation:
            if not (generated / 'latent_runtime_activation/wit_bindings.go').is_file():
                raise ValueError('go-activation-requires-explicit-runtime-import')
            before = (generated / 'wit_exports.go').read_bytes()
            exports(generated)
            entry_transform.append({'name': 'go-activation-entry-drain', 'upstreamDigest': digest(before),
                'adaptedDigest': digest((generated / 'wit_exports.go').read_bytes()), 'profile': runtime_profile})
        # No other module graph can be selected by a generated or handwritten
        # go.mod. The single reviewed package is vendored before runtime overlay.
        module = (generated / "go.mod").read_text()
        if module != "module wit_component\n\ngo 1.25\n\nrequire (\n    go.bytecodealliance.org/pkg v0.4.1\n)\n":
            raise ValueError("generated-go-module-drift")
        selected_module = None
        if self.application_closure is not None:
            from tools.go_application_dependencies import configure
            selected_module = configure(self.application_closure, generated)
        else:
            for name in ("go.mod", "go.sum"):
                module_input = read_file(source.parent / name)
                if module_input != read_file(self.sdk / "runtime-deps" / name):
                    raise ValueError("unreviewed-go-module-input")
                (generated / name).write_bytes(module_input)
        sources = snapshot(source)
        if not sources or self.application_closure is None and any(not name.endswith(".go") for name in sources):
            raise ValueError("Go application source must contain only captured .go files")
        replaced, source_locations, directories, application_source_paths = set(), {}, {}, set()
        package_names = {}
        compiler_edge_sources = {}
        for name, data in sources.items():
            if not name.endswith(".go") or name.endswith("_test.go"):
                continue
            text = data.decode("utf-8")
            package = re.search(r"(?m)^package\s+([a-zA-Z0-9_]+)\s*(?://[^\n]*)?$", text)
            if package is None:
                raise ValueError("Go entrypoint must implement its generated export package")
            relative = Path(name).parent.as_posix()
            if package[1].startswith("export_"):
                destination = generated / package[1]
            elif relative != "." or self.application_closure is not None:
                # The application module already owns src/. Local Go packages
                # need no resolver. External modules still require a reviewed lock.
                destination = generated / "src" / relative
            else:
                raise ValueError("Go entrypoint must implement its generated export package")
            if relative in directories and (directories[relative] != destination or package_names[relative] != package[1]):
                raise ValueError("selected-Go-source-directory-has-colliding-packages")
            directories[relative] = destination
            package_names[relative] = package[1]
        for name, data in sources.items():
            relative = Path(name).parent.as_posix()
            destination = directories.get(relative)
            if destination is None:
                parents = [key for key in directories if relative == key or relative.startswith(key + "/") or key == "."]
                if not parents:
                    if self.application_closure is None:
                        raise ValueError("Go application source must contain only captured .go files")
                    destination = generated / "src" / relative
                else:
                    parent = max(parents, key=len)
                    suffix = Path(relative).relative_to(parent)
                    destination = directories[parent] / suffix
            destination.mkdir(parents=True, exist_ok=True)
            stub = destination / "wit_bindings.go"
            if destination.parent == generated and destination.name.startswith("export_") and destination.name not in replaced:
                if not stub.is_file() or 'panic("not implemented")' not in stub.read_text():
                    raise ValueError(f"src/{name}: Go export package {destination.name} does not match the WIT world")
                # Report a renamed operation at the source adapter before Go
                # reports an undefined symbol in the generated dispatcher.
                declarations = stub.read_text()
                check_export_names(declarations, destination, directories, sources)
                stub.write_text(export_declarations(declarations), encoding="utf-8")
                replaced.add(destination.name)
            target = destination / Path(name).name
            if target.exists():
                raise ValueError("duplicate-or-generated-Go-application-filename")
            target.write_bytes(data)
            application_source_paths.add(target)
            compiler_edge_sources['src/' + name] = target
            if self.source_root is not None:
                source_locations[str(target)] = str(self.source_root / name)
                source_locations[target.relative_to(generated).as_posix()] = str(self.source_root / name)
                source_locations["./" + target.relative_to(generated).as_posix()] = str(self.source_root / name)
        if source_locations:
            write_json(self.commands.output / "diagnostic-files.json", source_locations)
        if any('panic("not implemented")' in path.read_text() for path in generated.glob("export_*/*.go")):
            raise ValueError("unimplemented-Go-WIT-export")
        binding_before = {path: path.read_bytes() for path in generated.glob("*/wit_bindings.go")}
        from tools.go_guest.network_context import selected as select_network
        network_context = select_network(generated, runtime_profile)
        http_context = install(self.sdk, generated, http_context=activation, network_context=network_context)
        from tools.go_guest.standard_log import install as install_standard_log
        standard_log, log_transformations = install_standard_log(self.sdk, generated, runtime_profile)
        transforms = entry_transform
        transforms.extend(log_transformations)
        for path, before in sorted(binding_before.items()):
            after = path.read_bytes()
            if after != before:
                transforms.append({"name": "go-sdk-resource-owner/" + path.parent.name,
                    "upstreamDigest": digest(before), "adaptedDigest": digest(after), "profile": runtime_profile})
        if selected_module is not None and selected_module["module"] != "wit_component":
            # Only generated SDK/WIT imports are rewritten. Application and
            # transitive source retains ordinary Go module semantics.
            for path in sorted(generated.rglob("*.go")):
                if path in application_source_paths or path.is_relative_to(generated / "dependencies"):
                    continue
                before = path.read_bytes()
                after = before.replace(b'"wit_component/', b'"' + selected_module["module"].encode() + b'/')
                if after != before:
                    path.write_bytes(after)
                    transforms.append({"path": path.relative_to(generated).as_posix(),
                        "upstreamDigest": digest(before), "adaptedDigest": digest(after), "profile": runtime_profile})
        previous = self.commands.root
        self.commands.root = generated
        try:
            self.run("locked-module-download", "go", "mod", "download", "all")
            expected_sums = read_file(source.parent / "go.sum") if self.application_closure else read_file(self.sdk / "runtime-deps/go.sum")
            if (generated / "go.sum").read_bytes() != expected_sums:
                raise ValueError("unreviewed-go-dependency-checksum")
            self.run("vendor-locked-module", "go", "mod", "vendor")
            overlay_path = overlay(self.goroot, output / "runtime-overlay",
                                   generated / "vendor/go.bytecodealliance.org/pkg", sdk=self.sdk,
                                   activation=activation, checkpoints=checkpoints, timers=timers, initializers=initializers,
                                   http_context=http_context, standard_log=standard_log, managed_idle=managed_idle,
                                   network_context=network_context, queued_work=queued_work, bounded_stacks=bounded_stacks,
                                   managed_heap_bytes=managed_heap_bytes, managed_stack_bytes=managed_stack_bytes)
            self.commands.environment["GOFLAGS"] = "-mod=vendor -overlay=" + str(overlay_path)
            if selected_module is not None and selected_module["tags"]:
                self.commands.environment["GOFLAGS"] += " -tags=" + ",".join(selected_module["tags"])
            replacements = json.loads(overlay_path.read_bytes())["Replace"]
            if http_context and initializers:
                from tools.go_guest.http import prepare as prepare_http
                module_identity = selected_module['module'] if selected_module is not None else 'wit_component'
                replacements.update(prepare_http(self.goroot, self.sdk, output/'standard-http', module_identity))
                overlay_path.write_text(json.dumps({'Replace': replacements}, indent=2, sort_keys=True) + '\n')
            if network_context:
                from tools.go_guest.network import prepare as prepare_network
                module_identity = selected_module['module'] if selected_module is not None else 'wit_component'
                replacements.update(prepare_network(self.goroot, self.sdk, output/'standard-network', module_identity))
                overlay_path.write_text(json.dumps({'Replace': replacements}, indent=2, sort_keys=True) + '\n')
            if checkpoints:
                from tools.go_application_dependencies import json_stream
                from tools.go_guest.checkpoints import transform
                packages = json_stream(self.run('checkpoint-selected-packages', 'go', 'list', '-deps', '-json', './...').encode())
                added, checkpoints_inputs = transform(self, generated, packages, application_source_paths, overlay_path.parent)
                if set(added) & set(replacements):
                    raise ValueError('go-checkpoint-overlaps-runtime-overlay')
                replacements.update(added)
                overlay_path.write_text(json.dumps({'Replace': replacements}, indent=2, sort_keys=True) + '\n')
                transforms.extend(checkpoints_inputs)
            for upstream, adapted in sorted(replacements.items()):
                transforms.append({"name": "go-runtime-overlay/" + Path(adapted).name,
                    "upstreamDigest": digest(read_file(Path(upstream))), "adaptedDigest": digest(read_file(Path(adapted))),
                    "profile": runtime_profile})
            write_json(self.commands.output / 'go-runtime-transformations.json',
                {'formatVersion': 1, 'profile': runtime_profile, 'automaticTransformations': transforms})
            if selected_module is not None:
                from tools.go_application_dependencies import json_stream, native_assembly
                packages = json_stream(self.run("selected-go-packages", "go", "list", "-deps", "-json", "./...").encode())
                selected_packages = []
                for package in packages:
                    selected_assembly = []
                    for name in package.get("SFiles", []):
                        path = Path(package["Dir"]) / name
                        if not package.get("Standard") and native_assembly(read_file(path)):
                            selected_assembly.append(name)
                    if (selected_assembly or package.get("SysoFiles") or package.get("CgoFiles")) and not package.get("Standard"):
                        raise ValueError("unsupported-native-operation-in-selected-Go-package:" + package["ImportPath"])
                    selected_packages.append({"importPath": package["ImportPath"], "standard": bool(package.get("Standard")),
                        "imports": package.get("Imports", []), "goFiles": package.get("GoFiles", []),
                        "embedFiles": package.get("EmbedFiles", []), "embedPatterns": package.get("EmbedPatterns", []),
                        "module": {key: (package.get("Module") or {}).get(key) for key in ("Path", "Version", "Sum")}})
                write_json(self.commands.output / "go-module-build-inputs.json", {"formatVersion": 1, **selected_module,
                    "packages": selected_packages, "automaticTransformations": transforms,
                    "initialization": "first-admitted-async-root" if initializers else "fresh-component-runtime"})
                self.isolation.protect_inputs(generated, overlay_path.parent)
            adapter = output / "closed-runtime.wasm"
            self.run("closed-runtime", "wasm-tools", "parse", self.sdk / "runtime/deny-wasi.wat", "-o", adapter)
            component = output / "component.wasm"
            original_flags = self.commands.environment['GOFLAGS']
            original_ssa = self.commands.environment.get('GOSSADIR')
            witnesses = None
            if self.compiler_edges is not None and self.compiler_edges.queries:
                witnesses = output / 'compiler-edge-witnesses'; witnesses.mkdir()
                groups, roots = {}, {}
                module_identity = selected_module['module'] if selected_module is not None else 'wit_component'
                for query in self.compiler_edges.queries:
                    path = compiler_edge_sources[query['source']]
                    source_directory = Path(query['source']).relative_to('src').parent.as_posix()
                    if package_names.get(source_directory) == 'main':
                        # Go's -p main exception is outside this ordinary
                        # non-main package/name binding. Keep it unavailable.
                        self.compiler_edges.failed(query['id']); continue
                    package = module_identity + '/' + path.parent.relative_to(generated).as_posix()
                    if re.fullmatch('[A-Za-z0-9_./-]+', package) is None:
                        self.compiler_edges.failed(query['id']); continue
                    try:
                        # Actual normal module selection + actual staged
                        # package path, never an application query manifest.
                        self.compiler_edges.bind_go_root(query['id'], package)
                    except ValueError:
                        self.compiler_edges.failed(query['id'])
                    roots.setdefault(query['root'], set()).add(package)
                    groups.setdefault(package, set()).add(query['root'])
                flags = []
                for package, names in sorted(groups.items()):
                    unique = sorted(name for name in names if len(roots[name]) == 1)
                    if unique:
                        flags.append('-gcflags=' + package + '=-d=' + ','.join(
                            'ssa/late_deadcode/dump=' + name for name in unique))
                for query in self.compiler_edges.queries:
                    if len(roots.get(query['root'], ())) != 1:
                        self.compiler_edges.failed(query['id'])
                self.commands.environment['GOFLAGS'] += ' ' + ' '.join(flags)
                self.commands.environment['GOSSADIR'] = str(witnesses)
            try:
                self.run("component-build", "componentize-go", *arguments, "build", "--go", self.paths["go"], "--adapt", adapter, "-o", component)
            finally:
                self.commands.environment['GOFLAGS'] = original_flags
                if original_ssa is None: self.commands.environment.pop('GOSSADIR', None)
                else: self.commands.environment['GOSSADIR'] = original_ssa
            if witnesses is not None:
                for query in self.compiler_edges.queries:
                    if query['id'] in self.compiler_edges.failures: continue
                    try:
                        matches = list(witnesses.glob(query['root'] + '_*__late_deadcode.dump'))
                        if len(matches) != 1:
                            raise ValueError('compiler-query-Go-SSA-selection')
                        self.compiler_edges.retain(query['id'], read_file(matches[0], 1024 * 1024))
                    except (OSError, ValueError):
                        self.compiler_edges.failed(query['id'])
            self.run("component-validate", "wasm-tools", "validate", "--features", "all", component)
            surface = self.run("component-wit", "wasm-tools", "component", "wit", component)
            if "import wasi:" in surface:
                raise ValueError("Go component retained ambient WASI authority")
            (output / "component.wit").write_text(surface, encoding="utf-8")
            self.check_unchanged()
            return component, json.loads(inventory(originals))
        finally:
            self.commands.root = previous

    def check_unchanged(self):
        if {name: file_identity(path, name) for name, path in self.paths.items()} != self.materials:
            raise ValueError("Go compiler tools changed during the build")
        if self.isolation is not None:
            self.isolation.check_unchanged()
