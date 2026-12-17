"""Focused source-built node checks inside the existing application-build owner.

This contributor probe reuses the shipped controller and public node APIs. It
does not produce an authenticated installation or clean-host qualification.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import socket
import time

from tools.dev_workflow import paths
from tools.dev_workflow.common import DevError, HOST_ABI, decode, digest, encode, require

if os.name == "posix":
    from tools.dev_workflow import helper, node_diagnostics, node_scenarios, node_test_profile, service, state
    from tools.native_runtime import configuration
    from tools.native_runtime.layout import Layout


def select_runtime(author, application: Path, profile: str) -> None:
    """Create the SDK's own async greeting without changing workspace ownership or limits."""
    root = application.parent
    generated = root / "activation-greeting"
    author("select-worker-runtime", "new", generated, "--template", "greeting",
           "--name", "my-greeting", "--runtime-profile", profile)
    original = decode(paths.read(application / "app", "capsule-project.json"))
    require(decode(paths.read(generated, "capsule-project.json")) == {**original, "runtimeProfile": profile},
            "watch-runtime-selection")
    (application / "app").rename(root / "default-greeting")
    generated.rename(application / "app")


def packaged_frontend(supplied: Path, helper_digest: str) -> tuple[Path, dict]:
    node = decode(paths.read(supplied, 'source-node.json'))
    root = supplied / 'frontend'
    raw = paths.read(root, 'build.json', 2 * 1024 * 1024)
    build = decode(raw, 2 * 1024 * 1024)
    require(build.get('schemaVersion') == 'latent.dev.frontend-build.v1'
            and build.get('target') == 'linux-x86_64' and build.get('hostAbi') == HOST_ABI
            and build.get('sourceDirty') is False and node.get('sourceDirty') is False
            and build.get('sourceCommit') == node['sourceCommit']
            and build.get('helperSha256') == helper_digest == node['helperSha256'],
            'watch-frontend-source-mismatch')
    expected = {name: entry for name, entry in build['files'].items() if name.startswith('dist/')}
    executable = 'dist/latent-dev/latent-dev'
    require(1 < len(expected) <= 4096 and executable in expected
            and expected[executable]['sha256'] == build['frontendSha256'], 'watch-frontend-inventory')
    observed = {}
    total = 0
    for parent, directories, files in os.walk(root / 'dist', followlinks=False):
        require(not Path(parent).is_symlink() and all(not (Path(parent) / name).is_symlink()
                for name in directories), 'watch-frontend-directory')
        for name in files:
            relative = (Path(parent) / name).relative_to(root).as_posix()
            require(relative in expected, 'watch-frontend-unlisted-file')
            checksum, size = paths.digest_file(root, relative, 256 * 1024 * 1024 - total)
            observed[relative] = {'sha256': checksum, 'size': size}
            total += size
    require(observed == expected and os.access(root / executable, os.X_OK), 'watch-frontend-file-mismatch')
    return root / executable, {'build': digest(raw), 'executable': build['frontendSha256'],
            'sourceCommit': build['sourceCommit'], 'files': len(observed), 'bytes': total}


def watch_observer(destination, python, command, executable_digest, events):
    destination.write_text(f"""#!{python} -IB
import hashlib
import subprocess
import sys

command = {list(map(str, command))!r}
with open(command[0], 'rb') as binary:
    if 'sha256:' + hashlib.file_digest(binary, 'sha256').hexdigest() != {executable_digest!r}:
        raise SystemExit('watch-frontend-changed')
with open({str(events)!r}, 'ab', buffering=0) as observed:
    with subprocess.Popen(command + sys.argv[1:], stdout=subprocess.PIPE) as child:
        while raw := child.stdout.read1(65536):
            observed.write(raw)
            sys.stdout.buffer.write(raw)
            sys.stdout.buffer.flush()
        raise SystemExit(child.wait())
""", encoding='utf-8')
    destination.chmod(0o700)


