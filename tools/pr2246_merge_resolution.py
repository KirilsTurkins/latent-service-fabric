"""Temporary exact-parent merge resolution; no ref updates or release authority."""
from pathlib import Path
import ast
import base64
import hashlib
import json
import os
import subprocess
import sys

HEAD = '8f01efd9ec78c6db75df280a7ab70e5fcf1e90cf'
BASE = '7f361ca7dc5366656318fd5370d227c602987bd5'
work = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=True)
os.chdir(work)
def git(*args):
    return subprocess.check_output(['git', *args], timeout=120)
assert git('rev-parse', 'HEAD').decode().strip() == HEAD
git('fetch', '--no-tags', '--depth=64', 'origin', BASE)
git('config', 'user.name', 'PR integration validation')
git('config', 'user.email', 'validation@example.invalid')
merged = subprocess.run(['git', 'merge', '--no-commit', '--no-ff', BASE], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
assert merged.returncode == 1, merged.stdout.decode()
(out / 'merge.log').write_bytes(merged.stdout)
conflicts = {}
for entry in git('ls-files', '-u', '-z').decode().split('\0'):
    if entry:
        metadata, name = entry.split('\t', 1)
        mode, blob, stage = metadata.split()
        conflicts.setdefault(name, {})[stage] = git('cat-file', 'blob', blob).decode()
assert len(conflicts) == 15

def take(name, stage):
    (work / name).write_bytes(conflicts[name][stage].encode())
def replace(text, old, new):
    assert text.count(old) == 1, (old, text.count(old))
    return text.replace(old, new, 1)
def method(source, name):
    nodes = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(nodes) == 1
    n = nodes[0]
    return ''.join(source.splitlines(True)[n.lineno - 1:n.end_lineno])

name = '.github/security/exceptions.json'
policies = [json.loads(conflicts[name][s]) for s in ('2', '3')]
for policy in policies:
    for item in policy['exceptions']:
        item.pop('rationale'); item.pop('review')
assert policies[0] == policies[1] and len(policies[0]['exceptions']) == 22
canonical = 'docs/evidence/security-false-positive-review-2026-11-29.json'
archived = 'docs/evidence/security-false-positive-review-pr2246-2026-11-29.json'
(work / archived).write_bytes(conflicts[canonical]['2'].encode())
for name in ('.github/security/exceptions.json', canonical):
    take(name, '3')
for name in ('tools/ci/contracts/workflows/dotnet-guest-development.yml/workflow.json', 'tools/ci/contracts/workflows/dotnet-guest.yml/workflow.json'):
    a, b = [json.loads(conflicts[name][s]) for s in ('2', '3')]
    assert {k for k in set(a) | set(b) if a.get(k) != b.get(k)} == {'reviewReason'}
    take(name, '3')
for name in ('docs/development/angular-build-evidence.md', 'examples/renderer-profile/README.md', 'tools/browser-boundary/build.mjs', 'tools/go_network_deadline_reference.py'):
    take(name, '2')
for name in ('tools/tests/test_java_namespace_read_backpressure.py', 'tools/native_loader_boundary.py'):
    take(name, '3')
name = 'apps/latentd/src/config/state/tests.rs'
(work / name).write_text(conflicts[name]['2'] + '\nmod combined_effects;\n')
name = 'tools/tests/test_go_deadline_provider_contract.py'
anchor = "            (b'observation && timeout == Some(0)', b'timeout == Some(0)'),\n"
extra = """            (b'let observation = direction == 2\\n            && !socket.protected_owner()',
             b'let observation = direction == 2'),
            (b'!socket.host_tls() || timeout == Some(0)', b'!socket.host_tls() || timeout.is_some()'),
            (b'!socket.host_tls() || timeout == Some(0)', b'!socket.host_tls()'),
"""
(work / name).write_text(replace(conflicts[name]['2'], anchor, anchor + extra))
name = 'tools/tests/test_go_network_deadline_contract.py'
text = replace(conflicts[name]['2'], 'let observation = direction == 2 && !socket.protected_owner()\n            && (!socket.host_tls() || timeout == Some(0));', 'let observation = direction == 2 && !socket.protected_owner() && (!socket.host_tls() || timeout == Some(0));')
extra = method(conflicts[name]['3'], 'test_observation_exception_is_only_unprotected_readiness_and_immediate_tls')
anchor = '    def test_tls_observation_requires_a_zero_time_linux_poll_on_an_unprotected_owner(self):\n'
(work / name).write_text(replace(text, anchor, extra + '\n\n' + anchor))
name = 'tools/tests/test_go_write_progress.py'
anchor = "                             (deadline.MATERIALS[2],b'direction == 2\\n            && !socket.protected_owner()\\n            && (!socket.host_tls() || timeout == Some(0))'),\n"
(work / name).write_text(replace(conflicts[name]['3'], anchor, anchor + "                             (deadline.MATERIALS[2],b'(!socket.host_tls() || timeout == Some(0))'),\n"))
name = 'tools/tests/test_guest_compatibility_recipes.py'
extra = '\n\n'.join(method(conflicts[name]['3'], n) for n in ('test_advertised_profile_does_not_remove_other_supported_host_manifests', 'test_distribution_refuses_each_missing_supported_manifest_without_fallback'))
extra = replace(extra, 'str(failure.exception.filename).endswith(name)', 'Path(failure.exception.filename).as_posix().endswith("/source/" + name)')
(work / name).write_text(replace(conflicts[name]['2'], '\n\nif __name__ == "__main__":', '\n\n' + extra + '\n\nif __name__ == "__main__":'))
name = 'tools/tests/test_renderer_dependencies.py'
p = work / name
old = '''        pin = re.search(r"^const angular = '([^']+)';$", script, re.MULTILINE)
        self.assertIsNotNone(pin, "browser boundary requires an explicit reviewed framework pin")
        self.assertEqual(pin.group(1), profile["angular"])
'''
new = '''        manifest = json.loads((ROOT / "examples/renderer-profile/package.json").read_bytes())
        pin = manifest["dependencies"]["@angular/core"]
        self.assertRegex(pin, r"^[0-9]+\\.[0-9]+\\.[0-9]+$")
        self.assertEqual(pin, profile["angular"])
        self.assertIn("path.join(root, 'examples/renderer-profile/package.json')", script)
        self.assertIn("const angular = profile.dependencies['@angular/core'];", script)
        self.assertIn("assert.equal(typeof angular, 'string');", script)
        self.assertIn(r"assert.match(angular, /^[0-9]+\\.[0-9]+\\.[0-9]+$/);", script)
'''
p.write_text(replace(p.read_text(), old, new))

expected = dict(line.split(' ', 1) for line in '''.github/security/exceptions.json e2f15868694d95bd1da15a17865f113e492c3f04
.github/workflows/java-guest-feasibility.yml f9d434b37e5d4eed325f1235f5f0b1eacc9ecd31
apps/latentd/src/config/state/tests.rs 2193da7d0579ebc844ecc0e0c6d91160023b3969
apps/latentd/src/config/state/tests/combined_effects.rs dd8b1e18ed166ba5943119400ada396cb9becf38
crates/latent-capabilities/src/broker/pools/client/dial_custody_tests.rs 295972b1acd368d657c09db766e1c620664d8e46
docs/component-development/angular-build.md 0ba68643dcc5875b8fee7ded72948685423e68e3
docs/component-development/library-compatibility.md 08e68784ed4a449635c524fc5c12898853f386d3
docs/evidence/security-false-positive-review-2026-11-29.json 4b6265bd3d317b0f2c2310166a813df13f3a1cee
docs/evidence/security-false-positive-review-pr2246-2026-11-29.json 54393957adcf9cad19ca344cb7d1a51d7f1c888e
docs/runtime/angular-renderer-profile.md 1760d0017c295e5420882cc1a7de053ec59600e8
docs/security/browser-boundary.md a61c1e179fdde1299b443716806cb3bbf8078b9f
docs/testing/evidence/pr2248-ci-repair-2026-11-29.json 562101d599a475311d4465c5734eb46b3632af7b
docs/testing/evidence/sdk-catalogue-free-link-diagnostics-2026-11-24.json 6f840fc3adf148e85df5b9c53015f454ac3eac86
examples/renderer-profile/profile.json 14e5b3cde3d7d0396d5cdc11a8ffd9e2f7a28146
tools/c_guest/threading_compatibility.py 38e0a15a6e96c62032758a16c0dacf21f621881c
tools/ci/contracts/workflows/dotnet-guest-development.yml/workflow.json 8a38bdbca7f1b45a7f1dcdfc4d26f44573678fed
tools/ci/contracts/workflows/dotnet-guest.yml/workflow.json 4b7109ffbda0ee102d758a9c4a01a5d062fdd53b
tools/ci/contracts/workflows/java-guest-feasibility.yml/jobs/compiler-component.json 60ed735f540d78cf62fd6fdc4d3f7bfd993e7f63
tools/dev_guest_recipe.py ee8f407560e1dd6b2dde34bc7f5335d2a238f18a
tools/dev_workflow/build.py 183e5ac1ea8bed6a1f289df4255c73c5e9df1775
tools/dev_workflow/cli.py 37c1f3a0b6f10c4e3b3411b2af888eb1caefc7c8
tools/dev_workflow/common.py 418a8b0bc0b3ccecc9782f7ae53abfc6dbb58690
tools/dev_workflow/helper.py 26c7663ca2a5c7381b6f67e82d78ee96140fd803
tools/dev_workflow/protocol.py d6056f4141af787d1a918e739a334be422576a5f
tools/dev_workflow/watch.py 7d811da5007a37fa829110dc3e22dd3d99d7fe48
tools/guest_compatibility_build.py 211a5923e0da6bd8aa7db43a9a3e30ef8fd00390
tools/native_loader_boundary.py b34e93329582f17abbaa83c3262e74ecb68eaa52
tools/tests/test_c_threading_compatibility.py f69ca04423fee56d28f9275ba7aa26072e5d4a2e
tools/tests/test_dev_contracts.py c7521e3929fb84123b54925d4adf64a9a9d03624
tools/tests/test_dev_link_diagnostics.py 137c6aa413f26bfe84ea1b393984c4c0f7feab3e
tools/tests/test_dev_workflow.py a25642b7cb169e27454bf1fd4e028ad6405b0eb1
tools/tests/test_go_deadline_provider_contract.py feab31c318da7e91bfd1d3eb44d26ae42b2aa97a
tools/tests/test_go_network_deadline_contract.py 89206e7275fd5aecd5c0a5959978842a4d3b0ca5
tools/tests/test_go_write_progress.py 2b112a917f51fc331a3349cfc6d812827ce497dc
tools/tests/test_guest_compatibility_profiles.py 067ad54281fc93bdc9773412e1536ea37e0e280c
tools/tests/test_guest_compatibility_recipes.py 91d3874203ecc42d152494209f077d506fcc884f
tools/tests/test_java_namespace_read_backpressure.py 107e3acc152b4fb8f9e7667c096094bba61b0d20
tools/tests/test_java_published_http.py 8f53c39726381d39bd121f7147cd73ff7f20c19b
tools/tests/test_java_scratch_wiring.py e0cb674adb565679f846b6895ea8bd4091a2429c
tools/tests/test_native_loader_boundary.py b6b7a8c5b7170502a943044bd48c1183cf139cb2
tools/tests/test_renderer_dependencies.py be6543832589ed7ebdbc0c810b8f982daea08760'''.splitlines())
custom = ['apps/latentd/src/config/state/tests.rs', 'tools/tests/test_go_deadline_provider_contract.py', 'tools/tests/test_go_network_deadline_contract.py', 'tools/tests/test_go_write_progress.py', 'tools/tests/test_guest_compatibility_recipes.py', 'tools/tests/test_native_loader_boundary.py', 'tools/tests/test_renderer_dependencies.py']
for name, blob in expected.items():
    data = (work / name).read_bytes()
    assert hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest() == blob, name
    assert not any(line.startswith((b'<<<<<<< ', b'=======', b'>>>>>>> ')) for line in data.splitlines()), name
    if name.endswith('.py'):
        ast.parse(data, filename=name)
sys.path.insert(0, str(work))
from tools.ci_python_policy import require_no_new_controls
for name in expected:
    if name.startswith('tools/tests/') and name.endswith('.py'):
        after = (work / name).read_text()
        for rev in (HEAD, BASE):
            old = subprocess.run(['git', 'show', rev + ':' + name], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            if old.returncode == 0:
                before = old.stdout.decode()
                require_no_new_controls(before, after)
                def cases(text):
                    return {n.name for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name.startswith('test_')}
                assert cases(before) <= cases(after), (name, rev)
git('add', '--', *conflicts, archived)
assert not git('ls-files', '-u')
changed = set(git('diff', '--name-only', HEAD).decode().splitlines())
assert changed == set(expected), (changed - set(expected), set(expected) - changed)
git('diff', '--check', HEAD)
for name in ('sdk/go-guest/runtime/net_stream.go.in', 'sdk/go-guest/capabilities/network.go.in'):
    assert (work / name).read_bytes() == git('show', HEAD + ':' + name)
(out / 'resolution.json').write_text(json.dumps({'head': HEAD, 'development': BASE, 'conflicts': sorted(conflicts), 'resolvedBlobs': expected, 'goReadCodeUnchanged': True, 'securityIdentitiesUnchanged': True, 'parentTestMethodsPreserved': True}, indent=2) + '\n')
(out / 'resolved.patch').write_bytes(git('diff', HEAD))
(out / 'blobs.json').write_text(json.dumps({name: base64.b64encode((work / name).read_bytes()).decode() for name in custom}) + '\n')
print('All 15 conflicts resolved; 41 exact reviewed file identities match. Both parent test inventories retained.')
