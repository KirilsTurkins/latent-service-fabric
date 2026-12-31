"""Verify the pinned HTTP tenant native products."""
from pathlib import Path
import sys

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.sdk_native_products_reader import FrozenNativeProducts

SOURCE = '8f7780dd0a35e3375524d72e7dfaddf847deaa5c'
RUN = 39453477174
JOB = 118734133231
# Exact successful public producer; these pins never select a moving branch.
ARTIFACT = {'id': 12280886264, 'size_in_bytes': 66088564, 'digest': 'sha256:be34c00e1c6d5971a750843de75715170c4dd6bd2319bd60110002954a82b76f'}
RECEIPTS = {'native-products.json': {'sha256': 'sha256:85397c7e67e24604e0e09b91e8eb214d13be10fa34d5527066c817ab81fc8f55', 'bytes': 21390}, 'source-inputs.json': {'sha256': 'sha256:b338d101d5fd34a4cff354f690d70c514bf4188715bd67b7955e38db34f9bea1', 'bytes': 18937}}
BRANCH = 'fix/http-phase-operational-authority-20261020'
STAGES = ('rust-version', 'normal-host-build', 'closed-http-refusal-controls', 'neutral-resource-signing-controls', 'positive-timer-observer-controls', 'phase-nominal-type-owner-controls', 'phase-emitted-type-owner-controls', 'independent-http-configuration-controls', 'independent-http-dispatch-controls', 'independent-http-secret-controls', 'phase-operational-metadata-controls', 'phase-operational-binding-controls')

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