def review_for_watch(report, label, author, application, candidate, *, native_lock):
    """Time the original authoring commands, including CLI startup and exit."""
    from tools.application_dependencies import LOCK, MAX_LOCK

    sample = {}

    def measure(name, field, *arguments):
        start = time.monotonic_ns()
        author(label + '-' + name, *arguments)
        sample[field] = (time.monotonic_ns() - start) // 1000

    if native_lock:
        measure('native-lock', 'nativeLockMicros', 'lock', application)
    measure('resolve', 'resolveMicros', 'resolve', application, '--candidate', candidate)
    raw = paths.read(candidate.parent, candidate.name, MAX_LOCK)
    expected = digest(raw)
    measure('review', 'reviewMicros', 'review-lock', application, '--candidate', candidate, '--expect', expected)
    measure('offline-status', 'offlineMicros', 'dependencies', application)
    require(paths.read(application, LOCK, MAX_LOCK) == raw, 'watch-reviewed-lock-changed')
    report.setdefault('resolutionCosts', {})[label] = {**sample, 'lock': expected, 'lockBytes': len(raw)}


def observe_build(report, label, build):
    from tools.dev_workflow.common import sha

    receipt = decode(build.stdout, 1024 * 1024)['result']
    observation = receipt['buildObservation']
    require(observation['cacheHit'] is False, 'watch-fresh-workspace-cache-hit')
    report.setdefault('buildCosts', {})[label] = {
        'buildKey': sha(receipt['buildKey']), 'component': sha(receipt['artifacts']['component']),
        'recipe': sha(receipt['recipe']), 'source': sha(receipt['source']),
        'fresh': build_costs(observation)}
    if 'resolutionCosts' in report:
        report['buildCosts'][label]['resolution'] = report['resolutionCosts'][label]


def build_costs(value):
    selected = {key: value[key] for key in ('snapshotBytes', 'componentBytes', 'elapsedMicros', 'compileMicros')}
    require(all(type(number) is int and number >= 0 for number in selected.values())
            and 0 < selected['componentBytes'] <= 64 * 1024 * 1024
            and selected['compileMicros'] <= selected['elapsedMicros'], 'watch-build-costs')
    return selected


def observe_reuse(report, label, receipt):
    result = report['buildCosts'][label]
    observation = receipt['buildObservation']
    require(observation['cacheHit'] is True and observation['compileMicros'] == 0
            and receipt['buildKey'] == result['buildKey'] and receipt['source'] == result['source']
            and receipt['artifacts']['component'] == result['component'] and receipt['recipe'] == result['recipe']
            and observation['componentBytes'] == result['fresh']['componentBytes']
            and observation['snapshotBytes'] == result['fresh']['snapshotBytes'], 'watch-warm-build-mismatch')
    result['reused'] = build_costs(observation)


def failed_invocation(report):
    """Keep only closed failure codes and numeric counters from the first failed test."""
    from tools.dev_workflow.node_diagnostics import TRAP_CODES, U64_FIELDS, U32_FIELDS, valid_trap_kind
    results = report.get('results') if isinstance(report, dict) else None
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return {}
    first = next((row for row in results[:128] if isinstance(row, dict) and row.get('status') == 'failed'), {})
    code = first.get('platformCode')
    allowed = TRAP_CODES | {'resource-exhausted', 'permission-denied', 'deadline-exceeded',
                            'unsupported', 'cancelled', 'unavailable', 'invalid-argument'}
    record = {'code': code if isinstance(code, str) and code in allowed else 'unclassified'}
    trap, kind, phase = (first.get(field) for field in ('guestTrapCode', 'guestTrapKind', 'guestRuntimePhase'))
    if code == 'guest-trap' and valid_trap_kind(kind, trap, phase):
        record.update(guestTrapKind=kind, guestTrapCode=trap)
        if phase is not None:
            record['guestRuntimePhase'] = phase
    usage = first.get('consumption')
    if isinstance(usage, dict):
        record['consumption'] = {key: usage[key] for key in (*U64_FIELDS, *U32_FIELDS)
            if isinstance(usage.get(key), str) and re.fullmatch(r'0|[1-9][0-9]{0,19}', usage[key])
            and int(usage[key]) < (1 << (64 if key in U64_FIELDS else 32))}
    return record


