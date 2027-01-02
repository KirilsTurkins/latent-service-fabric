"""Exercise the normal managed root with tools built from the current source."""
from __future__ import annotations

from contextlib import ExitStack
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import shlex
import sys
import subprocess
import tempfile
import time

from tools.build_observation import build_environment
from tools.build_process_signals import owned_cancellation
from tools.dotnet_guest.build import build
from tools.dotnet_guest.project import create
from tools.dotnet_guest.runtime import ACTIVATION, CLOCK, RANDOM, WALL
from tools.dotnet_task_runtime_probe import OPERATIONS, configure as task_configuration
from tools.java_http_release_preparation import prepare as prepare_release
from tools.java_http_tenant_node import cleanup_owner
from tools.phase2_operator_process import require, stopped_record
from tools.phase2_operator_scenario import connect, stop
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe
from tools.qualify_resource_tenants import client_for_foreign, signed_inputs
from tools.resource_tenant_node import (FOREIGN_TOKEN, SUBJECTS, TENANTS,
    provider_idle, require_denied_before_guest, scoped_deployment)
from tools.rust_capsule_build import Commands
from tools.rust_capsule_node import (RecordingClient, call, configure, delete_all,
    deploy, sample, selected_revision)
from tools.rust_capsule_project import ROOT, digest, fresh, inventory, read_file, read_json, snapshot, write_json

DATA = 'sdk/dotnet-guest/tests/fixtures/root-return/'
DATA_FILES = ('Library.cs', 'world.wit', 'Main-insertion.cs.fragment')
OWNER_CAPS = {'tasks': 8, 'executors': 2, 'queuedWork': 8, 'waits': 16,
              'timers': 8, 'results': 8, 'nativeOwners': 8}
STEPS = (('examples', 1, 'node-stop-pending'), ('foreign', 2, 'node-stop-drain'),
    ('examples', 3, 'ac7-handled-fault'), ('foreign', 4, 'ac7-handled-cancel'),
    ('examples', 5, 'ac7-settled-idle'), ('foreign', 6, 'ac7-fresh-b-first'),
    ('examples', 8, 'ac7-opaque-unattributed'), ('foreign', 6, 'ac7-fresh-b-after-opaque'),
    ('examples', 9, 'ac7-fault-unattributed'), ('foreign', 6, 'ac7-fresh-b-after-fault'),
    ('examples', 6, 'ac7-fresh-a-final'))
PROFILES = ((CLOCK, 'clockMonotonic', 'activation-monotonic-v1', ['now-nanos'], 'clock'),
    (WALL, 'clockWall', 'activation-wall-v1', ['now-unix-millis'], 'clock'),
    (RANDOM, 'random', 'system-random-v1', ['bytes'], 'random'),
    (ACTIVATION, 'activationRuntime', None, OPERATIONS, 'clock'))
PUBLIC_BYTES = 128 * 1024**2
PROBE_SOURCES = (
    'LsfManagedWorkRoot.g.cs',
    'Service.cs',
    'ServiceWorld.wit.Exports.examples.greeting.ApiExportsInterop.cs',
    'ServiceWorld.wit.Exports.examples.greeting.IApiExports.cs',
    'ServiceWorld.wit.Imports.latent.clock.IMonotonicImports.cs',
    'ServiceWorld.wit.Imports.latent.clock.IWallImports.cs',
    'ServiceWorld.wit.Imports.latent.clock.MonotonicImportsInterop.cs',
    'ServiceWorld.wit.Imports.latent.clock.WallImportsInterop.cs',
    'ServiceWorld.wit.Imports.latent.dotnetManagedWork.IOwnerImports.cs',
    'ServiceWorld.wit.Imports.latent.dotnetManagedWork.OwnerImportsInterop.cs',
    'ServiceWorld.wit.Imports.latent.dotnetRetirement.IOwnerImports.cs',
    'ServiceWorld.wit.Imports.latent.dotnetRetirement.OwnerImportsInterop.cs',
    'ServiceWorld.wit.Imports.latent.random.IRandomImports.cs',
    'ServiceWorld.wit.Imports.latent.random.RandomImportsInterop.cs',
    'ServiceWorld.wit.Imports.latent.runtime.ActivationImportsInterop.cs',
    'ServiceWorld.wit.Imports.latent.runtime.IActivationImports.cs',
    'ServiceWorld_wasm_import_linkage_attribute.cs',
)


