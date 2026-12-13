"""Read the installed socket programmes' own build, grant, peer and retirement observations."""
import re

from tools import sdk_network_residency as residency
from tools.sdk_resolution_cost import selected_files

DIGEST = re.compile(r'sha256:[0-9a-f]{64}')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(value):
    require(isinstance(value, str) and DIGEST.fullmatch(value), 'missing original SHA-256 identity')
    return value


def zero(value):
    return (type(value) is int and value == 0) or value == '0'


def by_case(rows):
    require(isinstance(rows, list) and 0 < len(rows) <= 256, 'missing or excessive signed cases')
    indexed = {row['case']: row for row in rows}
    require(len(indexed) == len(rows), 'duplicate signed case')
    return indexed


def observation(component, rows, granted, denied, cleanup):
    require(granted in rows and denied in rows and cleanup is True, 'incomplete signed socket programme')
    return {'componentDigest': digest(component), 'signedCaseCount': len(rows),
            'permittedCase': granted, 'deniedCase': denied, 'cleanShutdown': cleanup, 'releasePreparation': None}


def counter(value):
    if type(value) is str and re.fullmatch(r'0|[1-9][0-9]{0,19}', value):
        value = int(value)
    require(type(value) is int and 0 <= value < 2**64, 'missing or invalid invocation counter')
    return value


def invocation_costs(rows, granted, denied, fresh, *, memory_field='peakMemoryBytes'):
    result = {}
    for case, contacts in ((granted, 1), (denied, 0), (fresh, 1)):
        source = rows[case].get('consumption', rows[case])
        cpu = counter(source.get('cpuFuel'))
        memory = counter(source.get(memory_field))
        requests = counter(source.get('outboundRequests'))
        require(requests == contacts and (not contacts or cpu > 0 and memory > 0),
                'invocation costs do not match the admitted peer case')
        result[case] = {'cpuFuel': cpu, 'peakGuestBytes': memory, 'outboundRequests': requests,
                        'wallTimeMicros': counter(source['wallTimeMicros']) if 'wallTimeMicros' in source else None}
    return result


def source_resolution(read, directory, result, language, component, lock=None):
    if 'sourceResolution' not in result:
        return None
    measured = result['sourceResolution']
    require(isinstance(measured, dict) and measured['language'] == language and measured['componentDigest'] == component,
            'resolution belongs to another component or language')
    identity = digest(measured['lockDigest'])
    require(lock is None or identity == lock, 'resolution differs from the original reviewed dependency lock')
    digest(measured['inputIdentity'])
    original = read(directory + '/application-dependencies.json', digest(measured['captureReceiptDigest']))
    require(original['language'] == language and original['lockDigest'] == identity
            and original['inputIdentity'] == measured['inputIdentity'], 'different assembled dependency graph')
    fields = ('elapsedNanos', 'lockBytes', 'artifacts', 'fileEntries', 'uniqueFiles', 'selectedFileBytes', 'uniqueFileBytes')
    values = {key: counter(measured[key]) for key in fields}
    require(values['lockBytes'] > 0 and all(values[k] == v for k, v in selected_files(original['artifacts']).items()),
            'resolution totals differ from the selected input files')
    return {**values, 'lockDigest': identity, 'inputIdentity': measured['inputIdentity'],
            'captureReceiptDigest': measured['captureReceiptDigest']}


def build_costs(component_bytes, seconds):
    if component_bytes is not None:
        require(type(component_bytes) is int and 0 < component_bytes < 2**64, 'invalid component byte count')
    if seconds is not None:
        require(type(seconds) in (int, float) and 0 <= seconds < 2**64, 'invalid measured build duration')
    return {'componentBytes': component_bytes, 'authoringSeconds': seconds}


def build(read, directory, component, component_bytes=None, *, read_observation=False, legacy_size=False):
    finished = read(directory + '/BUILD-COMPLETE.json')
    require(finished['packageAssembled'] is True and finished['componentDigest'] == component,
            'signed component differs from the original assembled build')
    identity = digest(finished['observationDigest'])
    if read_observation:
        source = read(directory + '/build-observation.json', identity)
        require(source['componentDigest'] == component, 'authoring observation describes another component')
        component_bytes = source['componentSize']
    require(component_bytes is not None or legacy_size, 'missing component byte count')
    require(finished['buildSeconds'] is not None, 'missing measured build duration')
    return {'buildObservation': identity, 'buildCosts': build_costs(component_bytes, finished['buildSeconds'])}


def preparation(read, directory, component, *, publication=None, receipt=None):
    name = 'examples-preparation.json'
    if receipt is not None:
        require(receipt['path'] == name, 'unexpected release preparation record')
    source = read(directory + '/' + name, digest(receipt['sha256']) if receipt is not None else None)
    prepared = source['response']
    selected = source['publication']
    generation = source['lifecycleGeneration']
    require(source['tenant'] == 'examples' and source['componentDigest'] == component
            and isinstance(selected, str) and re.fullmatch(r'publication:sha256:[0-9a-f]{64}', selected)
            and (publication is None or publication == selected) and counter(generation) > 0
            and prepared['category'] == 'success' and prepared['command'] == 'release prepare'
            and prepared['outcomeKnown'] is True
            and prepared['data'] == {'publication': {'id': selected, 'tenant': 'examples'},
                                     'componentDigest': component, 'lifecycleGeneration': generation,
                                     'prepared': True, 'executionAuthorized': False}
            and prepared['data']['prepared'] is True and prepared['data']['executionAuthorized'] is False,
            'release preparation differs from the signed component, publication or lifecycle generation')
    return {'publication': selected, 'lifecycleGeneration': generation, 'elapsedNanos': counter(source['elapsedNanos'])}