def broker_sample(root):
    """Keep the private watch probe independent of checkout-only test modules."""
    layout, _ = helper.installation(root)
    providers = decode(paths.read(layout.node.parent, layout.node.name)).get('providers', {})
    if 'activationRuntime' not in providers:
        return None
    require(providers.get('maximumSessionsPerTenant') == 128, 'watch-broker-scope')
    deployment = state.load(root, 'last-deployment.json')['deployment']
    client, _ = helper.client(root, deadline=time.monotonic() + 8)
    reply = client.call('capability', 'list', '--deployment', deployment, '--include-node-usage', timeout=5)
    require(reply['category'] == 'success' and reply['outcomeKnown'] is True, 'watch-broker-usage')
    usage = reply['data']['nodeUsage']
    require(not usage['unavailable'], 'watch-broker-usage-unavailable')
    kinds = ('tasks', 'executors', 'queued_work', 'waits', 'timers', 'results', 'native_owners')
    events = ('draining', 'cancelling', 'stale_wake', 'retire_blocked', 'retired')
    keys = ('broker_session_limit', 'broker_reusable_session_slots', 'runtime_roots',
            'broker_memory_registered', 'broker_memory_released',
            'broker_native_reserved_peak_sum', 'broker_native_confirmed_peak_sum',
            'broker_store_reuse_reports', 'broker_store_quarantine_reports',
            'broker_stack_maps', 'broker_stack_unmaps', 'broker_stack_mapped_bytes', 'broker_stack_unmapped_bytes',
            *('runtime_' + name for name in kinds),
            *('closed_runtime_' + name + suffix for name in kinds for suffix in ('_peak_sum', '_refused_roots')),
            *('closed_runtime_' + event + '_roots' for event in events))
    return {key: int(usage['counters'][key]) for key in keys}


PLAIN_CASE = 'plain-greeting'
PLAIN_INPUT = b'["CTL"]'
PLAIN_OUTPUT = b'[{"ok":"CTL"}]'


def add_plain_control(application):
    """Keep the original grants, fixtures, method and timeout on the same component."""
    location = application / 'tests'
    document = decode(paths.read(location, 'scenarios.json'))
    cases = document['scenarios']
    require(cases[0]['id'] == 'dependency-output' and all(case['id'] != PLAIN_CASE for case in cases),
            'watch-control-needs-original-scenario')
    (location / 'plain-input.json').write_bytes(PLAIN_INPUT)
    (location / 'plain-expected.json').write_bytes(PLAIN_OUTPUT)
    cases.append({**cases[0], 'id': PLAIN_CASE, 'input': 'tests/plain-input.json',
                  'expect': {'category': 'success', 'payload': 'tests/plain-expected.json'}})
    (location / 'scenarios.json').write_bytes(encode(document))


