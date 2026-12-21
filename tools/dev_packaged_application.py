"""Run a compact Rust clone against the provisioned loopback SSH peer, without network."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile

if __package__:
    from .dev_packaged_process import digest, read_json, require
else:
    from dev_packaged_process import digest, read_json, require


def encode(value):
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')) + '\n').encode()


def campaign(api, config, kind, backend):
    require(kind in ('ssh', 'devcontainer') and config['independentPolicyApproved'] is True
            and config['consentProvisionAndInstall'] is True, 'reviewed-remote-needed')
    with tempfile.TemporaryDirectory(prefix='application-', dir=Path.home()) as temp:
        directory = Path(temp)
        inputs = directory / 'inputs'
        inputs.mkdir(mode=0o700)
        selected = config['artifacts']
        trust = config['trust']
        for target, key in [('developer-policy.json', 'developerPolicy'), ('native-policy.json', 'runtimePolicy'),
                            ('trusted_root.jsonl', 'trustedRoot'), ('gh-linux', 'guestVerifier')]:
            shutil.copyfile(trust[key], inputs / target)
        (inputs / 'gh-linux').chmod(0o700)
        require(digest(inputs / 'trusted_root.jsonl') == trust['trustedRootSha256'] and
                digest(inputs / 'gh-linux') == trust['guestVerifierSha256'], 'unexpected remote verifier inputs')
        for role in ('native', 'rust'):
            shutil.copytree(selected[role], inputs / role)
        packs = {role: read_json(Path(selected[role]) / 'developer-bundle.json', 16777216)['archive']['sha256']
                 for role in ('linux', 'rust')}
        # The installed frontend authenticates the native and guest archives
        # again. The outer conductor already verified this exact Linux binary.
        claim = {'schemaVersion': 'latent.dev.candidate.v1', 'sourceCommit': config['sourceCommit'],
            'version': config['version'], 'backend': kind, 'language': 'rust', 'profile': 'standard',
            'developerRun': str(config['candidateRuns']['developer']['id']),
            'runtimeRun': str(config['candidateRuns']['runtime']['id']), 'bundles': packs,
            'helperSha256': config['linuxHelperSha256'], 'trustedRootSha256': trust['trustedRootSha256'],
            'linuxVerifierSha256': trust['guestVerifierSha256'],
            'releaseManifestSha256': digest(inputs / 'native/release.json')}
        (inputs / 'candidate.json').write_bytes(encode(claim))
        proof = directory / 'checked.json'
        proof.write_bytes(encode(dict(claim, selectionSha256=digest(inputs / 'candidate.json'))))

        def call(project, *args, allow=(), refusal=False):
            approvals = {}
            while True:
                argv = [api.executable, 'app', '--state-root', directory / 'store', *args, '--json']
                for scope, key in approvals.items():
                    argv.extend(['--approve', scope + '=' + key])
                process = subprocess.run(argv, cwd=project, env=api.env, stdin=subprocess.DEVNULL,
                                         capture_output=True, timeout=900)
                value = json.loads(process.stdout)
                if refusal:
                    require(process.returncode == 4 and value['request']['scope'] == 'remote',
                            'clone did not request SSH consent')
                    return value
                if process.returncode == 0:
                    require(value['ok'] is True, 'unexpected application result')
                    return value
                require(process.returncode == 4 and not value.get('uncertain'),
                        'compact-remote-' + args[0] + '-failed')
                request = value['request']
                require(request['scope'] in allow and request['scope'] not in approvals, 'unexpected remote approval')
                approvals[request['scope']] = request['identity']

        registered = call(directory, 'restore', '--inputs', inputs, '--receipt', proof, '--ssh-backend', backend)
        require(registered['backend'] == kind and registered['bundle'] == packs['rust'], 'wrong installed guest')
        call(directory, 'new', 'hello', '--lang', 'rust')
        author = directory / 'hello'
        initial = {p.relative_to(author): digest(p) for p in author.rglob('*') if p.is_file()}
        output = []
        for project in (author, directory / 'second checkout'):
            if project != author:
                shutil.copytree(author, project)
            call(project, 'run', refusal=True)
            result = call(project, 'run', 'Remote', allow={'remote', 'workspace', 'build', 'fixture'})
            require(result['backend'] == kind and result['response']['values'] == [{'ok': 'Hello, Remote!'}]
                    and result['response']['activation'], 'remote application did not execute')
            tested = call(project, 'test')
            require(tested['passed'] and len(tested['tests']) == 3
                    and all(t['status'] == 'passed' and t['activationId'] for t in tested['tests']),
                    'remote scenario execution missing')
            call(project, 'stop')
            call(project, 'clean', allow={'clean'})
            require(initial == {p.relative_to(project): digest(p) for p in project.rglob('*') if p.is_file()},
                    'remote execution changed the tracked project')
            output.append({'workspace': result['workspace'], 'timingsMillis': result['timingsMillis'],
                'activation': result['response']['activation'], 'source': result['build']['source']})
        require(output[0]['workspace'] != output[1]['workspace'] and output[0]['source'] == output[1]['source'],
                'remote workspace or source alias')
        return {'backend': kind, 'application': 'rust', 'clones': output, 'files': len(initial), 'cleaned': True}
