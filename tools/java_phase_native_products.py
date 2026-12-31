"""Verify the pinned Java phase native products."""
from pathlib import Path
import sys

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.sdk_native_products_reader import FrozenNativeProducts

SOURCE = '77bf0e3f3b68e17342b6146abd6f2de34a3efa00'
RUN = 39420914927
JOB = 118621322461
# Exact completed public producer; these pins never select a moving branch.
ARTIFACT = {'id': 12265176239, 'size_in_bytes': 66066109, 'digest': 'sha256:f65c027e924d52767e7b05c7bdfd0220e31da04cdbf97bf8021fb2fe53c092cf'}
RECEIPTS = {'native-products.json': {'sha256': 'sha256:7dd05e38371c73ffc9e5e5bf490b2f8ffe5931686a181e508257e7118c778dca', 'bytes': 20590}, 'source-inputs.json': {'sha256': 'sha256:c95bc1e98167eda62fb1c9327c2a1a4b95283159da49a399997fc9b2a75050cc', 'bytes': 18936}}
BRANCH = 'diag/sdk-v7-native-products-20261020'
STAGES = ('rust-version', 'normal-host-build', 'closed-http-refusal-controls', 'neutral-resource-signing-controls',
          'positive-timer-observer-controls')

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
