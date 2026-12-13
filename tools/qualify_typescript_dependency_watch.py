#!/usr/bin/env python3
"""Exercise delivered TypeScript dependency authoring through the maintained watcher.

Run with the delivered Python, as an unprivileged Linux user in a compiler-contained
fixture with explicit native npm registry fetch. The supplied helper and native node are explicit source fixtures;
this programme does not manufacture publisher authentication or installation.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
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


PROMISE_PROFILE = 'spidermonkey-activation-promises-clocks-imports-v1'
# The isolated qualifier receives only the shipped controller and fixture.
# Keep the selection identical to typescript_standard_clock_probe.OWNER_LIMITS.
PROMISE_LIMITS = {'tasks': 16, 'executors': 2, 'queuedWork': 16, 'waits': 8,
                  'timers': 8, 'results': 8, 'nativeOwners': 64}


def write_dependency_tests(application: Path, expected: str, *, promises=False) -> None:
    from tools.dev_workflow import paths, scenarios
    from tools.dev_workflow.common import MAX_DOCUMENT, decode
    original = scenarios.validate(decode(paths.read(application, 'tests/scenarios.json', MAX_DOCUMENT)), 'node')
    cases = original['scenarios']
    require(all(case['service'] == 'examples/my-greeting'
                and case['contract'] == 'examples:greeting/api@1.0.0' and case['function'] == 'greet'
                for case in cases), 'maintained-greeting-scenarios-required')
    require(all(case['timeoutMillis'] == 5000 and 'nodeTimeoutMillis' in case for case in cases),
            'maintained-portable-and-node-timeouts-required')
    timeouts = {case['nodeTimeoutMillis'] for case in cases}
    require(len(timeouts) == 1, 'maintained-node-timeout-ambiguous')
    node_timeout = timeouts.pop()
    location = application / 'tests'
    fixtures, execution = [], {}
    if promises:
        providers = {'runtimeClocks': ['clockMonotonic', 'clockWall'],
                     'activationRuntime': PROMISE_LIMITS}
        write(location / 'promise-runtime.json', providers)
        for key, name in (('runtimeClocks', 'promise-clocks'), ('activationRuntime', 'promise-workers')):
            path = location / (name + '.json')
            write(path, {key: providers[key]})
            fixtures.append({'id': name, 'kind': 'real-provider', 'identity': digest(path),
                             'configuration': 'tests/' + path.name})
        execution = {'execution': {'grants': ['latent:clock/monotonic@0.1.0', 'latent:clock/wall@0.1.0',
                                               'latent:runtime/activation@0.1.0']}}
    (location / 'library-input.json').write_bytes(b'["SDK"]')
    (location / 'library-expected.json').write_bytes(json.dumps([{'ok': expected}], separators=(',', ':')).encode())
    write(location / 'scenarios.json', {'schemaVersion': 'latent.dev.scenarios.v1', 'scenarios': [{
        'id': 'dependency-output', 'service': 'examples/my-greeting',
        'contract': 'examples:greeting/api@1.0.0', 'function': 'greet',
        'input': 'tests/library-input.json', 'mediaType': 'application/vnd.latent.wit-values.v1+json',
        'expect': {'category': 'success', 'payload': 'tests/library-expected.json'},
        'requires': ['clock'] if promises else [], 'timeoutMillis': 5000, 'nodeTimeoutMillis': node_timeout,
        'required': True, 'fixtures': fixtures, **execution}]})


def public_failed_test_report(value):
    """Project already parsed scenario results without identifiers or payloads."""
    if (not isinstance(value, dict) or value.get('schemaVersion') != 'latent.dev.test-report.v1'
            or value.get('environment') != 'node' or type(value.get('passed')) is not bool
            or not isinstance(value.get('results'), list)):
        return None
    # Producer: dev_workflow.scenarios.run_prepared. Platform codes are the
    # actual latent-core error wire codes and latent CLI gRPC code names.
    labels = {
        'status': {'passed', 'failed', 'not-run', 'unsupported'},
        'category': {'success', 'declared-error', 'platform-failure', 'transport-failure'},
        'platformCode': {'unavailable', 'deadline-exceeded', 'cancelled', 'resource-exhausted',
            'permission-denied', 'unauthenticated', 'invalid-argument', 'not-found', 'already-exists',
            'incompatible-contract', 'state-conflict', 'dependency-failed', 'guest-trap', 'corrupt-artifact',
            'route-unavailable', 'admission-rejected', 'internal', 'unknown', 'unimplemented', 'data-loss',
            'out-of-range', 'ok', 'failed-precondition', 'aborted'},
        'reason': {'required-scenario-unsupported', 'test-run-deadline', 'earlier-adapter-failure',
            'earlier-outcome-unknown-no-new-invocation', 'OSError', 'ValueError', 'KeyboardInterrupt'},
    }
    result = {'qualification': False, 'passed': value['passed'], 'results': []}
    for ordinal, item in enumerate(value['results'][:8]):
        if not isinstance(item, dict):
            continue
        row = {'ordinal': ordinal}
        for key, allowed in labels.items():
            selected = item.get(key)
            if type(selected) is str and selected in allowed:
                row[key] = selected
        for key in ('required', 'outcomeKnown', 'targetMatches'):
            if type(item.get(key)) is bool:
                row[key] = item[key]
        consumption = item.get('consumption')
        if item.get('status') == 'failed' and isinstance(consumption, dict):
            from tools.dev_workflow.node_diagnostics import U64_FIELDS, U32_FIELDS
            retained = {}
            for name, bits in [(name, 64) for name in U64_FIELDS] + [(name, 32) for name in U32_FIELDS]:
                selected = consumption.get(name)
                if (type(selected) is str and re.fullmatch(r'0|[1-9][0-9]{0,19}', selected)
                        and int(selected) < 1 << bits):
                    retained[name] = selected
            if retained:
                row['consumption'] = retained
        result['results'].append(row)
    return result


def check_post_deploy_test(tested, report, label):
    try:
        require(tested['passed'] is True and tested['report']['passed'] is True,
                label + '-actual-node-test-failed')
    except Exception:
        try:
            projected = public_failed_test_report(tested.get('report'))
            if projected is not None:
                report['postDeployTestFailure'] = projected
        except Exception:
            pass  # A diagnostic observer cannot replace the original test error.
        raise


class ShutdownOnce:
    """Fence an external shutdown before dispatch, including uncertain failure."""
    def __init__(self):
        self.attempted = False

    def call(self, operation):
        require(not self.attempted, 'watch-down-already-attempted-no-retry')
        self.attempted = True
        return operation()


def unpack_resolver(installed: Path, destination: Path, descriptor: dict):
    """Use the installed recipe owner after its normal delivered inventory check."""
    from tools.dev_workflow import paths, tool_inventory
    from tools.dev_workflow.common import decode

    identity = tool_inventory.check(installed, descriptor, 'linux-x86_64')
    require(identity is not None, 'delivered-tool-inventory-required')
    selected = descriptor['build']['inventory']
    raw = paths.read(installed, selected['path'], tool_inventory.MAX_DOCUMENT)
    require('sha256:' + hashlib.sha256(raw).hexdigest() == selected['sha256'],
            'guest-tool-inventory-digest')
    inventory = decode(raw, tool_inventory.MAX_DOCUMENT)
    name = 'recipe/tools/dev_managed_tools.py'
    entry = next((item for item in inventory['files'] if item['path'] == name), None)
    require(entry is not None, 'delivered-managed-owner-outside-inventory')
    owner = installed / name
    require(paths.digest_file(installed, name, 1024**3) == (entry['sha256'], entry['size']),
            'guest-tool-companion-modified')
    spec = importlib.util.spec_from_file_location('delivered_typescript_managed_tools', owner)
    require(spec is not None and spec.loader is not None, 'delivered-managed-owner-unloadable')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    managed = module.unpack(installed / 'sdk', destination, lambda: None)
    require(tool_inventory.check(installed, descriptor, 'linux-x86_64') == identity,
            'delivered-tool-inventory-changed')
    return managed, {'path': name, 'sha256': entry['sha256'], 'inventoryIdentity': identity}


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
    parser.add_argument('--promises', action='store_true')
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
    fixture_spec = importlib.util.spec_from_file_location('typescript_watch_inputs', args.fixture_source)
    fixture = importlib.util.module_from_spec(fixture_spec)
    fixture_spec.loader.exec_module(fixture)
    installed = args.installed.resolve()
    python = installed / 'sdk/bin/python'
    typescript_cli = installed / 'recipe/tools/typescript_capsule.py'
    fixed_inputs = {str(p): digest(p) for p in (Path(__file__), python, typescript_cli, args.helper, args.source_probe,
        args.fixture_source, installed / 'guest-tools.json', installed / 'sdk/managed-inputs.json',
        installed / 'sdk/managed.zip')}
    report = {'schemaVersion': 'latent.typescript.dependency-watch-qualification.v1', 'passed': False,
        'publisherAuthenticated': False, 'cleanHost': False, 'sourceCandidate': True,
        'admission': 'explicit-signed-fixture-per-reviewed-build',
        'resolverNetwork': 'explicit-native-registry-fetch',
        'compilerNetwork': 'required-captured-compiler-network-namespace-denied',
        'ambientPath': os.environ.get('PATH'), 'uid': os.geteuid(), 'inputs': fixed_inputs,
        'sourceNode': json.loads((args.source_node / 'source-node.json').read_bytes()),
        'commands': [], 'stages': [], 'phase': 'prepare'}
    began = time.monotonic()
    watcher = None
    shutdown = ShutdownOnce()
    frontend = root / 'latent-dev-source'
    events = root / 'frontend-events.jsonl'
    controller = root / 'controller'
    workspace_prefix = 'test-typescript-lib-' + root.name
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
        native = ['--node', resolver_node, '--npm', resolver_npm] if arguments[0] in {'lock', 'resolve'} else []
        return command(label, [python, '-I', '-B', typescript_cli, *arguments, *native])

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
        write_dependency_tests(application, expected, promises=args.promises)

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
        check_post_deploy_test(tested, report, label)
        source_probe.observe_reuse(report, label, deployed['build'])
        source_probe.observe_runtime(report, label, workspace_name, front, deployed, tested['report'])
        report['stages'].append({'id': label, 'deployment': deployed['deployment'], 'tests': tested['report'],
                                 'build': deployed['build']})
        write(root / 'qualification.json', report)
        return offset

    def start_watch(label):
        nonlocal workspace_name, watcher, shutdown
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
              *(['--fixtures', application / 'tests/promise-runtime.json'] if args.promises else []))
        offset = len(observed())
        watch_command = [python, '-I', '-B', typescript_cli, 'watch', application, '--workspace', workspace_name,
            '--state-root', controller, '--tool-root', installed, '--select', 'dependency-output',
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
        require(watcher.returncode == 0, 'typescript-authoring-watch-did-not-complete-normally')
        report.setdefault('shutdowns', []).append({'id': label, 'result': stopped, 'watchExitCode': watcher.returncode})

    try:
        template_entry = decode((installed / 'templates.json').read_bytes())['templates']['greeting']
        template_root = installed / template_entry['path']
        descriptor = decode((template_root / 'template.json').read_bytes())
        managed, report['resolverOwner'] = unpack_resolver(installed, root / 'resolver-managed', descriptor['project'])
        fixed_inputs[str(installed / report['resolverOwner']['path'])] = report['resolverOwner']['sha256']
        resolver_node = managed / 'node/bin/node'
        resolver_npm = managed / 'node/lib/node_modules/npm/bin/npm-cli.js'
        require(resolver_node.is_file() and resolver_npm.is_file(), 'delivered-pinned-npm-tools-required')
        for selected in (resolver_node, resolver_npm):
            fixed_inputs[str(selected)] = digest(selected)
        project.scaffold(template_root, application, descriptor, template_entry['identity'])
        if args.promises:
            source_probe.select_runtime(author, application, PROMISE_PROFILE)
            world = application / 'app/wit/world.wit'
            raw = world.read_bytes()
            require(raw.count(b'greet: func(') == 1, 'maintained-synchronous-greeting-required')
            world.write_bytes(raw.replace(b'greet: func(', b'greet: async func('))
        inputs = fixture.create(application, promises=args.promises)
        report['outsideInputs'] = inputs['inputDigests']
        sdk_lock = application / 'app/sdk-lock.json'
        sdk_identity = digest(sdk_lock)
        author('add-closed-graph', 'add', application, fixture.PRIMARY, '--path', inputs['primary'])
        capsule = application / 'app/src/main.ts'
        capsule.write_text(fixture.application_source(promises=args.promises), encoding='utf-8')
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
        author('update-child', 'update', application, fixture.PRIMARY, '--path', inputs['primary'])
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
        offset, denied = await_event(offset, lambda value: value.get('event') == 'edit-failed', 'unreviewed-remove', 30)
        require(denied['uncertain'] is False, 'unreviewed-remove-must-be-certain')
        report['removeBeforeReview'] = denied
        capsule.write_text(fixture.application_source(removed=True, promises=args.promises), encoding='utf-8')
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
            runtimeProfile=PROMISE_PROFILE if args.promises else 'spidermonkey-public-sync-v1',
            runtimeLimits=PROMISE_LIMITS if args.promises else None,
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
            stages=[{'id': row['id'], 'passed': row['tests']['passed']} for row in report['stages']])
        if 'failure' in report:
            public['failure'] = report['failure']
        if 'postDeployTestFailure' in report:
            public['postDeployTestFailure'] = report['postDeployTestFailure']
        if 'testFailure' in report:
            public['testFailure'] = report['testFailure']
        write(root / 'public-qualification.json', public)


if __name__ == '__main__':
    raise SystemExit(main())
