"""Fixed WASI reactor link inputs derived from the kit's own Zig distribution."""
from __future__ import annotations

from pathlib import Path
import tempfile

from tools.build_observation import build_environment, file_identity
from tools.build_process import run_bounded

# These are Zig's four implicit link inputs for the single-threaded C
# reactor target. No cache directories or user translation units are shipped.
INPUTS = (("crt1-reactor.o", "c-wasi-reactor-start"), ("libc.a", "c-wasi-libc"),
          ("libzigc.a", "c-wasi-zigc"), ("libcompiler_rt.a", "c-wasi-compiler-rt"))
INCLUDES = ("wasm-wasi-musl", "generic-musl", "wasm32-wasi-any", "any-wasi-any")
MAXIMUM = 8 * 1024 * 1024


def prepare(sdk: Path) -> None:
    """Run only on the Linux kit builder, before sealing the tool inventory."""
    from tools.dev_guest_tools import unpack_zig
    with tempfile.TemporaryDirectory(prefix="lsf-c-reactor-", dir="/tmp") as name:
        root = Path(name)
        zig = unpack_zig(sdk / "zig.tar.xz", root / "zig", lambda: None)
        environment = build_environment(root)
        cache = root / "global"
        environment.update(ZIG_GLOBAL_CACHE_DIR=str(cache), ZIG_LOCAL_CACHE_DIR=str(root / "local"))
        (root / "probe.c").write_text('#include <stdlib.h>\n'
            '__attribute__((export_name("alloc"))) void *alloc(int n) { return malloc(n); }\n',
            encoding="ascii")
        run_bounded([str(zig), "cc", "-target", "wasm32-wasi", "-O2", "-mexec-model=reactor",
                     "-Wl,--no-entry", "-Wl,--export-memory", "-Wl,-z,stack-size=65536",
                     "-Wl,--max-memory=67108864", "probe.c", "-o", "probe.wasm"],
                    root, environment, 300, 65536)
        collect(cache / "o", sdk / "zig-reactor")


def collect(objects: Path, destination: Path) -> None:
    destination.mkdir(mode=0o700)
    for filename, name in INPUTS:
        # Zig can leave two identical copies of the startup object.
        found = sorted(objects.glob("*/" + filename))
        if not 1 <= len(found) <= 2:
            raise ValueError("unexpected Zig reactor runtime outputs")
        target = destination / filename
        expected = file_identity(found[0], name, MAXIMUM)
        if any(file_identity(p, name, MAXIMUM) != expected for p in found[1:]):
            raise ValueError("ambiguous Zig reactor runtime output")
        with target.open("xb") as output:
            output.write(found[0].read_bytes())
        if file_identity(target, name, MAXIMUM) != expected:
            raise ValueError("Zig reactor runtime changed during capture")


def installed(tools: dict[str, Path]) -> tuple[dict, list[str]]:
    """Use only the authenticated compiler inventory beside the installed tools."""
    sdk = tools["wasm-tools"].parent.parent
    root = sdk / "zig-reactor"
    if (tools["wit-bindgen"].parent != sdk / "bin" or tools["wasm-tools"].parent != sdk / "bin"
            or root.is_symlink() or not root.is_dir()
            or {p.name for p in root.iterdir()} != {name for name, _ in INPUTS}):
        raise ValueError("incomplete installed Zig reactor runtime")
    inputs = {name: root / filename for filename, name in INPUTS}
    # -nostdlib suppresses both Zig's implicit libraries and its four WASI
    # include directories. Restore their exact search order with the same Zig.
    flags = ["-nostdlib"]
    for family in INCLUDES:
        flags.extend(["-isystem", str(tools["zig"].parent / "lib/libc/include" / family)])
    return inputs, flags + [str(path) for path in inputs.values()]