def c(read):
    result = read('c-hiredis/qualification.json')
    require(result['status'] == 'passed' and len(result['libraries']) == 2, 'missing hiredis builds')
    observations = []
    for index, library in enumerate(result['libraries']):
        signed = library['signed']
        rows = by_case(signed['cases'])
        granted, denied = rows['echo'], rows['alternate']
        require(signed['status'] == 'passed' and zero(signed['alternateContacts'])
                and granted['peer']['command'] == 'ECHO' and granted['peer']['reply'] is True
                and granted['consumption']['outboundRequests'] == 1 and denied['peer'] is None
                and zero(denied['consumption']['outboundRequests']) and bool(rows['fresh']['peer'])
                and all(zero(v['streamOwners']) and zero(v['quarantined']) for v in rows.values()),
                'hiredis peer, grant or retirement observations differ')
        component = signed['component']['sha256']
        observations.append({**observation(component, rows, 'echo', 'alternate', signed['cleanShutdown']),
                             'invocationCosts': invocation_costs(rows, 'echo', 'alternate', 'fresh'),
                             'nodeResidency': residency.client('echo', granted, signed.get('nodeExecutable')),
                             **build(read, f'c-hiredis/client-{index}/authoring', component, signed['component']['bytes']),
                             'releasePreparation': preparation(read, f'c-hiredis/client-{index}/node', component,
                                                               publication=signed['publication'], receipt=signed['preparation']),
                             'sourceResolution': source_resolution(read, f'c-hiredis/client-{index}/authoring',
                                                                   library['captured'], 'c', component, library['captured']['lockDigest']),
                             'coordinate': library['captured']['coordinate'], 'clientVersion': library['release']['version'],
                             'upstreamSource': digest(library['release']['archive']),
                             'captureDigest': digest(library['captured']['lockDigest'])})
    return observations


def rust_socket_profile(composition, signed, rows, *, encrypted=False):
    profile = composition['profile']
    prefix = 'rust-wasi-p2-tcp-wall-entropy' if encrypted else 'rust-wasi-p2-tcp'
    require(composition['target'] == 'wasm32-wasip2' and profile in
            (prefix + '-v1', prefix + '-timers-v1'), 'unexpected SMTP socket profile')
    if profile == prefix + '-v1':
        require('no-timer-grant' not in rows and 'waitForCeiling' not in signed,
                'socket profile without timers cannot report timer checks')
        return {'runtimeProfile': profile}
    denied = rows.get('no-timer-grant', {})
    ceiling = signed.get('waitForCeiling')
    expected = {'operations': 1, 'inputBytes': 0, 'outputBytes': 128, 'wallTimeMillis': 5000}
    require(ceiling == expected and all(type(value) is int for value in ceiling.values())
            and denied.get('error') == 'permission-denied' and denied['peer'] is None
            and zero(denied['outboundRequests']), 'timer authority or pre-contact refusal differs')
    return {'runtimeProfile': profile, 'waitForCeiling': ceiling, 'missingTimerGrant': denied['error']}


def greeting_samples(row, size, executable):
    raw = row.get('nodeProcessTree', {})
    prefix = raw.get('parserPrefix')
    require(raw.get('peerAccepted') is True and isinstance(prefix, dict) and set(prefix) == {'before', 'after'},
            'missing held greeting observations')
    for sample in prefix.values():
        require(sample['deliveredBytes'] == size - 1 and zero(sample['writtenBytes']),
                'unexpected greeting prefix or early command')
        residency.checked_memory(sample['sessionMemory'], 'held greeting session memory')
    tree = residency.client(row['case'], row, executable)
    require(tree and tree.get('runtimeCost'), 'missing held greeting runtime')
    return {'prefix': prefix, 'nodeResidency': tree}


def lettre_parser(result):
    if 'parser' not in result and 'parserCases' not in result['stock']:
        return {}
    from tools.embedded_resource_fixture import EXPECTED
    signed = result['parser']
    native = by_case(result['stock']['parserCases'])
    rows = by_case(signed['cases'])
    profile = signed['parserProfile']
    require(signed['component'] == result['signed']['component'] and signed['cleanShutdown']
            and signed['allowedContacts'] == 5 and zero(signed['alternateContacts'])
            and profile == {'transferBytes': 131072, 'grantBytesPerDirection': 262144, 'operations': 128},
            'lettre parser profile or component mismatch')
    expected = {'exact-limit': (100000, None), 'overlong-line': (100000, 'SMTP response too large'),
                'aggregate-limit': (100000, 'SMTP response too large'),
                'unterminated': (16401, 'incomplete response'), 'fresh-delivery': (27, None)}
    require(list(native) == [name for name in rows if name in expected] == list(expected),
            'lettre parser order')
    costs = {}
    foreign = {}
    samples = {}
    measured = signed.get('greetingPrefixSamples', False)
    require(type(measured) is bool, 'lettre parser measurement marker')
    for name, (size, error) in expected.items():
        row = rows[name]
        peer = row['peer']
        expected_value = {'err': 'response error: ' + error} if error else {'ok': '250'}
        require(peer == native[name]['peer'] and peer['greetingBytes'] == size
                and peer['confirmed'] is (error is None) and peer['deliveries'] == int(error is None)
                and row['value'] == [native[name]['value']] == [expected_value]
                and row['outboundRequests'] == 1 and zero(row['finalOwners']) and zero(row['quarantined'])
                and row['cpuFuel'] > 0 and row['peakMemoryBytes'] > 0, 'lettre parser result or ownership')
        if error:
            require(peer['commands'] == [], 'SMTP command after failed greeting')
            foreign['after-' + name] = EXPECTED['rust']['text']
        costs[name] = {key: row[key] for key in ('cpuFuel', 'peakMemoryBytes', 'wallTimeMicros')}
        if measured:
            samples[name] = greeting_samples(row, size, signed['nodeExecutable'])
        else:
            require('parserPrefix' not in row.get('nodeProcessTree', {}), 'unmarked greeting observations')
    foreign['after-stream-revocation'] = EXPECTED['rust']['binary']
    return {'responseLimits': {'profile': profile, 'invocationCosts': costs,
                               **({'greetingSamples': samples} if measured else {
                                   'nodeResidency': residency.client('exact-limit', rows['exact-limit'],
                                                                     signed['nodeExecutable'])}),
                               'foreignRecovery': resource_recovery(signed, foreign, set())}}


