"""Check the exact packaged qualification selection. No payload download, provisioning or approval."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys

from tools import dev_candidate
from tools.dev_packaged_download import PLATFORMS, schedules
from tools.dev_workflow import bundle, candidate_release, candidate_runs, paths
from tools.dev_workflow.common import DevError, decode, encode, members, require
from tools.native_runtime import verify
from tools.native_runtime.common import InstallError


def inspect(policies, platform, developer_run, runtime_run):
    """The policies are inputs to compare, never derived from the run or its artifacts."""
    members(policies, {'developer', 'runtime'})
    version = verify.version(policies['developer']['version'])
    developer = bundle.policy(policies['developer'], version, allow_candidate=True)
    native = verify.publisher_policy(policies['runtime'], version, allow_candidate=True)
    require(native['purpose'] == 'candidate' and native['sourceCommit'] == developer['sourceCommit'],
            'matching-development-test-policy-required')
    command = shutil.which('gh')
    require(command, 'install-github-cli-first')
    verifier = Path(command).resolve(strict=True)
    tools = dev_candidate.successful_run(verifier, Path.cwd(), developer_run, developer)
    runtime = dev_candidate.successful_run(verifier, Path.cwd(), runtime_run, native)
    layout = schedules(platform, site=candidate_release.has_launcher(version))
    roles = {role for lane in layout.values() for role in lane}
    products = candidate_release.products(version)
    requested = [products[role] for role in sorted(roles - {'native'})]
    archives = candidate_runs.select(tools, requested, runtime)
    totals = {lane: sum(archives[key]['size'] for key in group) for lane, group in layout.items()}
    return {'platform': platform, 'sourceCommit': tools.source, 'version': version, 'archives': archives,
            'bytesBySchedule': totals, 'totalTransferBytes': sum(totals.values()),
            'uniqueArchiveBytes': sum(item['size'] for item in archives.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--policies', type=Path, required=True, help='candidate identities to compare independently')
    parser.add_argument('--platform', choices=PLATFORMS, default='all')
    parser.add_argument('--developer-run', required=True)
    parser.add_argument('--runtime-run', required=True)
    args = parser.parse_args()
    try:
        path = args.policies.absolute()
        policies = decode(paths.read(path.parent, path.name, 16384))
        report = inspect(policies, args.platform, args.developer_run, args.runtime_run)
    except (DevError, InstallError) as error:
        print(f'Candidate check stopped: {error}', file=sys.stderr)
        return 1
    except (KeyError, TypeError, ValueError, OSError):
        print('Candidate check stopped. Check the policy file, source and run identities.', file=sys.stderr)
        return 1
    print(encode({'metadataOnly': True, **report}).decode(), end='')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
