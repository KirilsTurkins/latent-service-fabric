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
