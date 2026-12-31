"""Current signed borrow receipts and socket controls."""
from __future__ import annotations
import json
import os
import re
import time
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT, read_file, digest, inventory, snapshot
from tools.typescript_guest import borrow_probe_profile as profile
from tools.typescript_guest.build import RECIPE as COMPILER_RECIPE
from tools.typescript_guest.project import create
from tools.typescript_guest.runtime_profile import IMPORT_PROFILE

TEST = 'signed_borrow_release_preserves_original_socket_until_consuming_close_and_root_retirement'
TARGET = 'typescript_import_borrow_release'
RECIPE = tuple(dict.fromkeys((*COMPILER_RECIPE, *profile.RECIPE,
    'tools/typescript_guest/borrow_signed_controls.py',
    'Cargo.toml', 'Cargo.lock', 'rust-toolchain.toml',
    'crates/latent-wasmtime/Cargo.toml',
    'crates/latent-wasmtime/src/lib.rs', 'crates/latent-wasmtime/src/backend.rs',
    'crates/latent-wasmtime/src/containment.rs', 'crates/latent-wasmtime/src/development_trap_observer.rs',
    'crates/latent-wasmtime/src/development_borrow_admission.rs', 'crates/latent-wasmtime/src/host.rs',
    'crates/latent-wasmtime/src/host/runtime.rs',
    'crates/latent-wasmtime/src/config.rs', 'crates/latent-wasmtime/src/config/engine.rs',
    'crates/latent-wasmtime/src/config/profile.rs',
    'crates/latent-wasmtime/tests/typescript_import_borrow_release.rs',
    'crates/latent-wasmtime/tests/typescript_import_borrow_release/gate.rs',
    'crates/latent-wasmtime/tests/typescript_import_borrow_release/composition.rs',
    'crates/latent-wasmtime/tests/typescript_import_borrow_release/node_net.rs',
    'sdk/typescript-guest/probes/node-net/main.ts',
    'sdk/typescript-guest/probes/node-net/world.wit',
    'crates/latent-wasmtime/tests/local_service/packages.rs',
    'crates/latent-wasmtime/tests/local_service/fixture.rs',
    'crates/latent-wasmtime/tests/guest_sdk/package.rs',
    'crates/latent-packaging/tests/fixtures/host.rs',
    'tools/tests/test_typescript_borrow_probe_profile.py',
    'tools/tests/test_typescript_native_carrier_scheduling.py')))


class Deadline:
    def __init__(self):
        raw = os.environ.get('LSF_BORROW_SIGNED_STARTED_NS', '')
        require(re.fullmatch(r'[1-9][0-9]{0,19}', raw) is not None, 'borrow-signed-setup-clock-required')
        elapsed = (time.time_ns() - int(raw)) / 1_000_000_000
        require(0 <= elapsed < 4500, 'borrow-signed-setup-deadline')
        self.end = time.monotonic() + 4500 - elapsed
        self.setup = elapsed
    def remaining(self, maximum):
        value = min(maximum, self.end - time.monotonic())
        require(value > 0, 'borrow-signed-aggregate-deadline')
        return value
    def finish(self): self.remaining(1)


