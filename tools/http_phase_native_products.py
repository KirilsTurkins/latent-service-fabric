"""Verify the pinned HTTP phase native products."""
from pathlib import Path
import sys

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.sdk_native_products_reader import FrozenNativeProducts

SOURCE = '36eaed79dbd92cac12bad2dd1f52cd5d1acd525f'
RUN = 39430989809
JOB = 118655688632
# Exact completed public producer; these pins never select a moving branch.
ARTIFACT = {'id': 12269226324, 'size_in_bytes': 66079674, 'digest': 'sha256:65131cb82bc78b88b91dd62867abc4c98b3c4054136f7ab065b6bc75412af837'}
RECEIPTS = {'native-products.json': {'sha256': 'sha256:c0eb90eb8e540ff972cee29d942ad213ae8b516c039063bd68c0df1daa80184b', 'bytes': 20704}, 'source-inputs.json': {'sha256': 'sha256:b62f451d63ff6e847fa67c79a82ec660e824b2e2a9c1f53a000d0cd4cd8fa5c3', 'bytes': 18936}}
BRANCH = 'feat/http-phase-nominal-semantics-20261020'
STAGES = ('rust-version', 'normal-host-build', 'closed-http-refusal-controls', 'neutral-resource-signing-controls',
          'positive-timer-observer-controls', 'phase-nominal-type-owner-controls')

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
