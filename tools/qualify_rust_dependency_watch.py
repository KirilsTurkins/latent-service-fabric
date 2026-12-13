#!/usr/bin/env python3
"""Exercise delivered Rust dependency authoring through the maintained watcher.

Run with the delivered Python, as an unprivileged Linux user in a compiler-contained
fixture with the delivered offline Cargo registry. The supplied helper and native node are explicit source fixtures;
this programme does not manufacture publisher authentication or installation.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import importlib.util
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import time


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return 'sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest()


def require(value, reason):
    if not value:
        raise ValueError(reason)


TOTAL_BUDGET_SECONDS = 3550


def command_timeout(began, timeout):
    """A late command cannot outlive the bounded whole-programme deadline."""
    remaining = TOTAL_BUDGET_SECONDS - (time.monotonic() - began)
    require(remaining > 0, 'qualification-total-deadline')
    return min(timeout, remaining)


def public_command_timings(commands, maximum=8):
    """Numeric observations and hashed labels only; never command arguments."""
    if not isinstance(commands, list) or len(commands) > 1024:
        return []
    result = []
    for command in commands[-maximum:]:
        if (not isinstance(command, dict) or type(command.get('id')) is not str
                or len(command['id']) > 96
                or any(type(command.get(key)) is not int or not 0 <= command[key] <= 3600000
                       for key in ('startedMillis', 'durationMillis'))):
            continue
        result.append({'labelSha256': hashlib.sha256(command['id'].encode('utf-8')).hexdigest(),
                       'startedMillis': command['startedMillis'], 'durationMillis': command['durationMillis']})
    return result


def public_checkpoint(value):
    """Validate the fixed private-account projection without copying unknown fields."""
    if (type(value) is not dict
            or set(value) != {'schemaVersion', 'phase', 'operation', 'labelSha256',
                             'completedCommands', 'completedDeployments', 'elapsedMillis', 'commandTimings'}
            or type(value['schemaVersion']) is not int or value['schemaVersion'] != 1
            or type(value.get('phase')) is not str or value['phase'] not in {'prepare', 'runtime', 'watch', 'complete'}
            or type(value.get('operation')) is not str or value['operation'] not in {'command', 'watch-event', 'complete'}
            or not isinstance(value.get('labelSha256'), str)
            or not re.fullmatch('[0-9a-f]{64}', value['labelSha256'])
            or any(type(value.get(key)) is not int or not 0 <= value[key] <= 1024
                   for key in ('completedCommands', 'completedDeployments'))
            or type(value.get('elapsedMillis')) is not int or not 0 <= value['elapsedMillis'] <= 3600000
            or type(value.get('commandTimings')) is not list
            or len(value['commandTimings']) > min(8, value['completedCommands'])):
        return {}
    for row in value['commandTimings']:
        if (type(row) is not dict or set(row) != {'labelSha256', 'startedMillis', 'durationMillis'}
                or type(row.get('labelSha256')) is not str or not re.fullmatch('[0-9a-f]{64}', row['labelSha256'])
                or any(type(row.get(key)) is not int or not 0 <= row[key] <= 3600000
                       for key in ('startedMillis', 'durationMillis'))
                or row['startedMillis'] + row['durationMillis'] > value['elapsedMillis']):
            return {}
    return value


def write(path: Path, value) -> None:
    path.write_text(json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n', encoding='utf-8')


def public_events(values):
    allowed = {
        'event': {'edit-failed', 'deployed', 'post-deploy-tests',
                  'post-deploy-tests-not-selected', 'build-superseded'},
        'phase': {'source', 'build', 'deploy', 'test'},
        'code': {'success', 'composition-checks-failed', 'required-tests-failed',
                 'interrupted-inspect-workspace-status', 'invalid-or-unavailable-input-inspect-doctor',
                 'source-unavailable-during-edit', 'guest-build-superseded',
                 'dependency-native-lock-drift',
                 'workspace-stopped-before-deployment', 'workspace-recipe-trust-required',
                 'signed-test-build-changed-use-new-workspace',
                 'guest-build-failed-last-deployment-retained', 'guest-build-cleanup-unconfirmed',
                 'build-deadline-exceeded', 'language-adapter-result-invalid',
                 'guest-tool-digest-mismatch', 'guest-tool-inventory-changed-during-build',
                 'guest-tool-unrecorded-directory', 'private-state-directory-required',
                 'source-file-unavailable-or-unsafe', 'compiler-process-failed',
                 'compiler-cleanup-unconfirmed', 'compiler-cancelled', 'compiler-input-or-build-failed'},
    }
    result = []
    for value in values[-32:]:
        if not isinstance(value, dict):
            continue
        row = {key: value[key] for key, vocabulary in allowed.items()
               if isinstance(value.get(key), str) and value[key] in vocabulary}
        if type(value.get('uncertain')) is bool:
            row['uncertain'] = value['uncertain']
        if row:
            result.append(row)
    return result


def unreviewed_lock_refusal(value):
    """A transient edit or recipe-trust refusal is not an unreviewed native lock."""
    return (isinstance(value, dict) and value.get('event') == 'edit-failed'
            and value.get('phase') == 'source'
            and value.get('code') == 'dependency-native-lock-drift'
            and value.get('uncertain') is False)


def public_gate_observations(report):
    """Project only the six fixed refusal witnesses, without private event fields."""
    gates = {
        'updateBeforeReview': ('source', 'dependency-native-lock-drift'),
        'updateBeforeTrust': ('build', 'workspace-recipe-trust-required'),
        'updateBeforeNewSignedWorkspace': ('build', 'signed-test-build-changed-use-new-workspace'),
        'removeBeforeReview': ('source', 'dependency-native-lock-drift'),
        'removeBeforeTrust': ('build', 'workspace-recipe-trust-required'),
        'removeBeforeNewSignedWorkspace': ('build', 'signed-test-build-changed-use-new-workspace'),
    }
    result = {}
    for name, (phase, code) in gates.items():
        value = report.get(name)
        if (isinstance(value, dict) and value.get('event') == 'edit-failed'
                and value.get('phase') == phase and value.get('code') == code
                and value.get('uncertain') is False):
            result[name] = {'event': 'edit-failed', 'phase': phase, 'code': code, 'uncertain': False}
    return result


def public_build_failure(value):
    """Keep bounded failure taxonomy; never retain compiler reasons or arguments."""
    if not isinstance(value, dict):
        return {}
    result = {}
    if isinstance(value.get('stage'), str) and value['stage'] in {
            'prepare', 'application-dependencies', 'executable-input-approval', 'bindings',
            'compile', 'component', 'contracts', 'compatibility', 'package', 'recheck'}:
        result['stage'] = value['stage']
    reason = value.get('reason')
    if isinstance(reason, str) and len(reason.encode('utf-8')) <= 4096:
        result['reasonSha256'] = 'sha256:' + hashlib.sha256(reason.encode('utf-8')).hexdigest()
        reasons = {
            'standalone build deadline exceeded': 'build-deadline',
            'standalone diagnostic retention limit exceeded': 'diagnostic-limit',
            'captured Rust compilation requires pinned Zig and Linux shell host linker tools': 'host-linker-tools-required',
            'Rust host linker Zig version differs from the pinned compiler profile': 'host-linker-profile-mismatch',
            'captured Cargo build scripts/macros require the exact retained executable-input approval identity': 'executable-input-approval-required',
            'wit-bindgen CLI does not match the project pin': 'bindgen-profile-mismatch',
            'generated SDK binding drift; review the WIT and generator pins': 'sdk-binding-drift',
        }
        if reason in reasons:
            result['reasonCode'] = reasons[reason]
        if reason in {'FileNotFoundError', 'PermissionError', 'ImportError', 'ModuleNotFoundError',
                      'OSError', 'RuntimeError', 'TypeError', 'KeyError'}:
            result['exceptionKind'] = reason
    commands = value.get('commands')
    if isinstance(commands, list):
        result['commands'] = []
        for command in commands[-8:]:
            if (not isinstance(command, dict) or not isinstance(command.get('stage'), str)
                    or len(command['stage'].encode('utf-8')) > 4096
                    or type(command.get('exitCode')) is not int or not -255 <= command['exitCode'] <= 255):
                continue
            row = {'exitCode': command['exitCode']}
            if command['stage'] in {'rust-sysroot', 'zig-version', 'bindgen-version',
                    'sdk-bindings', 'compile', 'component', 'validate', 'contracts', 'package',
                    'inspect', 'compatibility-final-wit', 'rust-thread-original', 'rust-thread-routing'}:
                row['stage'] = command['stage']
            else:
                row['stageSha256'] = 'sha256:' + hashlib.sha256(command['stage'].encode('utf-8')).hexdigest()
            result['commands'].append(row)
    return result


def public_executable_approval_request(value):
    """Bind a refused request without publishing names, paths or authorizing it."""
    if not isinstance(value, dict) or type(value.get('formatVersion')) is not int or value['formatVersion'] != 1:
        return {}
    specification = value.get('specification')
    if not isinstance(specification, dict):
        return {}
    def identity(value):
        return 'sha256:' + hashlib.sha256(json.dumps(value, sort_keys=True,
            separators=(',', ':'), ensure_ascii=True).encode()).hexdigest()
    if value.get('identity') != identity(specification):
        return {}
    if (specification.get('isolationProfile') != 'linux-captured-compiler-namespaces-v1'
            or specification.get('network') != 'denied' or specification.get('ambientHome') != 'absent'
            or specification.get('credentials') != 'not-inherited' or specification.get('hermetic') is not False
            or specification.get('boundary') != 'trusted-single-user-build-host-not-hardened-multitenant-vm'):
        return {}
    fields = ('inputIdentity', 'recipeDigest', 'compilerInputsDigest')
    if any(not isinstance(specification.get(key), str)
           or not re.fullmatch('sha256:[0-9a-f]{64}', specification[key]) for key in fields):
        return {}
    inputs = specification.get('executableInputs')
    if (not isinstance(specification.get('selection'), dict) or not isinstance(inputs, list)
            or not 1 <= len(inputs) <= 1024 or any(not isinstance(row, dict) for row in inputs)):
        return {}
    result = {'qualification': False, 'requestIdentity': value['identity'],
        **{key: specification[key] for key in fields},
        'selectionSha256': identity(specification['selection']),
        'executableInputsSha256': identity(inputs), 'executableInputCount': len(inputs), 'inputs': []}
    for ordinal, artifact in enumerate(inputs[:8]):
        row = {'ordinal': ordinal, 'artifactSha256': identity(artifact)}
        if artifact.get('role') == 'build-tool':
            row['role'] = 'build-tool'
        if artifact.get('format') in {'file', 'directory', 'zip', 'tar'}:
            row['format'] = artifact['format']
        metadata = artifact.get('metadata')
        if isinstance(metadata, dict):
            for name in ('package', 'version'):
                value = metadata.get(name)
                if isinstance(value, str) and len(value.encode('utf-8')) <= 4096:
                    row[name + 'Sha256'] = identity(value)
            value = metadata.get('nativeSourceDigest')
            if isinstance(value, str) and re.fullmatch('sha256:[0-9a-f]{64}', value):
                row['nativeSourceDigest'] = value
            if type(metadata.get('sdkCompilerInput')) is bool:
                row['sdkCompilerInput'] = metadata['sdkCompilerInput']
            kinds = metadata.get('executableKinds')
            if isinstance(kinds, list) and len(kinds) <= 8:
                row['executableKinds'] = sorted({kind for group in kinds
                    if isinstance(group, list) and len(group) <= 8 for kind in group
                    if isinstance(kind, str) and kind in {'proc-macro', 'custom-build'}})
        result['inputs'].append(row)
    return result


def optional_failure_file(root, relative, maximum):
    """Missing fixed paths are optional; unsafe existing entries still fail closed."""
    from tools.dev_workflow import paths
    parts = paths.relative(relative).split('/')
    parent = root
    with ExitStack() as held:
        for index, part in enumerate(parts):
            held.enter_context(paths.directory(parent))
            path = parent / part
            try:
                metadata = path.lstat()
            except FileNotFoundError:
                return None
            if index < len(parts) - 1:
                require(stat.S_ISDIR(metadata.st_mode)
                        and not getattr(metadata, 'st_file_attributes', 0) & 0x400,
                        'failure-projection-unsafe-parent')
            else:
                paths.regular(metadata)
            parent = path
        return paths.read(root, relative, maximum)


def collect_build_failures(workspace, output_root):
    """Read fixed metadata only from this workspace's at most four owned attempts."""
    from tools.dev_workflow import build_cache, paths
    from tools.dev_workflow.common import DevError
    from tools.dev_workflow.executable_approval_request import MAX_REQUEST
    paths.relative(output_root)
    builds = workspace / 'builds'
    try:
        builds.lstat()
    except FileNotFoundError:
        return []
    with paths.directory(builds):
        entries = list(itertools.islice(builds.iterdir(), 5))
        require(len(entries) <= build_cache.MAX_ATTEMPTS, 'failure-projection-attempt-limit')
        result = []
        for entry in sorted(entries):
            require(re.fullmatch('[0-9a-f]{32}', entry.name), 'failure-projection-owned-attempt-required')
            owner = build_cache.owner(entry)
            if owner['state'] not in {'failed', 'uncertain'}:
                continue
            row = {'state': owner['state']}
            relative = entry.name + '/source/'
            raw = optional_failure_file(builds, relative + output_root + '/BUILD-FAILED.json', 65536)
            if raw is not None:
                row.update(public_build_failure(json.loads(raw)))
            def optional_observation(name, maximum, field):
                try:
                    return optional_failure_file(builds, relative + name, maximum)
                except DevError as error:
                    if error.code != 'file-byte-limit':
                        raise
                    row.setdefault('unavailable', {})[field] = 'file-byte-limit'
                    return None
            raw = optional_observation(output_root + '/executable-input-approval-request.json',
                                       MAX_REQUEST, 'executableApprovalRequest')
            if raw is not None:
                requested = public_executable_approval_request(json.loads(raw))
                if requested:
                    row['executableApprovalRequest'] = requested
            for stream in ('stdout', 'stderr'):
                raw = optional_observation('build-cache/compiler-' + stream + '.log',
                                           1024 * 1024, 'compiler' + stream.title())
                if raw is None:
                    continue
                row['compiler' + stream.title() + 'Sha256'] = 'sha256:' + hashlib.sha256(raw).hexdigest()
                if stream == 'stdout':
                    try:
                        response = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(response, dict) and isinstance(response.get('code'), str) and response['code'] in {
                            'success', 'compiler-process-failed', 'compiler-cleanup-unconfirmed',
                            'compiler-cancelled', 'compiler-input-or-build-failed'}:
                        row['adapterCode'] = response['code']
            result.append(row)
        return result