def records(raw):
    values = []
    for line in raw.decode().splitlines():
        for kind in ('COMPOSITION', 'OWNER', 'CASE', 'COMPLETE'):
            prefix = 'TYPESCRIPT_BORROW_' + kind + ' '
            raw_line = line.removeprefix('test ' + TEST + ' ... ')
            if raw_line.startswith(prefix): values.append({'kind': kind, 'value': json.loads(raw_line[len(prefix):])})
    cases = [row['value'] for row in values if row['kind'] == 'CASE']
    expected = {'normal-copy-dispose': 3, 'logical-cancel-before-borrow-release': 0,
        'root-trap-with-held-borrow': 1, 'fresh-after-trap': 3,
        'root-deadline-with-held-borrow': 2, 'fresh-after-deadline': 3}
    require(len(cases) == len(expected) and {row['case']: row['mode'] for row in cases} == expected
            and all(type(row['mode']) is int and row['kernelRetirementQualified'] is False and row['productionProviderInstalled'] is False
                and type(row['consumedOutboundRequests']) is int and 0 <= row['consumedOutboundRequests'] <= 8
                and row['plannedNetworkWitDispatches'] == (5 if row['mode'] == 3 else 8)
                and row['status'] == ('succeeded' if row['mode'] in (0,3) else 'intended-platform-failure')
                for row in cases), 'borrow-signed-six-actual-cases')
    complete = [row['value'] for row in values if row['kind'] == 'COMPLETE']
    require(len(complete) == 1 and complete[0] == {'semanticCases': 4, 'freshAfterFailure': 2,
        'kernelRetirementQualified': False, 'wholeCostQualification': False, 'productionEnablement': False}
        and all(complete[0][name] is False for name in
                ('kernelRetirementQualified', 'wholeCostQualification', 'productionEnablement')),
        'borrow-signed-actual-complete-record')
    require(len([row for row in values if row['kind'] == 'COMPOSITION']) == 1
            and len([row for row in values if row['kind'] == 'OWNER']) >= 10,
            'borrow-signed-actual-composition-owner-records')
    return values


NET_PREFIX = 'sdk/typescript-guest/probes/node-net/'
NET_WORLD = 'tenant-a:typescript-node-net/service@1.0.0'
NET_PIPE_TEST = 'signed_socket_pipes_forward_original_tcp_bytes_and_drain'
NET_INPUTS = {'src/main.ts': NET_PREFIX+'main.ts', 'wit/world.wit': NET_PREFIX+'world.wit',
              'wit/deps/network/package.wit': 'wit/platform/network/package.wit'}
NET_PIPE_INPUTS = {**NET_INPUTS, 'src/main.ts': NET_PREFIX + 'pipe.ts'}
NET_LIMITS = {'cpuFuel':1_000_000_000,'memoryBytes':134217728,'wallTimeLimitMillis':120000,
    'logBytes':0,'outboundRequests':8,'childCalls':0,'effectCount':0,'blobReadBytes':0,
    'blobWriteBytes':0,'stateReadBytes':0,'stateWriteBytes':0}
# The transform application declares its own package budget. Its signed controls
# also exercise the original one-billion-fuel request on the same component.
NET_PIPE_LIMITS = {**NET_LIMITS, 'cpuFuel': 2_000_000_000}


def node_net_project(directory, *, pipe_transforms=False):
    from tools.typescript_guest.project import validate
    source = create(directory, 'greeting', 'caller', runtime_profile=IMPORT_PROFILE)
    inputs = NET_PIPE_INPUTS if pipe_transforms else NET_INPUTS
    for name, maintained in inputs.items():
        path = source/name; path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(read_file(ROOT/maintained))
    value = json.loads(read_file(source/'capsule-project.json'))
    value.update(tenant='tenant-a',service='caller',world=NET_WORLD,
                 limits=dict(NET_PIPE_LIMITS if pipe_transforms else NET_LIMITS))
    (source/'capsule-project.json').write_bytes((json.dumps(value,indent=2)+'\n').encode())
    lock = json.loads(read_file(source/'sdk-lock.json'))
    lock['template'] = {'name':'typescript-node-net','sourceDigest':digest(read_file(source/'src/main.ts')),
                        'witDigest':digest(read_file(source/'wit/world.wit'))}
    (source/'sdk-lock.json').write_bytes((json.dumps(lock,indent=2)+'\n').encode())
    validate(snapshot(source)); verify_node_net_project(source, pipe_transforms=pipe_transforms)
    return source


