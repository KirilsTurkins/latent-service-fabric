#!/usr/bin/env python3
"""Exercise actual signed Go work across real SIGTERM, physical shutdown and restart."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import go_node_stop_fixture as fixture, go_node_stop_probe as oracle
from tools import go_node_stop_positive as positive
from tools import go_node_stop_timer_observer as timer_observer
from tools import go_node_stop_restart as restart
from tools import java_control_refusal_diagnostic as control_refusal
from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.guest_runtime_grants import configure as runtime_configuration, grant as runtime_grants
from tools.phase2_operator_process import require, stopped_record
from tools.phase2_operator_scenario import configure_node, connect, stop
from tools.phase3_resource_identity import file_identity
from tools.qualify_sdk_scratch import build_component, package_identity, prepared
from tools.rust_capsule_build import Commands
from tools.rust_capsule_node import RecordingClient, assert_value, call, deploy, finish_call, selected_revision, start_call
from tools.rust_capsule_project import ROOT, fresh, inventory, read_file, read_json, snapshot, write_json

HELPERS = ('tools/qualify_go_node_stop.py', 'tools/go_node_stop_fixture.py', 'tools/go_node_stop_probe.py',
           'tools/qualify_sdk_scratch.py', 'tools/guest_runtime_grants.py',
           'tools/phase2_operator_process.py', 'tools/phase2_operator_scenario.py',
           'tools/rust_capsule_node.py', 'tools/java_control_refusal_diagnostic.py')
SERVICE = 'examples/my-greeting'


def configuration(directory, signed):
    path = configure_node(directory, signed, 'examples')
    value = read_json(path)
    # Keep the existing Go authoring request and real-node shutdown bounds.
    value['execution']['maximumWallTimeMillis'] = 120000
    value['shutdownGraceMillis'] = 5000
    value['cache'].update(entries=2, preparations=1)
    value['budgetProfile'] = {'mode': 'phase3', 'maximumOutboundRequests': 0,
                            'maximumBlobReadBytes': 0, 'maximumBlobWriteBytes': 0}
    value['capabilityPolicies'] = {'formatVersion': 1, 'maximumControlJobs': 2,
        'store': {'maximumRecords': 64, 'maximumOutcomes': 128, 'maximumCatalogBytes': 4194304,
                  'maximumReadOwners': 64, 'maximumPageRecords': 16}}
    value['audit'].update(records=1024, diskBytes=16777216)
    value['providers'] = {'formatVersion': 1, 'bindings': []}
    runtime_configuration(value, ('greeting',), language='go')
    # The helper's eight-slot audit queue drops optional observations during
    # normal v5 startup. Select the ordinary supported node default for this
    # strict evidence programme; guest, cell and request bounds stay unchanged.
    value['audit']['queuedOperations'] = 64
    value['providers']['activationRuntime'] = {'identity': {'id': 'activation', 'tenant': 'examples',
        'service': 'activation-host', 'epoch': 1}, 'limits': dict(oracle.OWNER_LIMITS)}
    value['providers']['bindings'].append({'name': 'activation-greeting', 'tenant': 'examples',
        'consumerService': SERVICE, 'providerService': 'activation-host',
        'contract': oracle.ACTIVATION, 'providerBinding': 'activation-installed'})
    require(len(value['providers']['bindings']) == 4, 'Go-node-stop-four-explicit-bindings')
    encoded = json.dumps(value, indent=2).encode() + b'\n'
    require(len(encoded) <= 262144, 'Go-node-stop-owned-config-bound')
    path.write_bytes(encoded)
    return path


def install_activation(client, node, signed, target, publication):
    descriptor, = [row for row in node.startup_record['providers'] if row['id'] == 'activation']
    require(descriptor['capability'] == oracle.ACTIVATION and descriptor['profile'] == oracle.PROFILE,
            'Go-node-stop-exact-installed-provider')
    for kind, name, value in [
        ('provider-binding', 'activation-installed', {'formatVersion': 1, 'tenant': 'examples',
            'capability': oracle.ACTIVATION, 'providerProfile': oracle.PROFILE,
            'configurationDigest': descriptor['configurationDigest'], 'configurationEpoch': 1,
            'restriction': {'operations': oracle.OPERATIONS}}),
        ('policy', 'activation-allow', {'formatVersion': 1, 'tenant': 'examples', 'rules': [{
            'id': 'runtime', 'effect': 'allow',
            'principals': [{'kind': 'administrator', 'subject': 'workflow-operator'}],
            'services': [SERVICE], 'publications': [publication], 'capability': oracle.ACTIVATION,
            'operations': oracle.OPERATIONS, 'resources': {'kind': 'clock'},
            'ceiling': {'operations': 4096, 'inputBytes': 0, 'outputBytes': 32768,
                        'wallTimeMillis': target['budget']['wallTimeLimitMillis']}}]})]:
        path = client.directory / (name + '.json')
        write_json(path, value)
        command = ['policy'] + (['--kind', kind] if kind != 'policy' else [])
        client.call(*command, 'apply', '--id', name, '--file', path,
                    '--operation-id', 'install-' + name, '--expected-generation', '0')
    return deploy(client, signed / 'my-greeting/deployment.json', publication,
        generation=str(target['generation']),
        grants=target['grants'] + [{'capability': oracle.ACTIVATION, 'policy': 'activation-allow'}])


def audit_pages(client, since):
    pages, identities, token, seen = [], [], None, set()
    for _ in range(4):
        command = ('audit', 'query', '--scope', 'tenant', '--page-size', '64',
                   '--from-unix-millis', str(since))
        if token is not None:
            command += ('--page-token', token)
        page = client.call(*command, codes=(0, 4))
        path = client.evidence / f'{client.calls:03}.json'
        identities.append({'path': path.name, **file_identity(path, 262144)})
        if page['category'] != 'success':
            refused = oracle.refused_observation(page)
            return None, {'refusal': refused, 'queryFiles': identities,
                'context': {'scope': 'tenant', 'fromUnixMillis': str(since),
                    'pageSize': 64, 'pageOrdinal': len(identities), 'cursorPresent': token is not None}}
        pages.append(page)
        token = page['data']['page']['nextPageToken']
        if token is None:
            return pages, identities
        require(type(token) is str and token not in seen, 'Go-node-stop-audit-cursor-cycle')
        seen.add(token)
    raise RuntimeError('Go-node-stop-audit-page-bound')


def wait_live(client, node, pending, mode):
    original = client.deadline
    client.deadline = min(original, time.monotonic() + 10)
    refused = []
    try:
        for attempt in range(16):
            require(time.monotonic() < client.deadline, 'Go-node-stop-live-barrier-deadline')
            require(not pending.owner.exited(), 'Go-node-stop-guest-completed-before-signal')
            node.drain()
            pages, identities = audit_pages(client, max(0, pending.authoring_started_unix_millis - 1000))
            if pages is None:
                node.drain()
                item = {'attempt': attempt + 1, **identities,
                        'hostRefusals': control_refusal.observe(bytes(node.buffers[1]))}
                refused.append(item)
                write_json(client.evidence / ('refused-audit-' + str(attempt + 1) + '.json'), item)
                require(not pending.owner.exited(), 'Go-node-stop-guest-completed-before-signal')
                require(time.monotonic() < client.deadline, 'Go-node-stop-live-barrier-deadline')
                time.sleep(0.01)
                continue
            inventory = client.call('node', 'get', 'operator-workflow-test')['data']['inventory']
            providers = client.call('capability', 'list', '--deployment', 'my-greeting', '--include-node-usage')['data']
            require(providers['nextPageToken'] is None, 'Go-node-stop-provider-page-bound')
            observed = oracle.barrier(inventory, pages, pending.authoring_activation, mode,
                                      provider_usage=providers)
            require(not pending.owner.exited(), 'Go-node-stop-guest-completed-before-signal')
            require(time.monotonic() < client.deadline, 'Go-node-stop-live-barrier-deadline')
            if observed is not None:
                return {'observation': observed, 'inventory': inventory, 'providerUsage': providers,
                        'auditFiles': identities,
                        'refusedAuditObservations': refused,
                        'hostRefusals': control_refusal.observe(bytes(node.buffers[1])),
                        'attempts': attempt + 1}
            time.sleep(0.01)
        raise RuntimeError('Go-node-stop-live-barrier-attempts')
    finally:
        client.deadline = original


def fresh_call(client, target, name):
    revision = selected_revision(client, target)
    row = call(client, target, 'greeting', 'greet', ['node-stop:fresh'], name)
    assert_value(client, row, [{'ok': 'node-stop|fresh=1|value=42'}])
    require(row['processReaped'], 'Go-node-stop-fresh-process-not-reaped')
    data = row['response']['data']
    require(data.get('resolvedRevision') == revision, 'Go-node-stop-fresh-published-identity')
    consumption = data['consumption']
    require(0 < oracle.integer(consumption['cpuFuel']) <= target['budget']['cpuFuel']
            and 0 < oracle.integer(consumption['peakMemoryBytes']) <= target['budget']['memoryBytes']
            and all(oracle.integer(consumption[name]) == 0 for name in
                    ('outboundRequests', 'childCalls', 'logBytes', 'effectCount')),
            'Go-node-stop-fresh-original-budget-and-effects')
    return row


def programme(native, signed, output, *, positive_timers=False):
    require(type(positive_timers) is bool, 'Go-node-stop-positive-timer-selection')
    result = {'status': 'in-progress', 'modes': []}
    for index, mode in enumerate(('pending', 'drain')):
        selected = output / mode
        selected.mkdir()
        with tempfile.TemporaryDirectory(prefix='lsf-go-node-stop-') as private, owned_cancellation() as cancellation:
            work = Path(private)
            for name in ('client', 'node'):
                (work / name).mkdir(mode=0o700)
            client = RecordingClient(native['latent'], work / 'client', cancellation,
                time.monotonic() + 120, evidence=selected / 'controls', invocation_timeout_millis=120000)
            if positive_timers:
                client.environment[timer_observer.ENVIRONMENT] = '1'
            path = configuration(work / 'node', signed)
            node = pending = None
            record = {'mode': mode, 'actualSignal': 'SIGTERM', 'shutdownGraceMillis': 5000,
                      'ownerLimits': dict(oracle.OWNER_LIMITS)}
            try:
                node = connect(client, native['latentd'], work / 'node', path, 'examples', index * 2 + 1,
                               control_refusal_diagnostic=True)
                record['startup'] = node.startup_record
                source = signed / 'my-greeting'
                publication = client.call('release', 'publish-package', source / 'package',
                    '--evidence', source / 'evidence/index.json', '--operation-id', 'publish-greeting',
                    '--expected-generation', '0')['data']['operation']['publication']['id']
                target = deploy(client, source / 'deployment.json', publication)
                targets = {'greeting': target}
                runtime_grants(client, node, signed, targets, {'greeting': publication}, record, language='go')
                target = install_activation(client, node, signed, targets['greeting'], publication)
                record['freshBefore'] = fresh_call(client, target, 'node-stop-' + mode + '-before')
                pending = start_call(client, target, 'greeting', 'greet', ['node-stop:' + mode], 'node-stop-' + mode)
                live = (positive.wait_live if positive_timers else wait_live)(client, node, pending, mode)
                write_json(selected / 'accepted-live-work.json', live)
                record['liveBarrier'] = live['observation']
                # This is the existing real SIGTERM/reap path. No cancel RPC,
                # invocation-handle drop or artificial elapsed-timer success.
                stop(client, node)
                stopped = stopped_record(node)
                record['shutdownWhileLive'] = stopped
                record['liveNodeControlRefusals'] = control_refusal.observe(bytes(node.buffers[1]))
                if positive_timers:
                    record['liveNodeTimerObserver'] = timer_observer.observe(bytes(node.buffers[1]))
                oracle.shutdown(stopped)
                node = None
                deadline = client.deadline
                try:
                    client.deadline = min(deadline, time.monotonic() + 10)
                    interrupted = finish_call(client, pending)
                finally:
                    client.deadline = deadline
                pending = None
                record['interruptedInvocation'] = interrupted
                record['transportDisposition'] = oracle.interrupted(interrupted)
                if positive_timers:
                    node, record['restartFloor'] = restart.restart(client, native['latentd'], work / 'node',
                        path, 'examples', index * 2 + 2, selected / 'restart-clock-floor.json')
                else:
                    node = connect(client, native['latentd'], work / 'node', path, 'examples', index * 2 + 2,
                                   control_refusal_diagnostic=True)
                record['restart'] = node.startup_record
                record['freshAfterRestart'] = fresh_call(client, target, 'node-stop-' + mode + '-after')
                stop(client, node)
                final = stopped_record(node)
                oracle.shutdown(final)
                record['shutdownAfterFresh'] = final
                record['freshNodeControlRefusals'] = control_refusal.observe(bytes(node.buffers[1]))
                node = None
                record['status'] = 'passed'
                write_json(selected / 'result.json', record)
                result['modes'].append(record)
            except BaseException as error:
                record['status'] = 'failed'
                if hasattr(error, 'startup_failure'):
                    record['failedNodeStartup'] = error.startup_failure
                if node is not None:
                    record['controlRefusals'] = control_refusal.observe(bytes(node.buffers[1]))
                    if positive_timers:
                        node.drain()
                        record['timerObserver'] = timer_observer.observe(bytes(node.buffers[1]))
                write_json(selected / 'FAILED.json', record)
                raise
            finally:
                if pending is not None:
                    pending.close()
                if node is not None:
                    node.close()
    result['status'] = 'passed'
    result['realNodeStarts'] = result['cleanReapedNodeStops'] = 4
    result['actualGoInvocations'] = 6
    result['unchangedSignedProductsAcrossRestart'] = True
    return result


def qualify(output, normal):
    require(sys.platform == 'linux' and sys.version_info >= (3, 13) and os.geteuid() != 0,
            'Go-node-stop-unprivileged-linux-python313')
    output, normal = output.resolve(), normal.resolve()
    require(output != normal and output not in normal.parents and normal not in output.parents,
            'Go-node-stop-separate-normal-inputs')
    require(output != ROOT and ROOT not in output.parents and output not in ROOT.parents,
            'Go-node-stop-output-outside-checkout')
    output = fresh(output)
    record = {'schemaVersion': 'latent.go.node-stop.v1', 'status': 'in-progress',
              'fullTicketQualification': False, 'newNativeBuild': False,
              'helpers': {name: file_identity(ROOT / name) for name in HELPERS}}
    stage = 'original-normal-products'
    try:
        binaries, _companions, inherited = prepared(normal, 'go')
        record['inherited'] = inherited
        for path in binaries.values():
            path.chmod(0o700)
        native = {'latent': binaries['latent'], 'latentd': binaries['latentd']}
        stage = 'ordinary-v5-source'
        app, record['fixture'] = fixture.project(output / 'application')
        before = inventory(snapshot(app))
        stage = 'fresh-component-build'
        artifact = build_component('go', app, output / 'build', binaries)
        require(read_file(artifact / 'source-inputs.json') == before, 'Go-node-stop-built-source-mismatch')
        record['build'] = read_json(artifact / 'BUILD-COMPLETE.json')
        record['package'] = package_identity(artifact, record['build'])
        stage = 'normal-demo-sign'
        commands = Commands(ROOT, output, build_environment(output), deadline_seconds=600, command_seconds=120)
        signed = output / 'signed'
        commands.run('actual-node-stop-demo-sign', binaries['examples/capsule_authoring'], 'demo-sign', signed, artifact)
        stage = 'actual-signed-node-stop'
        record['programme'] = programme(native, signed, output)
        stage = 'final-integrity'
        after = prepared(normal, 'go')
        require(after[2] == inherited and inventory(snapshot(app)) == before
                and record['helpers'] == {name: file_identity(ROOT / name) for name in HELPERS},
                'Go-node-stop-observed-inputs-changed')
        record.update(status='passed', component=file_identity(artifact / 'component.wasm', 64 * 1024 * 1024),
                      commands=commands.records)
        write_json(output / 'qualification.json', record)
        return record
    except BaseException as error:
        record.update(status='failed', stage=stage, errorCategory=type(error).__name__)
        write_json(output / 'FAILED.json', record)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--native-qualification', type=Path, required=True,
                        help='Current Go template qualification with native binaries')
    args = parser.parse_args()
    qualify(args.output, args.native_qualification)
