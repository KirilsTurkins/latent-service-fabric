"""Captured compiler distribution and narrowly mounted Linux build execution."""
from __future__ import annotations

import os
import math
from pathlib import Path
import re
import shutil
import sys
import time

from tools.application_dependency_store import DependencyError, read_bytes, regular_path
from tools.build_observation import file_identity
from tools.build_process import run_bounded_result
from tools.build_snapshot import canonical, digest


def dependency_paths(data: bytes) -> list[str]:
    """Parse Clang's bounded Make dependency output, including embedded files."""
    if len(data) > 2 * 1024 * 1024:
        raise DependencyError("compiler-preprocessor-dependency-limit")
    try:
        text = data.decode("utf-8").replace("\\\r\n", "").replace("\\\n", "")
    except UnicodeError:
        raise DependencyError("compiler-preprocessor-dependency-format") from None
    if not text.startswith("lsf-inputs:"):
        raise DependencyError("compiler-preprocessor-dependency-format")
    names, token, index = [], [], len("lsf-inputs:")
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 1
            if index >= len(text) or text[index] not in " \\#\t":
                raise DependencyError("compiler-preprocessor-dependency-escape")
            token.append(text[index])
        elif char == "$":
            index += 1
            if index >= len(text) or text[index] != "$":
                raise DependencyError("compiler-preprocessor-dependency-variable")
            token.append("$")
        elif char.isspace():
            if token:
                names.append("".join(token))
                token = []
        elif char in "\0:#":
            raise DependencyError("compiler-preprocessor-dependency-format")
        else:
            token.append(char)
        index += 1
    if token:
        names.append("".join(token))
    if not names or len(names) > 8192 or any(len(name) > 32768 for name in names):
        raise DependencyError("compiler-preprocessor-dependency-limit")
    return names


def distribution(root: Path) -> list[dict]:
    """Hash the real compiler/sysroot, not only its version-printing executable."""
    root = regular_path(root).resolve(strict=True)
    rows, total, count = [], 0, 0
    pending = [root]
    while pending:
        parent = pending.pop()
        for path in sorted(parent.iterdir()):
            count += 1
            if count > 32768:
                raise DependencyError("compiler-distribution-entry-limit")
            regular_path(path)
            if path.is_dir():
                pending.append(path)
                continue
            item = (file_identity(path, "compiler-file", 512 * 1024 * 1024) if path.stat().st_size else
                    {"digest": digest(b""), "size": 0})
            total += item["size"]
            if total > 2 * 1024**3:
                raise DependencyError("compiler-distribution-byte-limit")
            rows.append({"path": path.relative_to(root).as_posix(), "digest": item["digest"], "size": item["size"]})
    if not rows:
        raise DependencyError("compiler-distribution-empty")
    return sorted(rows, key=lambda row: row["path"])


def _typecheck_module_tree(root: Path) -> list[dict]:
    from tools.application_dependency_store import directory_files
    return [{'path': name, 'digest': digest(data), 'size': len(data)}
            for name, data in sorted(directory_files(root).items())]