def verify_node_net_project(source, *, pipe_transforms=False):
    from tools.typescript_guest.project import validate
    files = snapshot(source); project, _lock, _pins = validate(files)
    require(project['name']=='caller' and project['tenant']=='tenant-a' and project['service']=='caller'
            and project['world']==NET_WORLD and project['runtimeProfile']==IMPORT_PROFILE
            and json.dumps(project['limits'],sort_keys=True)==json.dumps(NET_PIPE_LIMITS if pipe_transforms else NET_LIMITS,sort_keys=True),
            'node-net-exact-normal-project')
    selected = {name for name in files if name.startswith(('src/','wit/'))}
    inputs = NET_PIPE_INPUTS if pipe_transforms else NET_INPUTS
    require(selected == set(inputs) and all(files[name]==read_file(ROOT/path)
            for name,path in inputs.items()), 'node-net-exact-ordinary-source')
    require('gate' not in files['wit/world.wit'].decode() and 'lsf:' not in files['src/main.ts'].decode(),
            'node-net-no-gate-or-private-application-import')
    return files


def qualify_piped_reads(pipe_directory, package, run, environment, test_command):
    """Run the same stock and signed transforms with fresh per-invocation limits."""
    pipe_directory.mkdir()
    pipe_project = node_net_project(pipe_directory/'project', pipe_transforms=True)
    pipe_before = inventory(snapshot(pipe_project))
    stock_entry = pipe_directory/'stock.mts'
    stock_entry.write_bytes(read_file(pipe_project/'src/main.ts'))
    stock = json.loads(run('stock-socket-pipes', 'node', ROOT/'tools/typescript_guest/socket_pipe_reference.mjs',
                           stock_entry, seconds=30))
    expected = {
        'end': ('node-net:pipe:end', ord('n')), 'detach': ('node-net:pipe:detach', ord('n')),
        'retained': ('node-net:iterator:retained', ord('n')), 'disposed': ('node-net:iterator:disposed', None),
    }
    expected_stock = {mode: {'guestResult': result, 'acknowledgement': ack, 'peerConnections': 1}
                      for mode, (result, ack) in expected.items()}
    expected_stock['gracefulWrites'] = {'guestResult': 'node-net:graceful-writes:pass',
                                        'peerConnections': 1, 'peerBytes': 12}
    require(stock == expected_stock, 'node-net-stock-pipe-results')
    pipe_artifact = package(pipe_project, pipe_directory)
    pipe_component = file_identity(pipe_artifact/'component.wasm', 64*1024**2)
    pipe_raw = run('signed-node-socket-pipes', *test_command, NET_PIPE_TEST, '--ignored', '--exact',
                   '--nocapture', '--test-threads=1', seconds=600,
                   env={**environment, 'LSF_GUEST_SDK_LANGUAGE':'typescript',
                        'LSF_TYPESCRIPT_BORROW_FIXTURE':str(pipe_directory), 'LSF_GUEST_CAPSULES':str(pipe_directory)})
    pipe_reports = [json.loads(line.split('TYPESCRIPT_NODE_NET_PIPE ', 1)[1])
                    for line in pipe_raw.decode().splitlines() if 'TYPESCRIPT_NODE_NET_PIPE ' in line]
    require(len(pipe_reports) == 1 and set(pipe_reports[0]) == set(stock) | {'limited', 'referenceProfile'}
            and 'test result: ok. 1 passed; 0 failed; 0 ignored;' in pipe_raw.decode(), 'node-net-signed-pipe-record')
    observed = pipe_reports[0]
    require(observed['referenceProfile']['preparation']['componentDigest'] == pipe_component['sha256']
            and pipe_before == inventory(verify_node_net_project(pipe_project, pipe_transforms=True)),
            'node-net-original-pipe-component')
    limited = observed['limited']
    require(limited.get('cpuFuel') == NET_LIMITS['cpuFuel'] and limited.get('outboundRequests') == 1
            and limited.get('dimension') == 'cpu-fuel' and limited.get('peerConnections') == 1,
            'node-net-limited-pipe-original-request')
    for mode, reference in stock.items():
        case = observed[mode]
        require(all(case.get(key) == value for key, value in reference.items()) and case.get('outboundRequests') == 1,
                'node-net-signed-pipe-' + mode)
    return {'stock': stock, 'signed': observed, 'component': pipe_component}