def source_map():
    """Actual current Git files, including real SDK fixturedata; no logical rows."""
    raw = subprocess.check_output(['git', 'ls-files', '--stage', '-z'], cwd=ROOT, timeout=15)
    require(len(raw) <= 4*1024**2, 'root-return-git-index-bound')
    rows = []
    for item in raw.split(b'\0'):
        if not item:
            continue
        header, path = item.split(b'\t', 1)
        mode, blob, stage = header.decode('ascii').split()
        require(mode in ('100644', '100755') and stage == '0', 'root-return-git-mode-stage')
        name = path.decode('utf-8')
        require(not name.startswith('/') and '..' not in PurePosixPath(name).parts, 'root-return-git-path')
        rows.append({'path': name, 'mode': mode, 'gitBlob': blob})
    require(0 < len(rows) <= 16384 and len({r['path'] for r in rows}) == len(rows), 'root-return-git-count')
    require(all(DATA+name in {r['path'] for r in rows} for name in DATA_FILES), 'root-return-real-fixture-git-inputs')
    return rows


def fixture(output):
    project = create(output, 'greeting')
    before = (project/'src/Main.cs').read_bytes()
    fragment = read_file(ROOT/(DATA+'Main-insertion.cs.fragment'), 4096)
    marker = b'public class ApiExportsImpl : IApiExports\n{\n'
    require(before.count(marker) == 1, 'root-return-original-main')
    after = before.replace(marker, marker+fragment+b'\n', 1)
    require(after.replace(fragment+b'\n', b'', 1) == before, 'root-return-original-greet-inverse')
    (project/'src/Main.cs').write_bytes(after)
    (project/'src/RootReturn.cs').write_bytes(read_file(ROOT/(DATA+'Library.cs'), 16384))
    (project/'wit/world.wit').write_bytes(read_file(ROOT/(DATA+'world.wit'), 4096))
    for package in ('activation-runtime', 'random'):
        for name, raw in snapshot(ROOT/'wit/platform'/package).items():
            target = project/'wit/deps'/package/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
    return project


def stage_probe_sources(compiled, output, binding, *, compiler_returned):
    """Bounded diagnostic FIRST; retain valid known inputs before strict closure."""
    outputs = binding['outputs']
    names = sorted(name for name in outputs if name.endswith('.cs'))
    details = []
    for name in names[:64]:
        safe = len(name) <= 256 and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]*\.cs', name) is not None
        source = compiled/'generated'/name if safe else None
        size = source.lstat().st_size if source is not None and source.exists() else None
        details.append({'name': name[:256], 'bytes': size, 'safeFlatName': safe})
    write_json(output/'probe-capture-inventory.json', {'formatVersion': 1,
        'outputCount': len(outputs), 'csharpCount': len(names), 'reported': details,
        'reportTruncated': len(names) > 64, 'expectedSources': PROBE_SOURCES,
        'compilerReturned': compiler_returned, 'captureComplete': False})
    # Compiler.compile's pinned successful return is compiled/component.wasm.
    # This is retained before any capture closure/shape check can lose it.
    if compiler_returned:
        component = read_file(compiled/'component.wasm', 64*1024**2)
        (output/'component.wasm').write_bytes(component)
    write_json(output/'probe-generated-bindings.json', binding)
    destination = output/'probe-inputs'; destination.mkdir()
    total, records = 0, {}
    for name in PROBE_SOURCES:
        if name not in outputs:
            continue
        raw = read_file(compiled/'generated'/name, 1024**2); total += len(raw)
        require(total <= 4*1024**2 and hashlib.sha256(raw).hexdigest() == outputs[name],
            'root-return-generated-source-identity')
        (destination/name).write_bytes(raw)
        records[name] = file_identity(destination/name, 1024**2)
    require(tuple(names) == PROBE_SOURCES, 'root-return-generated-source-shape')
    return names, records


