"""Build a direct Rust async export and exercise its canonical callback on a signed node."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from pathlib import Path
import shutil
import sys
import tempfile
import time

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import require, stopped_record
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.qualify_resource_tenants import stop_observation_peer
from tools.rust_capsule_build import Commands, build
from tools.rust_capsule_node import (RecordingClient, call, configure, delete_all, deploy, finish_call,
                                    sample, selected_revision, start_call)
from tools.rust_capsule_project import COMPONENT_TARGET, ROOT, canonical, create, fresh, read_json, write_json
from tools.sdk_provider_scenario import start_provider

REPOSITORY = 'https://github.com/KirilsTurkins/latent-service-fabric'
INTERFACE = 'examples:greeting/api@1.0.0'
CASES = (
    ('cold', ' e\u0301東京 ', 'success', [{'ok': '京東\u0301e'}], None),
    ('warm', 'Zoë', 'success', [{'ok': 'ëoZ'}], None),
    ('domain', '  ', 'declared-error', [{'err': 'Please enter a name.'}], None),
    ('cancel', 'wait', 'platform-failure', None, 'cancelled'),
    ('fresh', 'Grüße', 'success', [{'ok': 'eßürG'}], None),
    ('deadline', 'wait', 'platform-failure', None, 'deadline-exceeded'),
    ('fresh-after-deadline', 'abc', 'success', [{'ok': 'cba'}], None),
)


WORKER_CONTROLS = {
    'spawn': ('thread-spawn', 'return std::thread::spawn(|| Ok(String::from("joined"))).join().unwrap();'),
    'park': ('thread-park-timeout', 'std::thread::park_timeout(std::time::Duration::from_millis(1));'),
    'lazy-tls-drop': ('tls-destructor', 'std::thread_local! { static TLS: Vec<u8> = Vec::new(); } return Ok(TLS.with(|v| v.len()).to_string());'),
    'eager-tls-drop': ('tls-destructor', 'std::thread_local! { static TLS: Vec<u8> = const { Vec::new() }; } return Ok(TLS.with(|v| v.len()).to_string());'),
}


def compile_project(output, native, *, standard_runtime=None, rust_bin=None, worker_control=None):
    selection = {}
    worker = False
    if standard_runtime is not None:
        from tools.rust_standard_logging_inputs import CLOSED, THREAD
        from tools.rust_standard_sysroot_build import THREAD_PROFILE
        receipt = read_json(standard_runtime / 'std-sysroot-build.json')
        worker = receipt['profile'] == THREAD_PROFILE
        selection['runtimeProfile'] = THREAD if worker else CLOSED
    # Match the worker's compiler graph without declaring any platform
    # imports. A direct async export must remain a closed interface.
    project = create(output / 'project', 'greeting', worker_bindings=worker)
    config = project / 'capsule-project.json'
    profile = {**read_json(config), 'target': COMPONENT_TARGET, **selection}
    config.write_bytes(canonical(profile) + b'\n')
    wit = project / 'wit/world.wit'
    original = wit.read_bytes()
    require(original.count(b'greet: func') == 1, 'direct-async-template-function')
    wit.write_bytes(original.replace(b'greet: func', b'greet: async func'))
    source = (ROOT / 'tools/fixtures/rust-direct-async/lib.rs').read_bytes()
    if worker_control is not None:
        original = b'            let mut letters:'
        require(source.count(original) == 1, 'direct-async-thread-control-source')
        code = WORKER_CONTROLS[worker_control][1]
        source = source.replace(original, f'            if name == "worker-control" {{ {code} }}\n'.encode() + original)
    (project / 'src/lib.rs').write_bytes(source)
    package = output / 'package'
    build(project, package, native / 'capsule_contracts', native / 'package', REPOSITORY,
          standard_runtime=standard_runtime, rust_bin=rust_bin)
    return package


def inspect_component(package, output):
    component = package / 'component.wasm'
    identity = file_identity(component)
    complete = read_json(package / 'BUILD-COMPLETE.json')
    selection = read_json(package / 'standard-runtime-selection.json')
    observed = read_json(package / 'build-observation.json')
    require(0 < identity['bytes'] <= 2 * 1024 * 1024 and identity['sha256'] ==
            complete['componentDigest'] == observed['componentDigest'] == selection['componentDigest']
            and observed['parameters']['target'] == COMPONENT_TARGET, 'direct-async-compiled-component')
    require(read_json(package / 'surface.json')['imports'] == [], 'direct-async-capability-imports')
    inspection = fresh(output / 'inspection')
    commands = Commands(output, inspection, build_environment(output), deadline_seconds=60, command_seconds=30)
    wasm = shutil.which('wasm-tools')
    require(wasm, 'direct-async-wasm-tools')
    world = commands.run('emitted-wit', wasm, 'component', 'wit', component, max_output_bytes=65536)
    wat = commands.run('canonical-abi', wasm, 'print', component, max_output_bytes=2 * 1024 * 1024)
    require(f'export {INTERFACE};'.encode() in {line.strip() for line in world.splitlines()},
            'direct-async-exported-interface')
    require(b'greet: async func(name: string) -> result<string, string>;' in
            {line.strip() for line in world.splitlines()}, 'direct-async-emitted-function-type')

    entry = f'[async-lift]{INTERFACE}#greet'
    callback = '[callback]' + entry
    lines = wat.decode().splitlines()
    exports = [line.lstrip() for line in lines if line.startswith('    (export "')]
    require(all(any(line.startswith(f'(export "{name}" (func ') for line in exports)
                for name in (entry, callback)), 'direct-async-core-exports')
    lifts = [line for line in lines if line.startswith('  (func $greet ') and '(canon lift ' in line]
    require(len(lifts) == 1 and f'(core func $"{entry}")' in lifts[0] and
            f' async (callback $"{callback}")' in lifts[0], 'direct-async-canonical-lift-callback')
    builtins = [line for line in lines if line.startswith('  (core func ')]
    for instruction in ('task.return', 'waitable-set.new', 'waitable-set.poll'):
        require(any(f'(canon {instruction}' in line for line in builtins), 'direct-async-' + instruction)
    return {'component': identity, 'sourceDigest': complete['sourceDigest'], 'target': COMPONENT_TARGET,
            'runtimeProfile': selection['profile'], 'runtimeInputs': selection['originalRuntimeInputsDigest'],
            'bindingInputs': selection['bindingInputsDigest'], 'canonicalEntry': entry, 'callback': callback,
            'capabilityImports': [], 'taskReturn': True, 'waitableSetPoll': True}


def cancel_running(client, target, activation):
    process = start_call(client, target, 'greeting', 'greet', ['wait'], activation)
    try:
        for attempt in range(64):
            state = client.call('activation', 'get', activation, codes=(0, 6))
            data = state.get('data') or {}
            if state['category'] == 'success':
                require(state['outcomeKnown'] and data['activationId'] == activation
                        and data.get('terminalState') is None, 'direct-async-cancel-live-identity')
                if data['phase'] == 'running':
                    break
            require(process.owner.process.poll() is None, 'direct-async-terminal-before-cancel')
            time.sleep(.005)
        else:
            raise RuntimeError('direct-async-live-observation-count')
        ack = client.call('activation', 'cancel', activation, '--reason', 'Direct Rust async cancellation')
        require(ack['outcomeKnown'] and ack['data']['activationId'] == activation and
                ack['data']['disposition'] == 'accepted', 'direct-async-original-cancel-not-accepted')
        result = finish_call(client, process)
        return result, {'runningObserved': True, 'reads': attempt + 1, 'disposition': ack['data']['disposition']}
    finally:
        process.close()


def exercise(client, probe, target, revision):
    cases = []
    for case, argument, category, expected, code in CASES:
        activation = 'direct-async-' + case
        witness = {}
        if case == 'cancel':
            result, witness = cancel_running(client, target, activation)
        else:
            overrides = {'wall': 50} if case == 'deadline' else {}
            result = call(client, target, 'greeting', 'greet', [argument], activation, **overrides)
        response = result['response']
        data = response['data']
        require(result['processReaped'] and response['requestDispatched'] and response['outcomeKnown']
                and data['resolvedRevision'] == revision and response['category'] == category
                and (response.get('error') or {}).get('code') == code and result['decoded'] == expected,
                'direct-async-outcome-' + case)
        if code:
            require(data['terminalState'] == code.replace('-', '_'), 'direct-async-terminal-' + case)
        use = data['consumption']
        require(0 < int(use['cpuFuel']) <= target['budget']['cpuFuel'] and
                0 < int(use['peakMemoryBytes']) <= target['budget']['memoryBytes'] and
                all(int(use[key]) == 0 for key in ('childCalls', 'effectCount', 'logBytes', 'outboundRequests',
                    'blobReadBytes', 'blobWriteBytes', 'stateReadBytes', 'stateWriteBytes')), 'direct-async-budget-' + case)
        inventory = sample(client, probe, 'after-' + case, 1)['inventory']
        cases.append({'case': case, 'category': category, 'code': code, 'decoded': result['decoded'],
            'known': response['outcomeKnown'], 'revision': revision['releaseDigest'], 'consumption': use,
            'activationQuotaUseAfter': inventory['quotas']['usage'],
            'activeCellsAfter': sum(int(cell['active']) for cell in inventory['cellCapacity']),
            'quarantinedCellsAfter': sum(int(cell['quarantined']) for cell in inventory['cellCapacity']),
            **witness})
    return cases


def qualify(native, output, *, standard_runtime=None, rust_bin=None):
    native = native.resolve(strict=True)
    output = fresh(output)
    package = compile_project(output, native, standard_runtime=standard_runtime, rust_bin=rust_bin)
    evidence = inspect_component(package, output)
    if standard_runtime is not None:
        material = read_json(package / 'rust-standard-runtime.json')
        require(material['preparedBuildIdentity'] == read_json(standard_runtime / 'std-sysroot-build.json')['identity']
                and material['profile'] == evidence['runtimeProfile'], 'direct-async-prepared-sysroot')
        evidence['preparedRuntime'] = {key: material[key] for key in
            ('preparedBuildIdentity', 'compiler', 'originalInputsDigest', 'selectedInputsDigest')}
    if evidence['runtimeProfile'] == 'rust-standard-owned-thread-v1':
        member = read_json(package / 'rust-single-root-member.json')
        require(member['preparedBuildIdentity'] == read_json(standard_runtime / 'std-sysroot-build.json')['directAsyncMember'],
                'direct-async-original-member-identity')
        evidence['linkedStandardMember'] = {key: member[key] for key in
            ('profile', 'preparedBuildIdentity', 'compiler', 'originalInputsDigest', 'selectedInputsDigest')}
        evidence['refusedWorkerOperations'] = {}
        for case, (operation, _) in WORKER_CONTROLS.items():
            control = fresh(output / ('undeclared-' + case))
            try:
                compile_project(control, native, standard_runtime=standard_runtime, rust_bin=rust_bin, worker_control=case)
            except ValueError as error:
                require(str(error) == 'rust-owned-direct-async-requires-worker', 'direct-async-wrong-thread-refusal')
            else:
                raise RuntimeError('direct-async-undeclared-thread-was-admitted')
            failed = read_json(control / 'package/BUILD-FAILED.json')
            raw = read_json(control / 'package/raw-core-observation.json')
            reached = read_json(control / 'package/rust-direct-async-required-operations.json')
            require(operation in reached['operations'] and reached['originalCore'] == raw['coreDigest'],
                    'direct-async-original-required-operation')
            require(failed['stage'] == 'component' and not (control / 'package/BUILD-COMPLETE.json').exists()
                    and raw['coreDigest'] == file_identity(control / 'package/raw-core.wasm')['sha256'],
                    'direct-async-thread-control-stage')
            evidence['refusedWorkerOperations'][case] = {'reason': failed['reason'], **reached}
    with tempfile.TemporaryDirectory(prefix='rust-direct-async-') as name, owned_cancellation() as cancellation, ExitStack() as owners:
        work = Path(name)
        for directory in ('client', 'peer', 'node', 'signer'):
            (work / directory).mkdir(mode=0o700)
        signed = work / 'signed'
        Commands(work, work / 'signer', build_environment(work), deadline_seconds=60, command_seconds=60).run(
            'sign', native / 'capsule_authoring', 'demo-sign', signed, package)
        client = RecordingClient(native / 'latent', work / 'client', cancellation,
                                 time.monotonic() + 210, evidence=work / 'controls')
        peer, port = start_provider(client, work / 'peer', maximum_seconds=195)
        owners.callback(peer.close)
        config, _ = configure(work / 'node', signed, port)
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 0)
        owners.callback(node.close)
        probe = Probe(node, file_identity(native / 'latentd'))
        source = signed / 'my-greeting'
        publication = client.call('release', 'publish-package', source / 'package', '--evidence',
            source / 'evidence/index.json', '--operation-id', 'rust-direct-async-publish', '--expected-generation', '0')
        require(publication['outcomeKnown'] and publication['data']['release']['digest'] ==
                evidence['component']['sha256'], 'direct-async-signed-release')
        target = deploy(client, source / 'deployment.json', publication['data']['operation']['publication']['id'])
        revision = selected_revision(client, target)
        require(revision['releaseDigest'] == evidence['component']['sha256'] and target['grants'] == [],
                'direct-async-deployment-identity')
        cases = exercise(client, probe, target, revision)
        delete_all(client, [target['name']])
        sample(client, probe, 'after-removal', 0)
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'direct-async-node-shutdown')
        result = {'schemaVersion': 'latent.rust.direct-async.v1', **evidence, 'cases': cases,
            'native': {name: file_identity(native / name) for name in ('latent', 'latentd', 'capsule_authoring')},
            'budget': target['budget'], 'grants': target['grants'], 'peer': stop_observation_peer(peer),
            'cleanShutdown': True}
        write_json(output / 'signed.json', result)
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--standard-runtime', type=Path, help='Use a prepared closed standard library or an owned-thread build with its direct async member')
    parser.add_argument('--rust-bin', type=Path)
    args = parser.parse_args()
    qualify(args.native, args.output, standard_runtime=args.standard_runtime, rust_bin=args.rust_bin)
