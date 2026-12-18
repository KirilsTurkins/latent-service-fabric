"""Select finite NativeAOT support from declared authority and emitted imports."""
from __future__ import annotations

CLOCK = "latent:clock/monotonic@0.1.0"
WALL = "latent:clock/wall@0.1.0"
ACTIVATION = "latent:runtime/activation@0.1.0"
HTTP = "latent:http/streaming@0.3.0"
RANDOM = "latent:random/random@0.1.0"
LOG = "latent:log/log@0.1.0"
WASI_STDIO = frozenset({"wasi:cli/stdout@0.2.6", "wasi:cli/stderr@0.2.6"})
TASK_PROFILE = 'dotnet-managed-tasks-v1'
TASK_IMPORTS = frozenset((CLOCK, WALL, RANDOM, ACTIVATION))
SOCKET_PROFILE = 'dotnet-standard-tcp-v1'
MANAGED_SOCKET_PROFILE = 'dotnet-managed-tcp-v1'
SOCKET_PROFILES = (SOCKET_PROFILE, MANAGED_SOCKET_PROFILE)
STREAM = 'latent:network/streams@0.1.0'
NONBLOCKING = 'latent:network-nonblocking/streams@0.2.0'
WASI_TCP = frozenset('wasi:sockets/' + name + '@0.2.6' for name in
                     ('instance-network', 'network', 'tcp', 'tcp-create-socket'))
WASI_SOCKETS = WASI_TCP | {
    'wasi:sockets/udp@0.2.6', 'wasi:sockets/udp-create-socket@0.2.6', 'wasi:sockets/ip-name-lookup@0.2.6'}
SOCKET_WORLD = 'sdk/dotnet-guest/runtime/socket/wit/world.wit'
MANAGED_SOCKET_WORLD = 'sdk/dotnet-guest/runtime/socket/managed.wit'
ADAPTERS = {
    'socket': ('dotnet-socket-runtime', 'socket-runtime.wasm'),
    'socket-managed': ('dotnet-managed-socket-runtime', 'managed-socket-runtime.wasm'),
    "closed": ("dotnet-closed-runtime", "runtime.wasm"),
    "runtime": ("dotnet-activation-runtime", "activation-runtime.wasm"),
    "http": ("dotnet-http-runtime", "http-runtime.wasm"),
    "entropy": ("dotnet-noncrypto-entropy", "noncrypto-entropy.wasm"),
    "wall": ("dotnet-wall-clock-runtime", "wall-clock-runtime.wasm"),
    "closed-logging": ("dotnet-closed-logging-runtime", "closed-logging-runtime.wasm"),
    "runtime-logging": ("dotnet-activation-logging-runtime", "activation-logging-runtime.wasm"),
    "http-logging": ("dotnet-http-logging-runtime", "http-logging-runtime.wasm"),
    "runtime-managed": ("dotnet-managed-activation-runtime", "managed-activation-runtime.wasm"),
    "http-managed": ("dotnet-managed-http-runtime", "managed-http-runtime.wasm"),
    "runtime-managed-logging": ("dotnet-managed-activation-logging-runtime", "managed-activation-logging-runtime.wasm"),
    "http-managed-logging": ("dotnet-managed-http-logging-runtime", "managed-http-logging-runtime.wasm"),
}
EXAMPLES = tuple("tools/toolchain-smoke/examples/" + example.replace("-", "_") + ".rs"
                 for example, _binary in ADAPTERS.values())
WASI_HTTP_IMPORTS = frozenset({
    "wasi:http/types@0.2.0", "wasi:http/outgoing-handler@0.2.0"})
WASI_INSECURE_IMPORTS = frozenset({
    "wasi:random/insecure@0.2.0", "wasi:random/insecure@0.2.6"})
WASI_WALL = "wasi:clocks/wall-clock@0.2.6"
WASI_IMPORTS = frozenset(
    "wasi:" + name + "@0.2.6" for name in (
        "cli/environment", "cli/exit", "cli/stdin", "cli/stdout", "cli/stderr",
        "cli/terminal-input", "cli/terminal-output", "cli/terminal-stdin",
        "cli/terminal-stdout", "cli/terminal-stderr", "clocks/monotonic-clock",
        "clocks/wall-clock", "io/error", "io/poll", "io/streams",
        "filesystem/preopens", "filesystem/types", "random/random")) | WASI_HTTP_IMPORTS | WASI_INSECURE_IMPORTS


def available_adapters(root):
    selected = dict(ADAPTERS)
    for name, world in (('socket', SOCKET_WORLD), ('socket-managed', MANAGED_SOCKET_WORLD)):
        example = 'tools/toolchain-smoke/examples/' + ADAPTERS[name][0].replace('-', '_') + '.rs'
        present = (root / world).is_file()
        if present != (root / example).is_file():
            raise ValueError('dotnet-runtime-incomplete-socket-sdk')
        if not present:
            del selected[name]
    if 'socket-managed' in selected and 'socket' not in selected:
        raise ValueError('dotnet-runtime-incomplete-socket-sdk')
    return selected