def rust(read):
    observations = []
    for name in ('first', 'renamed'):
        base = 'rust-wasi-smtp/' + name
        result = read(base + '/result.json')
        signed = result['signed']
        rows = by_case(signed['cases'])
        granted, denied = rows['accepted'], rows['alternate-port']
        require(signed['status'] == 'passed' and zero(signed['alternateContacts'])
                and granted['peer']['confirmed'] is True and granted['peer']['deliveries'] == 1
                and granted['outboundRequests'] == 1 and denied['peer'] is None
                and zero(denied['outboundRequests']) and rows['fresh-delivery']['peer']['confirmed'] is True
                and all(zero(v['finalOwners']) and zero(v['quarantined']) for v in rows.values()),
                'lettre peer, grant or retirement observations differ')
        component = signed['component']['sha256']
        composition = read(base + '/authoring/rust-wasi-socket-composition.json', result['composition']['sha256'])
        observations.append({**observation(component, rows, 'accepted', 'alternate-port', signed['cleanShutdown']),
                             **rust_socket_profile(composition, signed, rows),
                             **lettre_parser(result),
                             **rust_recovery(signed),
                             'invocationCosts': invocation_costs(rows, 'accepted', 'alternate-port', 'fresh-delivery'),
                             'nodeResidency': residency.client('accepted', granted, signed.get('nodeExecutable')),
                             **build(read, base + '/authoring', component, signed['component']['bytes']),
                             'releasePreparation': preparation(read, base + '/signed', component, receipt=signed['preparation']),
                             'sourceResolution': source_resolution(read, base + '/authoring', result['library'], 'rust',
                                                                   component, result['library']['candidateDigest']),
                             'coordinate': result['library']['package'],
                             'clientVersion': result['library']['registry']['lettre'][0],
                             'captureDigest': digest(result['library']['candidateDigest'])})
    return observations