def retain_probe_inputs(compiled, output, binding, compiler):
    """Data-only capture inside original build owner, BEFORE its cleanup."""
    outputs = binding['outputs']
    names, records = stage_probe_sources(compiled, output, binding, compiler_returned=True)
    actual = list((compiled/'project/obj').rglob('bindings.json'))
    require(len(actual) == 1 and read_json(actual[0])['outputs'] == outputs, 'root-return-actual-bindings')
    destination = output/'probe-inputs'
    total, found = 0, 0
    for name in names:
        raw = read_file(actual[0].parent/name, 1024**2)
        total += len(raw)
        require(total <= 4*1024**2 and hashlib.sha256(raw).hexdigest() == outputs[name]
            and raw == read_file(compiled/'generated'/name, 1024**2), 'root-return-generated-source-identity')
        found += b'public static unsafe int wasmExportProbe(' in raw
    require(found == 1, 'root-return-complete-actual-probe-helper')
    # Use the ACTUAL ILC response root, not an assumed output directory.
    responses = list((compiled/'project/obj').rglob('*.rsp'))
    require(0 < len(responses) <= 64, 'root-return-ilc-response-count')
    roots, response_bytes, selected_responses = set(), 0, 0
    for path in responses:
        raw = read_file(path, 1024**2); response_bytes += len(raw)
        require(response_bytes <= 4*1024**2, 'root-return-ilc-response-total')
        args = [value for line in raw.decode('utf-8-sig').splitlines() for value in shlex.split(line)]
        if not any(value.startswith('-r:') and Path(value[3:]).name == 'System.Private.CoreLib.dll' for value in args):
            continue
        selected_responses += 1
        for value in args:
            candidate = Path(value)
            if not value.startswith('-') and candidate.suffix == '.dll':
                candidate = (candidate if candidate.is_absolute() else compiled/'project'/candidate).resolve(strict=True)
                require(candidate.is_relative_to((compiled/'project').resolve()), 'root-return-ilc-root-origin')
                roots.add(candidate)
    require(selected_responses == 1 and len(roots) == 1, 'root-return-unique-actual-ilc-root')
    require(compiler.task_wait_port is not None and compiler.filesystem_port is not None, 'root-return-normal-managed-ports')
    selected = {'application.dll': roots.pop(), 'original-System.Private.CoreLib.dll': compiler.task_wait_port.original}
    selected['task-System.Private.CoreLib.dll'] = compiler.task_wait_port.assembly
    selected['final-System.Private.CoreLib.dll'] = compiler.filesystem_port.final_for(compiler.task_wait_port)
    total = 0
    for name, path in selected.items():
        raw = read_file(path, 8*1024**2); total += len(raw)
        require(total <= 32*1024**2 and raw.startswith(b'MZ'), 'root-return-pre-aot-assembly-bound')
        (destination/name).write_bytes(raw)
        records[name] = file_identity(destination/name, 8*1024**2)
    receipt = {'formatVersion': 1, 'completeActualGeneratedSources': names,
        'files': records, 'diagnosticRewritePerformed': False, 'normalCompilationCount': 1,
        'actualIlcRoot': file_identity(destination/'application.dll', 8*1024**2)}
    write_json(output/'probe-inputs.json', receipt)


def retain_probe_failure(compiled, output):
    """Keep bounded actual generator bytes if a later compiler phase fails.

    These are independently generated inputs, NOT a successful AOT product or
    confirmed actual AOT source when that later binding check never ran.
    """
    receipt = compiled/'generated/bindings.json'
    if not receipt.is_file():
        return
    binding = read_json(receipt, 4*1024**2)
    _names, records = stage_probe_sources(compiled, output, binding, compiler_returned=False)
    write_json(output/'probe-inputs.json', {'formatVersion': 1, 'files': records,
        'compilerSucceeded': False, 'actualAotBindingConfirmed': False, 'diagnosticRewritePerformed': False})


