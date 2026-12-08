"""Measure SpiderMonkey GC, allocator and C stack in the original activation budget."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import qualify_typescript_fetch_runtime as fetch
from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import require, write_json
from tools.phase2_operator_scenario import connect
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.qualify_typescript_fetch_conformance import shutdown_owned_node
from tools.rust_capsule_node import RecordingClient, call, deploy
from tools.rust_capsule_project import ROOT, fresh
from tools.standard_http.peer import Peer
from tools.typescript_fetch_buffered import peer_evidence
from tools.typescript_guest import heap_probe


def execute(native, artifact, output):
    output = fresh(output)
    signed = output / 'signed'
    subprocess.run([native / 'capsule_authoring', 'demo-sign', signed, artifact], check=True,
                   cwd=output, capture_output=True, timeout=60)
    with tempfile.TemporaryDirectory(prefix='lsf-ts-heap-node-') as name, owned_cancellation() as cancel, ExitStack() as owners:
        work = Path(name)
        for directory in ('client', 'node', 'peer'):
            (work / directory).mkdir(mode=0o700)
        authorization = ('Bearer ' + secrets.token_hex(32)).encode()
        credential = work / 'peer/authorization'
        credential.write_bytes(authorization)
        credential.chmod(0o600)
        peer = Peer(authorization, maximum_seconds=300)
        owners.callback(peer.close)
        startup = {'destinations': peer.provider_destinations(),
                   'origins': {role: peer.origin(role) for role in ('primary', 'secondary')}}
        config = fetch.configuration(work / 'node', signed, startup, credential)
        client = RecordingClient(native / 'latent', work / 'client', cancel, time.monotonic() + 300,
                                 evidence=output / 'controls', invocation_timeout_millis=120000, control_timeout_millis=15000)
        node = connect(client, native / 'latentd', work / 'node', config, 'examples', 1)
        owners.callback(node.close)
        probe = Probe(node, file_identity(native / 'latentd'))
        source = signed / 'typescript-fetch'
        release = client.call('release', 'publish-package', source / 'package', '--evidence', source / 'evidence/index.json',
                              '--operation-id', 'typescript-heap-publish', '--expected-generation', '0')
        publication = release['data']['operation']['publication']['id']
        _, grants = fetch.grants(client, node, publication, startup['origins']['primary'])
        target = deploy(client, source / 'deployment.json', publication, grants=grants)
        budget = int(target['budget']['memoryBytes'])
        rows = []
        for label, mode in (('baseline', 0), ('promise-capture', 1), ('fresh', 0)):
            row = call(client, target, 'typescript-fetch', 'run', [mode, 'unused'], 'heap-' + label)
            write_json(output / (label + '.json'), row)
            decoded = row['decoded']
            require(isinstance(decoded, list) and len(decoded) == 1 and isinstance(decoded[0], str), 'typescript-heap-result')
            fetch.require_result(row, decoded[0], 0)
            value = json.loads(decoded[0])
            before = heap_probe.sample(value['before'], budget)
            usage = row['response']['data']['consumption']
            entry = {'case': label, 'before': before, 'cpuFuel': int(usage['cpuFuel']),
                     'activationPeakBytes': int(usage['peakMemoryBytes'])}
            if mode:
                held = heap_probe.sample(value['held'], budget)
                require(value['value'] == 8198, 'typescript-heap-capture-lost-before-reaction')
                entry.update(held=held, measuredGrowthBytes=heap_probe.compare_capture(before, held))
            fetch.retire(client, probe, target, output, label)
            rows.append(entry)
        shutdown = shutdown_owned_node(client, node)
        peer.close()
        network = peer_evidence(peer.observation())
    result = {'component': release['data']['release']['digest'], 'originalMemoryBudget': budget,
              'calls': rows, 'nodeShutdown': shutdown, 'peer': network}
    write_json(output / 'result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='operation', required=True)
    engine = modes.add_parser('engine', help='Link the profiling bindings with the existing SpiderMonkey library')
    signed = modes.add_parser('signed', help='Build and run the signed workload with the linked engine')
    for mode in (engine, signed):
        mode.add_argument('--output', type=Path, required=True)
        mode.add_argument('--source-splicer-build', type=Path, required=True)
    engine.add_argument('--library', type=Path, required=True)
    engine.add_argument('--wit-bindgen', default='wit-bindgen')
    engine.add_argument('--wasm-tools', default='wasm-tools')
    for key in ('engine', 'tools', 'native'):
        signed.add_argument('--' + key, type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output == ROOT or ROOT in output.parents:
        raise ValueError('typescript-heap-output-must-be-outside-checkout')
    output = fresh(output)
    sdk = heap_probe.stage(output / 'profiling')
    env = build_environment(output)
    splicer = args.source_splicer_build.resolve(strict=True)
    if args.operation == 'engine':
        subprocess.run([sys.executable, '-B', 'tools/build_typescript_native_engine.py',
                        '--library', args.library.resolve(strict=True), '--source-splicer-build', splicer,
                        '--output', output / 'engine', '--wit-bindgen', args.wit_bindgen, '--wasm-tools', args.wasm_tools],
                       cwd=sdk, env=env, check=True, timeout=1250)
        return
    native = args.native.resolve(strict=True)
    artifact = output / 'authoring'
    subprocess.run([sys.executable, '-B', '-m', 'tools.typescript_guest.heap_probe',
                    '--tools', args.tools.resolve(strict=True), '--engine', args.engine.resolve(strict=True),
                    '--splicer', splicer, '--native', native, '--output', artifact],
                   cwd=sdk, env=env, check=True, timeout=850)
    execute(native, artifact, output / 'node')


if __name__ == '__main__':
    main()
