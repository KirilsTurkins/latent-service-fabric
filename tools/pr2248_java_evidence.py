"""Temporary exact-preimage Java failure-evidence repair and verification."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
WORKFLOW = '.github/workflows/java-guest-feasibility.yml'
CONTRACT = 'tools/ci/contracts/workflows/java-guest-feasibility.yml/jobs/compiler-component.json'
TEST = 'tools/tests/test_java_published_http.py'
EXPECTED = {WORKFLOW: '3cbf02676c7ea855b4fd151d0c8c3d5f3b1ba181',
    CONTRACT: '2669b8ba21e0f47c42b1799c7745c5e39cf8a02e', TEST: 'd18a90db6f8c8455cc57824eac346eeda24ee730'}
for name, sha in EXPECTED.items():
    raw = (ROOT/name).read_bytes()
    assert hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest() == sha, name

methods = '''    def test_published_http_failure_artifacts_keep_control_results_not_private_workspaces(self):
        from fnmatch import fnmatchcase
        from tools.ci_lane_inventory import workflow_model
        root = Path(__file__).resolve().parents[2]
        model = workflow_model((root / '.github/workflows/java-guest-feasibility.yml').read_text())
        steps = model['jobs']['compiler-component']['steps']
        retention = next(step for step in steps
                         if step.get('name') == 'Retain diagnostics, generated source and component candidates')
        self.assertEqual(retention['if'], 'always()')
        paths = retention['with']['path'].splitlines()
        for branch in ('http-request/provider', 'webb-node'):
            prefix = '${{ runner.temp }}/java-published-http/campaign/' + branch + '/'
            for leaf in ('FAILED.json', 'controls/042.json', 'controls/timing-042.json',
                         'controls/unexpected-control-diagnostics.json'):
                with self.subTest(branch=branch, retained=leaf):
                    self.assertTrue(any(fnmatchcase(prefix + leaf, pattern) for pattern in paths), leaf)
            for leaf in ('node/config.json', 'client/config.json', 'peer/authorization',
                         'releases/publisher-key.json', 'controls/credentials.json',
                         'controls/raw.log', 'controls/0042.json'):
                with self.subTest(branch=branch, excluded=leaf):
                    self.assertFalse(any(fnmatchcase(prefix + leaf, pattern) for pattern in paths), leaf)

    def test_published_http_evidence_job_matches_its_reviewed_contract(self):
        from tools.ci_lane_inventory import structural_workflow, workflow_model
        root = Path(__file__).resolve().parents[2]
        model = structural_workflow(workflow_model(
            (root / '.github/workflows/java-guest-feasibility.yml').read_text()))
        contract = read_json(root / 'tools/ci/contracts/workflows/java-guest-feasibility.yml/jobs/compiler-component.json')
        self.assertEqual(model['jobs']['compiler-component'], contract['definition'])

'''
p = ROOT/TEST
old = p.read_text()
assert old.count('class PublishedJavaHttp(unittest.TestCase):\n') == 1
p.write_text(old.replace('class PublishedJavaHttp(unittest.TestCase):\n', 'class PublishedJavaHttp(unittest.TestCase):\n'+methods))
negative = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'tools.tests.test_java_published_http.PublishedJavaHttp.test_published_http_failure_artifacts_keep_control_results_not_private_workspaces'], capture_output=True, text=True)
assert negative.returncode != 0 and 'AssertionError: False is not true' in negative.stderr
print('Original retention failure reproduced', flush=True)
from tools.ci_lane_inventory import structural_workflow, workflow_model
before = structural_workflow(workflow_model((ROOT/WORKFLOW).read_text()))
contract = json.loads((ROOT/CONTRACT).read_text())
assert before['jobs']['compiler-component'] == contract['definition']
added = []
source = (ROOT/WORKFLOW).read_text()
for branch in ('http-request/provider', 'webb-node'):
    prefix = '${{ runner.temp }}/java-published-http/campaign/'+branch+'/'
    anchor = '            '+prefix+'controls/standard-*.json\n'
    assert source.count(anchor) == 1
    extra = [prefix+leaf for leaf in ('FAILED.json', 'controls/[0-9][0-9][0-9].json',
             'controls/timing-[0-9][0-9][0-9].json', 'controls/unexpected-control-diagnostics.json')]
    source = source.replace(anchor, anchor+''.join('            '+path+'\n' for path in extra))
    added.extend(extra)
(ROOT/WORKFLOW).write_text(source)
after = structural_workflow(workflow_model(source))
normalized = deepcopy(after)
step = next(row for row in normalized['jobs']['compiler-component']['steps']
            if row.get('name') == 'Retain diagnostics, generated source and component candidates')
for name in added:
    assert step['with']['path'].count(name+'\n') == 1
    step['with']['path'] = step['with']['path'].replace(name+'\n', '')
assert normalized == before, 'commands, permissions or unrelated policy changed'
contract['definition'] = after['jobs']['compiler-component']
contract['reviewReason'] = 'Retain bounded published Java HTTP failure summaries, numeric control results, timings and read-only diagnostics; preserve commands, permissions, deadlines and private-workspace exclusions.'
(ROOT/CONTRACT).write_text(json.dumps(contract, sort_keys=True, separators=(',', ':'))+'\n')
print('Only eight bounded public-evidence paths added; other workflow behavior unchanged', flush=True)
