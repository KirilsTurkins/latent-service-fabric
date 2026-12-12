"""Stage the pinned Rollup compiler and its portable parser in the existing isolation."""
import base64
import hashlib
import io
import tarfile

from tools.rust_capsule_project import read_file

ROOT = 'sdk/typescript-guest/ports/rollup/'
ARCHIVE = ROOT + 'wasm-node-4.70.0.tgz'
DECLARATIONS = 'sdk/typescript-guest/runtime/node-library-types.d.ts'
INTEGRITY = 'BAyFWt1lFsQpQfKVYZAW7dkJOnzpBWmaXO2WcdgPsc57Hn7S7YPtTtAVdARL86RVZZfDv51sbFr6LZz/nUiKOA=='
RECIPE = ('tools/typescript_guest/rollup_tool.py', 'tools/typescript_guest/optimize_optional_builtins.mjs',
          ARCHIVE, DECLARATIONS, ROOT + 'LICENSE.md')
FILES = ('dist/rollup.js', 'dist/native.js', 'dist/shared/fsevents-importer.js',
         'dist/shared/node-entry.js', 'dist/shared/parseAst.js', 'dist/shared/rollup.js',
         'dist/wasm-node/bindings_wasm.js', 'dist/wasm-node/bindings_wasm_bg.wasm')


# Exact declarations captured before adding type-only aliases for published
# clients. Only data files can select these earlier shapes, never runtime code.
PRIOR_TYPES = {
    'crypto.d.ts': '2bf3f22eb9350737f863fdbc2c075d7a877dd7d9f670c1c31ce41cedea1d47a7',
    'net.d.ts': 'd21b97ed00740b05a05d4efc28999ce2479bde3322c4fa280efa81fa62fa9911',
    'tls.d.ts': '44732d594d3a0bdff053fd4e5ce43b8d0381d47c26e000384abf8759f9a08f8c',
    'node-library-types.d.ts': 'db66647949ed575fee3443dc59bd0aeca883c95af0a7859a70d35059deaa1317',
}


def declaration(root, path, captured=None):
    if captured is not None and hashlib.sha256(captured).hexdigest() == PRIOR_TYPES[path.split('/')[-1]]:
        return captured
    return read_file(root / path)


def stage(root, destination):
    data = read_file(root / ARCHIVE, 2 * 1024 * 1024)
    if base64.b64encode(hashlib.sha512(data).digest()).decode('ascii') != INTEGRITY:
        raise ValueError('typescript-rollup-archive-integrity')
    destination.mkdir()
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
        for name in FILES:
            member = archive.getmember('package/' + name)
            if not member.isfile() or not 0 < member.size <= 2 * 1024 * 1024:
                raise ValueError('typescript-rollup-compiler-file')
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as output:
                output.write(archive.extractfile(member).read())
    return destination / 'dist/rollup.js'
