"""Complete the two prior false-positive reviews without broadening exception scope."""
from pathlib import Path

path = Path(__file__).with_name('pr2248_finalize_observations.py')
source = path.read_text()
old = "assert {identity(item) for item in old} == {identity(item) for item in scan['previousFindingsReproduced']}"
new = '''prior_identities = {identity(item) for item in old}
current_identities = {identity(item) for item in scan['findings']}
retired = [item for item in old if identity(item) not in current_identities]
assert len(old) == 23 and len(retired) == 1
assert {identity(item) for item in scan['previousFindingsReproduced']} < current_identities < prior_identities
assert retired[0]['path'] == 'tools/c_guest/threading.py'
assert retired[0]['fingerprint'] == 'c283fe4693e5e9a90c8af1e3fda8ff61b782e4d5bbb0198d280ccb8c896958cc'
'''
assert source.count(old) == 1
source = source.replace(old, new)
old = "new = [item for item in findings if identity(item.public()) not in {identity(row) for row in old}]"
new = "new = [item for item in findings if identity(item.public()) not in {identity(row) for row in scan['previousFindingsReproduced']}]"
assert source.count(old) == 1
source = source.replace(old, new)
source = source.replace("'reproducedPriorFindings': len(old), 'additionalTypedReviews': checks,",
    "'reproducedPriorFindings': len(findings), 'supplementalTypedReviews': checks, 'retiredUnmatchedExceptions': [{key: value for key, value in item.items() if key in fields} for item in retired], 'additionalPreviousReview': 'security-source-identity-review-2026-11-14.json',")
old = "FILES.append('tools/tests/test_renderer_dependencies.py')"
new = "FILES.extend(['tools/tests/test_renderer_dependencies.py', 'examples/renderer-profile/profile.json', 'examples/renderer-profile/README.md'])"
assert source.count(old) == 1
source = source.replace(old, new)
exec(compile(source, str(path), 'exec'), {'__file__': str(path), '__name__': '__main__'})