def go_lifecycle(read, variant, signed):
    if 'lifecycleDigest' not in variant:
        return {}
    lifecycle = read('outside/lifecycle-signed/result.json', variant['lifecycleDigest'])
    commands = {}
    if 'packagedOperator' in signed or 'packagedOperator' in lifecycle:
        expected = ['prepare', 'grant', 'inspect']
        current = 'currentPlanEpochs' in lifecycle
        refusals = 'planRefusals' in lifecycle
        if current:
            require(lifecycle['currentPlanEpochs'] == ['1', '2'], 'Go operator current epochs')
            commands['currentPlanEpochs'] = lifecycle['currentPlanEpochs']
            expected.append('inspect')
        expected.extend(['prepare-rotation', 'inspect'])
        if refusals:
            reasons = lifecycle['planRefusals']
            require(current and isinstance(reasons, dict) and set(reasons) == {'reloaded', 'adopted'}
                    and reasons['reloaded'] in ('stream-operator-plan-provider-changed',
                                                'stream-operator-plan-revision-changed',
                                                'stream-operator-plan-unavailable')
                    and reasons['adopted'] == 'stream-operator-no-owned-plan', 'Go operator stale plan')
            commands['planRefusals'] = reasons
            expected.extend(['inspect', 'adopt', 'inspect'])
        else:
            expected.append('adopt')
        expected.extend(['grant', 'inspect', 'inspect'])
        if current:
            expected.append('inspect')
        expected.append('revoke')
        require(lifecycle.get('packagedOperator') == signed.get('packagedOperator')
                and lifecycle.get('operatorCommands') == expected, 'Go operator rotation sequence')
        commands['operatorCommands'] = expected
    rotation, restart = lifecycle['rotation'], lifecycle['restart']
    if commands or 'tenantInspection' in rotation:
        scope = rotation.get('tenantInspection')
        require(type(scope) is dict and {k: v for k, v in scope.items() if k != 'sessionMemory'}
                == {'scope': 'tenant', 'nodeUsage': None, 'occupied': 1, 'roots': 1}
                and type(scope['occupied']) is type(scope['roots']) is int, 'Go held tenant inspection')
        if 'sessionMemory' in scope:
            residency.checked_memory(scope['sessionMemory'], 'Go held tenant memory')
        commands['tenantInspection'] = scope
    stopped = restart['shutdown']
    if 'capacity' in restart:
        counts = restart['capacity']
        slots = int(counts['stream_connection_limit'])
        require(slots > 0 and int(counts['streamAvailableConnectionSlots']) == slots
                and all(int(counts[field]) == 0 for field in ('stream_occupied_slots', 'stream_pending_operations',
                    'stream_owners', 'stream_connections', 'runtime_roots', 'streamQuarantinedConnections',
                    'unavailableCount')), 'Go restart capacity')
        commands['restoredConnectionSlots'] = slots
        if 'idleObservations' in restart:
            samples = restart['idleObservations']
            require(type(samples) is int and 1 <= samples <= 16
                    and counts['stream_configuration_epoch'] == restart['restoredEpoch']
                    and all(counts[field] == '0' for field in ('stream_stopped', 'stream_retained_chunks',
                        'stream_retired_slots', 'stream_retired_generations', 'streamWaitingReads',
                        'stream_live_accepted_write_bytes', 'stream_live_delivered_read_bytes')),
                    'Go idle observation at the restored epoch')
            commands['idleObservations'] = samples
    rows = by_case(lifecycle['cases'])
    # Startup descriptors serialize uint64 as decimal text. The rotation
    # control reports numeric epochs. Compare only canonical representations.
    restored = restart['restoredEpoch']
    require(lifecycle['status'] == 'passed' and lifecycle['componentDigest'] == signed['componentDigest']
            and lifecycle['nativeBinaries'] == signed['nativeBinaries']
            and lifecycle['cleanShutdown'] is True and lifecycle['deploymentDeleted'] is True
            and zero(lifecycle['streamOwners']) and zero(lifecycle['quarantinedConnections'])
            and type(rotation['sourceEpoch']) is int and rotation['sourceEpoch'] == 1
            and type(rotation['replacementEpoch']) is int and rotation['replacementEpoch'] == 2
            and (restored == '2' or (type(restored) is int and restored == 2))
            and restart['nodeProcess'] != restart['newProcess'] and stopped['reaped'] is True and stopped['clean'] is True
            and stopped['zeroOwners'] and all(zero(count) for count in stopped['zeroOwners'].values()),
            'Go SMTP lifecycle changed component, generation or retirement')
    events = [rotation, restart]
    revoked = {}
    if 'revocation' in lifecycle:
        event = lifecycle['revocation']
        require(event['activation'] == 'smtp-revoked-while-connected'
                and event['value'] == ['published-smtp-error'] and event['errorCode'] is None
                and zero(event['exitCode']) and int(event['consumption']['outboundRequests']) == 1
                and zero(event['heldGreetingBytes']), 'Go SMTP revocation did not interrupt the original call')
        events.append(event)
        revoked = {'revokedRead': event['readAudit']}
    for event in events:
        require(event['peerContacts'] == [1, 0] and event['originalPeerEof'] is True
                and event['observedOwners'] > 0 and event['observedConnections'] == 1
                and event['observedPendingOperations'] == 1 and event['pendingRuntime']['roots'] == 1
                and event['readAudit']['reason'] in ('mutation-uncertain', 'not-started'),
                'Go SMTP lifecycle requires a pending read and original audit outcome')
    for case in ('stale-generation', 'adopted-without-grant', 'revoked'):
        require(rows[case]['peerContacts'] == [0, 0] and rows[case]['errorCode'] == 'permission-denied',
                'Go SMTP stale authority dispatched')
    for case in ('new-generation', 'fresh-after-restart'):
        require(rows[case]['peerContacts'] == [1, 0] and rows[case]['value'] == ['published-smtp-plain'],
                'Go SMTP recovery failed')
    return {'providerLifecycle': {'restoredEpoch': rotation['replacementEpoch'], 'shutdown': stopped,
            'rotationRead': rotation['readAudit'], 'interruptedRead': restart['readAudit'],
            'pendingRuntime': restart['pendingRuntime'], 'freshContacts': rows['fresh-after-restart']['peerContacts'],
            **commands, **revoked}}


def recovery_stacks(rows):
    if not any('guardedStacks' in row for row in rows.values()):
        return {}
    observed = {}
    for phase, row in rows.items():
        sample = row.get('guardedStacks')
        require(isinstance(sample, dict), 'incomplete recovery stack series')
        values = {key: counter(sample.get(key)) for key in ('mappings', 'mappedBytes', 'unmaps', 'unmappedBytes')}
        require(values['mappings'] == values['unmaps'] and values['mappedBytes'] == values['unmappedBytes']
                and bool(values['mappings']) == bool(values['mappedBytes']), 'unreleased recovery stack')
        observed[phase] = values
    return {'guardedStacks': observed}


