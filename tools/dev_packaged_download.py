"""Fetch only the approved schedule's inputs before starting isolated host work."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from .dev_packaged_process import digest, read_json, require, write_json
else:
    # Under -I only the separately staged conductor directory is trusted.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from dev_packaged_process import digest, read_json, require, write_json

REPOSITORY = 'KirilsTurkins/latent-service-fabric'
LANGUAGES = ('rust', 'c', 'typescript', 'go', 'java', 'dotnet')
PLATFORMS = ('all', 'windows', 'windows-recovery', 'linux', 'java-composition')


def schedules(platform, *, site=False):
    """Use bundle directory names. A host may need both profiles of one language."""
    require(platform in PLATFORMS, 'known-packaged-platform-required')
    result = {}
    if platform in ('windows', 'windows-recovery', 'all'):
        roles = ['windows', 'wsl', 'native']
        roles.extend(LANGUAGES if platform != 'windows-recovery' else ('rust',))
        if platform != 'windows':
            roles.append('c-transaction')
        result['windows'] = roles
    if platform in ('linux', 'all'):
        for language in LANGUAGES:
            roles = ['linux', language + '-transaction', 'native']
            if language == 'c':
                roles.extend(('rust', 'clients'))
            result['linux-' + language] = roles
    if site and platform == 'all':
        result['web'] = ['linux', 'typescript-site', 'native']
    if platform == 'java-composition':
        result['java-composition'] = ['linux', 'java', 'native']
    return result


def inputs(selection, schedule):
    require(selection.get('independentPolicyApproved') is True and selection.get('consentProvisionAndInstall') is True,
            'explicit-provision-install-and-policy-approval-required')
    plan = selection['downloads']
    source = selection['sourceCommit']
    require(re.fullmatch(r'[0-9a-f]{40}', source) and plan['sourceCommit'] == source,
            'candidate-download-source-mismatch')
    layout = schedules(plan['platform'], site='typescript-site' in plan['archives'])
    require(schedule in layout and set(plan['archives']) == {role for roles in layout.values() for role in roles},
            'different-candidate-schedule')
    selected = {}
    for role in layout[schedule]:
        native = role == 'native'
        kind = 'runtime' if native else 'developer'
        run = selection['candidateRuns'][kind]
        archive = plan['archives'][role]
        require(type(run['id']) is int and run['id'] > 0 and archive['run'] == str(run['id'])
                and run['sourceCommit'] == source, 'different-candidate-run')
        # Scope every path to a fixed role. Never turn a remote artifact name into a path.
        prefix = {'windows': 'developer-windows', 'linux': 'developer-linux', 'wsl': 'developer-wsl',
                  'clients': 'developer-external-clients'}.get(role, 'developer-' + role + '-tools')
        prefix = 'native-runtime-candidate-development-test-' if native else prefix + '-candidate-'
        require(archive['name'] == prefix + source, 'unexpected-candidate-name')
        selected[role.replace('-transaction', 'Transaction')] = archive
    return selected


def stage(support: Path, schedule: str):
    config = read_json(support / 'selection.json')
    archives = inputs(config, schedule)
    windows = schedule == 'windows'
    require(windows == (sys.platform == 'win32'), 'wrong-qualification-host')
    java = schedule == 'java-composition'
    target = support.parent / ('packaged-java-candidates' if java else 'packaged-candidates')
    verifier = support / ('gh.exe' if windows else 'gh-linux')
    guest = support / 'gh-linux'
    pins = config['verificationInputs']
    host_pin = pins['verifierSha256']['windows' if windows else 'linux']
    root = support / 'trusted_root.jsonl'
    require(digest(verifier) == host_pin and digest(guest) == pins['verifierSha256']['linux']
            and digest(root) == pins['trustedRootSha256'], 'independent-verification-input-changed')
    if not windows:
        verifier.chmod(0o700)
    config['trust'] = {
        'developerPolicy': str(support / 'developer-policy.json'), 'runtimePolicy': str(support / 'runtime-policy.json'),
        'trustedRoot': str(root), 'trustedRootSha256': pins['trustedRootSha256'],
        'hostVerifier': str(verifier), 'hostVerifierSha256': host_pin,
        'guestVerifier': str(guest), 'guestVerifierSha256': pins['verifierSha256']['linux']}
    if windows:
        config['faultProbe'] = str(support / 'dev_node_fault_probe.py')
    elif not java:
        config['transactionLanguage'] = schedule.removeprefix('linux-')
    target.mkdir(mode=0o700)
    config['artifacts'] = {}
    for key, archive in archives.items():
        destination = target / key
        subprocess.run(['gh', 'run', 'download', archive['run'], '--repo', REPOSITORY, '--name', archive['name'],
                        '--dir', str(destination)], check=True, timeout=300)
        config['artifacts'][key] = str(destination)
    write_json(support / ('java-inputs.json' if java else 'inputs.json'), config)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('schedule')
    stage(Path(__file__).resolve().parent, parser.parse_args().schedule)