def plain_control(first, warm, control):
    require(control['selection'] == [PLAIN_CASE] and len(control['results']) == 1
            and control['passed'] is True and control['environment'] == 'node'
            and control['pendingOperation'] is None
            and control['cleanup'] == 'invocation-results-received-node-retained',
            'watch-control-result')
    row = control['results'][0]
    original = warm['results'][0]
    require(row['id'] == PLAIN_CASE and row['targetMatches'] is row['outcomeKnown'] is True
            and row['status'] == 'passed' and row['category'] == 'success'
            and row['activationId'] and row['activationId'] not in {
                sample['activationId'] for run in (first, warm) for sample in run['results']}
            and row['inputSha256'] == digest(PLAIN_INPUT) and row['payloadSha256'] == digest(PLAIN_OUTPUT)
            and row['resolvedRevision'] == original['resolvedRevision']
            and all(control['identity'][key] == warm['identity'][key]
                    for key in ('source', 'artifacts', 'testSigning', 'expectedRevision')),
            'watch-control-revision-or-payload')
    result = {'consumption': consumption(row), 'clientMicros': control['invocationClientMicros'][PLAIN_CASE],
              'component': control['identity']['artifacts']['component']}
    if 'runtimeMeasurements' in control:
        ownership = control['runtimeMeasurements'][PLAIN_CASE]
        process_only = ownership.get('scope') == 'node-process'
        process = ownership if process_only else ownership['nodeProcess']
        require(process['status'] == 'observed' and process['scope'] == 'node-process'
                and all(process[phase]['residentPages']['residentBytes'] > 0 for phase in ('before', 'after')),
                'watch-control-process')
        if process_only:
            require(process['tenantAccounting'] == 'not-configured', 'watch-control-ledger-scope')
        else:
            require(ownership['status'] == 'observed' and ownership['nativeMemory']['releasedLedgers'] == 1,
                    'watch-control-ownership')
            result['ownership'] = ownership
    return result


def observe_runtime(report, label, workspace, front, deployed, initial):
    """Repeat one successful, read-only greeting on the existing reviewed deployment."""
    root = helper.root_directory() / workspace
    before = service.request(root, 'usage', timeout=5)
    start = broker_sample(root)
    case = initial['selection'][0]
    reply = front(label + '-warm-node-test', 'test', '--environment', 'node', '--select', case)
    repeated = decode(reply.stdout, 1024 * 1024)['result']
    after = service.request(root, 'usage', timeout=5)
    end = broker_sample(root)
    result = report['buildCosts'][label]
    result['runtime'] = runtime_costs(result, deployed, initial, repeated, before, after)
    require((start is None) == (end is None), 'watch-broker-scope-changed')
    if start is not None:
        result['runtime']['warmBroker'] = {'before': start, 'after': end}
        measurements = initial.get('runtimeMeasurements')
        require(isinstance(measurements, dict) and set(measurements) == set(initial['selection']),
                'watch-first-call-measurement-missing')
        require(all(row.get('status') == 'observed' and row.get('scope') == 'isolated-node-interval'
                        and row['nativeMemory']['releasedLedgers'] == 1 for row in measurements.values()),
                'watch-first-call-measurement-' + next((row['reason'] for row in measurements.values()
                    if row.get('status') == 'unavailable' and re.fullmatch(
                        r'(?:sdk-runtime|runtime-measurement|guarded-stack)-[a-z-]{1,48}', row.get('reason', ''))),
                    'incomplete'))
        result['runtime']['firstOwnership'] = measurements[case]
        if label == 'initial':
            status = front(label + '-tenant-status', 'status', '--runtime', '--wait-idle')
            tenant = decode(status.stdout, 1024 * 1024)['result']
            require(tenant['scope'] == 'tenant' and tenant['executionPermission'] is False
                    and tenant['outcome'] == 'tenant-sessions-idle' and 1 <= tenant['observations'] <= 16
                    and tenant['sessions'] == tenant['occupiedSessionSlots'] == tenant['roots'] == '0'
                    and tenant['outstandingLedgers'] == '0'
                    and len(tenant['resources']) == 7 and all(
                        item['held'] == item['fullRoots'] == '0' for item in tenant['resources'].values()),
                    'watch-runtime-status-not-retired')
            result['runtime']['tenantAfterWarm'] = tenant
    # Keep the control outside the existing two-call timing and broker samples.
    reply = front(label + '-plain-node-test', 'test', '--environment', 'node', '--select', PLAIN_CASE,
                  '--measure-runtime')
    control = decode(reply.stdout, 1024 * 1024)['result']
    result['runtime']['plainControl'] = plain_control(initial, repeated, control)
    require('runtimeMeasurements' in control and ('ownership' in result['runtime']['plainControl']) == (start is not None),
            'watch-control-accounting-mode')
    last = service.request(root, 'usage', timeout=5)
    pages = {name: sample.get('residentPages') for name, sample in (
        ('first', before), ('warm', after), ('plain', last))}
    require(all(pages.values()), 'watch-node-resident-pages-unavailable')
    result['runtime']['residentPages'] = pages