def resource_recovery(signed, expected, grants):
    recovery = signed['foreignRecovery']
    component = digest(recovery['component'])
    rows = by_case(recovery['cases'])
    require(signed['status'] == 'passed' and signed['cleanShutdown'] is True
            and component != digest(signed['component']['sha256']) and recovery['cellCapacity'] == 1
            and recovery['publication'] != signed.get('publication') and list(rows) == list(expected)
            and len(recovery['grants']) == len(grants)
            and {grant['capability'] for grant in recovery['grants']} == grants,
            'foreign resource identity, authority or order differs')
    cleanup = {}
    for phase, value in expected.items():
        row = rows[phase]
        pin = row['resolvedRevision']
        require(pin['publicationId'] == recovery['publication'] and pin['releaseDigest'] == component
                and all(zero(row[key]) for key in ('contacts', 'activeCells', 'queuedCalls', 'streamOwners',
                                                   'quarantinedConnections'))
                and zero(row['consumption']['outboundRequests']), 'foreign resource dispatch or ownership')
        if value is None:
            require(row['exitCode'] == 4 and row['terminalState'] == 'guest_trap', 'foreign resource trap')
        else:
            require(row['exitCode'] == 0 and row['category'] == 'success' and row['value'] == [{'ok': value}],
                    'foreign resource value')
        if 'storeCleanupReports' in row:
            sample = row['storeCleanupReports']
            require(zero(sample['quarantine']) and counter(sample['reuse']) in ((1,) if grants else (0, 1)),
                    'foreign resource Store cleanup')
            cleanup[phase] = sample
    require(not cleanup or len(cleanup) == len(rows), 'incomplete foreign Store observations')
    return {'componentDigest': component, 'cases': list(rows), 'cellCapacity': 1, 'foreignContacts': 0,
            **({'storeCleanupReports': cleanup} if cleanup else {}), **recovery_stacks(rows)}


def rust_recovery(signed, *, encrypted=False):
    if 'foreignRecovery' not in signed:
        return {}
    from tools.embedded_resource_fixture import EXPECTED
    values = EXPECTED['rust']
    expected = {'after-certificate-refusal': values['independent']} if encrypted else {}
    if encrypted and 'issuerDigests' in signed:
        expected['after-root-refusal'] = values['independent']
    expected.update({'after-lost-final-reply': values['text'], 'trap-before-fresh-delivery': None,
                     'after-stream-revocation': values['binary']})
    return {'foreignRecovery': resource_recovery(signed, expected, set())}


def curl_recovery(reports):
    path = 'c-libcurl-authority/qualification.json'
    if path not in reports.members:
        return {}
    signed = reports.read(path)
    if 'foreignRecovery' not in signed:
        return {}
    expected = {'foreign-after-cancelled-post': 'fresh:1', 'foreign-resource-trap': None,
                'foreign-after-request-revocation': 'binary:00ff4180', 'foreign-after-copy-8mib': 'fresh:1',
                'foreign-after-copy-18mib': 'fresh:1', 'foreign-after-receive-refusal': 'fresh:1',
                'foreign-after-pending-error-root': 'fresh:1', 'foreign-after-stream-revocation': 'binary:00ff4180'}
    grants = {'latent:runtime/activation@0.1.0', 'latent:runtime-native/threads@0.1.0'}
    return {'libcurlRecovery': {'clientDigest': digest(signed['component']['sha256']),
                                'foreignRecovery': resource_recovery(signed, expected, grants)}}


def refused_identity_audit(journal):
    """Correlate the single rejected handshake, including its last possible write."""
    events = journal['events']
    require(8 <= len(events) <= 256 and len(events) % 2 == 0, 'Go identity audit length')
    attempts, outcomes = events[::2], events[1::2]
    operations = [event['operation'] for event in attempts]
    require(operations[0] == 'connect' and operations[-1] == 'close'
            and set(operations[1:-1]) == {'read', 'write'}, 'Go identity stream lifetime')
    last = 0
    unknown = None
    for index, (attempt, outcome) in enumerate(zip(attempts, outcomes, strict=True)):
        require(attempt['kind'] == 'attempt' and outcome['kind'] == 'outcome'
                and attempt['sequence'] == outcome['attemptSequence']
                and attempt['operation'] == outcome['operation']
                and last < int(attempt['sequence']) < int(outcome['sequence']), 'Go identity audit correlation')
        last = int(outcome['sequence'])
        pair = outcome['result'], outcome['reason']
        if pair == ('AUDIT_OPERATION_RESULT_COMMITTED', 'committed'):
            continue
        require(index == len(attempts) - 2 and attempt['operation'] == 'write'
                and pair == ('AUDIT_OPERATION_RESULT_UNKNOWN', 'mutation-uncertain'),
                'Go identity unexpected audit outcome')
        unknown = attempt['sequence']
    count = int(unknown is not None)
    require(journal['scopeUnknownOutcomes'] == count, 'Go identity unattributed uncertainty')
    return {'unknownOutcomes': count, 'uncertainWriteSequence': unknown,
            'attempts': len(attempts), 'closeSequence': outcomes[-1]['sequence']}