def node_configuration(work, releases):
    path, value = configure(work, releases, 9, runtime_grants=True, language='dotnet')
    task_configuration(value)
    require(value['providers']['activationRuntime']['limits'] == OWNER_CAPS
        and value['cells'][0]['capacity'] == 1 and value['cells'][0]['queueCapacity'] == 2,
        'root-return-original-owner-profile')
    providers = value['providers']; providers['scalarAliases'] = []
    for contract, name, _profile, _operations, _kind in PROFILES:
        original = providers[name]['identity']
        matches = [r for r in providers['bindings'] if r['contract'] == contract
            and r['consumerService'] == 'examples/my-greeting']
        require(len(matches) == 1, 'root-return-one-original-provider-binding')
        binding = matches[0]; binding['consumerService'] = 'my-greeting'
        foreign = {**original, 'id': original['id']+'-foreign', 'tenant': 'foreign', 'service': 'foreign-'+name.lower()}
        providers['scalarAliases'].append({'source': original['id'], 'identity': foreign})
        providers['bindings'].append({**binding, 'name': binding['name']+'-foreign', 'tenant': 'foreign',
            'providerService': foreign['service'], 'providerBinding': foreign['id']+'-installed'})
    require(len(providers['bindings']) == 13 and len(providers['scalarAliases']) == 4, 'root-return-no-binding-cap-growth')
    value['credentials'].append({'token': FOREIGN_TOKEN, 'subject': SUBJECTS['foreign'], 'tenant': 'foreign', 'role': 'operator'})
    path.write_text(json.dumps(value, indent=2)+'\n', encoding='utf-8')
    return path, value


def grants(client, node, settings, publication, source, target, tenant):
    selected = []
    for contract, name, profile, operations, kind in PROFILES:
        identity = settings['providers'][name]['identity']
        if tenant == 'foreign':
            identity, = [r['identity'] for r in settings['providers']['scalarAliases'] if r['source'] == identity['id']]
        row, = [r for r in node.startup_record['providers'] if r['id'] == identity['id']]
        require(row['tenant'] == tenant and row['service'] == identity['service']
            and row['capability'] == contract and row['configurationEpoch'] == '1'
            and (profile is None or row['profile'] == profile), 'root-return-actual-installed-provider')
        binding_id = identity['id']+'-installed'; policy_id = identity['id']+'-allow'
        binding = client.directory/(binding_id+'.json')
        write_json(binding, {'formatVersion': 1, 'tenant': tenant, 'capability': contract,
            'providerProfile': row['profile'], 'configurationDigest': row['configurationDigest'],
            'configurationEpoch': 1, 'restriction': {'operations': operations}})
        response = client.call('policy', '--kind', 'provider-binding', 'apply', '--id', binding_id, '--file', binding,
            '--operation-id', 'install-'+binding_id, '--expected-generation', '0')
        require(response['outcomeKnown'] is True and response['category'] == 'success', 'root-return-binding-success')
        policy = client.directory/(policy_id+'.json')
        write_json(policy, {'formatVersion': 1, 'tenant': tenant, 'rules': [{'id': 'root-return', 'effect': 'allow',
            'principals': [{'kind': 'administrator', 'subject': SUBJECTS[tenant]}],
            'services': ['my-greeting'], 'publications': [publication], 'capability': contract,
            'operations': operations, 'resources': {'kind': kind}, 'ceiling': {'operations': 16 if kind == 'random' else 4096,
                'inputBytes': 8 if kind == 'random' else 0, 'outputBytes': 4096 if kind == 'random' else 32768, 'wallTimeMillis': 5000}}]})
        response = client.call('policy', 'apply', '--id', policy_id, '--file', policy,
            '--operation-id', 'allow-'+policy_id, '--expected-generation', '0')
        require(response['outcomeKnown'] is True and response['category'] == 'success', 'root-return-policy-success')
        selected.append({'capability': contract, 'policy': policy_id})
    return deploy(client, source, publication, generation=str(target['generation']), grants=selected)


def positive_sequence(stderr):
    """Existing fixed producer only; parsing never creates qualification credit."""
    require(type(stderr) is bytes and len(stderr) <= 262144, 'root-return-observer-bytes')
    rows, seen, counts = [], set(), {'pending': 0, 'drain': 0}
    for line in stderr.splitlines():
        if not line.startswith(b'LSF-GO-NODE-STOP-TIMER-V1'):
            continue
        require(len(line) <= 128 and len(rows) < 15, 'root-return-observer-record-bound')
        parts = line.split(b'|')
        require(len(parts) == 7 and parts[0] == b'LSF-GO-NODE-STOP-TIMER-V1'
            and parts[1] in (b'pending', b'drain')
            and parts[2] in (b'start-accepted', b'next-entered', b'root-close', b'wait-pending')
            and all(re.fullmatch(rb'0|[1-9][0-9]?', p) for p in parts[3:]), 'root-return-observer-shape')
        sequence, tasks, waits, timers = map(int, parts[3:]); mode = parts[1].decode()
        counts[mode] += 1
        require(0 < sequence <= 15 and sequence not in seen and counts[mode] <= 8
            and tasks <= 8 and waits <= 16 and timers <= 8, 'root-return-observer-identity-limits')
        seen.add(sequence); rows.append({'mode': mode, 'event': parts[2].decode(), 'sequence': sequence,
            'tasks': tasks, 'waits': waits, 'timers': timers})
    for mode in counts:
        close, = [r for r in rows if r['mode'] == mode and r['event'] == 'root-close']
        require((close['tasks'] >= 2 if mode == 'pending' else close['timers'] >= 1)
            and any(r['mode'] == mode and r['event'] == 'wait-pending' and r['sequence'] > close['sequence']
                and r['waits'] > 0 for r in rows), 'root-return-real-close-before-pending')
    return sorted(rows, key=lambda r: r['sequence'])