def runtime_costs(build, deployed, initial, repeated, before, after):
    case = initial['selection'][0]
    require(repeated['selection'] == [case] and len(repeated['results']) == 1, 'warm-test-selection')
    timings = []
    for run in (initial, repeated):
        sample = run['results'][0]
        identity = run['identity']
        require(run['passed'] is True and run['environment'] == 'node'
                and run['cleanup'] == 'invocation-results-received-node-retained'
                and run['pendingOperation'] is None and sample['id'] == case
                and sample['targetMatches'] is True and sample['outcomeKnown'] is True
                and sample['category'] == 'success' and sample['status'] == 'passed'
                and sample['activationId'] and identity['testSigning']
                and identity['source'] == build['source']
                and identity['artifacts']['component'] == build['component'], 'runtime-target-mismatch')
        timings.append(run['invocationClientMicros'][case])
    first, second = initial['results'][0], repeated['results'][0]
    require(first['activationId'] != second['activationId']
            and all(first[key] == second[key] for key in ('inputSha256', 'payloadSha256', 'resolvedRevision'))
            and first['resolvedRevision'], 'warm-invocation-mismatch')
    values = {'deployMicros': deployed['deployMicros'], 'firstClientMicros': timings[0],
              'warmClientMicros': timings[1]}
    for name, usage in (('first', before), ('warm', after)):
        values[name + 'RssBytes'] = usage['rssBytes']
        values[name + 'PeakRssBytes'] = usage['peakRssBytes']
        values[name + 'Threads'] = usage['threads']
    require(all(type(value) is int and value > 0 for value in values.values()), 'node-usage-unavailable')
    for name, run in (('first', initial), ('warm', repeated)):
        values[name + 'Consumption'] = consumption(run['results'][0])
    return values


def consumption(result):
    sample = result.get('consumption', {})
    measured = {}
    for field in ('cpuFuel', 'peakMemoryBytes', 'wallTimeMicros', 'childCalls', 'outboundRequests'):
        value = sample.get(field)
        require(isinstance(value, str) and re.fullmatch(r'0|[1-9][0-9]{0,15}', value)
                and int(value) < 2 ** 53, 'invocation-consumption-unavailable')
        measured[field] = int(value)
    require(measured['cpuFuel'] > 0 and measured['peakMemoryBytes'] > 0
            and measured['childCalls'] == measured['outboundRequests'] == 0,
            'unexpected-dependency-invocation-consumption')
    return measured


def reject_changed_inputs(command, frontend, controller, staged, lock):
    """Exercise the packaged controller before trusting the relocated project."""
    from tools.application_dependencies import LOCK, MAX_LOCK
    from tools.dev_workflow import captured_inputs, dependencies

    def reject(label, expected, code):
        response = command(label, [frontend, '--state-root', controller, 'dev', 'dependencies',
                                   '--project', staged, '--expect-lock', expected], expected=2)
        value = decode(response.stdout)
        require(value.get('uncertain') is False and value.get('code') == code, 'unexpected-transfer-refusal')
        return code

    wrong = lock[:-1] + ('1' if lock[-1] == '0' else '0')
    stale = reject('refuse-other-review', wrong, 'dependency-lock-identity-mismatch')
    raw = paths.read(staged, LOCK, MAX_LOCK)
    require(digest(raw) == lock, 'watch-transfer-lock-changed')
    document = dependencies.capture_document(raw)
    rows = (row for artifact in document['artifacts'] for row in artifact['files'] if row['size'] > 0)
    selected = min(rows, key=lambda row: row['size'], default=None)
    require(selected is not None, 'watch-transfer-needs-nonempty-file')
    name = captured_inputs.object_path(selected['digest'])
    data = paths.read(staged, name, selected['size'])
    require(digest(data) == selected['digest'], 'watch-transfer-file-changed')
    # Replace only the staged copy. A one-byte difference preserves the
    # object path and length. Restore the original even on a failed check.
    original = staged / name
    saved = staged.parent / 'retained-watch-object'
    require(not os.path.lexists(saved), 'watch-transfer-needs-new-paths')
    original.rename(saved)
    try:
        paths.write_new(original, bytes([data[0] ^ 1]) + data[1:])
        tamper = reject('refuse-changed-object', lock, 'dependency-artifact-integrity')
    finally:
        saved.replace(original)
    return [stale, tamper]