def go_recovery(signed):
    if 'foreignRecovery' not in signed:
        return {}
    recovery = signed['foreignRecovery']
    component = digest(recovery['component'])
    rows = by_case(recovery['cases'])
    order = ['after-missing-grant', 'after-http-only', 'after-alternate', 'after-recipient-refusal',
             'after-lost-reply', 'trap-after-lost-reply', 'after-trap', 'after-revocation']
    if 'guestClientAuthentication' in signed:
        order = ['after-missing-grant', 'after-http-only', 'after-ungranted-identity', 'after-ungranted-port',
                 'after-retired-identity', 'trap-after-retired-identity', 'after-trap',
                 'after-superseded-grant', 'after-revocation']
    elif 'guestTrustRotation' in signed:
        order.insert(-1, 'after-retired-root')
    require(list(rows) == order and recovery['cellCapacity'] == 1 and recovery['withoutActivation'] == 'permission-denied'
            and component != signed['componentDigest'] and recovery['publication'] != signed['publication']
            and len(recovery['grants']) == 5 and {grant['capability'] for grant in recovery['grants']} == {
                'latent:runtime/activation@0.1.0', 'latent:clock/monotonic@0.1.0', 'latent:clock/wall@0.1.0',
                'latent:log/log@0.1.0', 'latent:random/random@0.1.0'}, 'Go SMTP recovery isolation')
    for phase, row in rows.items():
        mode = 'clear' if phase == 'after-recipient-refusal' else 'fresh'
        require(row['resolvedRevision']['releaseDigest'] == component
                and row['resolvedRevision']['publicationId'] == recovery['publication']
                and all(zero(row[key]) for key in ('contacts', 'activeCells', 'queuedCalls', 'streamOwners',
                                                   'quarantinedConnections'))
                and zero(row['consumption']['outboundRequests'])
                and row['storeCleanupReports'] == {'reuse': 1, 'quarantine': 0}, 'Go SMTP recovery retirement')
        if phase in ('trap-after-lost-reply', 'trap-after-retired-identity'):
            require(row['exitCode'] == 4 and row['terminalState'] == 'guest_trap', 'Go SMTP recovery trap')
        else:
            require(row['exitCode'] == 0 and row['category'] == 'success'
                    and row['value'] == [{'ok': 'resource-go|' + mode + '=00ff80410d0a|empty=0|fresh=1'}],
                    'Go SMTP fresh tenant lost its resource')
    return {'foreignRecovery': {'componentDigest': component, 'resourceLock': digest(recovery['resourceLock']),
            'cases': order, 'reusedStores': len(rows), 'foreignContacts': 0, 'cellCapacity': 1,
            **recovery_stacks(rows)}}


def installed_preparation(read, directory, signed, component):
    if 'preparation' not in signed:
        return None
    return preparation(read, directory, component, publication=signed['publication'], receipt=signed['preparation'])


def go(read, *, checkout=None):
    summary = read('outside/result.json')
    require(summary['status'] == 'passed', 'outside Go SMTP qualification failed')
    observations = []
    for name in ('original', 'renamed'):
        signed = read('outside/' + name + '-signed/result.json')
        operator = {}
        if 'packagedOperator' in signed:
            frontend = signed['packagedOperator']
            commands = signed['operatorCommands']
            require(frontend['source'] == checkout and frontend['target'] == 'linux-x86_64'
                    and type(frontend['fileCount']) is int and frontend['fileCount'] > 0
                    and commands == ['prepare', 'grant', 'inspect', 'revoke'], 'Go operator package or commands')
            operator['packagedOperator'] = {'build': digest(frontend['build']), 'source': checkout,
                                            'executable': digest(frontend['executable']), 'commands': commands}
        rows = by_case(signed['cases'])
        granted, denied = rows['delivery-accepted'], rows['alternate']
        component = signed['componentDigest']
        compiler = signed['compile']
        require(signed['status'] == 'passed' and zero(signed['alternateConnections'])
                and zero(signed['streamOwners']) and zero(signed['quarantinedConnections'])
                and granted['peerContacts'] == [1, 0] and denied['peerContacts'] == [0, 0]
                and granted['consumption']['outboundRequests'] == 1 and zero(denied['consumption']['outboundRequests'])
                and rows['delivery-fresh']['peerContacts'] == [1, 0] and signed['deploymentDeleted'] is True
                and compiler['authoringPackageAssembled'] is True and compiler['componentDigest'] == component
                and summary['variants'][name]['component'] == component
                and signed['componentBytes'] is not None and summary['variants'][name]['componentBytes'] == signed['componentBytes']
                and summary['variants'][name]['authoringObservationDigest'] == compiler['authoringObservationDigest'],
                'Go SMTP build, peer, grant or retirement observations differ')
        observations.append({**observation(component, rows, 'delivery-accepted', 'alternate', signed['cleanShutdown']),
                             **operator,
                             **go_lifecycle(read, summary['variants'][name], signed),
                             **go_recovery(signed),
                             'releasePreparation': installed_preparation(read, f'outside/{name}-signed', signed, component),
                             'invocationCosts': invocation_costs(rows, 'delivery-accepted', 'alternate', 'delivery-fresh'),
                             'nodeResidency': residency.client('delivery-accepted', granted, signed.get('nativeBinaries', {}).get('latentd')),
                             'buildObservation': digest(compiler['authoringObservationDigest']),
                             'buildCosts': build_costs(signed['componentBytes'], compiler.get('authoringBuildSeconds')),
                             'sourceResolution': source_resolution(read, 'outside/' + name + '/authoring', compiler, 'go',
                                                                   component, compiler['dependencyClosure']['lockDigest']),
                             'coordinate': summary['variants'][name]['library']['module'],
                             'sourceDigest': digest(compiler['sourceDigest'])})
    require(observations[0].get('packagedOperator') == observations[1].get('packagedOperator'),
            'different Go operator packages')
    return observations


