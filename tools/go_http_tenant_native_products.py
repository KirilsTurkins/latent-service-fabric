"""Verify the pinned Go HTTP tenant native products."""
from pathlib import Path
import sys

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.sdk_native_products_reader import FrozenNativeProducts

SOURCE = '6f5f180136d140ac670561695260f71514781015'
RUN = 39443901256
JOB = 118700610031
# Exact successful public producer; these pins never select a moving branch.
ARTIFACT = {'id': 12275691963, 'size_in_bytes': 66080276, 'digest': 'sha256:fa6c846ffcf5f79b1153d60053aeb79f2e3495228f1c7c510159f7a2c072e399'}
RECEIPTS = {'native-products.json': {'sha256': 'sha256:e90056e7b967ad859ac8311ffd5b27d6513473673006f79be15a47636ff1ba0b', 'bytes': 21159}, 'source-inputs.json': {'sha256': 'sha256:8f10be2d3d773b288df3a76c0bcc4e8b799e6fbbc931c767f82028d9094f7ce1', 'bytes': 18936}}
BRANCH = 'fix/http-phase-unused-nominal-type-20261020'
STAGES = ('rust-version', 'normal-host-build', 'closed-http-refusal-controls', 'neutral-resource-signing-controls', 'positive-timer-observer-controls', 'phase-nominal-type-owner-controls', 'phase-emitted-type-owner-controls', 'independent-http-configuration-controls', 'independent-http-dispatch-controls', 'independent-http-secret-controls')

READER = FrozenNativeProducts(
    source=SOURCE, run=RUN, job=JOB, artifact=ARTIFACT, receipts=RECEIPTS,
    branch=BRANCH, stages=STAGES)
prepare = READER.prepare
verify_prepared = READER.verify_prepared
native_products = READER.native_products
_git_materials = READER._git_materials

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.output)