class Isolation:
    @staticmethod
    def observe_distribution(root: Path):
        return distribution(root)

    def __init__(self, workspace: Path, tools: dict[str, Path], distributions: dict[str, Path], *,
                 loader_directories: tuple[Path, ...] = (), host_tool_path: str | None = None,
                 _deadline: float | None = None):
        if _deadline is not None and (type(_deadline) not in (int, float) or not math.isfinite(_deadline)
                                     or _deadline <= time.monotonic() + 5):
            raise DependencyError('compiler-isolation-original-owner-deadline')
        if host_tool_path is not None and (not isinstance(host_tool_path, str)
                or not host_tool_path or "\0" in host_tool_path):
            raise DependencyError("compiler-host-tool-path-invalid")
        search = {} if host_tool_path is None else {"path": host_tool_path}
        if (sys.platform != "linux" or not (sandbox := shutil.which("bwrap", **search))
                or not (loader_probe := shutil.which("ldd", **search))):
            raise DependencyError("captured-compiler-isolation-requires-linux-bubblewrap")
        self.workspace = regular_path(workspace).resolve(strict=True)
        self.read_only_inputs: list[Path] = []
        self._typecheck_modules = None
        self.child_path: Path | None = None
        # Bind discovered host tools to physical files across system bin aliases.
        self.sandbox = regular_path(Path(sandbox).resolve(strict=True))
        loader_probe = str(regular_path(Path(loader_probe).resolve(strict=True)))
        self.tools = {name: regular_path(path).resolve(strict=True) for name, path in tools.items()}
        self.distributions = {name: regular_path(path).resolve(strict=True) for name, path in distributions.items()}
        if len(loader_directories) > 8:
            raise DependencyError("compiler-loader-directory-limit")
        self.loader_directories = tuple(regular_path(path).resolve(strict=True) for path in loader_directories)
        if (len(set(self.loader_directories)) != len(self.loader_directories)
                or any(not path.is_dir() or ":" in str(path)
                       or not any(path.is_relative_to(root) for root in self.distributions.values())
                       for path in self.loader_directories)):
            raise DependencyError("compiler-loader-directory-outside-captured-distribution")
        self.before = {name: self.observe_distribution(root) for name, root in self.distributions.items()}
        self.tool_before = {name: file_identity(path, name) for name, path in self.tools.items()}
        self.sandbox_before = file_identity(self.sandbox, "build-sandbox")
        self.shared: dict[str, dict] = {}
        probe_identity = file_identity(Path(loader_probe), "loader-dependency-observer")
        probe_environment = {"PATH": os.defpath, "LC_ALL": "C"}
        if self.loader_directories:
            probe_environment["LD_LIBRARY_PATH"] = ":".join(map(str, self.loader_directories))
        for tool in self.tools.values():
            timeout = 10
            if _deadline is not None:
                timeout = min(timeout, _deadline - time.monotonic() - 5)
                if timeout <= 0:
                    raise DependencyError('compiler-isolation-parent-cleanup-reserve')
            result = run_bounded_result([loader_probe, str(tool)], self.workspace, probe_environment, timeout, 16384)
            text = (result.stdout + result.stderr).decode("utf-8")
            if result.returncode and "not a dynamic executable" not in text and "statically linked" not in text:
                raise DependencyError("compiler-runtime-library-observation-failed")
            if "not found" in text:
                raise DependencyError("compiler-runtime-library-missing")
            for name in re.findall(r"(?:=>\s*)?(/[^\s()]+)", text):
                if any(Path(name).resolve(strict=True).is_relative_to(root) for root in self.distributions.values()):
                    continue  # Already bound by the complete selected distribution.
                if not name.startswith(("/lib/", "/lib64/", "/usr/lib/")):
                    raise DependencyError("compiler-runtime-library-outside-system-root")
                path = Path(name).resolve(strict=True)
                self.shared[name] = file_identity(path, "compiler-host-library", 64 * 1024 * 1024)
        self.receipt = {"formatVersion": 1, "profile": "linux-captured-compiler-namespaces-v1",
            "distributions": self.before, "tools": self.tool_before, "sandbox": self.sandbox_before,
            "loaderObserver": probe_identity, "hostRuntimeLibraries": self.shared,
            "network": "denied", "ambientHome": "absent", "credentials": "not-inherited",
            "boundary": "trusted-single-user-compiler-host-not-hardened-multitenant-vm"}
        if self.loader_directories:
            # Approval binds the selected owner and relative path, so a fresh
            # owned build directory preserves the same compiler input identity.
            selected = []
            for path in self.loader_directories:
                name, root = next((name, root) for name, root in self.distributions.items() if path.is_relative_to(root))
                selected.append({"distribution": name, "path": path.relative_to(root).as_posix()})
            self.receipt["loaderLibraryDirectories"] = selected

    def wrap(self, tool: Path, arguments: list[str], cwd: Path, environment: dict[str, str], *,
             typecheck_node_modules: bool = False) -> list[str]:
        if Path(tool).resolve(strict=True) not in self.tools.values():
            raise DependencyError("compiler-executable-not-captured")
        cwd = regular_path(cwd).resolve(strict=True)
        if cwd != self.workspace and self.workspace not in cwd.parents:
            raise DependencyError("compiler-working-directory-outside-captured-workspace")
        command = [str(self.sandbox), "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
                   "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/home",
                   "--setenv", "HOME", "/home", "--setenv", "PATH", str(self.child_path) if self.child_path else "/nonexistent",
                   "--bind", str(self.workspace), str(self.workspace)]
        for root in self.distributions.values():
            command += ["--ro-bind", str(root), str(root)]
        for root in self.read_only_inputs:
            command += ["--ro-bind", str(root), str(root)]
        if type(typecheck_node_modules) is not bool:
            raise DependencyError('compiler-typecheck-alias-selection-invalid')
        if typecheck_node_modules:
            self._check_typecheck_modules()
            source, destination, _before = self._typecheck_modules
            command += ['--ro-bind', str(source), str(destination)]
        for selected in self.tools.values():
            if any(selected.is_relative_to(root) for root in self.distributions.values()):
                continue
            command += ["--ro-bind", str(selected), str(selected)]
        for name in self.shared:
            command += ["--ro-bind", str(Path(name).resolve(strict=True)), name]
        if self.loader_directories:
            command += ["--setenv", "LD_LIBRARY_PATH", ":".join(map(str, self.loader_directories))]
        for key in ("LC_ALL", "LANG", "TZ", "ZIG_GLOBAL_CACHE_DIR", "ZIG_LOCAL_CACHE_DIR",
                    "CARGO_HOME", "CARGO_NET_OFFLINE", "CARGO_TARGET_DIR", "CARGO_INCREMENTAL", "CARGO_BUILD_JOBS",
                    "RUSTC", "RUSTDOC", "RUSTUP_AUTO_INSTALL", "RUSTUP_TOOLCHAIN",
                    "CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER", "LSF_CAPTURED_ZIG"):
            if key in environment:
                command += ["--setenv", key, environment[key]]
        if 'wasi-sdk-29-wasip2-c' in self.distributions:
            from tools.rust_compiler_environment import TARGET_C_DISTRIBUTION, TARGET_C_PATHS, TARGET_C_TOOLS
            root = self.distributions[TARGET_C_DISTRIBUTION]
            for key, owner in TARGET_C_PATHS.items():
                target = root / TARGET_C_TOOLS[owner]
                if self.tools.get(owner) != target or environment.get(key) != str(target):
                    raise DependencyError('wasi-target-c-tool-selection')
                command += ['--setenv', key, str(target)]
        go_fixed = {"GOTOOLCHAIN": "local", "GOWORK": "off", "GOENV": "off", "CGO_ENABLED": "0",
                    "GOPROXY": "off", "GOSUMDB": "off", "GOOS": "wasip1", "GOARCH": "wasm"}
        for key, expected in go_fixed.items():
            if key in environment:
                if environment[key] != expected:
                    raise DependencyError("captured-go-compiler-policy-invalid:" + key)
                command += ["--setenv", key, expected]
        for key in ("GOROOT", "GOCACHE", "GOMODCACHE", "GOFLAGS"):
            if key in environment:
                command += ["--setenv", key, environment[key]]
        if 'GOSSADIR' in environment:
            selected = Path(environment['GOSSADIR'])
            if not selected.is_absolute():
                raise DependencyError('compiler-SSA-output-outside-owned-workspace')
            selected = regular_path(selected).resolve(strict=True)
            if (not selected.is_dir() or selected == self.workspace or not selected.is_relative_to(self.workspace)
                    or any(selected.is_relative_to(root) for root in self.read_only_inputs)):
                raise DependencyError('compiler-SSA-output-outside-owned-workspace')
            command += ['--setenv', 'GOSSADIR', str(selected)]
        return [*command, "--chdir", str(cwd), "--", str(tool), *arguments]

    def enable_children(self, directory: Path):
        """Expose only an explicitly captured SDK executable directory."""
        directory = regular_path(directory).resolve(strict=True)
        if not any(directory.is_relative_to(root) for root in self.distributions.values()):
            raise DependencyError("compiler-child-directory-outside-captured-distribution")
        entries = [regular_path(path).resolve(strict=True) for path in directory.iterdir()]
        if not entries or any(not path.is_file() or path not in self.tools.values() for path in entries):
            raise DependencyError("compiler-child-executable-not-captured")
        self.child_path = directory
        owner = next(name for name, root in self.distributions.items() if directory.is_relative_to(root))
        self.receipt["childExecutables"] = {"distribution": owner, "directory": directory.relative_to(self.distributions[owner]).as_posix(), "tools": {
            name: self.tool_before[name] for name, path in self.tools.items() if path in entries}}

    def protect_inputs(self, *roots: Path):
        for root in roots:
            root = regular_path(root).resolve(strict=True)
            if not root.is_relative_to(self.workspace) or root == self.workspace:
                raise DependencyError("compiler-read-only-inputs-outside-owned-workspace")
            if root not in self.read_only_inputs:
                self.read_only_inputs.append(root)

    def select_typecheck_node_modules(self, closure):
        """One phase-only conventional view of an already verified npm closure.

        This is not an additional-mount API: both paths belong to the same
        owned project, and the destination is always its empty node_modules.
        The original captured mount and every untrusted-link refusal remain.
        """
        from tools.application_dependencies import Closure
        from tools.application_dependency_store import path_name
        if getattr(self, '_typecheck_modules', None) is not None:
            raise DependencyError('compiler-typecheck-alias-already-selected')
        if not isinstance(closure, Closure) or closure.lock['language'] != 'typescript':
            raise DependencyError('compiler-typecheck-requires-verified-typescript-closure')
        project = regular_path(closure.work).resolve(strict=True)
        if project == self.workspace or not project.is_relative_to(self.workspace):
            raise DependencyError('compiler-typecheck-module-root-invalid')
        closure.check_unchanged()
        roots = [row for row in closure.lock['artifacts']
                 if row['metadata'].get('assetType') == 'selected-node-modules']
        if (len(roots) != 1 or roots[0]['format'] != 'directory'
                or roots[0]['metadata'].get('ecosystem') != 'npm'):
            raise DependencyError('compiler-typecheck-module-root-invalid')
        mount = path_name(roots[0]['mount'])
        if mount.split('/')[0] not in {'dependencies', 'application-vendor'}:
            raise DependencyError('compiler-typecheck-module-root-invalid')
        source = regular_path(project/mount).resolve(strict=True)
        destination = regular_path(project/'node_modules')
        if (not source.is_dir() or not source.is_relative_to(project)
                or source == destination or source.is_relative_to(destination)
                or destination.is_relative_to(source) or os.path.lexists(destination)):
            raise DependencyError('compiler-typecheck-alias-path-collision')
        before = _typecheck_module_tree(source)
        if before != sorted(roots[0]['files'], key=lambda row: row['path']):
            raise DependencyError('compiler-typecheck-module-bytes-differ')
        destination.mkdir(mode=0o700)
        self.protect_inputs(source)
        self._typecheck_modules = source, destination, before
        self.receipt['typeScriptNodeModulesAlias'] = {
            'phase': 'typecheck', 'access': 'read-only',
            'source': source.relative_to(self.workspace).as_posix(),
            'destination': destination.relative_to(self.workspace).as_posix(),
            'inputIdentity': closure.identity, 'treeDigest': digest(canonical(before)),
            'files': len(before), 'bytes': sum(row['size'] for row in before)}

    def _check_typecheck_modules(self):
        if getattr(self, '_typecheck_modules', None) is None:
            raise DependencyError('compiler-typecheck-alias-not-selected')
        source, destination, before = self._typecheck_modules
        regular_path(source); regular_path(destination)
        if (not destination.is_dir() or any(destination.iterdir())
                or _typecheck_module_tree(source) != before):
            raise DependencyError('compiler-typecheck-alias-input-mutated')

    def observe_inputs(self, depfile: Path) -> list[dict]:
        rows = []
        for name in dependency_paths(read_bytes(depfile, 2 * 1024 * 1024)):
            path = Path(name)
            if not path.is_absolute():
                path = self.workspace / path
            path = regular_path(path).resolve(strict=True)
            if path.is_relative_to(self.workspace):
                owner = "captured-build-workspace"
            elif matches := [name for name, root in self.distributions.items() if path.is_relative_to(root)]:
                owner = matches[0]
            elif any(path == Path(name).resolve(strict=True) for name in self.shared):
                owner = "captured-compiler-host-library"
            else:
                raise DependencyError("compiler-preprocessor-read-outside-captured-inputs")
            item = file_identity(path, "preprocessor-input", 64 * 1024 * 1024) if path.stat().st_size else {
                "digest": digest(b""), "size": 0}
            rows.append({"path": str(path), "owner": owner, "digest": item["digest"], "size": item["size"]})
        return rows

    def check_unchanged(self):
        if getattr(self, '_typecheck_modules', None) is not None:
            self._check_typecheck_modules()
        if self.before != {name: self.observe_distribution(root) for name, root in self.distributions.items()}:
            raise DependencyError("compiler-distribution-or-sysroot-mutated")
        if self.tool_before != {name: file_identity(path, name) for name, path in self.tools.items()}:
            raise DependencyError("compiler-executable-mutated")
        if self.sandbox_before != file_identity(self.sandbox, "build-sandbox"):
            raise DependencyError("compiler-sandbox-mutated")
        for name, expected in self.shared.items():
            if file_identity(Path(name).resolve(strict=True), "compiler-host-library", 64 * 1024 * 1024) != expected:
                raise DependencyError("compiler-host-runtime-mutated")
        for row in self.receipt.get("preprocessorInputs", []):
            path = regular_path(Path(row["path"])).resolve(strict=True)
            item = file_identity(path, "preprocessor-input", 64 * 1024 * 1024) if path.stat().st_size else {
                "digest": digest(b""), "size": 0}
            if item["digest"] != row["digest"] or item["size"] != row["size"]:
                raise DependencyError("compiler-preprocessor-input-mutated")
