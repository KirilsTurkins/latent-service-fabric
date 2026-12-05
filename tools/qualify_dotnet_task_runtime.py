#!/usr/bin/env python3
"""Capture/build/sign ordinary .NET Task/ThreadPool/timer APIs with explicit finite authority."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import dotnet_monitor_wait_fixture as monitor_wait, dotnet_task_runtime_periodic as periodic
from tools import dotnet_task_runtime_context as event_context
from tools.build_observation import build_environment
from tools.dotnet_guest.build import build
from tools.dotnet_guest.compiler import runtime_inputs
from tools.dotnet_guest.task_wait import PROFILE, validate_current_receipt
from tools.dotnet_task_runtime_fixture import EVENT_WAIT_MODE, FAULT_CASES, QUALIFICATION_CASES, RESET_NOTIFICATION_MODE, TIMER_CHANGE_CASES, WAIT_ANY_CASES, expected, prepare, selected_fixture
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.qualify_dotnet_standard_console import inherited
from tools.run_rust_capsule_workflow import run
from tools.rust_capsule_build import Commands
from tools.rust_capsule_project import ROOT, TEMPLATES, digest, fresh, inventory, read_json, snapshot, write_json

HELPERS = ('tools/dotnet_task_runtime_fixture.py', 'tools/dotnet_task_runtime_context.py',
    'tools/dotnet_monitor_cancel_fixture.py', 'tools/dotnet_monitor_wait_fixture.py', 'tools/dotnet_task_runtime_periodic.py',
    'tools/dotnet_task_runtime_probe.py', 'tools/dotnet_standard_http_node.py',
    'tools/qualify_dotnet_task_runtime.py', 'tools/run_rust_capsule_workflow.py',
    'tools/dotnet_guest/task_wait.py', 'tools/dotnet_guest/async_exports.py',
    'tools/dotnet_guest/compiler.py', 'tools/dotnet_guest/entropy_grants.py')


def require_current_task_wait_receipt(port):
    if type(port) is not dict:
        raise ValueError('dotnet-tasks-task-wait-receipt')
    extras = {'profile', 'frameworkInput', 'tool', 'derived', 'sourceCaptureDigest', 'targetsDigest',
              'nativeAotReferenceBinding', 'selection'}
    validate_current_receipt({key: value for key, value in port.items() if key not in extras},
        finite=True, managed='managedAcceptedWork' in port, aggregate='aggregateTaskWait' in port,
        require_finite_observation=True)


def require_current_task_wait_binding(port, *, require_monitor=False):
    """Bind this managed programme to the current receipt before signing.

    The shared validator owns version and helper identities. Requiring the
    aggregate section here also prevents a valid finite-only receipt from
    qualifying the ordinary managed-task programme.
    """
    require_current_task_wait_receipt(port)
    selection = port.get('selection')
    native = port.get('nativeAotReferenceBinding')
    require(port.get('profile') == PROFILE and 'aggregateTaskWait' in port
            and 'waitAny' in port['aggregateTaskWait']
            and (not require_monitor or 'monitorWait' in port['aggregateTaskWait'])
            and type(selection) is dict
            and selection.get('requiredDeclarations') == sorted((
                'latent:clock/monotonic@0.1.0', 'latent:runtime/activation@0.1.0',
                'latent:clock/wall@0.1.0', 'latent:random/random@0.1.0'))
            and type(native) is dict and type(native.get('responseFiles')) is list
            and len(native['responseFiles']) == 1,
            'dotnet-tasks-final-corelib-binding')


def require_reset_notification_receipt(captured, observed):
    cases = observed.get('dotnetTaskRuntime', {}).get('cases')
    library, selected = selected_fixture(reset_notification=True)
    require(selected == QUALIFICATION_CASES and captured.get('cases') == list(QUALIFICATION_CASES)
            and captured.get('originalFiles', {}).get('Library.cs') == digest(library.encode('utf-8'))
            and type(cases) is list
            and all(type(row) is dict for row in cases)
            and [row.get('mode') for row in cases] == list(QUALIFICATION_CASES),
            'dotnet-tasks-exact-case-inventory')
    for mode in (EVENT_WAIT_MODE, *event_context.CASES, *TIMER_CHANGE_CASES, RESET_NOTIFICATION_MODE, *FAULT_CASES, *WAIT_ANY_CASES, *monitor_wait.CASES, *periodic.CASES):
        witness = cases[QUALIFICATION_CASES.index(mode)]
        invocation = witness.get('invocation')
        retirement = witness.get('retirement')
        require(isinstance(invocation, dict), 'dotnet-tasks-runtime-witness-receipt')
        if mode == 'attached-fault-at-root':
            from tools.dotnet_standard_http_node import guest_trap
            result_matches = guest_trap(invocation)
        else:
            result_matches = invocation.get('exitCode') == 0 and invocation.get('decoded') == [{'ok': expected(mode)}]
        require(result_matches and invocation.get('processReaped') is True
                and invocation.get('response', {}).get('outcomeKnown') is True
                and type(retirement) is dict
                and retirement.get('phase') == 'dotnet-ordinary-tasks-' + mode + '-retired',
                'dotnet-tasks-runtime-witness-receipt')


def qualify(output: Path, tools: Path, native_qualification: Path):
    require(sys.platform == 'linux' and sys.version_info >= (3, 13), 'dotnet-tasks-Linux-python313-required')
    output = output.absolute()
    require(output != ROOT and ROOT not in output.parents and output not in ROOT.parents,
            'dotnet-tasks-output-must-be-outside-checkout')
    status = subprocess.run(['git', '-c', 'safe.directory=' + str(ROOT), 'status', '--porcelain'],
        cwd=ROOT, capture_output=True, check=True, timeout=15)
    require(not status.stdout, 'dotnet-tasks-clean-source-required')
    revision = subprocess.check_output(['git', '-c', 'safe.directory=' + str(ROOT), 'rev-parse', 'HEAD'],
                                      cwd=ROOT, timeout=15).decode().strip()
    output = fresh(output)
    commands = Commands(ROOT, output, build_environment(output))
    helpers = {name: file_identity(ROOT / name) for name in HELPERS}
    runtime = runtime_inputs(ROOT)
    record = {'schemaVersion': 'latent.dotnet.tasks.qualification.v1', 'status': 'in-progress',
        'source': {'head': revision, 'helpers': helpers, 'runtimeInputsDigest': digest(runtime)},
        'profile': PROFILE, 'publisherAuthenticated': False, 'releasePublished': False,
        'fullTicketQualification': False, 'applicationSchedulerReplacement': False, 'httpAuthorityAdded': False,
        'cpuPreemptionQualified': False, 'monitorWaitQualified': False,
        'threadLocalLogicalIsolationQualified': False, 'transactionalReplayQualified': False}
    stage = 'observed-inputs'
    try:
        binaries, companions, baseline = inherited(native_qualification)
        record['inherited'] = baseline
        stage = 'outside-library-and-normal-capture'
        application, captured = prepare(output / 'project', output / 'outside', tools,
                                        reset_notification=True)
        record['captured'] = captured
        reference = periodic.reference(output / 'periodic-reference', selected_fixture(reset_notification=True)[0])
        require(reference['librarySource'] == captured['originalFiles']['Library.cs'],
                'periodic-timer-same-captured-library')
        record['periodicTimerReference'] = reference
        require(captured['originalLibraryAndFeedRemoved'], 'dotnet-tasks-originals-must-be-unavailable')
        before = inventory(snapshot(application))
        stage = 'offline-native-aot-component'
        greeting = build(application, output / 'build', binaries['capsule_contracts'], binaries['package'],
            'https://github.com/KirilsTurkins/latent-service-fabric', tools=tools, offline=True)
        require((greeting / 'source-inputs.json').read_bytes() == before, 'dotnet-tasks-source-capture-changed')
        record['build'] = read_json(greeting / 'BUILD-COMPLETE.json')
        port = read_json(greeting / 'task-wait-port.json')
        require_current_task_wait_binding(port, require_monitor=True)
        record['taskWaitPort'] = port
        stage = 'sign'
        builds = [greeting if template == 'greeting' else companions[template] for template in TEMPLATES]
        commands.run('demo-sign', binaries['capsule_authoring'], 'demo-sign', output / 'releases', *builds)
        stage = 'signed-node'
        observed = run(binaries['latent'], binaries['latentd'], output / 'releases', output / 'node',
                       language='dotnet', dotnet_task_runtime=True, dotnet_task_reset_witness=True)
        require(observed['status'] == 'passed'
                and len(observed['dotnetTaskRuntime']['cases']) == len(QUALIFICATION_CASES)
                and observed['dotnetTaskRuntimeAuthority']['denied']['response']['outcomeKnown']
                and observed['nodeShutdown']['reaped'] and observed['nodeShutdown']['record']['clean'],
                'dotnet-tasks-original-and-new-signed-gates-required')
        require_reset_notification_receipt(captured, observed)
        fields = ('schemaVersion', 'status', 'scope', 'limits', 'invocations', 'samples', 'providerIdle',
                  'dotnetTaskRuntimeAuthority', 'dotnetTaskRuntime', 'runtimeGrantDenied',
                  'nodeShutdown', 'peerShutdown', 'cliCalls')
        write_json(output / 'node/public-workflow.json', {name: observed[name] for name in fields})
        stage = 'final-integrity'
        require(inherited(native_qualification)[2] == baseline
                and helpers == {name: file_identity(ROOT / name) for name in HELPERS}
                and runtime_inputs(ROOT) == runtime and inventory(snapshot(application)) == before,
                'dotnet-tasks-observed-inputs-changed')
        record.update(status='passed', invocations=len(observed['invocations']),
            monitorWaitQualified=True, monitorWaitCases=list(monitor_wait.CASES), periodicTimerCases=list(periodic.CASES),
            component=file_identity(greeting / 'component.wasm', 64 * 1024 * 1024),
            workflow=file_identity(output / 'node/workflow.json'), commands=commands.records)
        write_json(output / 'qualified.json', record)
        return record
    except BaseException as error:
        record.update(status='failed', stage=stage, reason=type(error).__name__, commands=commands.records)
        write_json(output / 'FAILED.json', record)
        raise


if __name__ == '__main__':
    if '--join-cause-replay' in sys.argv[1:]:
        parser = argparse.ArgumentParser(description='Closed retained-component Join-cause replay')
        parser.add_argument('--join-cause-replay', action='store_true', required=True)
        for name in ('output', 'replay-archive'):
            parser.add_argument('--'+name, type=Path, required=True)
        parser.add_argument('--source-commit', required=True)
        arguments = parser.parse_args()
        from tools.dotnet_root_return import qualify_join_cause_replay
        print(json.dumps(qualify_join_cause_replay(arguments.output.resolve(),
            arguments.replay_archive.resolve(), arguments.source_commit)))
        raise SystemExit(0)
    if '--join-cause' in sys.argv[1:]:
        parser = argparse.ArgumentParser(description='Closed auxiliary Join-cause fixture')
        parser.add_argument('--join-cause', action='store_true', required=True)
        for name in ('output', 'tools'):
            parser.add_argument('--'+name, type=Path, required=True)
        parser.add_argument('--source-commit', required=True)
        arguments = parser.parse_args()
        from tools.dotnet_root_return import qualify_join_cause
        print(json.dumps(qualify_join_cause(arguments.output.resolve(), arguments.tools.resolve(),
                                           arguments.source_commit)))
        raise SystemExit(0)
    if '--root-return-current' in sys.argv[1:]:
        parser = argparse.ArgumentParser(description='Closed current-products NORMAL root-return fixture')
        parser.add_argument('--root-return-current', action='store_true', required=True)
        for name in ('output', 'tools'):
            parser.add_argument('--' + name, type=Path, required=True)
        parser.add_argument('--source-commit', required=True)
        parser.add_argument('--local', action='store_true', help='Start the 22-minute qualification deadline locally')
        arguments = parser.parse_args()
        from tools.dotnet_root_return import qualify_current_products
        print(json.dumps(qualify_current_products(arguments.output.resolve(), arguments.tools.resolve(),
                                                 arguments.source_commit, local=arguments.local)))
        raise SystemExit(0)
    if '--root-return' in sys.argv[1:]:
        parser = argparse.ArgumentParser(description='Closed NORMAL root-return fixture')
        parser.add_argument('--root-return', action='store_true', required=True)
        for name in ('output', 'tools', 'prerequisite-archive'):
            parser.add_argument('--'+name, type=Path, required=True)
        arguments = parser.parse_args()
        from tools.dotnet_root_return import qualify as root_return
        print(json.dumps(root_return(arguments.output.resolve(), arguments.tools.resolve(),
                                    arguments.prerequisite_archive.resolve())))
        raise SystemExit(0)
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('output', 'tools', 'native-qualification'):
        parser.add_argument('--' + name, type=Path, required=True)
    arguments = parser.parse_args()
    print(json.dumps(qualify(arguments.output.resolve(), arguments.tools.resolve(),
                             arguments.native_qualification.resolve())))