def add_public_diagnostics(public, observe, workspace, output_root):
    """Observe fixed bounded metadata without replacing qualification/cleanup errors."""
    try:
        public['watchEvents'] = public_events(observe())
    except Exception:
        pass
    if not public['passed'] and workspace is not None:
        phase = 'output-root'
        try:
            selected_output = output_root()
            phase = 'owned-attempt-metadata'
            public['buildFailures'] = collect_build_failures(workspace, selected_output)
        except Exception as error:
            try:
                code = error.args[0] if len(error.args) == 1 else None
                if type(code) is str and len(code) <= 128 and code in {
                        'source-file-unavailable-or-unsafe', 'source-changed-during-read',
                        'single-link-regular-file-required', 'reparse-point-rejected', 'file-byte-limit',
                        'private-state-directory-required', 'unowned-build-attempt', 'build-attempt-state',
                        'failure-projection-attempt-limit', 'failure-projection-owned-attempt-required',
                        'failure-projection-unsafe-parent'}:
                    public['buildFailureObservation'] = {'qualification': False,
                        'status': 'unavailable', 'phase': phase, 'code': code}
            except Exception:
                pass


class ShutdownOnce:
    """Fence an external shutdown before dispatch, including uncertain failure."""
    def __init__(self):
        self.attempted = False

    def call(self, operation):
        require(not self.attempted, 'watch-down-already-attempted-no-retry')
        self.attempted = True
        return operation()


