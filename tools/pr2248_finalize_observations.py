"""Temporary review conductor: retain verified repairs, never move a repository ref."""
from __future__ import annotations

import ast
from dataclasses import replace
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.security_common import SecurityError
from tools.security_findings import Finding, apply_exceptions, finding, load_exceptions

WORK = Path(os.environ['RUNNER_TEMP'])
OUTPUT = WORK / 'finalized'
OUTPUT.mkdir()
FILES = []

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def retain(name, raw):
    path = ROOT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    FILES.append(name)

def document(name, value):
    retain(name, (json.dumps(value, indent=2, sort_keys=True) + '\n').encode())

def verified(name, checksum):
    raw = (WORK / name).read_bytes()
    assert sha(raw) == checksum, name
    return raw

# These exact files passed real npm/AOT/SSR and Rust qualification on the merge input.
for artifact, target, checksum in [
    ('angular/package.json', 'examples/renderer-profile/package.json', '3ee4f79645999890c78fef5b765a2545642244bac0aeaf9d4a503e3d1cf64e54'),
    ('angular/package-lock.json', 'examples/renderer-profile/package-lock.json', '0ac7ee2345916168488b5eee53757c2891eae9ee2ab0be6484a89eaeef9bc8e5'),
    ('state/tests.rs', 'apps/latentd/src/config/state/tests.rs', '409d8f461f79b2399db9d813baa718c5198fa94c64f101c37cf40fd1de51e349'),
    ('state/combined_effects.rs', 'apps/latentd/src/config/state/tests/combined_effects.rs', '2cb44c8e3bbcb6b9ef6136c0c713c2a89cc6e8a565b067fd397ad73f58f4fe03'),
]:
    retain(target, verified(artifact, checksum))
FILES.append('tools/tests/test_renderer_dependencies.py')

raw = verified('security/review.json', '2a6f5c7f53deb2d96371cb486fcc413a9d86e173f49036d53271ed49b14faa05')
scan = json.loads(raw)
assert scan['sourceRevision'] == 'ccdd5a82b7fd7a6ec48cfb09320b3e0487d9550d'
assert scan['exceptionsApplied'] is False
assert scan['scannerCanaries']['status'] == 'pass' and len(scan['scannerCanaries']['canaries']) == 8
policy = ROOT / '.github/security'
assert sha((policy / 'exceptions.json').read_bytes()) == scan['previousExceptionsSha256']
old = json.loads((policy / 'exceptions.json').read_bytes())['exceptions']
fields = ('scanner', 'finding', 'path', 'package', 'fingerprint')
identity = lambda item: tuple(item[key] for key in fields)
assert {identity(item) for item in old} == {identity(item) for item in scan['previousFindingsReproduced']}
for name, expected in scan['unchangedSourceFiles'].items():
    payload = (ROOT / name).read_bytes()
    assert {'sha256': sha(payload), 'bytes': len(payload)} == expected

# Confirm each full-file/location fingerprint against the checkout, then review the
# five additional observations as typed source/metadata, not raw scanner matches.
findings = [Finding(**item) for item in scan['findings']]
assert len(set(findings)) == 22
source_files = {}
for item in findings:
    payload = (ROOT / item.path).read_bytes()
    assert finding(item.scanner, item.finding, item.path, item.package, item.line, item.column, payload) == item
    source_files[item.path] = {'sha256': sha(payload), 'bytes': len(payload)}
new = [item for item in findings if identity(item.public()) not in {identity(row) for row in old}]
assert len(new) == 5
checks = []
for item in new:
    payload = (ROOT / item.path).read_bytes()
    if item.path == 'tools/qualify_c_http_media.py':
        tree = ast.parse(payload)
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call) and node.lineno == item.line]
        assert len(calls) == 1
        call = calls[0]
        assert isinstance(call.func, ast.Attribute) and call.func.attr == 'update'
        assert isinstance(call.func.value, ast.Name) and call.func.value.id == 'environment'
        keywords = {entry.arg: entry.value for entry in call.keywords}
        assert isinstance(keywords['GH_TOKEN'], ast.Name) and keywords['GH_TOKEN'].id == 'token'
        assert isinstance(keywords['GH_PROMPT_DISABLED'], ast.Constant) and keywords['GH_PROMPT_DISABLED'].value == '1'
        reason = 'Python environment update passes a runtime variable; the matched source expression contains no credential value'
    else:
        assert item.path in {'docs/testing/evidence/stream-credential-handoff-ready-2026-11-08.json',
                             'docs/testing/evidence/stream-credential-handoff-2026-11-08.json'}
        value = json.loads(payload)
        line = payload.decode().splitlines()[item.line - 1].strip().rstrip(',')
        row = json.loads('{' + line + '}')
        assert len(row) == 1
        name, blob = next(iter(row.items()))
        assert name in {'tools/outbound_stream_credential_scenario.py', 'tools/tests/test_outbound_stream_credential_scenario.py'}
        assert re.fullmatch('[0-9a-f]{40}', blob) and value['pythonSourceGitBlobs'][name] == blob
        reason = 'Public Git blob identity in the explicit pythonSourceGitBlobs evidence map, not a credential'
    checks.append({**item.public(), 'classification': reason})