def java(read):
    signed = read('node/mail/result.json')
    rows = by_case(signed['cases'])
    granted, denied = rows['mail-echo'], rows['mail-denied']
    require(signed['status'] == 'passed' and zero(signed['alternateContacts'])
            and 'connected' in granted['peerEvents'] and 'mail-echo-eof' in granted['peerEvents']
            and granted['consumption']['outboundRequests'] == 1 and denied['peerEvents'] == []
            and zero(denied['consumption']['outboundRequests']) and 'connected' in rows['mail-fresh']['peerEvents']
            and all(zero(v['streamQuarantinedConnections']) and all(zero(n) for n in v['idleCounters'].values())
                    for v in rows.values()), 'Angus peer, grant or retirement observations differ')
    component = signed['component']
    return [{**observation(component, rows, 'mail-echo', 'mail-denied', signed['cleanShutdown']),
             'invocationCosts': invocation_costs(rows, 'mail-echo', 'mail-denied', 'mail-fresh'),
             'nodeResidency': residency.java(rows, signed.get('native', {}).get('latentd')),
             **build(read, 'mail-authoring', component, signed['componentBytes']),
             'releasePreparation': preparation(read, 'node/mail', component, publication=signed['publication']),
             'sourceResolution': source_resolution(read, 'mail-authoring', signed, 'java', component),
             'profile': signed['profile']['profile'], 'sourceDigest': digest(signed['profile']['sourceDigest'])}]


def managed_socket_costs(read, original):
    managed = read('dotnet-managed-socket/qualification.json')
    component = digest(managed['component'])
    require(component != original['component'] and managed['nodeExecutable'] == original['nodeExecutable']
            and managed['runtimeProfile'] == 'dotnet-managed-tcp-v1' and managed['cleanShutdown'] is True
            and managed['missingGrant'] == managed['revokedGrant'] == 'permission-denied',
            'unexpected managed socket identity or grants')
    rows = by_case(managed['signed'])
    samples = []
    for key in ('flush-queued', 'flush-delayed'):
        row = rows[key]
        require(row['outboundRequests'] == 1 and zero(row['streamOwnersAfter']) and zero(row['quarantinedAfter']),
                'managed flush did not retire')
        sample = residency.client(key, row, managed['nodeExecutable'])
        cost = sample['runtimeCost']
        require(cost['pendingReservations']['native_owners'] > 0 and cost['pendingReservations']['tasks'] > 0
                and (key != 'flush-delayed' or cost['peakSums']['timers'] > 0), 'managed flush missing worker')
        samples.append(sample)
    journal = {}
    if 'journalCapacity' in managed:
        capacity = managed['journalCapacity']
        final = rows['fresh']['auditCounts']
        require(capacity in (4096, 8192) and 0 < counter(final['audit_retained_records']) <= capacity
                and zero(final['audit_unavailable_events']), 'managed audit unavailable at final connection')
        journal['finalAudit'] = {'capacity': capacity, 'retained': counter(final['audit_retained_records']),
                                 'droppedObservations': counter(final['audit_dropped_observations'])}
    return {'component': component, 'profile': managed['runtimeProfile'], 'samples': samples, **journal}


def dotnet(read):
    signed = read('dotnet-mailkit-host/qualification.json')
    rows = by_case(signed['signed'])
    granted, denied = rows['message-accepted'], rows['alternate']
    require(signed['missingGrant'] == signed['revokedGrant'] == 'permission-denied'
            and granted['peer']['contacts'] == 1 and granted['outboundRequests'] == 1
            and zero(denied['outboundRequests']) and denied.get('peer') is None and rows['fresh']['outboundRequests'] == 1
            and all(zero(v['streamOwnersAfter']) and zero(v['quarantinedAfter']) for v in rows.values()),
            'MailKit peer, grant or retirement observations differ')
    component = signed['component']
    original_preparation = None
    if 'preparation' in signed:
        original_preparation = preparation(read, 'dotnet-mailkit-host', component, publication=signed['publication'],
                                           receipt=signed['preparation'])
    return [{**observation(component, rows, 'message-accepted', 'alternate', signed['cleanShutdown']),
             'invocationCosts': invocation_costs(rows, 'message-accepted', 'alternate', 'fresh', memory_field='peakGuestBytes'),
             'nodeResidency': residency.client('message-accepted', granted, signed.get('nodeExecutable'), synchronous=True),
             **build(read, 'dotnet-mailkit-host/authoring', component, signed.get('componentBytes'),
                     legacy_size='componentBytes' not in signed and 'preparation' not in signed),
             'releasePreparation': original_preparation,
             'sourceResolution': source_resolution(read, 'dotnet-mailkit-host/authoring', signed, 'dotnet', component),
             'packageDigest': digest(signed['packages']['mailkit']['digest'])}]