def signed_node(native, artifact, output, commands, record):
    releases = output/'releases'
    commands.run('neutral-sign', native['examples/capsule_authoring'], 'demo-sign-neutral-resources', releases, artifact)
    component = file_identity(artifact/'component.wasm', 64*1024**2)['sha256']
    release = signed_inputs(releases, component)
    source = releases/release['name']
    # Neutral packaging must preserve compiler ancestry and component, not just its label.
    previous = read_json(artifact/'build-observation.json')
    derived = read_json(source/'build-observation.json')
    require(all(derived[key] == previous[key] for key in ('source', 'parameters', 'componentDigest', 'componentSize', 'buildType')),
        'root-return-neutral-original-compiler-ancestry')
    write_json(output/'neutral-build-observation.json', derived)
    write_json(output/'neutral-release-set.json', read_json(releases/'release-set.json'))
    materials = {r['name']: r for r in derived['materials']}
    require(len(materials) == len(derived['materials']) and all(materials.get(r['name']) == r
        for r in previous['materials'] if r['name'] != 'package-inputs')
        and materials.get('resource-original-build-observation') == {'name': 'resource-original-build-observation',
            'digest': digest(read_file(artifact/'build-observation.json')), 'size': len(read_file(artifact/'build-observation.json'))}
        and {'resource-neutral-package-source', 'resource-neutral-derivation'} <= materials.keys(), 'root-return-neutral-materials')
    with tempfile.TemporaryDirectory(prefix='lsf-root-return-') as temporary, owned_cancellation() as cancellation, ExitStack() as cleanup:
        work = Path(temporary)
        for name in ('node', 'examples'): (work/name).mkdir(mode=0o700)
        configuration, settings = node_configuration(work/'node', releases)
        first = RecordingClient(native['latent'], work/'examples', cancellation, commands.deadline,
            evidence=output/'examples-controls', invocation_timeout_millis=120000, control_timeout_millis=15000)
        first.environment['LSF_GO_NODE_STOP_TIMER_OBSERVER'] = '1'
        node = connect(first, native['latentd'], work/'node', configuration, 'examples', 1)
        cleanup_owner(cleanup, node, record, 'node')
        probe = Probe(node, file_identity(native['latentd'], 512*1024**2))
        clients = {'examples': first, 'foreign': client_for_foreign(first, node, work/'foreign', output/'foreign-controls')}
        targets, sources, publications = {}, {}, {}
        for tenant in TENANTS:
            client = clients[tenant]
            published = client.call('release', 'publish-package', source/'package', '--evidence', source/'evidence/index.json',
                '--operation-id', 'root-return-publish-'+tenant, '--expected-generation', '0')
            require(published['outcomeKnown'] is True and published['category'] == 'success'
                and published['data']['release']['digest'] == component, 'root-return-actual-publication')
            publication = published['data']['operation']['publication']['id']; publications[tenant] = publication
            prepare_release(client, publication, tenant, component, output)
            manifest = client.directory/'deployment.json'
            write_json(manifest, scoped_deployment(read_json(source/'deployment.json'), tenant))
            target = deploy(client, manifest, publication)
            sources[tenant] = manifest
            targets[tenant] = grants(client, node, settings, publication, manifest, target, tenant)
        require(publications['examples'] != publications['foreign'], 'root-return-distinct-tenant-publications')
        denials = []
        original = targets['examples']['grants']
        for ordinal, missing in enumerate((CLOCK, WALL, RANDOM, ACTIVATION)):
            target = targets['examples']
            target = deploy(first, sources['examples'], publications['examples'], generation=str(target['generation']),
                grants=[r for r in original if r['capability'] != missing])
            row = call(first, target, 'greeting', 'probe', [6], 'ac7-missing-grant-'+str(ordinal))
            require_denied_before_guest(row); denials.append({'missing': missing, 'invocation': row})
            targets['examples'] = target
        target = targets['examples']
        targets['examples'] = deploy(first, sources['examples'], publications['examples'], generation=str(target['generation']), grants=original)
        record['grantDenials'] = denials; record['cases'] = []
        for tenant, mode, activation in STEPS:
            client, target = clients[tenant], targets[tenant]
            pin = selected_revision(client, target)
            row = call(client, target, 'greeting', 'probe', [mode], activation)
            response = row['response']
            require(row['processReaped'] and response['outcomeKnown'] is True
                and response['data']['resolvedRevision'] == pin and pin['releaseDigest'] == component, 'root-return-exact-invocation')
            if mode in (8, 9):
                require(row['exitCode'] == 4 and response['error']['code'] == 'guest-trap', 'root-return-normal-negative-not-success')
            else:
                require(row['exitCode'] == 0 and row['decoded'] == [0xAC700000 | mode]
                    and response['category'] == 'success', 'root-return-normal-exact-success')
            usage = response['data']['consumption']
            require(0 < int(usage['cpuFuel']) <= target['budget']['cpuFuel']
                and 0 < int(usage['peakMemoryBytes']) <= target['budget']['memoryBytes']
                and all(int(usage[k]) == 0 for k in ('outboundRequests', 'effectCount', 'logBytes',
                    'stateReadBytes', 'stateWriteBytes', 'blobReadBytes', 'blobWriteBytes')), 'root-return-original-usage')
            record['cases'].append({'tenant': tenant, 'mode': mode, 'invocation': row,
                'originalCauseQualified': False if mode in (8, 9) else None,
                'physical': sample(first, probe, activation, 2), 'providerIdle': provider_idle(client, target)})
            write_json(output/f"node-progress-{len(record['cases']):02d}.json", record)
        for tenant in TENANTS: delete_all(clients[tenant], [targets[tenant]['name']])
        record['finalPhysical'] = sample(first, probe, 'after-two-tenants', 0)
        clients['foreign'].node = None
        stop(first, node)
        shutdown = stopped_record(node)
        require(shutdown['reaped'] is True and shutdown['record']['clean'] is True, 'root-return-physical-stop')
        stderr = bytes(node.buffers[1]); (output/'node.stderr.txt').write_bytes(stderr)
        record['observer'] = positive_sequence(stderr)
        record['nodeShutdown'] = shutdown
    require(len(record['cases']) == 11 and len(record['grantDenials']) == 4, 'root-return-finite-invocations')


