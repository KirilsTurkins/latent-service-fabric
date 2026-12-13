#!/usr/bin/env python3
"""Exercise delivered C dependency authoring through the maintained watcher.

Run with the delivered Python, as an unprivileged Linux user in a network-none
container. The supplied helper and native node are explicit source fixtures;
this programme does not manufacture publisher authentication or installation.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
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


def shutdown_once(attempts: set[str], workspace: str, dispatch):
    require(workspace not in attempts, 'normal-down-already-attempted')
    attempts.add(workspace)
    return dispatch()


def public_watch_events(values):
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


def add_public_watch_events(public, observe):
    """An optional event projection cannot replace the qualification result."""
    try:
        public['watchEvents'] = public_watch_events(observe())
    except Exception:
        pass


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
    fixture_spec = importlib.util.spec_from_file_location('c_watch_inputs', args.fixture_source)
    fixture = importlib.util.module_from_spec(fixture_spec)
    fixture_spec.loader.exec_module(fixture)
    installed = args.installed.resolve()
    python = installed / 'sdk/bin/python'
    c_cli = installed / 'recipe/tools/c_capsule.py'
    fixed_inputs = {str(p): digest(p) for p in (Path(__file__), python, c_cli, args.helper, args.source_probe,
        args.fixture_source, installed / 'guest-tools.json', installed / 'sdk/zig.tar.xz')}
    report = {'schemaVersion': 'latent.c.dependency-watch-qualification.v1', 'passed': False,
        'publisherAuthenticated': False, 'cleanHost': False, 'sourceCandidate': True,
        'admission': 'explicit-signed-fixture-per-reviewed-build',
        'ambientPath': os.environ.get('PATH'), 'uid': os.geteuid(), 'inputs': fixed_inputs,
        'sourceNode': json.loads((args.source_node / 'source-node.json').read_bytes()),
        'commands': [], 'stages': [], 'phase': 'prepare'}
    began = time.monotonic()
    watcher = None
    frontend = root / 'latent-dev-source'
    events = root / 'frontend-events.jsonl'
    controller = root / 'controller'
    workspace_prefix = 'test-c-lib-' + root.name
    workspace_name = workspace_prefix + '-initial'
    shutdown_attempts: set[str] = set()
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
        return command(label, [python, '-I', '-B', c_cli, *arguments])

    def front(label, operation, *arguments):
        def dispatch():
            return command(label, [packaged, '--state-root', controller, 'dev', operation,
                                   '--workspace', workspace_name, *arguments])
        if operation == 'down':
            report['cleanup'] = 'unconfirmed'
            return shutdown_once(shutdown_attempts, workspace_name, dispatch)
        return dispatch()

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
        selected = location / 'native-runtime.json'
        report['runtimeLimits'] = {'tasks': 8, 'executors': 2, 'queuedWork': 8, 'waits': 16,
                                   'timers': 8, 'results': 8, 'nativeOwners': 8}
        write(selected, {'nativeThreadProfile': fixture.PROFILE, 'activationRuntime': report['runtimeLimits']})
        (location / 'library-input.json').write_bytes(b'["SDK"]')
        (location / 'library-expected.json').write_bytes(json.dumps([{'ok': expected}], separators=(',', ':')).encode())
        write(location / 'scenarios.json', {'schemaVersion': 'latent.dev.scenarios.v1', 'scenarios': [{
            'id': 'dependency-output', 'service': 'examples/my-greeting',
            'contract': 'examples:greeting/api@1.0.0', 'function': 'greet',
            'input': 'tests/library-input.json', 'mediaType': 'application/vnd.latent.wit-values.v1+json',
            'expect': {'category': 'success', 'payload': 'tests/library-expected.json'},
            'execution': {'grants': ['latent:runtime/activation@0.1.0', 'latent:runtime-native/threads@0.1.0']},
            'requires': [], 'timeoutMillis': 5000, 'required': True, 'fixtures': [{
                'id': 'native-runtime', 'kind': 'real-provider', 'identity': digest(selected),
                'configuration': 'tests/native-runtime.json'}]}]})

    def review(label):
        candidate = root / (label + '-candidate.json')
        author(label + '-resolve', 'resolve', application, '--candidate', candidate)
        author(label + '-review', 'review-lock', application, '--candidate', candidate,
               '--expect', digest(candidate))
        author(label + '-offline-status', 'dependencies', application)

    def after_deploy(offset, label):
        offset, deployed = await_event(offset, lambda value: value.get('event') == 'deployed', label)
        offset, tested = await_event(offset, lambda value: value.get('event') == 'post-deploy-tests', label + '-test')
        if tested.get('passed') is not True:
            report['testFailure'] = source_probe.failed_invocation(tested.get('report'))
        require(tested['passed'] is True and tested['report']['passed'] is True,
                label + '-actual-node-test-failed')
        source_probe.observe_reuse(report, label, deployed['build'])
        source_probe.observe_runtime(report, label, workspace_name, front, deployed, tested['report'])
        report['stages'].append({'id': label, 'deployment': deployed['deployment'], 'tests': tested['report'],
                                 'build': deployed['build']})
        write(root / 'qualification.json', report)
        return offset

    def start_watch(label):
        nonlocal workspace_name, watcher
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
              '--fixtures', application / 'tests/native-runtime.json')
        offset = len(observed())
        watch_command = [python, '-I', '-B', c_cli, 'watch', application, '--workspace', workspace_name,
            '--state-root', controller, '--tool-root', installed, '--select', 'dependency-output',
            '--frontend', frontend, '--frontend-sha256', digest(frontend), '--frontend-timeout', '1800']
        with (root / (label + '-watch.stdout')).open('xb') as stdout, (root / (label + '-watch.stderr')).open('xb') as stderr:
            watcher = subprocess.Popen([str(item) for item in watch_command], cwd=root, env=env,
                                       stdout=stdout, stderr=stderr, start_new_session=True)
        return after_deploy(offset, label)

    def stop_watch(label):
        stopped = json.loads(front(label + '-normal-down', 'down').stdout)['result']
        require(stopped['state'] == 'stopped' and stopped.get('reaped') is True
                and stopped.get('cleanShutdown') is True, 'normal-node-shutdown-unconfirmed')
        watcher.wait(timeout=30)
        require(watcher.returncode == 0, 'c-authoring-watch-did-not-complete-normally')
        report.setdefault('shutdowns', []).append({'id': label, 'result': stopped, 'watchExitCode': watcher.returncode})
        report['cleanup'] = 'confirmed-normal-down'

    try:
        template_entry = decode((installed / 'templates.json').read_bytes())['templates']['greeting']
        template_root = installed / template_entry['path']
        project.scaffold(template_root, application, decode((template_root / 'template.json').read_bytes()),
                         template_entry['identity'])
        generated = root / 'threaded-greeting'
        author('select-worker-runtime', 'new', generated, '--template', 'greeting',
               '--name', 'my-greeting', '--threading-profile', fixture.PROFILE)
        config = generated / 'capsule-project.json'
        original = json.loads((application / 'app/capsule-project.json').read_bytes())
        settings = json.loads(config.read_bytes())
        require(settings == {**original, 'threadingProfile': fixture.PROFILE}, 'c-watch-threading-selection')
        # A C11 worker may park. Keep the synchronous C entry point while
        # declaring suspension on the public component export.
        world = generated / 'wit/world.wit'
        raw = world.read_bytes()
        require(raw.count(b'greet: func(') == 1, 'c-watch-greeting-world')
        world.write_bytes(raw.replace(b'greet: func(', b'greet: async func('))
        # Use the established C worker envelope, including the native stack
        # mappings. All three builds run with this same explicit budget.
        settings['limits'].update(memoryBytes=32 * 1024 * 1024, cpuFuel=1_000_000_000, wallTimeLimitMillis=5000)
        write(config, settings)
        (application / 'app').rename(root / 'default-greeting')
        generated.rename(application / 'app')
        report['workerProfile'] = {'profile': fixture.PROFILE, 'limits': settings['limits']}
        inputs = fixture.create(application)
        report['outsideInputs'] = inputs['inputDigests']
        sdk_lock = application / 'app/sdk-lock.json'
        sdk_identity = digest(sdk_lock)
        author('add-closed-graph', 'add', application,
               '--artifact', inputs['declarations']['child-v1'],
               '--artifact', inputs['declarations']['primary'])
        capsule = application / 'app/src/main.c'
        capsule.write_text(fixture.application_source(), encoding='utf-8')
        tests('42/SDK/captured watch data')
        review('initial')
        fixture.remove_original(inputs, 'child-v1')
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
        author('update-child', 'update', application, '--id', fixture.CHILD,
               '--artifact', inputs['declarations']['child-v2'])
        offset, denied = await_event(offset, lambda value: value.get('event') == 'edit-failed', 'unreviewed-update', 30)
        require(denied['uncertain'] is False, 'unreviewed-update-must-be-certain')
        report['updateBeforeReview'] = denied
        fixture.restore_primary(inputs)
        review('updated')
        fixture.remove_original(inputs, 'primary')
        fixture.remove_original(inputs, 'child-v2')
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
        author('remove-closed-graph', 'remove', application, '--id', fixture.PRIMARY, '--id', fixture.CHILD)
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
        return 0
    except BaseException as error:
        report['failure'] = str(error) if isinstance(error, ValueError) else type(error).__name__
        raise
    finally:
        if watcher is not None and watcher.poll() is None:
            try:
                report['cleanupAfterFailure'] = json.loads(front('failure-normal-down', 'down').stdout)
                watcher.wait(timeout=30)
            except BaseException:
                report['cleanup'] = 'unconfirmed'
                os.killpg(watcher.pid, signal.SIGTERM)
                try:
                    watcher.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(watcher.pid, signal.SIGKILL)
                    watcher.wait(timeout=10)
        report['durationSeconds'] = round(time.monotonic() - began, 6)
        write(root / 'qualification.json', report)
        # Only this bounded projection is suitable for public CI artifacts.
        # Raw workspace state and private signed fixtures stay on the runner.
        public = {key: report[key] for key in (
            'schemaVersion', 'passed', 'publisherAuthenticated', 'cleanHost', 'sourceCandidate',
            'admission', 'phase', 'durationSeconds')}
        public.update(qualifier=digest(Path(__file__)), fixture=args.fixture_sha256,
            helper=args.helper_sha256, sourceProbe=args.source_probe_sha256,
            outsideInputs=report.get('outsideInputs', {}),
            workerProfile=report.get('workerProfile'),
            runtimeLimits=report.get('runtimeLimits'),
            originalInputsRemovedBeforeCompile=report.get('originalInputsRemovedBeforeCompile', False),
            offlineTransfer=report.get('offlineTransfer'),
            packagedFrontend=report.get('packagedFrontend'),
            buildCosts=report.get('buildCosts'),
            normalDownAttempts=len(shutdown_attempts), cleanup=report.get('cleanup', 'not-performed'),
            deploymentCount=len(report['stages']),
            shutdowns=[{'id': row['id'], 'watchExitCode': row['watchExitCode'],
                        'state': row['result']['state'], 'reaped': row['result']['reaped'],
                        'cleanShutdown': row['result']['cleanShutdown']} for row in report.get('shutdowns', [])],
            stages=[{'id': row['id'], 'passed': row['tests']['passed']} for row in report['stages']])
        if 'failure' in report:
            public['failure'] = report['failure']
        if 'testFailure' in report:
            public['testFailure'] = report['testFailure']
        add_public_watch_events(public, observed)
        write(root / 'public-qualification.json', public)


if __name__ == '__main__':
    raise SystemExit(main())