def operator_recovery(signed, checkout):
    if 'packagedOperator' not in signed:
        return {}
    frontend = signed['packagedOperator']
    require(frontend['source'] == checkout and frontend['target'] == 'linux-x86_64'
            and type(frontend['fileCount']) is int and frontend['fileCount'] > 0,
            'packaged stream operator differs from checkout')
    capacity = signed['providerCapacity']
    commands = ['prepare', 'grant', 'inspect', 'revoke']
    require(capacity['operatorCommands'] == commands and signed['operatorCommands'] ==
            ['prepare', 'grant', 'inspect', 'adopt-client', 'inspect', 'revoke'],
            'missing stream operator handoff or cleanup')
    measurements = signed['resourceMeasurements']
    points = measurements['checkpoints']
    held = measurements['parkedInvocation']
    drain = capacity['drain']
    refusals = capacity['refusals']
    require([point['availableConnectionSlots'] for point in points] == [1, 1, 0, 1]
            and capacity['afterRecovery']['node'] == points[2]['node']
            and capacity['afterRecovery']['availableConnectionSlots'] == capacity['freshPeerContacts'] == 1
            and capacity['heldActivation'] == held['activation'] and capacity['executionCells'] == 2
            and capacity['maximumConnections'] == drain['maximumConnections'] == drain['peakOccupiedConnectionSlots'] == 1
            and drain['outcome'] == 'retirement-unconfirmed'
            and all(zero(drain[key]) for key in ('occupiedConnectionSlots', 'retiredConnectionSlots',
                                                 'availableConnectionSlots', 'quarantinedConnections')),
            'missing connection exhaustion and recovery on the same node')
    rounds = capacity['rounds']
    require(len(rounds) == len(refusals) == drain['connectionCapacityRefusals'] == 2
            and rounds[-1]['held'] == held and rounds[-1]['parked'] == points[2] and rounds[-1]['retired'] == points[3]
            and len({capacity['freshActivation'], *(row['activation'] for row in refusals),
                     *(row['held']['activation'] for row in rounds)}) == 5
            and all(row['held']['activation'] == refusal['heldActivation']
                    and row['held']['reachable'] is True and row['held']['peerContacts'] == 1
                    and row['parked']['node'] == row['retired']['node'] == points[2]['node']
                    and row['parked']['availableConnectionSlots'] == 0 and row['retired']['availableConnectionSlots'] == 1
                    for row, refusal in zip(rounds, refusals))
            and all(row['reachable'] is False and zero(row['peerContacts']) and zero(row['availableConnectionSlots'])
                    and zero(row['consumption']['outboundRequests']) and int(row['consumption']['cpuFuel']) > 0
                    for row in refusals), 'provider refusals differ from guest calls')
    pressure = signed['drain']
    denied = pressure['tenantRefusal']
    registry = pressure['control']['control']['stream']
    require(registry['maximumConnections'] == 2 and registry['maximumConnectionsPerTenant'] == 1
            and registry['tenantConnectionRefusals'] == registry['peakOccupiedConnectionSlots'] == 1
            and zero(registry['connectionCapacityRefusals']) and denied['availableConnectionSlots'] == 1
            and denied['activation'] != pressure['held']['activation'] and denied['reachable'] is False
            and zero(denied['peerContacts']) and zero(denied['consumption']['outboundRequests'])
            and int(denied['consumption']['cpuFuel']) > 0, 'tenant refusal differs from guest call')
    sessions = {}
    if 'tenantSessions' in pressure:
        expected = {
            'held': {'limit': 2, 'occupied': 1, 'brokerRefusals': 0},
            'retired': {'limit': 2, 'occupied': 0, 'brokerRefusals': 0},
        }
        if 'nodeLimit' in pressure['tenantSessions']['held']:
            expected['held'].update(nodeLimit=128, reusableNodeSlots=127)
            expected['retired'].update(nodeLimit=128, reusableNodeSlots=128)
        require(pressure['tenantSessions'] == expected, 'tenant session counts differ from provider pressure')
        sessions['tenantSessions'] = pressure['tenantSessions']
    return {'operatorRecovery': {**sessions, 'build': digest(frontend['build']), 'executable': digest(frontend['executable']),
                                 'tenantRefusals': registry['tenantConnectionRefusals'],
                                 'slotsAvailableAtTenantLimit': denied['availableConnectionSlots'],
                                 'source': checkout, 'commands': signed['operatorCommands'],
                                 'availableSlots': [point['availableConnectionSlots'] for point in points],
                                 'peakOccupied': drain['peakOccupiedConnectionSlots'], 'refusals': len(refusals),
                                 'freshPeerContacts': capacity['freshPeerContacts'], 'drain': drain['outcome']}}


def typescript(read, checkout=None):
    signed = read('result/result.json')
    rows = by_case(signed['cases'])
    granted, denied = rows['granted'], rows['alternate-port']
    require(signed['status'] == 'passed' and signed['sourcePackage'].startswith('is-port-reachable@')
            and granted['reachable'] is True and granted['peerContacts'] == 1
            and denied['reachable'] is False and zero(denied['peerContacts'])
            and signed['revoked'] == 'permission-denied' and zero(signed['streamOwners'])
            and zero(signed['quarantinedConnections']) and signed['deploymentDeleted'] is True
            and signed['drain']['restarted']['reachable'] is True and signed['drain']['restarted']['peerContacts'] == 1,
            'npm socket peer, grant or retirement observations differ')
    component = signed['componentDigest']
    restarted = signed['drain']['restarted']
    revision = restarted['resolvedRevision']
    require(revision['releaseDigest'] == component, 'restarted TypeScript invocation used another component')
    calls = {'after-restart': restarted}
    for case, expected in (('granted', True), ('alternate-port', False)):
        call = read('result/' + case + '.json')
        require(call['outcomeKnown'] is True and call['exitCode'] == 0 and call['result'] == [expected]
                and call['result'][0] is expected and call['resolvedRevision'] == revision,
                'TypeScript consumption belongs to a different invocation or revision')
        calls[case] = call
    return [{**observation(component, rows, 'granted', 'alternate-port', signed['cleanShutdown']),
             **operator_recovery(signed, checkout),
             'releasePreparation': installed_preparation(read, 'result', signed, component),
             'invocationCosts': invocation_costs(calls, 'granted', 'alternate-port', 'after-restart'),
             'nodeResidency': residency.typescript(signed.get('resourceMeasurements'), component,
                                                   signed.get('nativeBinaries', {}).get('latentd'),
                                                   signed.get('providerCapacity', {}).get('rounds')),
             **build(read, 'artifact', component, read_observation=True),
             'sourceResolution': source_resolution(read, 'artifact', signed, 'typescript', component), 'coordinate': signed['sourcePackage']}]