def transfer_for_watch(command, frontend, controller, application):
    from tools.application_dependencies import LOCK, MAX_LOCK

    parent = application.parent.resolve(strict=True)
    require(application.name == 'application' and application.resolve(strict=True) == parent / 'application'
            and not application.is_symlink(), 'watch-application-directory')
    saved = parent / 'retained-application'
    staged = parent / 'offline-application'
    require(not os.path.lexists(saved) and not os.path.lexists(staged), 'watch-transfer-needs-new-paths')
    lock = digest(paths.read(application, LOCK, MAX_LOCK))
    prefix = [frontend, '--state-root', controller, 'dev', 'dependencies', '--expect-lock', lock, '--project']
    copied = command('transfer-reviewed-inputs', [*prefix, application, '--copy-to', staged])
    receipt = decode(copied.stdout)['result']
    require(receipt['copied'] is True and receipt['trustRequired'] is True
            and receipt['capture']['lockDigest'] == lock and receipt['artifactCount'] > 0
            and staged.resolve(strict=True) == staged and staged.is_dir(), 'watch-transfer-identity')
    application.rename(saved)
    staged.rename(application)
    refusals = reject_changed_inputs(command, frontend, controller, application, lock)
    offline = decode(command('verify-offline-inputs', [
        *prefix, application, '--expect-snapshot', receipt['snapshot']]).stdout)['result']
    require(offline['copied'] is False and receipt == {**offline, 'copied': True, 'trustRequired': True},
            'watch-offline-inputs-changed')
    return {'snapshot': offline['snapshot'], 'lock': lock, 'recipe': offline['recipeIdentity'],
            'objects': offline['capture']['objectsIdentity'], 'bytes': offline['capture']['objectBytes'],
            'artifacts': offline['artifactCount'], 'refusals': refusals}


def failed_diagnostics(root: Path, scenarios: dict, deadline: float) -> list[dict]:
    """Read bounded privileged history for original failed activations once."""
    selected = []
    for row in scenarios.get("results", []):
        activation = row.get("activationId")
        if (row.get("status") == "failed" and isinstance(activation, str)
                and re.fullmatch(r"dev-[a-f0-9]{32}", activation)
                and activation not in selected and len(selected) < 8):
            selected.append(activation)
    if not selected:
        return []
    observed = []
    until = min(deadline, time.monotonic() + 16)
    try:
        client, _journal = helper.client(root, deadline=until)
    except Exception:
        return [{"activationId": activation, "state": "unavailable", "reason": "client-unavailable"}
                for activation in selected]
    for activation in selected:
        if time.monotonic() >= until:
            observed.append({"activationId": activation, "state": "unavailable", "reason": "observation-deadline"})
            continue
        try:
            response = client.call("--rpc-timeout-ms", "1500", "activation", "tree", activation,
                                   "--page-size", "16", timeout=2)
            require(response.get("category") == "success" and response.get("outcomeKnown") is True,
                    "diagnostic-observation-unavailable")
            tree = response["data"]
            require(tree.get("schemaVersion") == 1 and tree.get("historyAvailable") is True
                    and isinstance(tree.get("nodes"), list) and len(tree["nodes"]) <= 16
                    and len(encode(tree)) <= 65536
                    and any(node.get("activationId") == activation for node in tree["nodes"]),
                    "diagnostic-observation-invalid")
            observed.append({"activationId": activation, "state": "observed", "tree": tree})
        except Exception:
            # The original scenario remains failed. No invocation or mutation
            # is retried, and raw exception messages are not retained.
            observed.append({"activationId": activation, "state": "unavailable", "reason": "history-unavailable"})
    return observed