reasons = {
    'benchmarks/optimization/kubernetes-comparison/2026-09-11-container-linux-8b0441f/README.md': 'Labelled public API-journal SHA256 identity',
    'benchmarks/optimization/prepared-cache/2026-09-09-container-linux-7e03a2f/behavior/aggregate.json': 'Public prepared-handle digest identity in retained benchmark observations',
    'crates/latent-wasmtime/tests/local_secrets/environment.rs': 'Synthetic denied environment-variable name in a test fixture',
    'sdk/c-guest/runtime-fixtures/libucl/upstream/src/mum.h': 'Public integer MUM hash-mixing prime in upstream source',
}
reasons.update({item['path']: item['classification'] for item in checks})
evidence = 'docs/evidence/security-false-positive-review-2026-11-29.json'
entries = []
for item in sorted(set(findings)):
    entry = {field: getattr(item, field) for field in fields}
    entry.update(owner='@KirilsTurkins', created='2026-11-29', expires='2026-12-13',
                 review='https://github.com/KirilsTurkins/latent-service-fabric/pull/2248',
                 rationale='Automated review on 2026-11-29 for user-authorized PR 2248 CI repair. '
                 + reasons[item.path] + '. Pinned Gitleaks reproduced this exact complete normalized-file/location fingerprint; '
                 'all eight real-scanner canaries passed. Only this identity is accepted until exclusive 2026-12-13. '
                 'Changed content, location, rule or path remains unwaived. Source-free evidence: ' + evidence + '. '
                 'No human-owner approval is claimed.')
    entries.append(entry)
document('.github/security/exceptions.json', {'schema': 1, 'exceptions': entries})
accepted = load_exceptions(policy, date(2026, 11, 29))
assert load_exceptions(policy, date(2026, 12, 12)) == accepted
assert apply_exceptions(findings, accepted) == ([], sorted(set(findings)))
for day in (date(2026, 11, 28), date(2026, 12, 13)):
    try:
        load_exceptions(policy, day)
    except SecurityError as error:
        assert str(error) == 'expired-or-future-exception'
    else:
        raise AssertionError('expiry validation bypassed')
for item in findings:
    payload = (ROOT / item.path).read_bytes()
    mutations = [replace(item, path='docs/unreviewed.md'), replace(item, finding='unreviewed-rule'),
                 finding(item.scanner, item.finding, item.path, item.package, item.line + 1, item.column, payload),
                 finding(item.scanner, item.finding, item.path, item.package, item.line, item.column + 1, payload),
                 finding(item.scanner, item.finding, item.path, item.package, item.line, item.column, payload + b'\nchanged\n')]
    remaining, waived = apply_exceptions(mutations, accepted)
    assert not waived and set(remaining) == set(mutations)
document(evidence, {
    'schema': 1, 'reviewedAt': scan['reviewedAt'],
    'reviewer': 'Automated assistant under user-authorized CI repair; no human-owner approval claimed',
    'sourceRevision': scan['sourceRevision'], 'integrationInput': 'b7d39b481a5d0dba675020da372131d78ee9b4a8',
    'workflowRun': 46293744773, 'artifact': 15323132723,
    'artifactSha256': '12cf4afbc49133368fd5df5b6b837602300a6a91320af0cb4b03e5f97037440b',
    'observationSha256': sha(raw), 'previousExceptionsSha256': scan['previousExceptionsSha256'],
    'previousReview': 'security-false-positive-review-2026-11-14.json',
    'reproducedPriorFindings': len(old), 'additionalTypedReviews': checks,
    'reviewedFingerprints': [item.public() for item in sorted(set(findings))],
    'reviewedSourceFiles': source_files, 'scanner': scan['tools']['gitleaks'],
    'scannerCanaries': scan['scannerCanaries'], 'scan': scan['observation'],
    'exceptionsAppliedDuringScan': False, 'created': '2026-11-29', 'expiresExclusive': '2026-12-13',
    'scope': 'Only 22 complete normalized-file/location fingerprints; no paths, rules, packages or advisories are blanket-ignored',
    'exceptionControls': {'validAtCreation': True, 'expiredAtExclusiveDate': True, 'futureCreationRefused': True,
                          'changedContentLocationRuleAndPathRefused': True, 'mutationCases': 110}
})