def public_admission(output, *, parent_deadline):
    """Only bounded public source/results; never signing keys or node credentials."""
    public = output/'public'; public.mkdir(mode=0o700)
    candidates = list(output.glob('*.json')) + list(output.glob('node.stderr.txt'))
    for folder in ('logs', 'examples-controls', 'foreign-controls', 'build/logs', 'build/probe-inputs',
                   'project/src', 'project/wit'):
        path = output/folder
        if path.exists(): candidates.extend(p for p in path.rglob('*') if p.is_file())
    candidates.extend((output/'build').glob('*.json'))
    candidates.extend(p for p in (output/'build/component.wasm', output/'project/Capsule.csproj',
        output/'project/global.json', output/'project/sdk-lock.json', output/'project/capsule-project.json') if p.exists())
    require(len(candidates) == len(set(candidates)) and len(candidates) <= 4095, 'root-return-public-file-count')
    rows, total = [], 0
    for path in sorted(candidates):
        require(time.monotonic() < parent_deadline, 'root-return-public-original-deadline')
        require(not path.is_symlink(), 'root-return-public-symlink')
        identity = file_identity(path, 64*1024**2)
        total += identity['bytes']; require(total <= PUBLIC_BYTES, 'root-return-public-union')
        name = path.relative_to(output).as_posix(); target = public/name
        target.parent.mkdir(parents=True, exist_ok=True)
        raw = read_file(path, 64*1024**2)
        require(digest(raw) == identity['sha256'] and len(raw) == identity['bytes'], 'root-return-public-copy-identity')
        with target.open('xb') as stream: stream.write(raw)
        rows.append({'path': name, **identity})
    write_json(public/'ADMISSION.json', {'formatVersion': 1, 'files': rows, 'bytes': total,
        'maximumBytes': PUBLIC_BYTES, 'productExecutionPermission': False})


