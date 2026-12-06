"""Stage the pinned WASI SDK 29 C compiler, archiver and WASIp2 C headers."""
from pathlib import Path
import os

from tools.application_dependency_store import DependencyError, read_bytes, regular_path
from tools.build_snapshot import canonical, digest
from tools.rust_compiler_environment import TARGET_C_DIGEST, TARGET_C_FILES, TARGET_C_TOOLS

DIRECTORIES = ('lib/clang/21/include', 'share/wasi-sysroot/include/wasm32-wasip2')
FILES = ('VERSION', 'bin/clang.cfg', *TARGET_C_TOOLS.values(),
         'lib/libclang-cpp.so.21.1-wasi-sdk', 'lib/libLLVM.so.21.1-wasi-sdk')
TOTAL_BYTES = 140_003_318


def stage(source: Path, destination: Path) -> dict[str, Path]:
    """Copy only the paths covered by the independently hashed release inventory."""
    source = regular_path(source).resolve(strict=True)
    names = list(FILES)
    visited = 0
    for directory in DIRECTORIES:
        start = regular_path(source / directory)
        if not start.is_dir():
            raise DependencyError('wasi-target-c-headers-unavailable')
        for parent, directories, files in os.walk(start, followlinks=False):
            visited += len(directories) + len(files)
            if visited > 4096 or len(names) + len(files) > TARGET_C_FILES:
                raise DependencyError('wasi-target-c-archive-tree-limit')
            for name in directories:
                regular_path(Path(parent) / name)
            names.extend((Path(parent) / name).relative_to(source).as_posix() for name in files)
    if len(names) != TARGET_C_FILES:
        raise DependencyError('wasi-target-c-release-inventory')

    destination.mkdir(mode=0o700)
    rows, total = [], 0
    for name in sorted(names):
        data = read_bytes(source / name, min(64 * 1024**2, TOTAL_BYTES - total))
        total += len(data)
        rows.append({'path': name, 'digest': digest(data), 'size': len(data)})
        out = destination / name
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open('xb') as stream:
            stream.write(data)
        out.chmod(0o500 if name in TARGET_C_TOOLS.values() else 0o400)
    if total != TOTAL_BYTES or digest(canonical(rows)) != TARGET_C_DIGEST:
        raise DependencyError('wasi-target-c-release-identity')
    return {name: destination / relative for name, relative in TARGET_C_TOOLS.items()}