document('docs/testing/evidence/pr2248-ci-repair-2026-11-29.json', {
    'schemaVersion': 'latent.ci.repair-observations.v1', 'pullRequest': 2248,
    'integrationInput': 'b7d39b481a5d0dba675020da372131d78ee9b4a8',
    'angular': {'workflowRun': 46293136076, 'artifact': 15322662652,
        'artifactSha256': 'c3dbd8868cfa05c3058ec3a3cefab7d86bb73510a249c34b5b2abe6c736f03be',
        'node': (WORK / 'angular/node.txt').read_text().strip(), 'npm': (WORK / 'angular/npm.txt').read_text().strip(),
        'version': '22.2.6', 'originalNpmCi': 'ERESOLVE', 'npmCi': 'passed',
        'aotCompilation': 'passed', 'serverAndClientBundle': 'passed', 'nativeSsrCalls': 2,
        'lifecycleScripts': False, 'peerChecksBypassed': False,
        'browserHydrationExecuted': False, 'wasmComponentExecuted': False, 'signedNodeInvocations': 0,
        'manifestSha256': sha((ROOT / 'examples/renderer-profile/package.json').read_bytes()),
        'lockSha256': sha((ROOT / 'examples/renderer-profile/package-lock.json').read_bytes())},
    'state': {'workflowRun': 46293744773, 'artifact': 15323133645,
        'artifactSha256': 'e8ebe082b746c475ad7c874156582f4b90b7c3d2e44317b289e505781f66e043',
        'originalAssertion': 'failed', 'configurationTestsPassed': 19, 'installationTestsPassed': 16,
        'explicitFixtureExportersIgnored': 3, 'latentdClippy': 'passed',
        'productionAuthorityChanged': False, 'combinedEffectsOwner': 2235},
    'scope': 'Focused dependency, configuration and security repairs, not full PR or six-language qualification'
})
for name, old_text, new_text in [
    ('docs/development/angular-build-evidence.md', 'compiles Angular 22.2.4 server', 'compiles Angular 22.2.6 server'),
    ('docs/component-development/angular-build.md', 'These examples use Angular 22.2.4 and', 'These examples use Angular 22.2.6 and'),
    ('docs/security/browser-boundary.md', 'The current fixture uses pinned Angular 22.2.4 and', 'The current fixture uses pinned Angular 22.2.6 and'),
    ('docs/runtime/angular-renderer-profile.md', '| 22.2.4; full AOT', '| 22.2.6; full AOT'),
]:
    text = (ROOT / name).read_text()
    assert text.count(old_text) == 1
    retain(name, text.replace(old_text, new_text).encode())
name = 'docs/runtime/angular-renderer-profile.md'
text = (ROOT / name).read_text().replace('24.19.0 / 0.23.0 / 1.40.0', '24.19.0 / 0.23.0 / 1.42.0')
anchor = 'reports retain the versions exercised by their recorded builds.\n'
assert text.count(anchor) == 1
text = text.replace(anchor, anchor + '\nThe [22.2.6 repair observation](../testing/evidence/pr2248-ci-repair-2026-11-29.json)\nreproduces the mixed-patch npm failure and verifies clean installation, AOT\ncompilation, both bundles and two native Node SSR calls. It does not requalify\nbrowser hydration, Wasm execution or signed node admission for the new inputs.\n')
(ROOT / name).write_text(text)
FILES = sorted(set(FILES))
for name in FILES:
    target = OUTPUT / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((ROOT / name).read_bytes())
(OUTPUT / 'files.json').write_text(json.dumps({name: {'sha256': sha((ROOT / name).read_bytes()),
    'bytes': (ROOT / name).stat().st_size} for name in FILES}, indent=2) + '\n')
print(json.dumps({'files': FILES, 'reviewedExceptions': len(entries), 'mutationControls': 110}))