def current_managed_port(artifact):
    """Require the actual current producer; a dated v2 receipt is not its proof."""
    from tools.qualify_dotnet_task_runtime import require_current_task_wait_binding
    port = read_json(artifact / 'task-wait-port.json', 128 * 1024)
    require(type(port) is dict and 'managedAcceptedWork' in port,
            'root-return-current-managed-work-required')
    require_current_task_wait_binding(port)
    return port


def qualify_current_products(output, tools, source_commit):
    """One fresh normal v3 component, current default products and original calls."""
    from tools.build_observation import resolve_tools, file_identity as tool_identity
    from tools.qualify_java_server_lifecycle_suite import native as build_native
    import tomllib
    deadline = time.monotonic() + 1320
    require(sys.platform == 'linux' and sys.version_info >= (3, 13), 'root-return-current-linux-python313')
    require(output != ROOT and ROOT not in output.parents and output not in ROOT.parents,
        'root-return-current-output-ownership')
    require(math.isfinite(deadline) and time.monotonic() < deadline <= time.monotonic() + 1320,
        'root-return-current-original-deadline')
    require(re.fullmatch(r'[0-9a-f]{40}', source_commit)
        and subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, timeout=15).decode().strip() == source_commit
        and not subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, timeout=15),
        'root-return-current-clean-source')
    output = fresh(output)
    shared = {'bytes': 0, 'records': []}
    environment = build_environment(output)
    environment.update(CARGO_TARGET_DIR=str(ROOT / 'target'), CARGO_INCREMENTAL='0', CARGO_BUILD_JOBS='2',
        CARGO_PROFILE_DEV_DEBUG='0', CARGO_PROFILE_TEST_DEBUG='0', CARGO_PROFILE_DEV_DEBUG_ASSERTIONS='true',
        CARGO_PROFILE_TEST_DEBUG_ASSERTIONS='true', CARGO_PROFILE_DEV_OVERFLOW_CHECKS='true',
        CARGO_PROFILE_TEST_OVERFLOW_CHECKS='true', RUSTUP_TOOLCHAIN='1.97.1', RUSTUP_AUTO_INSTALL='0')
    commands = RootReturnCommands(ROOT, output, environment, shared, deadline)
    record = {'schemaVersion': 'latent.dotnet.root-return.current-products.v1', 'status': 'in-progress',
        'sourceCommit': source_commit, 'executionOrigin': 'local',
        'full746Qualified': False, 'fullAC7Qualified': False,
        'originalFaultCauseQualified': False, 'opaqueCauseQualified': False, 'lateGenerationQualified': False,
        'deadlineCancellationQualified': False, 'nativeAccountingComplete': False,
        'diagnosticRewritePerformed': False, 'nativeBuildCount': 0, 'normalComponentBuildCount': 0,
        'hermetic': False, 'implicitCompilerInputsAttested': False,
        'limits': {'absoluteSeconds': 1320, 'commandSeconds': 600, 'cleanupReserveSeconds': 5,
            'jobs': 2, 'commands': 128, 'diagnosticBytes': 16 * 1024**2, 'publicBytes': PUBLIC_BYTES},
        'ownerCaps': OWNER_CAPS, 'programme': list(STEPS)}
    stage = 'source-before'
    try:
        before = source_map(); write_json(output / 'current-git-inputs.json', before)
        pins = tomllib.loads(read_file(ROOT / 'tools/toolchain.toml', 128 * 1024).decode())
        paths, identities = resolve_tools(pins, ROOT, environment, _deadline=deadline)
        record['nativeToolIdentities'] = identities
        stage = 'five-current-default-products'
        record['nativeBuildCount'] = 1
        native_directory, native_receipt = build_native(commands, fresh(output / 'native-build'), pins)
        native_tuple = read_json(native_receipt, 128 * 1024)
        write_json(output / 'native-tuple.json', native_tuple)
        native = {name if name in ('latent', 'latentd') else 'examples/' + name: native_directory / name
            for name in ('latent', 'latentd', 'package', 'capsule_contracts', 'capsule_authoring')}
        native_identities = {name: file_identity(path, 512 * 1024**2) for name, path in native.items()}
        record['nativeProducts'] = native_identities
        record['nativeTuple'] = file_identity(native_receipt, 128 * 1024)
        stage = 'one-normal-v3-component'
        project = fixture(output / 'project'); captured = inventory(snapshot(project))
        (output / 'project-inputs.json').write_bytes(captured)
        def command_owner(root, folder, env):
            return RootReturnCommands(root, folder, env, shared, deadline)
        record['normalComponentBuildCount'] = 1
        artifact = build(project, output / 'build', native['examples/capsule_contracts'], native['examples/package'],
            'https://github.com/KirilsTurkins/latent-service-fabric', tools=tools, offline=True,
            _deadline=deadline, _root_return_capture=(retain_probe_inputs, retain_probe_failure),
            _root_return_commands=command_owner)
        require(read_file(artifact / 'source-inputs.json') == captured, 'root-return-current-captured-source')
        record['taskWaitPort'] = current_managed_port(artifact)
        stage = 'original-fifteen-signed-outcomes'
        signed_node(native, artifact, output, commands, record)
        stage = 'source-products-tools-after'
        require(source_map() == before
            and not subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, timeout=15)
            and inventory(snapshot(project)) == captured, 'root-return-current-source-after')
        require(native_identities == {name: file_identity(path, 512 * 1024**2) for name, path in native.items()}
            and record['nativeTuple'] == file_identity(native_receipt, 128 * 1024)
            and identities == [tool_identity(path, name) for name, path in sorted(paths.items())],
            'root-return-current-products-tools-after')
        record.update(status='passed', invocations=15, sourceBeforeEqualsAfter=True,
            normalComponent=file_identity(artifact / 'component.wasm', 64 * 1024**2),
            actualGeneratedProbe=file_identity(artifact / 'probe-inputs.json', 1024**2))
        write_json(output / 'qualified.json', record)
        return record
    except BaseException as error:
        record.update(status='failed', stage=stage, errorCategory=type(error).__name__)
        write_json(output / 'FAILED.json', record)
        raise
    finally:
        write_json(output / 'commands.json', shared['records'])
        try:
            public_admission(output, parent_deadline=deadline)
        except BaseException:
            if record['status'] == 'passed':
                raise