def stage_runtime(root: Path, supplied: Path) -> dict:
    record = decode(paths.read(supplied, "source-node.json"))
    require(record.get("purpose") == "source-application-node-tests" and record.get("publisherAuthenticated") is False
            and record["engine"]["hostAbiProfile"] == HOST_ABI, "explicit-source-node-observation-required")
    require(digest(paths.read(supplied, "helper.pyz")) == record["helperSha256"], "source-node-helper-identity")
    runtime = root / "runtime"
    runtime.mkdir(mode=0o700)
    release = runtime / "releases" / record["version"]
    paths.relative("releases/" + record["version"])
    (runtime / "releases").mkdir(mode=0o700)
    release.mkdir(mode=0o700)
    (release / "bin").mkdir(mode=0o700)
    for name in ("latent", "latentd", "latent-aot-compiler"):
        raw = paths.read(supplied, "bin/" + name, 256 * 1024 * 1024)
        require(digest(raw) == record["binaries"][name], "source-node-binary-identity")
        paths.write_new(release / "bin" / name, raw)
        (release / "bin" / name).chmod(0o700)
    paths.write_new(release / "release-source.json", encode(record))
    (runtime / "current").symlink_to("releases/" + record["version"])
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    configuration.provision(Layout.local(runtime), (os.geteuid(), os.getegid()), configuration.LOCAL,
                            record, None, port, True)
    return record


