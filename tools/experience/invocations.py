"""Launch through the installed entry point, with no checkout in the child process."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from tools.dev_workflow.common import digest, require
from . import measure, terminal


def environment(scripts, verifier):
    """Expose the installed scripts, system transport and verifier. No guest build tools."""
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        'SYSTEMROOT', 'WINDIR', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'PROGRAMDATA', 'TEMP', 'TMP',
        # CPython falls back to the OS architecture variables when WMI is busy.
        'PROCESSOR_ARCHITEW6432', 'PROCESSOR_ARCHITECTURE',
        'PATHEXT', 'COMSPEC', 'SYSTEMDRIVE', 'HOMEDRIVE', 'HOMEPATH', 'HOME', 'USER', 'USERNAME',
        'LANG', 'LC_ALL', 'TERM', 'GH_TOKEN', 'GH_CONFIG_DIR', 'SSL_CERT_FILE', 'TMPDIR', 'XDG_RUNTIME_DIR'}}
    system = ([Path(env.get('SYSTEMROOT') or os.environ['SystemRoot']) / 'System32',
               Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0',
               Path(os.environ['SystemRoot']) / 'System32/OpenSSH'] if os.name == 'nt'
              else [Path('/usr/bin'), Path('/bin')])
    env['PATH'] = os.pathsep.join(map(str, [scripts, verifier.parent, *system]))
    env.update(LSF_TIMINGS='1', GH_PROMPT_DISABLED='1', GH_NO_UPDATE_NOTIFIER='1')
    require(Path(shutil.which('gh', path=env['PATH']) or '').resolve() == verifier.resolve(),
            'shadowed independent verifier')
    return env


def install(support, work, *, verifier=None):
    """Offline, hash-locked install of the selected launcher into a fresh environment."""
    import venv
    dest = work / 'clean install'
    require(not dest.exists(), 'new installation path required')
    started = time.monotonic()
    venv.EnvBuilder(with_pip=True).create(dest)
    scripts = dest / ('Scripts' if os.name == 'nt' else 'bin')
    python = scripts / ('python.exe' if os.name == 'nt' else 'python')
    prep = measure.elapsed(started)
    requirement = support / 'install.txt'
    wheel, hash_value = requirement.read_text('ascii').strip().split(' --hash=sha256:')
    require(re.fullmatch(r'latent_service_fabric-[0-9a-z.]+-py3-none-any\.whl', wheel) and
            digest((support / wheel).read_bytes()) == 'sha256:' + hash_value, 'unexpected wheel or requirement')
    command = [str(python), '-I', '-m', 'pip', '--isolated', 'install', '--disable-pip-version-check',
        '--no-cache-dir', '--no-deps', '--no-index', '--require-hashes', '--only-binary=:all:', '-r', 'install.txt']
    # Use a real corrupt wheel of the same name against the original trust root.
    bad = work / 'corruption'
    bad.mkdir()
    shutil.copyfile(requirement, bad / 'install.txt')
    (bad / wheel).write_bytes((support / wheel).read_bytes() + b'x')
    refused = subprocess.run(command, cwd=bad, capture_output=True, timeout=90)
    require(refused.returncode and b'hashes' in refused.stderr.lower() and
            not shutil.which('lsf', path=str(scripts)), 'hash enforcement missing or changed')
    started = time.monotonic()
    subprocess.run(command, cwd=support, capture_output=True, timeout=120, check=True)
    env = environment(scripts, verifier or support / ('gh.exe' if os.name == 'nt' else 'gh'))
    lsf = shutil.which('lsf', path=env['PATH'])
    require(lsf and Path(lsf).parent == scripts, 'entry point not found in a fresh shell')
    return Path(lsf), env, {'actions': 1, 'wheelBytes': (support / wheel).stat().st_size,
                            'environmentMillis': prep, 'installMillis': measure.elapsed(started),
                            'corruptWheel': 'refused'}


class Commands:
    """Only for the isolated fixtures created by this invocation. Consent is scoped per operation."""

    def __init__(self, binary, env, root, source, backend, *, ssh=None, state=None):
        self.binary = str(binary)
        self.prefix = []
        self.env = env
        self.root, self.source, self.backend = root, source, backend
        self.options = ['--state-root', str(state)] if state else []
        if ssh:
            self.options.extend(['--backend', backend, '--ssh-backend', str(ssh)])
        default = (Path(os.environ['LOCALAPPDATA']) / 'LatentDev' if os.name == 'nt' else Path.home() / '.latent-dev')
        self.store = state or (default / ('lsf-' + source[:16]))
        self.rows = []
        self.timeout = 1500
        self.execute = None

    def first(self, directory, label, args, prompts, expected):
        before = time.monotonic()
        output, answers = terminal.interactive([self.binary, *args, *self.options], prompts,
                                               self.timeout, self.env, directory)
        require(set(answers) == set(prompts) and expected in output, f'{label}: first-use acceptance failed')
        self.rows.append({'stage': label, 'prompts': answers, 'elapsedMillis': measure.elapsed(before),
                          **measure.events(output)})

    def discard_counter_reply(self, directory):
        """Submit exactly once. No process in this test can inspect the terminal reply."""
        where = directory.absolute()
        require(where.is_relative_to(self.root) and where.name == 'inventory', 'unexpected counter project')
        start = time.monotonic()
        command = [self.binary, 'state', 'add', 'accepted', '3', '--apply', *self.options, '--json']
        result = subprocess.run(command, cwd=where, env=self.env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=self.timeout)
        require(result.returncode == 0, 'counter submission failed before reply recovery')
        self.rows.append({'stage': 'discarded-counter-reply', 'status': 0, 'decisions': [],
                          'elapsedMillis': measure.elapsed(start), **measure.events(result.stderr)})

    def call(self, directory, *args, approve=(), expect=0, label=None, timeout=None, env=None):
        """Refusals before dispatch can request a scoped decision. Never retry transport failures."""
        choices = {}
        where = directory.absolute()
        require(where == self.root or where.is_relative_to(self.root), 'outside qualification project root')
        started = time.monotonic()
        counter = bytearray()
        while True:
            options = [*self.options, '--json']
            for key, value in choices.items():
                options.extend(['--approve', key + '=' + value])
            result = (self.execute or subprocess.run)([self.binary, *self.prefix, *args, *options], cwd=where, env=env or self.env, stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=timeout or self.timeout)
            counter.extend(result.stderr)
            phase = label or args[0]
            require(len(result.stdout) < 8388608 and len(counter) < 4194304, 'command output exceeded bounds')
            try:
                payload = json.loads(result.stdout)
                require(isinstance(payload, dict), 'non-object command response')
            except (ValueError, UnicodeError):
                raise ValueError(f'{phase}: missing result, status {result.returncode}') from None
            if result.returncode == expect and (expect != 4 or
                    payload.get('request', {}).get('scope') not in approve):
                break
            failure = payload.get('code') or payload.get('error') or 'refused'
            if not isinstance(failure, str) or not re.fullmatch(r'[A-Za-z0-9._ -]{1,140}', failure):
                failure = 'rejected'
            require(result.returncode == 4 and 'request' in payload and not payload.get('uncertain'),
                    f'{phase}: {failure} (status {result.returncode})')
            scope, key = payload['request']['scope'], payload['request']['identity']
            require(scope in approve and scope not in choices and re.fullmatch(r'sha256:[a-f0-9]{64}', key),
                    f'{phase}: unexpected or repeated decision')
            if scope == 'download':
                request = payload['request']['inputs']
                require(request['sourceCommit'] == self.source and request['backend'] == self.backend,
                        'different download request')
            choices[scope] = key
        require(not expect or not payload.get('ok'), 'negative case reported success')
        require(not re.search(rb'-----BEGIN [A-Z ]*PRIVATE KEY-----', result.stdout + counter),
                'signing material in process output')
        self.rows.append({'stage': phase, 'status': expect, 'decisions': list(choices),
            'elapsedMillis': measure.elapsed(started), **measure.events(counter)})
        return payload


def reply(result, expected):
    response = result['response']
    require(result['passed'] and response['activation'] and response['category'] == 'success' and
            response['values'] == [{'ok': expected}], 'unexpected installed node response')


def assertions(result, expected):
    tests = result['tests']
    require(result['passed'] and len(tests) == len(expected) and all(t['status'] == 'passed' for t in tests)
            and [t['id'] for t in tests] == expected, 'not every required assertion passed')
    for test in tests:
        require(test.get('activationId') and test.get('expectedRevision'), 'missing real node activation')
        if test['id'].endswith('-runtime-denied'):
            require(test['category'] == 'platform-failure' and test['execution']['deniedCapabilities'],
                    'denial assertion missing')
        if test['id'].endswith('-after-runtime-denial'):
            require(test['category'] == 'success', 'fresh invocation missing')