def remove_owned_revision(inputs, application, fixture, author):
    """Give native Cargo its original path manifests, never the later compiler."""
    fixture.restore_revision(inputs, 2)
    author('remove-closed-graph', 'remove', application, fixture.PRIMARY)
    fixture.remove_original(inputs, 'primary')
    fixture.remove_original(inputs, 'child')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installed', required=True, type=Path)
    parser.add_argument('--helper', required=True, type=Path)
    parser.add_argument('--helper-sha256', required=True)
    parser.add_argument('--source-probe', required=True, type=Path)
    parser.add_argument('--source-probe-sha256', required=True)
    parser.add_argument('--source-node', required=True, type=Path)
    parser.add_argument('--fixture-source', required=True, type=Path)
    parser.add_argument('--fixture-sha256', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    require(sys.platform == 'linux' and os.geteuid() != 0, 'unprivileged-linux-required')
    require(not args.output.exists(), 'fresh-output-required')
    args.output.mkdir(mode=0o700)
    root = args.output.resolve()
    shutil.copyfile(__file__, root / 'qualifier-source.py')
    require(digest(args.helper) == args.helper_sha256, 'source-helper-changed')
    require(digest(args.source_probe) == args.source_probe_sha256, 'source-probe-changed')
    sys.path.insert(0, str(args.helper))
    from tools.dev_workflow import paths, project, state
    from tools.dev_workflow.common import decode
    module_spec = importlib.util.spec_from_file_location('source_node_probe', args.source_probe)
    source_probe = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(source_probe)
    require(digest(args.fixture_source) == args.fixture_sha256, 'fixture-source-changed')
    fixture_spec = importlib.util.spec_from_file_location('rust_watch_inputs', args.fixture_source)
    fixture = importlib.util.module_from_spec(fixture_spec)
    fixture_spec.loader.exec_module(fixture)
    installed = args.installed.resolve()
    python = installed / 'sdk/bin/python'
    rust_cli = installed / 'recipe/tools/rust_capsule.py'
    fixed_inputs = {str(p): digest(p) for p in (Path(__file__), python, rust_cli, args.helper, args.source_probe,
        args.fixture_source, installed / 'guest-tools.json', installed / 'sdk/zig.tar.xz',
        installed / 'sdk/rust/bin/cargo', installed / 'sdk/rust/bin/rustc')}
    report = {'schemaVersion': 'latent.rust.dependency-watch-qualification.v1', 'passed': False,
        'publisherAuthenticated': False, 'cleanHost': False, 'sourceCandidate': True,
        'admission': 'explicit-signed-fixture-per-reviewed-build',
        'resolverNetwork': 'cargo-offline-installed-sdk',
        'compilerNetwork': 'required-captured-compiler-network-namespace-denied',
        'ambientPath': os.environ.get('PATH'), 'uid': os.geteuid(), 'inputs': fixed_inputs,
        'sourceNode': json.loads((args.source_node / 'source-node.json').read_bytes()),
        'commands': [], 'stages': [], 'phase': 'prepare'}
    began = time.monotonic()
    watcher = None
    node_root = None
    shutdown = ShutdownOnce()
    frontend = root / 'latent-dev-source'
    events = root / 'frontend-events.jsonl'
    controller = root / 'controller'
    workspace_prefix = 'test-rust-lib-' + root.name
    workspace_name = workspace_prefix + '-initial'
    application = root / 'application'
    env = {'PATH': '/nonexistent', 'HOME': str(Path.home()), 'LANG': 'C.UTF-8',
           'TMPDIR': str(root), 'TEMP': str(root), 'TMP': str(root)}

    def checkpoint(kind, label):
        require(kind in {'command', 'watch-event', 'complete'}, 'unknown-watch-checkpoint')
        require(report['phase'] in {'prepare', 'runtime', 'watch', 'complete'}, 'unknown-watch-phase')
        require(type(label) is str and len(label) <= 96, 'invalid-watch-checkpoint-label')
        public = {'schemaVersion': 1, 'phase': report['phase'], 'operation': kind,
                  'labelSha256': hashlib.sha256(label.encode('utf-8')).hexdigest(),
                  'completedCommands': len(report['commands']), 'completedDeployments': len(report['stages']),
                  'elapsedMillis': int((time.monotonic() - began) * 1000),
                  'commandTimings': public_command_timings(report['commands'])}
        require(public_checkpoint(public), 'invalid-watch-checkpoint')
        temporary = root / 'public-progress.tmp'
        write(temporary, public)
        os.replace(temporary, root / 'public-progress.json')

    def command(label, argv, *, timeout=1000, expected=0):
        checkpoint('command', label)
        timeout = command_timeout(began, timeout)
        started = time.monotonic()
        result = subprocess.run([str(item) for item in argv], cwd=root, env=env,
                                capture_output=True, timeout=timeout)
        finished = time.monotonic()
        require(len(result.stdout) + len(result.stderr) <= 1024 * 1024, 'command-output-limit')
        (root / (label + '.stdout')).write_bytes(result.stdout)
        (root / (label + '.stderr')).write_bytes(result.stderr)
        report['commands'].append({'id': label, 'exitCode': result.returncode,
            'stdout': digest(root / (label + '.stdout')), 'stderr': digest(root / (label + '.stderr')),
            'startedMillis': int((started - began) * 1000), 'durationMillis': int((finished - started) * 1000)})
        write(root / 'qualification.json', report)
        require(result.returncode == expected, label + '-failed')
        return result

    def author(label, *arguments):
        native = ['--offline-sdk'] if arguments[0] in {'add', 'update', 'remove', 'lock', 'resolve'} else []
        return command(label, [python, '-I', '-B', rust_cli, *arguments, *native])

    def front(label, operation, *arguments):
        return command(label, [packaged, '--state-root', controller, 'dev', operation,
                               '--workspace', workspace_name, *arguments])

    def observed():
        raw = events.read_bytes() if events.exists() else b''
        require(len(raw) <= 4 * 1024 * 1024, 'watch-event-byte-limit')
        result = []
        for line in raw.splitlines():
            try:
                result.append(json.loads(line))
            except ValueError:
                pass  # A bounded observer can overlap a partial output write.
        return result

    def await_event(offset, predicate, label, timeout=1000):
        checkpoint('watch-event', label)
        deadline = min(began + TOTAL_BUDGET_SECONDS, time.monotonic() + timeout)
        while time.monotonic() < deadline:
            values = observed()
            for index, value in enumerate(values[offset:], offset):
                if predicate(value):
                    return index + 1, value
            require(watcher is not None and watcher.poll() is None, 'watch-exited-before-' + label)
            time.sleep(0.2)
        raise ValueError('watch-event-deadline-' + label)

    def tests(expected):
        location = application / 'tests'
        # Match the signed timer workloads in rust_idle_timer_qualification.
        # The timer driver needs its own executor and native owner slots.
        worker = {'nativeThreadProfile': fixture.ENGINE,
                  'activationRuntime': {'tasks': 8, 'executors': 3, 'queuedWork': 8, 'waits': 16,
                                        'timers': 8, 'results': 8, 'nativeOwners': 12}}
        clocks = {'runtimeClocks': ['clockMonotonic']}
        report['runtimeLimits'] = worker['activationRuntime']
        write(location / 'thread-providers.json', {**worker, **clocks})
        fixtures = []
        for name, config in (('native-runtime', worker), ('worker-clock', clocks)):
            path = location / (name + '.json')
            write(path, config)
            fixtures.append({'id': name, 'kind': 'real-provider', 'identity': digest(path),
                             'configuration': 'tests/' + path.name})
        # Scenario results compare the exact WIT payload, without a document newline.
        for case, argument, reply in (('library', 'SDK', expected), ('pools', 'pools', 'ordinary-default-pools:42')):
            (location / f'{case}-input.json').write_bytes(json.dumps([argument]).encode())
            (location / f'{case}-expected.json').write_bytes(json.dumps([{'ok': reply}], separators=(',', ':')).encode())
        library = {
            'id': 'dependency-output', 'service': 'examples/my-greeting',
            'contract': 'examples:greeting/api@1.0.0', 'function': 'greet',
            'input': 'tests/library-input.json', 'mediaType': 'application/vnd.latent.wit-values.v1+json',
            'expect': {'category': 'success', 'payload': 'tests/library-expected.json'},
            'execution': {'grants': ['latent:runtime/activation@0.1.0', 'latent:runtime-native/threads@0.1.0',
                                     'latent:clock/monotonic@0.1.0']},
            'requires': ['clock'], 'timeoutMillis': 5000, 'required': True, 'fixtures': fixtures}
        pools = {**library, 'id': 'pool-output', 'input': 'tests/pools-input.json',
                 'expect': {'category': 'success', 'payload': 'tests/pools-expected.json'}}
        write(location / 'scenarios.json', {'schemaVersion': 'latent.dev.scenarios.v1', 'scenarios': [library, pools]})

    def review(label):
        candidate = root / (label + '-candidate.json')
        author(label + '-native-lock', 'lock', application)
        author(label + '-resolve', 'resolve', application, '--candidate', candidate)
        author(label + '-review', 'review-lock', application, '--candidate', candidate,
               '--expect', digest(candidate))
        author(label + '-offline-status', 'dependencies', application)

    def after_deploy(offset, label):
        offset, deployed = await_event(offset, lambda value: value.get('event') == 'deployed', label)
        offset, tested = await_event(offset, lambda value: value.get('event') == 'post-deploy-tests', label + '-test')
        if tested.get('passed') is not True:
            report['testFailure'] = source_probe.failed_invocation(tested.get('report'))
            results = (tested.get('report') or {}).get('results', [])
            report['testFailure']['cases'] = {row['id']: row.get('status') == 'passed' for row in results
                                              if row.get('id') in ('dependency-output', 'pool-output')}
        require(tested['passed'] is True and tested['report']['passed'] is True,
                label + '-actual-node-test-failed')
        require(tested['report']['selection'] == ['dependency-output', 'pool-output']
                and len({row['activationId'] for row in tested['report']['results']}) == 2,
                'rust-watch-distinct-worker-and-pool-activations')
        source_probe.observe_reuse(report, label, deployed['build'])
        source_probe.observe_runtime(report, label, workspace_name, front, deployed, tested['report'])
        report['stages'].append({'id': label, 'deployment': deployed['deployment'], 'tests': tested['report'],
                                 'build': deployed['build']})
        write(root / 'qualification.json', report)
        return offset

    def start_watch(label):
        nonlocal workspace_name, watcher, shutdown, node_root
        require(watcher is None or watcher.poll() is not None, 'previous-watch-owner-not-retired')
        shutdown = ShutdownOnce()
        workspace_name = workspace_prefix + '-' + label
        node_root = source_probe.helper.root_directory() / workspace_name
        front(label + '-connect', 'connect', '--backend-config', root / 'backend.json')
        require(state.workspace(source_probe.helper.root_directory(), workspace_name, create=True) == node_root,
                'explicit-source-node-workspace-mismatch')
        source_probe.stage_runtime(node_root, args.source_node)
        front(label + '-trust', 'trust', '--project', application)
        built = front(label + '-build', 'build', '--project', application, '--tool-root', installed)
        source_probe.observe_build(report, label, built)
        front(label + '-prepare-explicit-signed-profile', 'prepare-test', '--consent-test-fixtures',
              '--admission', 'signed-fixture', '--tool-root', installed,
              '--fixtures', application / 'tests/thread-providers.json')
        offset = len(observed())
        watch_command = [python, '-I', '-B', rust_cli, 'watch', application, '--workspace', workspace_name,
            '--state-root', controller, '--tool-root', installed, '--select', 'dependency-output',
            '--select', 'pool-output',
            '--frontend', frontend, '--frontend-sha256', digest(frontend), '--frontend-timeout', '1800']
        with (root / (label + '-watch.stdout')).open('xb') as stdout, (root / (label + '-watch.stderr')).open('xb') as stderr:
            watcher = subprocess.Popen([str(item) for item in watch_command], cwd=root, env=env,
                                       stdout=stdout, stderr=stderr, start_new_session=True)
        return after_deploy(offset, label)

    def stop_watch(label):
        stopped = json.loads(shutdown.call(lambda: front(label + '-normal-down', 'down')).stdout)['result']
        require(stopped['state'] == 'stopped' and stopped.get('reaped') is True
                and stopped.get('cleanShutdown') is True, 'normal-node-shutdown-unconfirmed')
        watcher.wait(timeout=30)
        require(watcher.returncode == 0, 'rust-authoring-watch-did-not-complete-normally')
        report.setdefault('shutdowns', []).append({'id': label, 'result': stopped, 'watchExitCode': watcher.returncode})

    try:
        template_entry = decode((installed / 'templates.json').read_bytes())['templates']['greeting']
        template_root = installed / template_entry['path']
        project.scaffold(template_root, application, decode((template_root / 'template.json').read_bytes()),
                         template_entry['identity'])
        generated = root / 'threaded-greeting'
        author('select-worker-runtime', 'new', generated, '--template', 'greeting',
               '--name', 'my-greeting', '--runtime-profile', fixture.PROFILE)
        config = generated / 'capsule-project.json'
        original = json.loads((application / 'app/capsule-project.json').read_bytes())
        settings = json.loads(config.read_bytes())
        require(settings == {**original, 'runtimeProfile': fixture.PROFILE, 'target': 'wasm32-unknown-unknown'},
                'rust-watch-threading-selection')
        settings['limits'].update(memoryBytes=32 * 1024 * 1024, wallTimeLimitMillis=5000)
        write(config, settings)
        (application / 'app').rename(root / 'default-greeting')
        generated.rename(application / 'app')
        report['workerProfile'] = {'profile': fixture.PROFILE, 'limits': settings['limits']}
        inputs = fixture.create(application)
        report['outsideInputs'] = inputs['inputDigests']
        sdk_lock = application / 'app/sdk-lock.json'
        sdk_identity = digest(sdk_lock)
        author('add-worker-executor', 'add', application, 'futures-executor', '--version', '0.3.31',
               '--target', 'cfg(target_arch = "wasm32")', '--feature', 'thread-pool')
        author('add-closed-graph', 'add', application, fixture.PRIMARY, '--version', '0.1.0', '--path', inputs['primary'])
        capsule = application / 'app/src/lib.rs'
        capsule.write_text(fixture.application_source(), encoding='utf-8')
        tests('42/SDK/captured watch data')
        review('initial')
        fixture.remove_original(inputs, 'child')
        fixture.remove_original(inputs, 'primary')
        report['originalInputsRemovedBeforeCompile'] = True
        packaged, report['packagedFrontend'] = source_probe.packaged_frontend(args.source_node, args.helper_sha256)
        source_probe.watch_observer(frontend, python, [packaged], report['packagedFrontend']['executable'], events)
        report['observer'] = digest(frontend)
        report['offlineTransfer'] = source_probe.transfer_for_watch(command, packaged, controller, application)
        report['phase'] = 'runtime'
        config = root / 'backend.json'
        write(config, {'kind': 'linux', 'python': str(python), 'helper': str(args.helper),
                       'helperSha256': args.helper_sha256})
        report['phase'] = 'watch'
        offset = start_watch('initial')
        fixture.restore_revision(inputs, 2)
        author('update-child', 'update', application, fixture.PRIMARY, '--version', '0.1.1', '--path', inputs['primary'])
        offset, denied = await_event(offset, unreviewed_lock_refusal, 'unreviewed-update', 30)
        require(denied['uncertain'] is False, 'unreviewed-update-must-be-certain')
        report['updateBeforeReview'] = denied
        review('updated')
        fixture.remove_original(inputs, 'primary')
        fixture.remove_original(inputs, 'child')
        tests('43/SDK/captured watch data')
        # The watcher can finish a queued source/dependency observation before
        # reaching the recipe-trust refusal; the whole-programme limit still applies.
        offset, denied = await_event(offset, lambda value: value.get('code') == 'workspace-recipe-trust-required',
                                     'updated-recipe-trust', 120)
        report['updateBeforeTrust'] = denied
        front('updated-explicit-trust', 'trust', '--project', application)
        offset, denied = await_event(offset, lambda value: value.get('code') == 'signed-test-build-changed-use-new-workspace',
                                     'updated-signature-boundary')
        report['updateBeforeNewSignedWorkspace'] = denied
        stop_watch('initial')
        offset = start_watch('updated')
        remove_owned_revision(inputs, application, fixture, author)
        offset, denied = await_event(offset, unreviewed_lock_refusal, 'unreviewed-remove', 30)
        require(denied['uncertain'] is False, 'unreviewed-remove-must-be-certain')
        report['removeBeforeReview'] = denied
        capsule.write_text(fixture.application_source(removed=True), encoding='utf-8')
        tests('removed/SDK')
        review('removed')
        offset, denied = await_event(offset, lambda value: value.get('code') == 'workspace-recipe-trust-required',
                                     'removed-recipe-trust', 120)
        report['removeBeforeTrust'] = denied
        front('removed-explicit-trust', 'trust', '--project', application)
        offset, denied = await_event(offset, lambda value: value.get('code') == 'signed-test-build-changed-use-new-workspace',
                                     'removed-signature-boundary')
        report['removeBeforeNewSignedWorkspace'] = denied
        stop_watch('updated')
        offset = start_watch('removed')
        front('final-actual-node-test', 'test', '--environment', 'node', '--select', 'dependency-output')
        report['finalStatus'] = json.loads(front('final-status', 'status').stdout)['result']
        stop_watch('removed')
        report['watchExitCode'] = watcher.returncode
        require(digest(sdk_lock) == sdk_identity, 'application-lifecycle-changed-platform-sdk-lock')
        actual_deployments = [row for row in observed() if row.get('event') == 'deployed']
        require(len(actual_deployments) == 3, 'exactly-one-deployment-per-reviewed-selection-required')
        require(all(digest(Path(path)) == identity for path, identity in fixed_inputs.items()), 'tool-input-changed')
        require(digest(args.helper) == args.helper_sha256 and digest(args.source_probe) == args.source_probe_sha256,
                'source-owner-changed')
        report.update(passed=True, phase='complete', deploymentCount=3, cleanup='confirmed-normal-down')
        checkpoint('complete', 'three-reviewed-builds')
        return 0
    except BaseException as error:
        report['failure'] = str(error) if isinstance(error, ValueError) else type(error).__name__
        raise
    finally:
        if watcher is not None and watcher.poll() is None:
            try:
                report['cleanupAfterFailure'] = json.loads(shutdown.call(lambda: front('failure-normal-down', 'down')).stdout)
                watcher.wait(timeout=30)
            except BaseException:
                report['cleanup'] = 'unconfirmed'
                try:
                    try:
                        os.killpg(watcher.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        watcher.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(watcher.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        watcher.wait(timeout=10)
                except BaseException:
                    # Preserve the original command failure; failed observer
                    # retirement cannot establish a clean node shutdown.
                    report['observerCleanup'] = 'unconfirmed'
        report['durationSeconds'] = round(time.monotonic() - began, 6)
        write(root / 'qualification.json', report)
        # Only this bounded projection is suitable for public CI artifacts.
        # Raw workspace state and private signed fixtures stay on the runner.
        public = {key: report[key] for key in (
            'schemaVersion', 'passed', 'publisherAuthenticated', 'cleanHost', 'sourceCandidate',
            'admission', 'resolverNetwork', 'compilerNetwork', 'phase', 'durationSeconds')}
        public.update(qualifier=digest(Path(__file__)), fixture=args.fixture_sha256,
            workerProfile=report.get('workerProfile'),
            runtimeLimits=report.get('runtimeLimits'),
            helper=args.helper_sha256, sourceProbe=args.source_probe_sha256,
            commandTimings=public_command_timings(report['commands'], 1024),
            outsideInputs=report.get('outsideInputs', {}),
            originalInputsRemovedBeforeCompile=report.get('originalInputsRemovedBeforeCompile', False),
            offlineTransfer=report.get('offlineTransfer'),
            packagedFrontend=report.get('packagedFrontend'),
            buildCosts=report.get('buildCosts'),
            deploymentCount=len(report['stages']),
            shutdowns=[{'id': row['id'], 'watchExitCode': row['watchExitCode'],
                        'state': row['result']['state'], 'reaped': row['result']['reaped'],
                        'cleanShutdown': row['result']['cleanShutdown']} for row in report.get('shutdowns', [])],
            stages=[{'id': row['id'], 'passed': row['tests']['passed']} for row in report['stages']])
        if 'failure' in report:
            public['failure'] = report['failure']
        if 'testFailure' in report:
            public['testFailure'] = report['testFailure']
        gates = public_gate_observations(report)
        if gates:
            public['gateObservations'] = gates
        add_public_diagnostics(public, observed, node_root,
            lambda: project.load(application)[0]['build']['outputRoot'])
        write(root / 'public-qualification.json', public)


if __name__ == '__main__':
    raise SystemExit(main())