def select(declared: list[str], emitted: list[str], *, managed_work: bool = False) -> str:
    """An emitted WASI dependency is never a grant of LSF network authority.

    The caller extracts these identities from bounded authoritative wasm-tools
    graphs. Exact resource and operation shapes are then checked by actual
    component composition and the normal frozen host-ABI admission checks.
    """
    if type(managed_work) is not bool:
        raise ValueError('dotnet-managed-work-selection')
    declarations, actual = set(declared), set(emitted)
    if len(declarations) != len(declared) or len(actual) != len(emitted):
        raise ValueError("dotnet-runtime-duplicate-import")
    if CLOCK not in declarations:
        raise ValueError("dotnet-runtime-requires-declared-monotonic-clock")
    if any(name.startswith("wasi:") for name in declarations):
        raise ValueError("dotnet-runtime-source-cannot-declare-ambient-wasi")
    socket = bool(actual & WASI_SOCKETS)
    socket_authority = {STREAM, NONBLOCKING} <= declarations
    for name in sorted(actual):
        if name in WASI_SOCKETS and socket_authority:
            continue
        if name.startswith("wasi:"):
            if name not in WASI_IMPORTS:
                raise ValueError("dotnet-runtime-unsupported-wasi-import:" + name)
        elif name not in declarations:
            raise ValueError("dotnet-runtime-undeclared-emitted-import:" + name)
    for name in sorted(declarations):
        if name.startswith("latent:runtime/activation@") and name != ACTIVATION:
            raise ValueError("dotnet-runtime-unsupported-activation-version:" + name)
        if name.startswith("latent:http/streaming@") and name != HTTP:
            raise ValueError("dotnet-runtime-unsupported-http-version:" + name)
        if name.startswith("latent:random/random@") and name != RANDOM:
            raise ValueError("dotnet-runtime-unsupported-entropy-version:" + name)
        if name.startswith("latent:log/log@") and name != LOG:
            raise ValueError("dotnet-runtime-unsupported-log-version:" + name)
        if name.startswith("latent:clock/wall@") and name != WALL:
            raise ValueError("dotnet-runtime-unsupported-wall-clock-version:" + name)
    if socket and (not WASI_TCP <= actual or LOG in declarations and WASI_STDIO & actual
                   or WASI_HTTP_IMPORTS & actual or managed_work != (ACTIVATION in declarations)
                   or (managed_work and not {CLOCK, WALL, RANDOM} <= declarations)):
        raise ValueError('dotnet-socket-unsupported-runtime-combination')
    if WASI_INSECURE_IMPORTS & actual and RANDOM not in declarations:
        raise ValueError("dotnet-runtime-noncrypto-entropy-requires-declaration")
    # Generated SDK calls already import typed HTTP directly and do not require
    # the default BCL adapter or its activation-owned pending-call machinery.
    # Select that adapter only for its declared authority AND the actual emitted
    # outgoing WASI HTTP graph. Declarations alone are not evidence of BCL use.
    if socket:
        return 'socket-managed' if managed_work else 'socket'
    if HTTP in declarations and ACTIVATION in declarations and WASI_HTTP_IMPORTS <= actual:
        if WASI_WALL in actual and WALL not in declarations:
            raise ValueError("dotnet-runtime-http-wall-clock-requires-declaration")
        profile = "http"
    else:
        profile = "runtime" if ACTIVATION in declarations else "closed"
    if managed_work:
        if profile not in ('runtime', 'http') or not {CLOCK, ACTIVATION, WALL, RANDOM} <= declarations:
            raise ValueError('dotnet-managed-work-authority-selection')
        profile += '-managed'
    return profile + "-logging" if LOG in declarations and WASI_STDIO & actual else profile


def additional(declared: list[str], emitted: list[str], *, managed_work: bool = False) -> tuple[str, ...]:
    """Only explicit declarations can enable the separate runtime facets.

    Secure WASI random is deliberately still supplied by the selected primary
    adapter's denial. This module never creates a provider or an entropy grant.
    """
    select(declared, emitted, managed_work=managed_work)
    actual = set(emitted)
    result = ("entropy",) if WASI_INSECURE_IMPORTS & actual else ()
    if WALL in declared and WASI_WALL in actual:
        result += ("wall",)
    return result


def wall_override(name, required, primary_exports, imports, exports) -> bool:
    """The named wall facet can replace only the primary's closed wall port.

    The compiler has already selected this facet from authoritative source
    declarations and actual raw imports. WAC remains responsible for checking
    the complete function and datetime type; no compatible-version fallback is
    permitted here. All facet bytes and inspected graphs are rechecked.
    """
    if name != "wall":
        return False
    if (set(imports) != {WALL} or set(exports) != {WASI_WALL}
            or WASI_WALL not in required or WASI_WALL not in primary_exports):
        raise ValueError("dotnet-runtime-wall-facet-shape")
    return True
