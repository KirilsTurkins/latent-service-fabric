"""Run the source repair with each remaining fork's actual tooling scope."""
import hashlib
import sys
import types
import urllib.request

URL = 'https://raw.githubusercontent.com/KirilsTurkins/latent-service-fabric/e697111974b1e6abef41f11f255be9b8c46a83b2/.pr2254/repair_action.py'
with urllib.request.urlopen(URL, timeout=30) as response:
    raw = response.read(100000)
assert hashlib.sha256(raw).hexdigest() == 'bd9de60594a8f793ac41bd3faed472a89acdd20de805a0b8befd00572d8ed1d0'
text = raw.decode()
changes = [
    ("    for guard in sorted((ROOT / '.lsf-source').glob('verify*.mjs')):",
     "    if name == 'lsf-bytecodealliance-actions':\n        run('npm', 'run', 'format')\n    for guard in sorted((ROOT / '.lsf-source').glob('verify*.mjs')):"),
    ("    run('node', str(regression))\n    for command in ('format-check', 'format:check'):",
     "    run('node', str(regression))\n    if name == 'lsf-deploy-pages':\n        run(str(ROOT / 'node_modules/.bin/prettier'), '--write', str(regression))\n    for command in ('format-check', 'format:check'):"),
    ("    if 'lint:check' in scripts:\n", "    if name == 'lsf-attest':\n        run('npm', 'run', 'lint:eslint', '--', 'src', '__tests__')\n        run('npm', 'run', 'lint:markdown')\n        for control in sorted((ROOT / '.lsf-source').glob('*')):\n            if control.suffix in {'.mjs', '.cjs'}:\n                run('node', '--check', str(control))\n    elif 'lint:check' in scripts:\n"),
    ("or path.startswith(('.lsf-source/', 'dist/')), path", "or path.startswith(('.lsf-source/', 'dist/')) or (result['repository'] == 'KirilsTurkins/lsf-bytecodealliance-actions' and path in {'src/action.ts', 'src/action.test.ts', 'src/wasmtime.ts'}), path"),
    ("    for path in ('package.json', 'package-lock.json', '.lsf-source', 'dist'):\n", "    if result['repository'] == 'KirilsTurkins/lsf-bytecodealliance-actions':\n        run('git', 'add', '--', 'src/action.ts', 'src/action.test.ts', 'src/wasmtime.ts')\n    for path in ('package.json', 'package-lock.json', '.lsf-source', 'dist'):\n"),
]
for before, after in changes:
    assert text.count(before) == 1, before
    text = text.replace(before, after)
recipe = types.ModuleType('authenticated_recipe')
recipe.__file__ = __file__
exec(compile(text, URL, 'exec'), recipe.__dict__)
assert recipe.os.environ['GITHUB_REPOSITORY'] in {'KirilsTurkins/lsf-attest', 'KirilsTurkins/lsf-deploy-pages', 'KirilsTurkins/lsf-bytecodealliance-actions'}
{'build': recipe.build, 'publish': recipe.publish}[sys.argv[1]]()
