"""Select the installed socket programme when this PR's compiled tree also identifies its head."""
import argparse
from pathlib import Path
import re
import subprocess


SOCKET_PATHS = (
    '.github/workflows/typescript-guest.yml',
    'tools/typescript_guest/stream_ci.py', 'tools/typescript_guest/optional_builtin_imports.mjs',
    'tools/typescript_guest/optimize_optional_builtins.mjs', 'tools/typescript_guest/rollup_tool.py',
    'sdk/typescript-guest/ports/rollup/**',
    'tools/typescript_guest/node_net*.mjs', 'tools/typescript_guest/node_tls.mjs',
    'tools/typescript_guest/tls_profile.py', 'tools/qualify_typescript_guest_tls.py',
    'tools/typescript_guest/node-inspect-*.mjs', 'tools/typescript_guest/util_profile.py',
    'sdk/typescript-guest/ports/node-inspect-extracted/**', 'sdk/typescript-guest/runtime/util.d.ts',
    'sdk/typescript-guest/runtime/node-util-notices.txt',
    'tools/typescript_guest/node_fs.mjs', 'tools/typescript_guest/fs_profile.py', 'sdk/typescript-guest/runtime/fs.d.ts',
    'tools/typescript_guest/node_zlib.mjs', 'tools/typescript_guest/pako-*.mjs', 'tools/typescript_guest/zlib_profile.py',
    'sdk/typescript-guest/runtime/zlib.d.ts', 'sdk/typescript-guest/runtime/node-zlib-notices.txt',
    'tools/typescript_guest/node_crypto.mjs', 'tools/typescript_guest/crypto*', 'sdk/typescript-guest/runtime/crypto.d.ts',
    'tools/typescript_guest/node_url.mjs', 'tools/typescript_guest/node_querystring.mjs',
    'tools/typescript_guest/url_*.mjs', 'tools/typescript_guest/url_profile.py',
    'sdk/typescript-guest/runtime/url.d.ts', 'sdk/typescript-guest/runtime/querystring.d.ts',
    'tools/qualify_typescript_heap.py', 'tools/typescript_guest/heap_probe.py', 'sdk/typescript-guest/probes/heap/**',
    'tools/guest_tls*.py', 'tools/fixtures/typescript-standard-tls/**', 'sdk/guest-tls/**',
    'sdk/typescript-guest/runtime/tls.d.ts', 'sdk/typescript-guest/templates/tls-client.ts',
    'sdk/c-guest/ports/mbedtls/configure.cmake',
    'tools/qualify_stream_reachability.py', 'tools/sdk_resolution_cost.py', 'tools/sdk_network_residency.py',
    'tools/stream_operator_client.py', 'tools/sdk_runtime_costs.py',
    'tools/stream_reachability_*.py',
    'tools/qualify_typescript_socket_pipes.py',
    'tools/qualify_typescript_nodemailer_streams.py',
    'sdk/typescript-guest/templates/stream-reachability.ts',
    'crates/latent-wasmtime/tests/typescript_import_borrow_release/node_net.rs',
)


def selected(root: Path, head: str) -> bool:
    if re.fullmatch(r'[0-9a-f]{40}', head) is None:
        raise ValueError('invalid pull request head')

    def revision(ref):
        return subprocess.check_output(['git', 'rev-parse', '--verify', ref], cwd=root,
                                       text=True, timeout=15).strip()

    if revision('HEAD^2') != head:
        raise ValueError('checkout does not contain this pull request head')
    if revision('HEAD^{tree}') != revision('HEAD^2^{tree}'):
        return False
    change = subprocess.run(['git', 'diff', '--quiet', 'HEAD^1', 'HEAD', '--', *SOCKET_PATHS],
                            cwd=root, timeout=30)
    if change.returncode not in (0, 1):
        change.check_returncode()
    return change.returncode == 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('head')
    args = parser.parse_args()
    print('qualify=' + str(selected(Path.cwd(), args.head)).lower())


if __name__ == '__main__':
    main()
