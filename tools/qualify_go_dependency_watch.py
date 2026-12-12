#!/usr/bin/env python3
"""Exercise delivered Go dependency authoring through the maintained watcher.

Run with the delivered Python, as an unprivileged Linux user in a compiler-contained
fixture with explicit native Go registry fetch. The supplied helper and native node are explicit source fixtures;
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


def write(path: Path, value) -> None:
    path.write_text(json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n', encoding='utf-8')


def stage_tests_passed(report, scenario_ids, grants):
    """Require two distinct successful activations of the same reviewed target."""
    if (not isinstance(report, dict) or report.get('passed') is not True
            or report.get('environment') != 'node' or report.get('selection') != list(scenario_ids)
            or report.get('cleanup') != 'invocation-results-received-node-retained'
            or 'pendingOperation' not in report or report['pendingOperation'] is not None):
        return False
    rows = report.get('results')
    if not isinstance(rows, list) or len(rows) != 2 or len(scenario_ids) != 2:
        return False
    for row, identifier in zip(rows, scenario_ids):
        if (not isinstance(row, dict) or row.get('id') != identifier
                or row.get('status') != 'passed' or row.get('category') != 'success'
                or row.get('required') is not True or row.get('outcomeKnown') is not True
                or row.get('targetMatches') is not True or row.get('execution') != {'grants': list(grants)}
                or not isinstance(row.get('activationId'), str)
                or re.fullmatch(r'dev-[a-f0-9]{32}', row['activationId']) is None):
            return False
        for field in ('inputSha256', 'payloadSha256'):
            if (not isinstance(row.get(field), str)
                    or re.fullmatch(r'sha256:[a-f0-9]{64}', row[field]) is None):
                return False
        if any(not isinstance(row.get(field), dict) or not row[field]
               for field in ('expectedRevision', 'resolvedRevision')):
            return False
    return (rows[0]['activationId'] != rows[1]['activationId']
            and all(rows[0][field] == rows[1][field] for field in (
                'inputSha256', 'payloadSha256', 'expectedRevision', 'resolvedRevision')))


def public_events(values):
    allowed = {
        'event': {'edit-failed', 'deployed', 'post-deploy-tests',
                  'post-deploy-tests-not-selected', 'build-superseded'},
        'phase': {'source', 'build', 'deploy', 'test'},
        'code': {'success', 'composition-checks-failed', 'required-tests-failed',
                 'interrupted-inspect-workspace-status', 'invalid-or-unavailable-input-inspect-doctor',
                 'source-unavailable-during-edit', 'guest-build-superseded',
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


def public_test_failure(values):
    """Retain only the last actual failing report, never scenario names or payloads."""
    vocabulary = {
        'status': {'passed', 'failed', 'not-run', 'unsupported'},
        'category': {'success', 'declared-error', 'platform-failure', 'transport-failure'},
        'platformCode': {'cancelled', 'unknown', 'deadline-exceeded', 'unimplemented', 'internal',
            'unavailable', 'data-loss', 'out-of-range', 'resource-exhausted', 'ok', 'invalid-argument',
            'not-found', 'already-exists', 'permission-denied', 'unauthenticated',
            'failed-precondition', 'aborted', 'guest-trap', 'guest-runtime-error',
            'budget-accounting-failed', 'result-limit-exceeded', 'invalid-component-result'},
        'reason': {'earlier-adapter-failure', 'earlier-outcome-unknown-no-new-invocation',
            'test-run-deadline', 'required-scenario-unsupported', 'ValueError', 'OSError', 'KeyboardInterrupt'},
    }
    for event in reversed(values[-32:]):
        if not isinstance(event, dict) or event.get('event') != 'post-deploy-tests':
            continue
        report = event.get('report')
        if not isinstance(report, dict) or report.get('passed') is not False:
            continue
        result = {'qualification': False, 'passed': False, 'results': []}
        rows = report.get('results')
        if not isinstance(rows, list):
            return result
        start = max(0, len(rows) - 8)
        for ordinal, row in enumerate(rows[start:], start + 1):
            if not isinstance(row, dict):
                continue
            selected = {'ordinal': ordinal}
            for key, allowed in vocabulary.items():
                value = row.get(key)
                if isinstance(value, str) and value in allowed:
                    selected[key] = value
                elif isinstance(value, str) and len(value.encode('utf-8')) <= 4096:
                    selected[key + 'Sha256'] = 'sha256:' + hashlib.sha256(value.encode('utf-8')).hexdigest()
            for key in ('outcomeKnown', 'targetMatches'):
                if type(row.get(key)) is bool:
                    selected[key] = row[key]
            for key in ('inputSha256', 'payloadSha256'):
                if isinstance(row.get(key), str) and re.fullmatch('sha256:[0-9a-f]{64}', row[key]):
                    selected[key] = row[key]
            result['results'].append(selected)
        return result
    return {}


def public_build_failure(value):
    """Keep bounded failure taxonomy; never retain compiler reasons or arguments."""
    if not isinstance(value, dict):
        return {}
    result = {}
    if isinstance(value.get('stage'), str) and value['stage'] in {'capture', 'application-dependencies', 'compile', 'contracts',
                              'compatibility', 'package', 'recheck'}:
        result['stage'] = value['stage']
    reason = value.get('reason')
    if isinstance(reason, str) and len(reason.encode('utf-8')) <= 4096:
        result['reasonSha256'] = 'sha256:' + hashlib.sha256(reason.encode('utf-8')).hexdigest()
        if reason in {'unreviewed-go-toolchain', 'unreviewed-componentize-go',
                      'unreviewed-go-component-validator', 'generated-go-module-drift',
                      'unreviewed-go-module-input', 'unreviewed-go-dependency-checksum',
                      'go-runtime-profile-not-installed', 'captured-Go-build-cannot-use-an-additional-cache'}:
            result['reasonCode'] = reason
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
            if command['stage'] in {'go-version', 'generator-version', 'validator-version', 'go-root',
                    'typed-bindings', 'locked-module-download', 'vendor-locked-module',
                    'checkpoint-selected-packages', 'selected-go-packages', 'closed-runtime',
                    'component-build', 'component-validate', 'component-wit', 'contracts', 'package',
                    'inspect', 'compatibility-final-wit', 'checkpoint-parser-host',
                    'checkpoint-parser-controls', 'checkpoint-parser-build', 'checkpoint-parser'}:
                row['stage'] = command['stage']
            else:
                row['stageSha256'] = 'sha256:' + hashlib.sha256(command['stage'].encode('utf-8')).hexdigest()
            result['commands'].append(row)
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
            for stream in ('stdout', 'stderr'):
                raw = optional_failure_file(builds, relative + 'build-cache/compiler-' + stream + '.log', 1024 * 1024)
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
        values = observe()
        public['watchEvents'] = public_events(values)
        if not public['passed']:
            failure = public_test_failure(values)
            if failure:
                public['postDeployTestFailure'] = failure
    except Exception:
        pass
    if not public['passed'] and workspace is not None:
        try:
            public['buildFailures'] = collect_build_failures(workspace, output_root())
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
    fixture_spec = importlib.util.spec_from_file_location('go_watch_inputs', args.fixture_source)
    fixture = importlib.util.module_from_spec(fixture_spec)
    fixture_spec.loader.exec_module(fixture)
    installed = args.installed.resolve()
    python = installed / 'sdk/bin/python'
    go_cli = installed / 'recipe/tools/go_capsule.py'
    fixed_inputs = {str(p): digest(p) for p in (Path(__file__), python, go_cli, args.helper, args.source_probe,
        args.fixture_source, installed / 'guest-tools.json', installed / 'sdk/managed-inputs.json', installed / 'sdk/managed.zip')}
    report = {'schemaVersion': 'latent.go.dependency-watch-qualification.v1', 'passed': False,
        'publisherAuthenticated': False, 'cleanHost': False, 'sourceCandidate': True,
        'admission': 'explicit-signed-fixture-per-reviewed-build',
        'resolverNetwork': 'explicit-native-registry-fetch',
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
    workspace_prefix = 'test-go-lib-' + root.name
    workspace_name = workspace_prefix + '-initial'
    application = root / 'application'
    env = {'PATH': '/nonexistent', 'HOME': str(Path.home()), 'LANG': 'C.UTF-8',
           'TMPDIR': str(root), 'TEMP': str(root), 'TMP': str(root)}

    def command(label, argv, *, timeout=1000, expected=0):
        require(time.monotonic() - began < 2400, 'qualification-total-deadline')
        result = subprocess.run([str(item) for item in argv], cwd=root, env=env,
                                capture_output=True, timeout=timeout)
        require(len(result.stdout) + len(result.stderr) <= 1024 * 1024, 'command-output-limit')
        (root / (label + '.stdout')).write_bytes(result.stdout)
        (root / (label + '.stderr')).write_bytes(result.stderr)
        report['commands'].append({'id': label, 'exitCode': result.returncode,
            'stdout': digest(root / (label + '.stdout')), 'stderr': digest(root / (label + '.stderr'))})
        write(root / 'qualification.json', report)
        require(result.returncode == expected, label + '-failed')
        return result

    def author(label, *arguments):
        native = ['--go', resolver_go] if arguments[0] in {'add','update','remove','lock','resolve'} else []
        return command(label, [python, '-I', '-B', go_cli, *arguments, *native])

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
        deadline = min(began + 2400, time.monotonic() + timeout)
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
        (location / 'library-input.json').write_bytes(b'["SDK"]')
        (location / 'library-expected.json').write_bytes(json.dumps([{'ok': expected}], separators=(',', ':')).encode())
        (location / 'worker-runtime.json').write_bytes(fixture.FIXTURE)
        write(location / 'scenarios.json', fixture.scenarios())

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
        require(tested['passed'] is True and stage_tests_passed(
                    tested['report'], fixture.SCENARIO_IDS, fixture.RUNTIME_GRANTS),
                label + '-actual-node-test-failed')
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
              '--fixtures', application / 'tests/worker-runtime.json')
        offset = len(observed())
        watch_command = [python, '-I', '-B', go_cli, 'watch', application, '--workspace', workspace_name,
            '--state-root', controller, '--tool-root', installed,
            *[argument for identifier in fixture.SCENARIO_IDS for argument in ('--select', identifier)],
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
        require(watcher.returncode == 0, 'go-authoring-watch-did-not-complete-normally')
        report.setdefault('shutdowns', []).append({'id': label, 'result': stopped, 'watchExitCode': watcher.returncode})

    try:
        template_entry = decode((installed / 'templates.json').read_bytes())['templates']['greeting']
        template_root = installed / template_entry['path']
        project.scaffold(template_root, application, decode((template_root / 'template.json').read_bytes()),
                         template_entry['identity'])
        unpack = ('import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);'
                  'from tools.dev_managed_tools import unpack;unpack(Path(sys.argv[2]),Path(sys.argv[3]),lambda:None)')
        managed = root / 'resolver-tools'
        command('delivered-compiler-unpack', [python, '-I', '-B', '-c', unpack,
            installed / 'recipe', installed / 'sdk', managed])
        resolver_go = managed / 'go/bin/go'
        require(resolver_go.is_file(), 'delivered-pinned-go-compiler-required')
        fixed_inputs[str(resolver_go)] = digest(resolver_go)
        # Select the installed SDK's async WIT and runtime before capture.
        # The workspace descriptor, template identity and pinned tools stay intact.
        generated = root / 'activation-greeting'
        author('select-worker-runtime', 'new', generated, '--template', 'greeting',
               '--name', 'my-greeting', '--runtime-profile', fixture.PROFILE)
        original = json.loads((application / 'app/capsule-project.json').read_bytes())
        require(json.loads((generated / 'capsule-project.json').read_bytes())
                == {**original, 'runtimeProfile': fixture.PROFILE}, 'go-watch-runtime-selection')
        (application / 'app').rename(root / 'default-greeting')
        generated.rename(application / 'app')
        inputs = fixture.create(application)
        report['outsideInputs'] = inputs['inputDigests']
        sdk_lock = application / 'app/sdk-lock.json'
        sdk_identity = digest(sdk_lock)
        author('add-closed-graph', 'add', application, fixture.PRIMARY, '--version', 'v0.1.0', '--path', inputs['primary'])
        author('add-transitive-root-replacement', 'add', application, fixture.CHILD, '--version', 'v0.1.0', '--path', inputs['child'])
        capsule = application / 'app/src/main.go'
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
        author('update-child', 'update', application, fixture.PRIMARY, '--version', 'v0.1.1', '--path', inputs['primary'])
        author('update-transitive-root-replacement', 'update', application, fixture.CHILD, '--version', 'v0.1.1', '--path', inputs['child'])
        offset, denied = await_event(offset, lambda value: value.get('event') == 'edit-failed', 'unreviewed-update', 30)
        require(denied['uncertain'] is False, 'unreviewed-update-must-be-certain')
        report['updateBeforeReview'] = denied
        review('updated')
        fixture.remove_original(inputs, 'primary')
        fixture.remove_original(inputs, 'child')
        tests('43/SDK/captured watch data')
        offset, denied = await_event(offset, lambda value: value.get('code') == 'workspace-recipe-trust-required',
                                     'updated-recipe-trust', 30)
        report['updateBeforeTrust'] = denied
        front('updated-explicit-trust', 'trust', '--project', application)
        offset, denied = await_event(offset, lambda value: value.get('code') == 'signed-test-build-changed-use-new-workspace',
                                     'updated-signature-boundary')
        report['updateBeforeNewSignedWorkspace'] = denied
        stop_watch('initial')
        offset = start_watch('updated')
        author('remove-closed-graph', 'remove', application, fixture.PRIMARY)
        author('remove-transitive-root-replacement', 'remove', application, fixture.CHILD)
        offset, denied = await_event(offset, lambda value: value.get('event') == 'edit-failed', 'unreviewed-remove', 30)
        require(denied['uncertain'] is False, 'unreviewed-remove-must-be-certain')
        report['removeBeforeReview'] = denied
        capsule.write_text(fixture.application_source(removed=True), encoding='utf-8')
        tests('removed/SDK')
        review('removed')
        offset, denied = await_event(offset, lambda value: value.get('code') == 'workspace-recipe-trust-required',
                                     'removed-recipe-trust', 30)
        report['removeBeforeTrust'] = denied
        front('removed-explicit-trust', 'trust', '--project', application)
        offset, denied = await_event(offset, lambda value: value.get('code') == 'signed-test-build-changed-use-new-workspace',
                                     'removed-signature-boundary')
        report['removeBeforeNewSignedWorkspace'] = denied
        stop_watch('updated')
        offset = start_watch('removed')
        final_tests = json.loads(front('final-actual-node-test', 'test', '--environment', 'node',
            *[argument for identifier in fixture.SCENARIO_IDS for argument in ('--select', identifier)]).stdout)['result']
        require(stage_tests_passed(final_tests, fixture.SCENARIO_IDS, fixture.RUNTIME_GRANTS),
                'final-actual-node-test-failed')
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
            runtimeProfile=fixture.PROFILE, runtimeFixture=fixture.digest(fixture.FIXTURE),
            helper=args.helper_sha256, sourceProbe=args.source_probe_sha256,
            outsideInputs=report.get('outsideInputs', {}),
            originalInputsRemovedBeforeCompile=report.get('originalInputsRemovedBeforeCompile', False),
            offlineTransfer=report.get('offlineTransfer'),
            packagedFrontend=report.get('packagedFrontend'),
            buildCosts=report.get('buildCosts'),
            deploymentCount=len(report['stages']),
            shutdowns=[{'id': row['id'], 'watchExitCode': row['watchExitCode'],
                        'state': row['result']['state'], 'reaped': row['result']['reaped'],
                        'cleanShutdown': row['result']['cleanShutdown']} for row in report.get('shutdowns', [])],
            stages=[{'id': row['id'], 'passed': row['tests']['passed'],
                     'freshActivations': len(row['tests']['results'])} for row in report['stages']])
        if 'failure' in report:
            public['failure'] = report['failure']
        add_public_diagnostics(public, observed, node_root,
            lambda: project.load(application)[0]['build']['outputRoot'])
        write(root / 'public-qualification.json', public)


if __name__ == '__main__':
    raise SystemExit(main())