def run(root: Path, supplied: Path, tools: Path, descriptor: dict, output: Path, *,
        fixtures: dict | None = None, selection: list[str] | None = None,
        retained_selection: list[str] | None = None,
        local_service_refusal_observation: bool = False) -> dict:
    require(os.name == "posix" and os.geteuid() != 0 and root.name.startswith("test-"),
            "explicit-unprivileged-test-workspace-required")
    require(type(local_service_refusal_observation) is bool and (not local_service_refusal_observation
            or fixtures is not None and "localService" in fixtures), "explicit-local-service-observation-required")
    require(not output.exists(), "new-source-node-report-required")
    output.mkdir(mode=0o700, parents=True)
    report = {"schemaVersion": "latent.dev.application-node-probe.v1", "language": descriptor["language"],
        "publisherAuthenticated": False, "cleanHost": False, "qualificationComplete": False,
        "passed": False, "cleanup": "unconfirmed", "phase": "source-runtime"}
    diagnostics = node_diagnostics.Capture()
    uncertain = False
    began = time.monotonic()
    deadline = began + 900
    report["maximumSeconds"] = 900
    state.atomic(root, "source-node-probe.json", report)
    try:
        report["runtime"] = stage_runtime(root, supplied)
        report["phase"] = "signed-test-profile"
        report["profile"] = node_test_profile.prepare(root, descriptor, consent=True,
                                                      admission="signed-fixture", tool_root=tools, fixtures=fixtures,
            **({"local_service_refusal_observation": True} if local_service_refusal_observation else {}))
        report["phase"] = "node-start"
        report["startup"] = service.start(root, supplied / "helper.pyz")
        report["phase"] = "publish-deploy"
        helper.deploy(root, deadline=deadline)
        report["phase"] = "common-scenarios"
        report["tests"] = node_scenarios.run(root, {"environment": "node", "selection": selection or []}, deadline=deadline,
                                             diagnostic_observer=diagnostics.observer("common-scenarios"))
        state.atomic(output, "node-tests.json", report["tests"])
        report["scenarioDiagnostics"] = failed_diagnostics(root, report["tests"], deadline)
        if local_service_refusal_observation:
            from tools.dev_workflow import local_service_refusals
            try:
                retained_logs = service.request(root, "logs", timeout=2)
                report["localServiceRefusals"] = local_service_refusals.observe(retained_logs.get("logs"), report["tests"])
            except Exception:
                # Diagnostic absence must not replace the original scenario failure.
                report["localServiceRefusals"] = {"state": "unavailable", "reason": "owned-node-logs-unavailable"}

        require(report["tests"]["passed"], "source-node-application-scenarios-failed")
        selected = state.load(root, "last-deployment.json")
        report["phase"] = "retained-restart"
        down = service.request(root, "down", timeout=20)
        require(down["state"] == "stopped" and down.get("reaped") is True and down.get("cleanShutdown") is True,
                "source-node-clean-shutdown-required")
        report["shutdownBeforeRestart"] = down
        service.start(root, supplied / "helper.pyz")
        report["retained"] = node_scenarios.run(root, {"environment": "node", "selection":
                                                retained_selection or [report["tests"]["selection"][0]]},
                                                deadline=deadline, diagnostic_observer=diagnostics.observer("retained-restart"))
        report["retainedDiagnostics"] = failed_diagnostics(root, report["retained"], deadline)
        require(report["retained"]["passed"] and state.load(root, "last-deployment.json") == selected,
                "source-node-retained-invocation-must-not-redeploy")
        report["retainedDeployment"] = selected
        require(time.monotonic() < deadline, "source-node-probe-deadline")
        report.update(passed=True, phase="complete")
    except BaseException as error:
        uncertain = isinstance(error, DevError) and error.uncertain
        report["failure"] = error.code if isinstance(error, DevError) else type(error).__name__
        raise
    finally:
        try:
            if (root / "lifecycle.json").exists():
                try:
                    down = service.request(root, "down", timeout=20)
                except (FileNotFoundError, ConnectionRefusedError):
                    down = service.disconnected(root)
                require(down["state"] == "stopped" and down.get("reaped") is True,
                        "source-node-owned-cleanup-unconfirmed")
                report["shutdown"] = down
            pending = state.load(root, "operations.json")["pending"] if (root / "operations.json").exists() else None
            from tools.dev_workflow.local_service_fixture import pending_operation
            dependency_pending = pending_operation(root)
            if (root / "local-service-build.json").exists():
                report["pendingDependencyOperation"] = dependency_pending
            report["pendingOperation"] = {key: pending[key] for key in ("kind", "id", "requestDigest")} if pending else None
            if pending and (root / "last-operation-observation.json").exists():
                observation = state.load(root, "last-operation-observation.json")
                if observation["id"] == pending["id"] and observation["kind"] == pending["kind"]:
                    report["operationObservation"] = observation
            if (uncertain or pending or dependency_pending
                    or diagnostics.snapshot()["invocationClientCleanup"] == "unconfirmed"
                    or report.get("tests", {}).get("cleanup") == "client-cleanup-unconfirmed-node-retained"):
                report.update(passed=False, cleanup="unconfirmed-private-workspace-retained")
            else:
                report["cleanup"] = "owned-node-and-client-processes-reaped"
        except BaseException as error:
            report.update(passed=False, cleanup="unconfirmed-private-workspace-retained",
                          cleanupFailure=error.code if isinstance(error, DevError) else type(error).__name__)
        report["diagnostics"] = diagnostics.snapshot()
        report["processCleanup"] = node_diagnostics.process_cleanup(report.get("shutdown"), report["diagnostics"])
        report["seconds"] = round(time.monotonic() - began, 3)
        state.atomic(root, "source-node-probe.json", report)
        state.atomic(output, "probe.json", report)
    require(report["passed"], "source-node-probe-cleanup-unconfirmed")
    return report