class RootReturnCommands(Commands):
    """Share the 16 MiB log budget and deadline across the native and guest builds."""
    def __init__(self, root, output, environment, shared, deadline):
        super().__init__(root, output, environment, deadline_seconds=1320, command_seconds=600)
        self.shared, self.original_deadline = shared, deadline
        self.deadline = min(self.deadline, deadline-5)

    def run(self, stage, *command):
        from tools.build_process import run_bounded_result
        remaining = 16*1024**2-self.shared['bytes']
        require(remaining > 0 and len(self.shared['records']) < 128, 'root-return-command-retention-bound')
        timeout = min(self.command_seconds, self.deadline-time.monotonic(),
                      self.original_deadline-5-time.monotonic())
        require(timeout > 0, 'root-return-original-deadline')
        start = time.monotonic()
        result = run_bounded_result([str(x) for x in command], cwd=self.root, env=self.environment,
            timeout_seconds=timeout, max_output_bytes=min(4*1024**2, remaining))
        self.shared['bytes'] += len(result.stdout)+len(result.stderr)
        logs = {}
        for channel in ('stdout', 'stderr'):
            path = self.output/'logs'/f'{len(self.records):02d}-{stage}.{channel}.txt'
            with path.open('xb') as stream: stream.write(getattr(result, channel))
            logs[channel] = str(path)
        row = {'stage': stage, 'argv': [str(x) for x in command], 'cwd': str(self.root),
            'exitCode': result.returncode, 'seconds': time.monotonic()-start, 'logs': logs,
            'completedOwnedProcess': True}
        self.records.append(row); self.shared['records'].append(row)
        require(result.returncode == 0, 'root-return-command-nonzero')
        return result.stdout
