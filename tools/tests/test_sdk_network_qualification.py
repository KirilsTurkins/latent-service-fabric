import io
import json
import unittest
from unittest.mock import patch
import warnings
import zipfile

from tools import sdk_network_cases as cases, sdk_network_qualification as qualification


class NetworkQualificationTests(unittest.TestCase):
    def test_shared_stream_host_requires_five_ordered_products(self):
        names = ('capsule_authoring', 'capsule_contracts', 'latent', 'latentd', 'package')
        def verify(files):
            output = io.BytesIO()
            with zipfile.ZipFile(output, 'w') as archive:
                archive.writestr('stream-host.sha256', ''.join('a' * 64 + '  ' + name + '\n' for name in files))
            with zipfile.ZipFile(output) as archive:
                return qualification.host_identity(qualification.Reports(archive))
        self.assertEqual(verify(names), dict.fromkeys(names, 'sha256:' + 'a' * 64))
        for invalid in (names[1:], names[::-1], (*names, 'extra'), (*names[:4], 'latentd')):
            with self.assertRaisesRegex(ValueError, 'shared stream host'):
                verify(invalid)

    def test_stream_shards_keep_their_own_job_and_match_the_installed_node(self):
        host = {'id': 100, 'html_url': '/native', 'conclusion': 'success'}
        def part(language, identity='node', observed='node'):
            return {'sharedHost': {'latentd': identity}, 'status': 'passed', 'jobUrl': '/' + language,
                    'languages': {language: [{'nodeResidency': {'node': {'executableSha256': observed}}}]},
                    'guestTls': {language: [{}]}}
        def verify(rust):
            with patch.object(qualification, 'completed_job', return_value=host), \
                    patch.object(qualification, 'api'), patch.object(qualification, 'source_checkout'), \
                    patch.object(qualification, 'inspect_clients', side_effect=[part('c'), rust]):
                return qualification.parallel_streams({'id': 1}, 'head', {}, {}, {}, True)
        report = verify(part('rust'))
        self.assertEqual(report['jobsByLanguage']['rust']['jobUrl'], '/rust')
        self.assertEqual(set(report['guestTls']), {'rust', 'c'})
        with self.assertRaisesRegex(ValueError, 'changed between clients'):
            verify(part('rust', identity='other'))
        with self.assertRaisesRegex(ValueError, 'observed stream node'):
            verify(part('rust', observed='other'))

    def test_parser_observations_require_the_last_byte_to_remain_at_the_peer(self):
        from tools.sdk_runtime_costs import SESSION_BYTES
        sample = dict(deliveredBytes=99999, writtenBytes=0, sessionMemory=dict.fromkeys(SESSION_BYTES, 0))
        pair = {'before': sample, 'after': dict(sample)}
        row = dict(case='exact-limit', nodeProcessTree=dict(peerAccepted=True, parserPrefix=pair))
        with patch.object(cases.residency, 'client', return_value={'runtimeCost': {'retired': 1}}):
            self.assertEqual(cases.greeting_samples(row, 100000, 'node')['prefix'], pair)
            for record, change in [(sample, {'writtenBytes': 1}), (pair['after'], {'deliveredBytes': 99998}),
                                   (sample['sessionMemory'], {'session_native_confirmed_bytes': 1})]:
                with patch.dict(record, change), self.assertRaises(ValueError):
                    cases.greeting_samples(row, 100000, 'node')

    def test_lettre_greeting_limit_and_unchanged_application(self):
        from tools.rust_wasi_smtp_peer import EXPECTED, PARSER_CASES, greeting
        rows, native = [], []
        for label, mode in PARSER_CASES:
            accepted = 'ok' in EXPECTED[mode]
            peer = dict(greetingBytes=len(greeting(mode)), confirmed=accepted, deliveries=int(accepted),
                        commands=['EHLO'] if accepted else [])
            native.append(dict(case=label, peer=peer, value=EXPECTED[mode]))
            rows.append(dict(case=label, peer=peer, value=[EXPECTED[mode]], outboundRequests=1,
                             finalOwners=0, quarantined=0, cpuFuel=1, peakMemoryBytes=8192, wallTimeMicros=2))
        signed = dict(component='original', cases=rows, cleanShutdown=True, allowedContacts=5, alternateContacts=0,
                      nodeExecutable='binary', parserProfile=dict(transferBytes=131072,
                                                                  grantBytesPerDirection=262144, operations=128))
        result = dict(stock=dict(parserCases=native), parser=signed, signed=dict(component='original'))
        with patch.object(cases, 'resource_recovery', return_value={}) as recovery:
            self.assertEqual(len(cases.lettre_parser(result)['responseLimits']['invocationCosts']), 5)
            self.assertEqual(list(recovery.call_args.args[1]), ['after-overlong-line', 'after-aggregate-limit',
                             'after-unterminated', 'after-stream-revocation'])
            for record, change in [(signed, dict(component='different')), (rows[1], dict(outboundRequests=2)),
                                   (rows[2]['peer'], dict(commands=['EHLO'])), (rows[3], dict(finalOwners=1)),
                                   (rows[0]['peer'], dict(greetingBytes=99999))]:
                with patch.dict(record, change), self.assertRaises(ValueError):
                    cases.lettre_parser(result)

    def test_lettre_refuses_new_issuer_then_delivers_under_original_root(self):
        from tools.sdk_network_tls import lettre_exchange
        denied = dict(upgradeRequested=True, authenticatedGreeting=False, dataCommitted=False)
        accepted = dict(denied, contacts=1, negotiatedTls='TLSv1.2', authenticatedGreeting=True,
                        dataCommitted=True, messageBytes=5, replyAfterCommit=True)
        stock = {label: dict(peer=denied, value={'err': label}) for label in ('wrong-name', 'wrong-root')}
        stock['restored'] = dict(peer=accepted, value={'ok': '250'})
        rows = {k: dict(v, value=[v['value']]) for k, v in stock.items()}
        roots = dict(valid='sha256:' + '0' * 64, alternate='sha256:' + '1' * 64)
        signed = dict(issuerDigests=roots)
        self.assertIn('wrong-root', lettre_exchange(signed, rows, stock, {})[0])
        with self.assertRaises(ValueError):
            lettre_exchange({}, rows, stock, {})
        with self.assertRaises(ValueError):
            lettre_exchange(signed, dict(reversed(list(rows.items()))), stock, {})
        roots['alternate'] = roots['valid']
        with self.assertRaises(ValueError):
            lettre_exchange(signed, rows, stock, {})

    def test_catalogue_costs_bind_the_same_build_and_show_missing_memory(self):
        from tools import sdk_network_catalogue as catalogue
        sha = 'sha256:' + '3' * 64
        row = dict(component=sha, buildObservation=sha, node=sha, permitted='echo')
        points = [dict(phase=name, rootRssBytes=value) for name, value in
                  [('before', 1048576), ('connected', 2097152), ('after', None)]]
        resident = dict(node={'executableSha256': sha}, case='held', checkpoints=points)
        variant = dict(nodeResidency=resident, componentDigest=sha, permittedCase='echo', buildObservation=sha,
                       invocationCosts={'echo': {'peakGuestBytes': 524288}},
                       buildCosts=dict(componentBytes=262144, authoringSeconds=4.125))
        self.assertIn('4.1 | 0.25 | 0.50 | held | 1.00 / 2.00 / —', catalogue.cost_row('c', row, variant))
        self.assertEqual(list(catalogue.ownership_rows('c', row, resident)), [])
        with self.assertRaisesRegex(ValueError, 'different build'):
            catalogue.cost_row('c', row, dict(variant, componentDigest='sha256:' + '4' * 64))
        points.reverse()
        with self.assertRaisesRegex(ValueError, 'out of order'):
            catalogue.cost_row('c', row, variant)

    def test_retired_root_refuses_tls_before_mail_and_requires_the_new_root(self):
        from tools.installed_smtp_tls_peer import check_retired_root
        from tools.sdk_network_tls import go
        from types import SimpleNamespace
        rejected = dict(upgraded=True, handshakeRefused=True, phase='tls-handshake', version=None,
                        noop=False, quit=False, acknowledged=False, committedBytes=0, committedDigest=None, failure=None)
        check_retired_root(rejected)
        for change in (dict(committedBytes=1), dict(noop=True), dict(version='TLSv1.3'), dict(failure='peer-eof')):
            with self.assertRaises(ValueError):
                check_retired_root({**rejected, **change})
        valid = dict(transport='tcp', upgraded=True, version='TLSv1.3', acknowledged=True, committedBytes=1)
        before, after = ('sha256:' + digit * 64 for digit in ('1', '2'))
        rotation = dict(previousRoot=before, currentRoot=after)
        runs = dict(cleanShutdown=True, streamOwners=0, quarantinedConnections=0, componentDigest=before,
                    cases=[dict(case='delivery-accepted', peerSession=valid), dict(case='delivery-fresh', peerSession=valid),
                           dict(case='delivery-retired-root', peerSession=rejected, peerContacts=[1, 0],
                                value=['published-smtp-error'], consumption={'outboundRequests': 1})],
                    guestTrustRotation=rotation)
        reports = SimpleNamespace(read=lambda name: runs)
        self.assertEqual(go(reports)[0]['verifiedRefusals'], ['retired-root'])
        rotation['currentRoot'] = before
        with self.assertRaises(ValueError):
            go(reports)

    def test_operator_preserves_an_uncertain_last_write(self):
        from tools.sdk_network_tls import operator_audit
        journal = dict(scopeUnknownOutcomes=1, events=[])
        counts = {}
        for operation in ('connect', 'read', 'write', 'close'):
            journal['events'].extend([dict(operation=operation), dict(operation=operation)])
            counts[operation] = dict(attempts=1, committed=int(operation != 'write'), unknown=int(operation == 'write'),
                                     rejected=0, notStarted=0, unpairedAttempts=0, unpairedOutcomes=0)
        summary = dict(executionPermission=False, scope='tenant', operations=counts,
                       coverage=dict(pages=2, timeFiltered=True, scanned=16, unknownOutcomes=1))
        self.assertEqual(operator_audit(summary, journal)['pages'], 2)
        counts['write'].update(committed=1, unknown=0)
        with self.assertRaisesRegex(ValueError, 'does not match'):
            operator_audit(summary, journal)

    def test_client_certificates_change_independently_of_the_endpoint_grant(self):
        from types import SimpleNamespace
        from tools.sdk_network_tls import go_client_identity
        key, other = 'a' * 64, 'b' * 64
        sha = 'sha256:' + '3' * 64
        closure = dict(lockDigest=sha, guestClientAuthentication='crypto/tls.X509KeyPair via protected secret reader')
        build = dict(profile='go-component-activation-v7', sourceDigest=sha, authoringPackageAssembled=True,
                     componentDigest=sha, authoringObservationDigest=sha, dependencyClosure=closure)
        rotation = dict(previousCertificate=key, currentCertificate=other, guestVisible=True, sessions=[])
        signed = dict(status='passed', componentDigest=sha, compile=build, cleanShutdown=True, deploymentDeleted=True,
                      streamOwners=0, quarantinedConnections=0, alternateConnections=0, acceptedConnections=5,
                      guestClientAuthentication=rotation, cases=[])
        for label, result, identity in (
                ('missing-grant', None, None), ('http-get-only', 'session-refused', None),
                ('ungranted-identity', 'identity-denied', None), ('ungranted-port', 'session-refused', None),
                ('first-identity', 'authenticated', key), ('first-tls12', 'authenticated', key),
                ('retired-identity', 'session-refused', None), ('superseded-grant', 'identity-denied', None),
                ('second-identity', 'authenticated', other), ('second-tls12', 'authenticated', other),
                ('revoked', None, None)):
            contacted = int(identity is not None or label == 'retired-identity')
            row = dict(case=label, exitCode=0 if result else 4, errorCode=None if result else 'permission-denied',
                       value=[result] if result else None, peerContacts=[contacted, 0],
                       consumption={'outboundRequests': contacted})
            if contacted:
                session = dict(upgraded=True, handshakeRefused=not identity, noop=bool(identity),
                               quit=bool(identity), version=None, failure=None)
                if identity:
                    session.update(clientCertificate=identity, version='TLSv1.2' if label.endswith('12') else 'TLSv1.3')
                row['peerSession'] = session
                rotation['sessions'].append(session)
            signed['cases'].append(row)
        reports = SimpleNamespace(read=lambda name, *_: signed if name.endswith('result.json') else build)
        self.assertEqual(go_client_identity(reports)['currentCertificate'], 'sha256:' + other)
        self.assertNotIn('liveRotation', go_client_identity(reports))
        rotation['liveRotation'] = {'boundary': 'authenticated-noop-before-reply',
                                    'original': 'Ed25519', 'replacement': 'ECDSA-P256'}
        with self.assertRaises(ValueError):
            go_client_identity(reports)
        rotation['sessions'][1]['nextClientCertificate'] = other
        self.assertEqual(go_client_identity(reports)['liveRotation'], rotation['liveRotation'])
        signed['protectedInputs'] = {'secretEpoch': 1, 'replacedAfterStartup': 2, 'refusals': {
            key: {'stage': 'providerCatalog', 'code': 'unavailable', 'exitStatus': 1}
            for key in ('missing', 'group-writable', 'symlink', 'oversized')}}
        controls = signed['protectedInputs']
        self.assertEqual(go_client_identity(reports)['protectedInputs'], controls)
        for field, invalid in [('refusals', {}), ('secretEpoch', True), ('replacedAfterStartup', 1)]:
            with patch.dict(controls, {field: invalid}), self.assertRaises(ValueError):
                go_client_identity(reports)
        for row, field, wrong in ((rotation, 'currentCertificate', key),
                                  (rotation['sessions'][1], 'nextClientCertificate', key),
                                  (rotation['sessions'][0], 'nextClientCertificate', other),
                                  (signed['cases'][7], 'peerContacts', [1, 0]),
                                  (rotation['sessions'][2], 'noop', True),
                                  (rotation['sessions'][3], 'clientCertificate', key)):
            with patch.dict(row, {field: wrong}), self.assertRaises(ValueError):
                go_client_identity(reports)

    def test_catalogue_distinguishes_angus_jar_from_metadata_and_rejects_ambiguity(self):
        from tools import sdk_network_catalogue as catalogue
        sha = 'sha256:' + '3' * 64
        jar = {'id': 'org.eclipse.angus:angus-mail:2.0.5', 'metadata': {}, 'role': 'application',
               'files': [{'path': '0003.jar'}], 'format': 'file', 'original': {'digest': sha}, 'treeDigest': sha}
        pom = dict(jar, id=jar['id'] + '/metadata-5', files=[{'path': '0005.pom'}])
        selected = catalogue.package('java', {'artifacts': [pom, jar]}, {})
        self.assertEqual(selected['version'], '2.0.5')
        for choices in ([pom], [jar, jar], [dict(jar, role='build-tool')]):
            with self.assertRaisesRegex(ValueError, 'missing or ambiguous'):
                catalogue.package('java', {'artifacts': choices}, {})
        with self.assertRaisesRegex(ValueError, 'all six'):
            catalogue.markdown({'complete': False})

    def test_catalogue_checks_installed_mailkit_against_the_captured_archive(self):
        from tools import sdk_network_catalogue as catalogue
        sha = 'sha256:' + '4' * 64
        archive = {'id': 'mailkit/5.0.0', 'metadata': {}, 'role': 'application',
                   'format': 'zip', 'original': {'digest': sha}, 'treeDigest': sha}
        graph = {'artifacts': [archive]}
        observed = catalogue.package('dotnet', graph, {'packageDigest': sha})
        self.assertEqual(observed['originalDigest'], sha)
        with self.assertRaisesRegex(ValueError, 'different MailKit'):
            catalogue.package('dotnet', graph, {'packageDigest': 'sha256:' + '2' * 64})

    def test_curl_encrypted_recovery_requires_both_suites_and_no_foreign_stream(self):
        from tools.c_libcurl_named_ipv4 import RECOVERY_CASES
        from tools.sdk_network_tls import curl_tls_recovery
        record = dict(component={'sha256': 'sha256:' + '1' * 64})
        self.assertEqual(curl_tls_recovery(record), {})
        other = 'sha256:' + '2' * 64
        grants = [{'capability': name} for name in ('latent:runtime/activation@0.1.0',
                                                    'latent:runtime-native/threads@0.1.0')]
        for key, suite in (('starttlsNode', 'starttls'), ('httpsResponseNode', 'https-responses')):
            rows = [dict(case='after-' + name, exitCode=0, category='success', contacts=0,
                         value=[{'ok': 'binary:00ff4180' if name == 'revocation' else 'fresh:1'}],
                         resolvedRevision=dict(publicationId='foreign', releaseDigest=other),
                         activeCells=0, queuedCalls=0, streamOwners=0, quarantinedConnections=0,
                         consumption={'outboundRequests': 0}) for name in (*RECOVERY_CASES[suite], 'revocation')]
            recovery = dict(cases=rows, component=other, publication='foreign', grants=grants,
                            cellCapacity=1, withoutNativeStart=dict(code='permission-denied'))
            record[key] = dict(component=record['component'], publication='primary', cleanShutdown=True,
                               status='passed', cases=RECOVERY_CASES[suite], foreignRecovery=recovery)
        self.assertEqual(len(curl_tls_recovery(record)['encryptedTenantRecovery']), 2)
        with patch.dict(record, httpsResponseNode={}), self.assertRaises(ValueError):
            curl_tls_recovery(record)
        with patch.dict(rows[2], contacts=1), self.assertRaises(ValueError):
            curl_tls_recovery(record)

    def test_foreign_resource_refuses_primary_identity_or_extra_grants(self):
        primary = 'sha256:' + 'a' * 64
        other = 'sha256:' + 'b' * 64
        row = dict(case='fresh', exitCode=0, category='success', value=[{'ok': 'test'}], contacts=0,
                   resolvedRevision={'publicationId': 'other', 'releaseDigest': other}, activeCells=0, queuedCalls=0,
                   streamOwners=0, quarantinedConnections=0, consumption={'outboundRequests': 0})
        recovery = dict(cases=[row], component=other, publication='other', grants=[], cellCapacity=1)
        signed = dict(status='passed', cleanShutdown=True, component={'sha256': primary}, foreignRecovery=recovery)
        self.assertEqual(cases.resource_recovery(signed, {'fresh': 'test'}, set())['componentDigest'], other)
        for field, value in (('component', primary), ('publication', 'different'),
                             ('grants', [{'capability': 'stream'}])):
            with self.subTest(field=field), patch.dict(recovery, {field: value}), self.assertRaises(ValueError):
                cases.resource_recovery(signed, {'fresh': 'test'}, set())

    def test_stack_recovery_distinguishes_unused_from_missing_or_partially_released(self):
        from tools.socket_client_tenant_recovery import guarded_stacks
        from tools.phase2_operator_process import WorkflowError
        idle = dict(broker_stack_maps='2', broker_stack_mapped_bytes='16384',
                    broker_stack_unmaps='2', broker_stack_unmapped_bytes='16384')
        retired = dict(broker_stack_maps='3', broker_stack_mapped_bytes='24576',
                       broker_stack_unmaps='3', broker_stack_unmapped_bytes='24576')
        rows = {'trap': {}, 'fresh': {}}
        self.assertEqual(cases.recovery_stacks(rows), {})
        rows['trap']['guardedStacks'] = guarded_stacks(idle, retired)
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            cases.recovery_stacks(rows)
        rows['fresh']['guardedStacks'] = guarded_stacks(retired, retired)
        report = cases.recovery_stacks(rows)['guardedStacks']
        self.assertEqual(report['trap']['mappedBytes'], 8192)
        self.assertEqual(report['fresh']['mappings'], 0)
        with self.assertRaises(WorkflowError):
            guarded_stacks(idle, dict(retired, broker_stack_unmapped_bytes='16384'))
        rows['trap']['guardedStacks']['unmaps'] = 0
        with self.assertRaisesRegex(ValueError, 'unreleased'):
            cases.recovery_stacks(rows)

    def test_go_foreign_resource_is_independent_and_reusable_after_the_trap(self):
        from tools import go_smtp_tenant_recovery as recovery, resource_runtime_node as runtime
        from tools.guest_runtime_grants import configure
        settings = {'cells': [{'capacity': 1}], 'credentials': [], 'audit': {},
                    'providers': {'bindings': [], 'maximumSessionsPerTenant': 1,
                                  'activationRuntime': {'identity': {'id': 'activation'}}}}
        configure(settings, ['greeting'], 'go')
        recovery.configure(settings)
        bindings = [row for row in settings['providers']['bindings'] if row['tenant'] == 'foreign']
        self.assertEqual(len(bindings), 5)
        self.assertEqual({row['consumerService'] for row in bindings}, {runtime.SERVICE})
        component = 'sha256:' + '3' * 64
        def result(phase):
            mode = 'clear' if phase == 'after-recipient-refusal' else 'fresh'
            return {'case': phase, 'category': 'success', 'exitCode': 0, 'consumption': {'outboundRequests': 0},
                    'value': [{'ok': 'resource-go|' + mode + '=00ff80410d0a|empty=0|fresh=1'}],
                    'activeCells': 0, 'queuedCalls': 0, 'contacts': 0, 'streamOwners': 0, 'quarantinedConnections': 0,
                    'resolvedRevision': {'releaseDigest': component, 'publicationId': 'foreign'},
                    'storeCleanupReports': {'reuse': 1, 'quarantine': 0}}
        rows = [result(key) for key in ('after-missing-grant', 'after-http-only', 'after-alternate',
                'after-recipient-refusal', 'after-lost-reply', 'trap-after-lost-reply', 'after-trap', 'after-revocation')]
        rows[5].update(exitCode=4, terminalState='guest_trap', category='platform-failure', value=None)
        receipt = {'publication': 'original', 'componentDigest': 'sha256:' + '1' * 64,
                   'foreignRecovery': {'publication': 'foreign', 'component': component, 'cases': rows,
                       'cellCapacity': 1, 'withoutActivation': 'permission-denied', 'resourceLock': 'sha256:' + '2' * 64,
                       'grants': [{'capability': row['contract']} for row in bindings]}}
        self.assertEqual(cases.go_recovery(receipt)['foreignRecovery']['reusedStores'], 8)
        for field, value in (('contacts', 1), ('streamOwners', 1), ('value', []),
                             ('storeCleanupReports', {'reuse': 0, 'quarantine': 1})):
            with self.subTest(field=field), patch.dict(rows[6], {field: value}), self.assertRaises(ValueError):
                cases.go_recovery(receipt)

        recovery = receipt['foreignRecovery']
        receipt['guestClientAuthentication'] = {}
        with self.assertRaises(ValueError):
            cases.go_recovery(receipt)
        recovery['cases'] = [result(key) for key in ('after-missing-grant', 'after-http-only',
            'after-ungranted-identity', 'after-ungranted-port', 'after-retired-identity',
            'trap-after-retired-identity', 'after-trap', 'after-superseded-grant', 'after-revocation')]
        recovery['cases'][5].update(exitCode=4, terminalState='guest_trap', category='platform-failure', value=None)
        self.assertEqual(cases.go_recovery(receipt)['foreignRecovery']['reusedStores'], 9)
        with patch.dict(recovery['cases'][6], contacts=1), self.assertRaises(ValueError):
            cases.go_recovery(receipt)
        with patch.dict(recovery['grants'][0], capability='latent:secrets/reader@0.1.0'), self.assertRaises(ValueError):
            cases.go_recovery(receipt)

    def test_refused_client_identity_only_attributes_the_final_write(self):
        events = []
        for operation in ('connect', 'write', 'read', 'write', 'close'):
            seq = str(len(events) + 1)
            events.append({'kind': 'attempt', 'operation': operation, 'sequence': seq})
            events.append({'kind': 'outcome', 'operation': operation, 'sequence': str(len(events) + 1),
                           'attemptSequence': seq, 'result': 'AUDIT_OPERATION_RESULT_COMMITTED', 'reason': 'committed'})
        record = {'events': events, 'scopeUnknownOutcomes': 0}
        self.assertEqual(cases.refused_identity_audit(record)['unknownOutcomes'], 0)
        record['scopeUnknownOutcomes'] = 1
        uncertain = {'result': 'AUDIT_OPERATION_RESULT_UNKNOWN', 'reason': 'mutation-uncertain'}
        for pos in (1, 3, 5, 9):
            with patch.dict(events[pos], uncertain), self.assertRaises(ValueError):
                cases.refused_identity_audit(record)
        with patch.dict(events[7], uncertain):
            result = cases.refused_identity_audit(record)
            self.assertEqual(result['uncertainWriteSequence'], '7')
            self.assertEqual(result['closeSequence'], '10')
            with patch.dict(events[7], attemptSequence='3'), self.assertRaises(ValueError):
                cases.refused_identity_audit(record)
            with patch.dict(record, scopeUnknownOutcomes=2), self.assertRaises(ValueError):
                cases.refused_identity_audit(record)

    def test_go_recovery_requires_original_ownership_and_fresh_contact(self):
        held = {'peerContacts': [1, 0], 'originalPeerEof': True, 'observedOwners': 2, 'observedConnections': 1,
                'observedPendingOperations': 1, 'pendingRuntime': {'roots': 1}, 'readAudit': {'reason': 'mutation-uncertain'}}
        signed = {'componentDigest': 'component', 'nativeBinaries': {'latentd': 'node'}}
        restart = {**held, 'restoredEpoch': 2, 'nodeProcess': 12, 'newProcess': 13,
                   'shutdown': {'clean': True, 'reaped': True, 'zeroOwners': {'liveStores': 0}}}
        allowed = [{'case': case, 'peerContacts': [1, 0], 'value': ['published-smtp-plain']}
                   for case in ('new-generation', 'fresh-after-restart')]
        denied = [{'case': case, 'peerContacts': [0, 0], 'errorCode': 'permission-denied'}
                  for case in ('stale-generation', 'adopted-without-grant', 'revoked')]
        receipt = {**signed, 'status': 'passed', 'restart': restart, 'cleanShutdown': True, 'deploymentDeleted': True,
                   'streamOwners': 0, 'quarantinedConnections': 0, 'cases': allowed + denied,
                   'rotation': {**held, 'sourceEpoch': 1, 'replacementEpoch': 2}}
        def collect():
            return cases.go_lifecycle(lambda *_: receipt, {'lifecycleDigest': 'trial'}, signed)

        self.assertEqual(collect()['providerLifecycle']['restoredEpoch'], 2)
        capacity = dict.fromkeys(('stream_occupied_slots', 'stream_pending_operations', 'stream_owners',
                                  'stream_connections', 'runtime_roots', 'streamQuarantinedConnections'), '0')
        capacity.update(stream_connection_limit='4', streamAvailableConnectionSlots='4', unavailableCount=0)
        with patch.dict(restart, capacity=capacity):
            self.assertEqual(collect()['providerLifecycle']['restoredConnectionSlots'], 4)
            for key, value in (('stream_owners', '1'), ('streamAvailableConnectionSlots', '3')):
                with patch.dict(capacity, {key: value}), self.assertRaisesRegex(ValueError, 'restart capacity'):
                    collect()
        commands = ['prepare', 'grant', 'inspect', 'prepare-rotation', 'inspect',
                    'adopt', 'grant', 'inspect', 'inspect', 'revoke']
        inspection = {'scope': 'tenant', 'nodeUsage': None, 'occupied': 1, 'roots': 1}
        with patch.dict(signed, packagedOperator={'build': 'one'}), patch.dict(
                receipt, packagedOperator={'build': 'one'}, operatorCommands=commands), patch.dict(
                receipt['rotation'], tenantInspection=inspection):
            self.assertEqual(collect()['providerLifecycle']['operatorCommands'], commands)
            current = ['prepare', 'grant', 'inspect', 'inspect', 'prepare-rotation', 'inspect',
                       'adopt', 'grant', 'inspect', 'inspect', 'inspect', 'revoke']
            reasons = {'reloaded': 'stream-operator-plan-revision-changed',
                       'adopted': 'stream-operator-no-owned-plan'}
            checked = current[:6] + ['inspect', 'adopt', 'inspect'] + current[7:]
            with patch.dict(receipt, currentPlanEpochs=['1', '2'], operatorCommands=current):
                self.assertEqual(collect()['providerLifecycle']['currentPlanEpochs'], ['1', '2'])
                with patch.dict(receipt, currentPlanEpochs=['2', '1']), self.assertRaisesRegex(ValueError, 'epochs'):
                    collect()
                with patch.dict(receipt, planRefusals=reasons):
                    with self.assertRaisesRegex(ValueError, 'rotation sequence'):
                        collect()
                    receipt['operatorCommands'] = checked
                    self.assertEqual(collect()['providerLifecycle']['planRefusals'], reasons)
                    with patch.dict(reasons, adopted='ok'), self.assertRaisesRegex(ValueError, 'stale plan'):
                        collect()
            from tools.sdk_runtime_costs import SESSION_BYTES
            memory = dict.fromkeys(SESSION_BYTES, 0)
            with patch.dict(inspection, sessionMemory=memory):
                self.assertEqual(collect()['providerLifecycle']['tenantInspection']['sessionMemory'], memory)
                memory['session_native_confirmed_bytes'] = 1
                with self.assertRaisesRegex(ValueError, 'held tenant memory'):
                    collect()
            for field, value in (('scope', 'node'), ('nodeUsage', {}), ('occupied', 0), ('roots', True)):
                with patch.dict(inspection, {field: value}), self.assertRaisesRegex(ValueError, 'held tenant'):
                    collect()
            receipt['operatorCommands'] = commands[:-1]
            with self.assertRaisesRegex(ValueError, 'rotation sequence'):
                collect()
        self.assertNotIn('revokedRead', collect()['providerLifecycle'])
        revoked = {**held, 'activation': 'smtp-revoked-while-connected', 'value': ['published-smtp-error'],
                   'exitCode': 0, 'errorCode': None, 'consumption': {'outboundRequests': 1}, 'heldGreetingBytes': 0}
        receipt['revocation'] = revoked
        self.assertEqual(collect()['providerLifecycle']['revokedRead'], held['readAudit'])
        for field, value in (('observedPendingOperations', 0), ('originalPeerEof', False),
                             ('heldGreetingBytes', 1), ('consumption', {'outboundRequests': 2})):
            with self.subTest(field=field), patch.dict(revoked, {field: value}), self.assertRaises(ValueError):
                collect()
        for epoch in ('02', '3', 2.0, True):
            restart['restoredEpoch'] = epoch
            with self.assertRaisesRegex(ValueError, 'generation'):
                collect()
        restart['restoredEpoch'] = '2'
        self.assertEqual(collect()['providerLifecycle']['restoredEpoch'], 2)
        restart['observedOwners'] = 0
        with self.assertRaisesRegex(ValueError, 'pending read'):
            collect()
        restart['observedOwners'] = 2
        allowed[1]['peerContacts'] = [0, 0]
        with self.assertRaisesRegex(ValueError, 'recovery failed'):
            collect()

    def test_rust_socket_timer_requires_a_separate_denial_before_contact(self):
        composed = {'target': 'wasm32-wasip2', 'profile': 'rust-wasi-p2-tcp-v1'}
        self.assertNotIn('waitForCeiling', cases.rust_socket_profile(composed, {}, {}))
        signed = {'waitForCeiling': {'operations': 1, 'inputBytes': 0, 'outputBytes': 128, 'wallTimeMillis': 5000}}
        denied = {'error': 'permission-denied', 'outboundRequests': 0, 'peer': None}
        rows = {'no-timer-grant': denied}
        with self.assertRaises(ValueError):
            cases.rust_socket_profile(composed, signed, rows)
        composed['profile'] = 'rust-wasi-p2-tcp-timers-v1'
        self.assertEqual(cases.rust_socket_profile(composed, signed, rows)['missingTimerGrant'], 'permission-denied')
        with self.assertRaises(ValueError):
            cases.rust_socket_profile(composed, signed, rows, encrypted=True)
        secure = dict(composed, profile='rust-wasi-p2-tcp-wall-entropy-timers-v1')
        self.assertEqual(cases.rust_socket_profile(secure, signed, rows, encrypted=True)['missingTimerGrant'],
                         'permission-denied')
        with self.assertRaises(ValueError):
            cases.rust_socket_profile(secure, signed, rows)
        with self.assertRaises(ValueError):
            cases.rust_socket_profile(composed, signed, {})
        denied['outboundRequests'] = 1
        with self.assertRaises(ValueError):
            cases.rust_socket_profile(composed, signed, rows)

    def test_absent_or_failed_run_keeps_the_aggregate_incomplete(self):
        commit = 'a' * 40
        empty = qualification.collect(commit, [])
        self.assertFalse(empty['complete'])
        self.assertEqual(len(empty['languages']), 6)
        self.assertEqual(empty['costCoverage'], {'installedClients': 0, 'componentBytes': 0, 'authoringSeconds': 0,
                                                 'sourceResolution': 0, 'nodeResidency': 0, 'releasePreparation': 0})
        self.assertEqual({row['status'] for row in empty['languages'].values()}, {'not-run'})
        failed = {'id': 42, 'path': '.github/workflows/c-stream-authority.yml', 'head_sha': commit,
                  'status': 'completed', 'conclusion': 'failure', 'repository': {'full_name': qualification.REPOSITORY},
                  'run_attempt': 1, 'event': 'pull_request', 'html_url': '/runs/42'}
        job = {'id': 87, 'name': qualification.OWNERS['c-stream-authority'][0], 'run_id': 42, 'status': 'completed',
               'conclusion': 'failure', 'html_url': '/jobs/87', 'steps': [{'name': 'Signed client', 'conclusion': 'failure'}]}
        with patch.object(qualification, 'api', side_effect=[
                json.dumps(failed).encode(), json.dumps({'total_count': 1, 'jobs': [job]}).encode()]):
            result = qualification.collect(commit, [42])
        self.assertEqual(result['languages']['c']['status'], 'workflow-failed')
        self.assertEqual(result['languages']['rust']['run'], 42)
        self.assertEqual(result['programmes']['c-stream-authority']['runUrl'], '/runs/42')
        self.assertEqual(result['programmes']['c-stream-authority']['conclusion'], 'failure')
        self.assertEqual(result['programmes']['c-stream-authority']['jobUrl'], '/jobs/87')
        self.assertEqual(result['programmes']['c-stream-authority']['failedSteps'], ['Signed client'])
        self.assertFalse(result['complete'])

    def test_only_the_actual_checkout_can_identify_the_tested_commit(self):
        commit, other = 'a' * 40, 'b' * 40
        prefix = b'2026-12-07T01:00:00Z '
        command = prefix + b'[command]/usr/bin/git log -1 --format=%H\n'
        correct = command + prefix + commit.encode() + b'\n'
        qualification.source_checkout(correct, commit)
        with self.assertRaisesRegex(ValueError, 'checkout differs'):
            qualification.source_checkout(command + prefix + other.encode() + b'\n' + correct, commit)
        with self.assertRaisesRegex(ValueError, 'checkout differs'):
            qualification.source_checkout(prefix + commit.encode() + b'\n', commit)

    def test_skipped_programme_produces_a_not_run_record(self):
        commit = 'a' * 40
        name = qualification.OWNERS['typescript-guest'][0]
        run = {'path': '.github/workflows/typescript-guest.yml', 'repository': {'full_name': qualification.REPOSITORY},
               'id': 35, 'run_attempt': 2, 'head_sha': commit, 'event': 'pull_request', 'html_url': '/runs/35',
               'status': 'completed', 'conclusion': 'success'}
        job = {'name': name, 'id': 15, 'run_id': 35, 'status': 'completed', 'conclusion': 'skipped', 'html_url': '/jobs/15'}
        with patch.object(qualification, 'api', return_value=json.dumps({'total_count': 1, 'jobs': [job]}).encode()) as read:
            result = qualification.inspect_run(run, commit)
        self.assertEqual(result['status'], 'not-run')
        self.assertEqual(result['job'], 15)
        read.assert_called_once()

    def test_repeated_upload_names_select_only_the_successful_job_window(self):
        commit = 'a' * 40
        name = 'dotnet-standard-socket-' + commit
        job = {'run_id': 42, 'started_at': '2026-12-12T11:00:00Z', 'completed_at': '2026-12-12T11:12:00Z'}
        current = {'id': 12, 'name': name, 'workflow_run': {'id': 42, 'head_sha': commit},
                   'created_at': '2026-12-12T11:11:59Z', 'expired': False}
        prior = dict(current, id=11, created_at='2026-12-12T10:56:25Z')
        for rows in ([prior, current], [current, prior]):
            self.assertIs(qualification.signed_artifact(rows, name, job, commit), current)
        for rows in ([prior], [current, dict(current, id=13)], [prior, dict(current, expired=True)],
                     [prior, dict(current, workflow_run={'id': 43, 'head_sha': commit})]):
            with self.assertRaises(ValueError):
                qualification.signed_artifact(rows, name, job, commit)

    def test_oversized_signed_archive_is_refused_before_download(self):
        commit = 'a' * 40
        owner = 'go-smtp-tls-runtime'
        name, prefix, _ = qualification.OWNERS[owner]
        run = {'path': '.github/workflows/' + owner + '.yml', 'repository': {'full_name': qualification.REPOSITORY},
               'id': 42, 'run_attempt': 1, 'head_sha': commit, 'event': 'workflow_dispatch', 'html_url': '/runs/42',
               'status': 'completed', 'conclusion': 'success'}
        job = {'id': 17, 'name': name, 'run_id': 42, 'status': 'completed', 'conclusion': 'success',
               'html_url': '/jobs/17', 'started_at': '2026-12-07T01:00:00Z', 'completed_at': '2026-12-07T01:10:00Z'}
        artifact = {'id': 11, 'name': prefix + '-' + commit, 'workflow_run': {'id': 42, 'head_sha': commit},
                    'created_at': '2026-12-07T01:09:00Z', 'expired': False, 'size_in_bytes': qualification.MAX_ARCHIVE + 1}
        checkout = b'2026-12-07T01:00:01Z [command]git log -1 --format=%H\n2026-12-07T01:00:02Z ' + commit.encode() + b'\n'
        responses = [json.dumps({'total_count': 1, 'jobs': [job]}).encode(), checkout,
                     json.dumps({'total_count': 1, 'artifacts': [artifact]}).encode()]
        with patch.object(qualification, 'api', side_effect=responses) as read:
            with self.assertRaisesRegex(ValueError, 'download limit'):
                qualification.inspect_run(run, commit)
        self.assertEqual(read.call_count, 3)

    def test_java_smtp_is_distinct_from_adapter_and_jsse(self):
        from tools import sdk_network_tls
        from tools.qualify_java_angus_reader import JARS
        path = 'java-smtp/transport/result.json'
        component = 'sha256:' + 'a' * 64
        tls = [{'componentDigest': 'sha256:' + 'b' * 64}]
        raw = [{'componentDigest': 'sha256:' + 'c' * 64}]
        result = {'component': component, 'transport': 'org.eclipse.angus.mail.smtp.SMTPTransport',
                  'protocol': 'SMTP over TCP', 'dialogue': ['EHLO client.example.test', 'NOOP', 'QUIT'],
                  'jdk25': {'result': 'connected', 'jars': {k: 'sha256:' + v for k, v in JARS.items()}},
                  'signedComponent': ['permission-denied', 'connected'], 'deniedContacts': 0}

        def collect(record, files=None, cases=()):
            with io.BytesIO() as data:
                with zipfile.ZipFile(data, 'w') as archive:
                    if record:
                        archive.writestr(path, json.dumps(record))
                    for name, value in (files or {}).items():
                        archive.writestr('java-smtp/transport/authoring/' + name, json.dumps(value))
                    for i, case in enumerate(cases):
                        archive.writestr(f'java-smtp/transport/node/case-{i}.json', json.dumps(case))
                with zipfile.ZipFile(data) as archive:
                    return sdk_network_tls.java_smtp(qualification.Reports(archive), tls, raw)

        self.assertEqual(collect(None), {})
        report = collect(result)['smtpTransport']
        self.assertIs(report['encrypted'], False)
        self.assertIs(report['delivery'], False)
        delivery = {**result, 'jdk25': {**result['jdk25'], 'result': 'delivered'},
                    'signedComponent': ['permission-denied', 'delivered']}
        with self.assertRaisesRegex(ValueError, 'SMTP connection'):
            collect(delivery)
        delivery['dialogue'] = ['EHLO client.example.test', 'NOOP', 'MAIL FROM:<sender@example.test>',
                                'RCPT TO:<receiver@example.test>', 'DATA', 'message-accepted', 'QUIT']
        self.assertIs(collect(delivery)['smtpTransport']['delivery'], True)
        from tools.sdk_resolution_cost import selected_files
        jars = result['jdk25']['jars']
        graph = {'language': 'java', 'lockDigest': component, 'inputIdentity': component,
                 'artifacts': [{'files': [{'digest': jar, 'size': 20}]} for jar in jars.values()]}
        measured = {**selected_files(graph['artifacts']), 'componentDigest': component,
                    'language': 'java', 'lockDigest': component, 'inputIdentity': component,
                    'lockBytes': 100, 'elapsedNanos': 123,
                    'captureReceiptDigest': qualification.sha(json.dumps(graph).encode())}
        files = {'application-dependencies.json': graph,
                 'java-socket-profile.json': {'implicitGrant': False, 'profile': 'java-net-socket-tcp-v1',
                     'teaVMOptimization': 'BALANCED', 'serviceInitializersDigest': component,
                     'serviceMarkersDigest': component},
                 'BUILD-COMPLETE.json': {'packageAssembled': True, 'componentDigest': component,
                                        'buildSeconds': 34, 'observationDigest': component}}
        record = {**delivery, 'componentBytes': 1000, 'sourceResolution': measured}
        cases = [{'activation': 'java-mail-' + str(i), 'processReaped': True, 'decoded': [payload],
                  'elapsedNanos': '1250000', 'response': {'requestDispatched': True, 'outcomeKnown': True,
                  'data': {'resolvedRevision': 'same', 'consumption': {'outboundRequests': str(i),
                           'cpuFuel': '1421', 'peakMemoryBytes': '65536'}}}}
                 for i, payload in enumerate(({'err': 'permission-denied'}, {'ok': 'delivered'}))]
        assembled = collect(record, files, cases)['smtpTransport']
        self.assertEqual(assembled['invocations']['send']['peakMemoryBytes'], 65536)
        with self.assertRaisesRegex(ValueError, 'SMTP invocation'):
            collect(record, files, cases[::-1])
        cases[0]['response']['data']['consumption']['outboundRequests'] = '1'
        with self.assertRaisesRegex(ValueError, 'SMTP usage'):
            collect(record, files, cases)
        self.assertEqual(assembled['sourceResolution']['artifacts'], len(jars))
        self.assertEqual(assembled['buildCosts']['componentBytes'], 1000)
        for change in (tls[0]['componentDigest'], raw[0]['componentDigest']):
            with self.assertRaisesRegex(ValueError, 'SMTP connection'):
                collect(dict(result, component=change))
        for mutation in ({'dialogue': ['QUIT']}, {'signedComponent': ['connected']},
                         {'jdk25': {'result': 'connected', 'jars': {}}},
                         {'deniedContacts': 1}, {'deniedContacts': False}):
            with self.assertRaisesRegex(ValueError, 'SMTP connection'):
                collect({**result, **mutation})

    def test_mail_receipt_requires_separate_component_and_marks_cleartext(self):
        from tools import sdk_network_tls
        path = 'tls/node/smtp/result.json'
        accepted = ['250 2.0.0 accepted']
        with io.BytesIO() as data:
            with zipfile.ZipFile(data, 'w') as archive:
                archive.writestr(path, json.dumps({'component': 'sha256:' + 'a' * 64, 'stockNode': accepted,
                                                   'signedComponent': accepted}))
            with zipfile.ZipFile(data) as archive:
                reports = qualification.Reports(archive)
                tls = [{'client': 'node:tls', 'componentDigest': 'sha256:' + 'b' * 64}]
                self.assertIs(sdk_network_tls.mail_delivery(reports, tls)['smtpDelivery']['encrypted'], False)
                tls[0]['componentDigest'] = 'sha256:' + 'a' * 64
                with self.assertRaisesRegex(ValueError, 'mail delivery mismatch'):
                    sdk_network_tls.mail_delivery(reports, tls)

    def test_tls_reports_require_the_stock_and_signed_certificate_refusal(self):
        from tools import sdk_network_tls
        path = 'tls/node/result.json'
        accepted = ['TLSv1.3:pong', 'TLSv1.2:pong', 'TLS peer rejected']
        volatile = {'nodeStorage': {'kind': 'volatile-linux-shm', 'durabilityQualified': False}}
        for last, metadata in ((accepted[-1], {}), (accepted[-1], volatile), ('TLSv1.3:pong', volatile)):
            with self.subTest(last=last, metadata=metadata), io.BytesIO() as data:
                with zipfile.ZipFile(data, 'w') as archive:
                    archive.writestr(path, json.dumps({'component': 'sha256:' + 'a' * 64, 'stockNode': accepted,
                                                       'signedComponent': [*accepted[:2], last], **metadata}))
                with zipfile.ZipFile(data) as archive:
                    reports = qualification.Reports(archive)
                    if last == accepted[-1]:
                        client, = sdk_network_tls.observations('typescript', reports)
                        self.assertEqual(client.get('nodeStorage'), metadata.get('nodeStorage'))
                        self.assertEqual(client['exchanges'], {'direct': ['TLSv1.3'], 'starttls': ['TLSv1.2']})
                        self.assertEqual(client['verifiedRefusals'], ['wrong-hostname'])
                        self.assertIn(path, reports.read_digests)
                    else:
                        with self.assertRaisesRegex(ValueError, 'stock and signed TLS'):
                            sdk_network_tls.observations('typescript', reports)

    def test_java_reports_keep_the_original_paths_in_both_upload_layouts(self):
        from tools.sdk_network_tls import tls_recovery
        primary = 'sha256:' + 'a' * 64
        idle = dict(contacts=0, activeCells=0, queuedCalls=0, streamOwners=0, quarantinedConnections=0)
        recovery = dict(component='sha256:' + 'b' * 64, cellCapacity=1, cleanShutdown=True, peerConnections=6,
                        cases=[dict(idle, case='after-tls-rejection', exitCode=0, category='success'),
                               dict(idle, case='trap-after-tls', exitCode=4, terminalState='guest_trap'),
                               dict(idle, case='fresh-after-trap', exitCode=0, category='success')])
        self.assertEqual(tls_recovery(recovery, primary, 'SSLSocket')['foreignContacts'], 0)
        from tools.sdk_network_tls import standard
        leaf, other, root, changed = ['sha256:' + c * 64 for c in 'cdef']
        trace = dict(trusted=dict(leaf=leaf, root=root), alternate=dict(leaf=other, root=changed),
                     presented=[leaf, leaf, leaf, other, leaf] * 2)
        allowed = ['TLSv1.3:pong', 'TLSv1.2:pong']
        sequence = [*allowed, 'TLS peer rejected', 'TLS peer rejected', allowed[0]]
        record = dict(component=primary, stockJdk=sequence, signedComponent=sequence, trustChallenge=trace,
                      foreignRecovery=dict(recovery, peerConnections=10),
                      untrustedPeerRecovery=dict(recovery, peerConnections=10))
        from types import SimpleNamespace
        def replay():
            return standard(SimpleNamespace(read=lambda _: record), 'test', 'stockJdk', 'SSLSocket', allowed)
        self.assertIn('same-host-untrusted-certificate', replay()['verifiedRefusals'])
        trace['presented'][8] = leaf
        with self.assertRaisesRegex(ValueError, 'alternate issuer'):
            replay()
        measured = dict(recovery, cases=[dict(row, storeCleanupReports={'reuse': 1, 'quarantine': 0})
                                         for row in recovery['cases']])
        report = tls_recovery(measured, primary, 'SSLSocket')
        self.assertEqual(report['storeCleanupReports']['trap-after-tls']['reuse'], 1)
        measured['cases'][1]['storeCleanupReports']['quarantine'] = 1
        with self.assertRaisesRegex(ValueError, 'Store retirement'):
            tls_recovery(measured, primary, 'SSLSocket')
        js = dict(recovery, withoutGrants='permission-denied', grants=[{'capability': name} for name in (
            'latent:runtime/activation@0.1.0', 'latent:clock/wall@0.1.0', 'latent:clock/monotonic@0.1.0')])
        self.assertEqual(tls_recovery(js, primary, 'node:tls')['foreignContacts'], 0)
        for invalid in (dict(js, withoutGrants='guest-trap'),
                        dict(js, grants=[*js['grants'][:2], {'capability': 'latent:network/streams@0.1.0'}])):
            with self.assertRaisesRegex(ValueError, 'grants'):
                tls_recovery(invalid, primary, 'node:tls')
        secure = dict(idle, case='secure-random-before-grant', exitCode=0, category='success')
        managed = {**recovery, 'cases': [secure, *recovery['cases']]}
        self.assertEqual(tls_recovery(managed, primary, 'SslStream')['foreignContacts'], 0)
        smtp = dict(managed, peerConnections=10)
        self.assertEqual(tls_recovery(smtp, primary, 'MailKit', 10)['foreignContacts'], 0)
        with self.assertRaises(ValueError):
            tls_recovery(dict(recovery, peerConnections=10), primary, 'MailKit', 10)
        for invalid, name in ((managed, 'SSLSocket'), (recovery, 'SslStream'), (managed, 'MailKit')):
            with self.assertRaises(ValueError):
                tls_recovery(invalid, primary, name)
        for change in (dict(component=primary), dict(peerConnections=7), dict(cleanShutdown=False),
                       dict(cases=recovery['cases'][1:]), dict(cases=list(reversed(recovery['cases'])))):
            with self.assertRaises(ValueError):
                tls_recovery({**recovery, **change}, primary, 'SSLSocket')
        for key in idle:
            with patch.dict(recovery['cases'][2], {key: 1}), self.assertRaises(ValueError):
                tls_recovery(recovery, primary, 'SSLSocket')
        for prefixes in ([''], ['java-standard-socket/'], ['', 'java-standard-socket/']):
            with self.subTest(prefixes=prefixes), io.BytesIO() as data:
                with zipfile.ZipFile(data, 'w') as archive:
                    for prefix in prefixes:
                        archive.writestr(prefix + 'node/mail/result.json', '{}')
                with zipfile.ZipFile(data) as archive:
                    reports = qualification.Reports(archive)
                    if len(prefixes) == 2:
                        with self.assertRaisesRegex(ValueError, 'ambiguous programme root'):
                            reports.read_programme('java-standard-socket', 'node/mail/result.json')
                    else:
                        read = reports.read_programme('java-standard-socket', 'node/mail/result.json')
                        self.assertEqual(read('node/mail/result.json'), {})
                        self.assertEqual(list(reports.read_digests), [prefixes[0] + 'node/mail/result.json'])

    def test_duplicate_members_and_incomplete_inventories_are_rejected(self):
        buffer = io.BytesIO()
        with warnings.catch_warnings(), zipfile.ZipFile(buffer, 'w') as archive:
            warnings.simplefilter('ignore', UserWarning)
            archive.writestr('result.json', '{}')
            archive.writestr('result.json', '{}')
        with zipfile.ZipFile(buffer) as archive, self.assertRaisesRegex(ValueError, 'duplicate artifact member'):
            qualification.Reports(archive)
        with self.assertRaisesRegex(ValueError, 'incomplete GitHub'):
            qualification.collection({'total_count': 101, 'jobs': []}, 'jobs')
        with self.assertRaisesRegex(ValueError, 'duplicate signed case'):
            cases.by_case([{'case': 'echo'}, {'case': 'echo'}])

    def test_costs_preserve_zero_denial_and_unreported_wall_time(self):
        accepted = {'cpuFuel': '9', 'peakGuestBytes': '64', 'outboundRequests': 1}
        denied = {'cpuFuel': '0', 'peakGuestBytes': 0, 'outboundRequests': '0'}
        rows = {'accepted': accepted, 'denied': denied, 'fresh': dict(accepted, wallTimeMicros='17')}
        def costs():
            return cases.invocation_costs(rows, 'accepted', 'denied', 'fresh', memory_field='peakGuestBytes')
        self.assertIsNone(costs()['accepted']['wallTimeMicros'])
        self.assertEqual(costs()['fresh']['wallTimeMicros'], 17)
        self.assertEqual(costs()['denied']['cpuFuel'], 0)
        for value in (True, '00', '-1', 2**64, 'NaN', None):
            denied['cpuFuel'] = value
            with self.assertRaisesRegex(ValueError, 'invocation counter'):
                costs()

    def test_original_preparation_is_bound_to_the_uploaded_bytes_and_selected_publication(self):
        component = 'sha256:' + '5' * 64
        publication = 'publication:sha256:' + '4' * 64
        selection = {'componentDigest': component, 'publication': {'tenant': 'examples', 'id': publication},
                     'lifecycleGeneration': '3', 'prepared': True, 'executionAuthorized': False}
        source = {'componentDigest': component, 'publication': publication, 'tenant': 'examples',
                  'lifecycleGeneration': '3', 'elapsedNanos': '123456789',
                  'response': {'command': 'release prepare', 'outcomeKnown': True, 'category': 'success', 'data': selection}}
        name = 'examples-preparation.json'
        data = json.dumps(source).encode()
        receipt = {'path': name, 'sha256': qualification.sha(data)}
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w') as archive:
            archive.writestr('first/' + name, data)
        with zipfile.ZipFile(stream) as archive:
            reports = qualification.Reports(archive)
            observed = cases.preparation(reports.read, 'first', component, publication=publication, receipt=receipt)
            self.assertEqual(observed, {'publication': publication, 'lifecycleGeneration': '3', 'elapsedNanos': 123456789})
            self.assertEqual(reports.read_digests['first/' + name], receipt['sha256'])
            with self.assertRaisesRegex(ValueError, 'record digest differs'):
                cases.preparation(reports.read, 'first', component, receipt=dict(receipt, sha256=component))
            with self.assertRaisesRegex(ValueError, 'publication or lifecycle'):
                cases.preparation(reports.read, 'first', component, publication='publication:' + component)
        for key, value in (('lifecycleGeneration', '2'), ('prepared', 1), ('executionAuthorized', 0)):
            with self.subTest(key=key):
                changed = dict(source, response=dict(source['response'], data=dict(selection, **{key: value})))
                with self.assertRaisesRegex(ValueError, 'publication or lifecycle'):
                    cases.preparation(lambda *args: changed, 'first', component)

    def test_resolved_graph_counts_each_selected_file_and_binds_the_actual_reviewed_inputs(self):
        from pathlib import Path
        import tempfile
        from tools import application_dependencies, c_dependency_authoring, sdk_resolution_cost
        from tools.rust_capsule_project import canonical

        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            project, library, output, stage = (work / n for n in ('project', 'library', 'artifact', 'stage'))
            for directory in (project, library, output, stage, project / 'src'):
                directory.mkdir()
            (project / 'src/main.c').write_bytes(b'int main(void) { return 0; }')
            (project / 'sdk-lock.json').write_bytes(canonical({'formatVersion': 1, 'language': 'c',
                                                              'reviewedCompiler': 'zig-0.16.0'}))
            payload = b'int feature(void) { return 4; }'
            (library / 'feature.c').write_bytes(payload)
            (library / 'copy.c').write_bytes(payload)
            dependency = {'id': 'outside/measured/1', 'role': 'application', 'format': 'directory',
                          'mount': 'dependencies/measured', 'source': {'path': '../library'}, 'dependencies': [],
                          'metadata': {'cSources': ['feature.c'], 'includeDirectories': ['.'], 'license': 'MIT'}}
            c_dependency_authoring.edit(project, 'add', [dependency], [])
            candidate = work / 'candidate.json'
            selected, elapsed = sdk_resolution_cost.timed_resolve(c_dependency_authoring.resolve, project, candidate)
            costs = sdk_resolution_cost.candidate_cost(candidate, elapsed)
            self.assertEqual(costs['lockDigest'], selected['candidateDigest'])
            self.assertEqual(costs['lockBytes'], candidate.stat().st_size)
            self.assertEqual((costs['fileEntries'], costs['uniqueFiles']), (2, 1))
            self.assertEqual((costs['selectedFileBytes'], costs['uniqueFileBytes']), (len(payload) * 2, len(payload)))
            c_dependency_authoring.review(project, candidate, selected['candidateDigest'])
            closure = application_dependencies.prepare(project, stage, output, 'c')
            self.assertEqual((stage / 'dependencies/measured/copy.c').read_bytes(), payload)
            component = 'sha256:' + '3' * 64
            (output / 'BUILD-COMPLETE.json').write_bytes(canonical({'packageAssembled': True, 'componentDigest': component}))
            measured = sdk_resolution_cost.installed_cost(output, costs)
            self.assertEqual(measured['inputIdentity'], closure.identity)
            self.assertEqual(measured['captureReceiptDigest'], qualification.sha((output / 'application-dependencies.json').read_bytes()))
            def read_capture(name, expected):
                self.assertEqual(name, 'artifact/application-dependencies.json')
                data = (output / 'application-dependencies.json').read_bytes()
                self.assertEqual(expected, qualification.sha(data))
                return json.loads(data)
            def replay(result, language='c', lock=None):
                return cases.source_resolution(read_capture, 'artifact', result, language, component, lock)
            self.assertEqual(replay({'sourceResolution': measured})['elapsedNanos'], elapsed)
            with self.assertRaisesRegex(ValueError, 'selected input files'):
                replay({'sourceResolution': dict(measured, fileEntries=1)})
            with self.assertRaisesRegex(ValueError, 'assembled dependency inputs'):
                sdk_resolution_cost.installed_cost(output, dict(costs, uniqueFileBytes=len(payload) + 1))
            with self.assertRaisesRegex(ValueError, 'reviewed dependency lock'):
                replay({'sourceResolution': measured}, lock='sha256:' + '4' * 64)
            with self.assertRaisesRegex(ValueError, 'another component'):
                replay({'sourceResolution': measured}, 'rust')
            self.assertIsNone(replay({}))

    def test_build_costs_preserve_absent_measurements_and_reject_invalid_values(self):
        self.assertEqual(cases.build_costs(None, 0), {'componentBytes': None, 'authoringSeconds': 0})
        self.assertEqual(cases.build_costs(131072, None), {'componentBytes': 131072, 'authoringSeconds': None})
        for size in (0, -1, True, 2**64, '64'):
            with self.assertRaisesRegex(ValueError, 'component byte count'):
                cases.build_costs(size, 0.125)
        for seconds in (-1, float('inf'), float('nan'), False, '0.125'):
            with self.assertRaisesRegex(ValueError, 'build duration'):
                cases.build_costs(65536, seconds)

    def test_packaged_operator_matches_the_provider_and_original_signed_calls(self):
        source = 'b' * 40
        sha = 'sha256:' + 'd' * 64
        points = [{'node': 'original', 'availableConnectionSlots': n} for n in (1, 1, 0, 1)]
        refusals = [{'activation': activation, 'reachable': False, 'peerContacts': 0, 'availableConnectionSlots': 0,
                     'consumption': {'cpuFuel': '10', 'outboundRequests': '0'}} for activation in ('second', 'third')]
        drain = {'maximumConnections': 1, 'peakOccupiedConnectionSlots': 1, 'connectionCapacityRefusals': 2,
                 'outcome': 'retirement-unconfirmed', 'availableConnectionSlots': 0, 'occupiedConnectionSlots': 0,
                 'retiredConnectionSlots': 0, 'quarantinedConnections': 0}
        capacity = {'operatorCommands': ['prepare', 'grant', 'inspect', 'revoke'], 'maximumConnections': 1,
                    'afterRecovery': dict(points[-1]), 'executionCells': 2, 'heldActivation': 'first',
                    'freshActivation': 'fourth', 'freshPeerContacts': 1, 'refusals': refusals, 'drain': drain}
        capacity['rounds'] = []
        for refusal, activation in zip(refusals, ('earlier', 'first')):
            refusal['heldActivation'] = activation
            capacity['rounds'].append({'held': {'activation': activation, 'reachable': True, 'peerContacts': 1},
                                       'parked': dict(points[2]), 'retired': dict(points[3])})
        signed = {'operatorCommands': ['prepare', 'grant', 'inspect', 'adopt-client', 'inspect', 'revoke'],
                  'packagedOperator': {'source': source, 'target': 'linux-x86_64', 'fileCount': 154,
                                       'build': sha, 'executable': sha}, 'providerCapacity': capacity,
                  'resourceMeasurements': {'checkpoints': points, 'parkedInvocation': capacity['rounds'][-1]['held']}}
        tenant = dict(refusals[0], availableConnectionSlots=1)
        registry = dict(drain, maximumConnections=2, maximumConnectionsPerTenant=1, tenantConnectionRefusals=1,
                        connectionCapacityRefusals=0)
        signed['drain'] = {'tenantRefusal': tenant, 'held': {'activation': 'first'},
                           'control': {'control': {'stream': registry}}}
        recovery = cases.operator_recovery(signed, source)['operatorRecovery']
        self.assertEqual(recovery['refusals'], 2)
        self.assertEqual(recovery['tenantRefusals'], 1)
        self.assertEqual(recovery['slotsAvailableAtTenantLimit'], 1)
        with self.assertRaisesRegex(ValueError, 'checkout'):
            cases.operator_recovery(signed, 'c' * 40)
        for row, key, wrong in ((refusals[0], 'peerContacts', 1), (drain, 'connectionCapacityRefusals', 1),
                                (refusals[1], 'heldActivation', 'earlier'),
                                (capacity['rounds'][0]['retired'], 'availableConnectionSlots', 0),
                                (registry, 'tenantConnectionRefusals', 0), (registry, 'connectionCapacityRefusals', 1),
                                (tenant, 'availableConnectionSlots', 0), (tenant, 'activation', 'first'),
                                (capacity, 'freshActivation', 'first'), (capacity['afterRecovery'], 'node', 'other')):
            with self.subTest(key=key):
                original, row[key] = row[key], wrong
                with self.assertRaises(ValueError):
                    cases.operator_recovery(signed, source)
                row[key] = original

    def test_package_identity_and_original_peer_observations_are_required(self):
        component = 'sha256:' + '1' * 64
        result = {'status': 'passed', 'sourcePackage': 'is-port-reachable@4.0.0', 'componentDigest': component,
                  'cases': [{'case': 'granted', 'reachable': True, 'peerContacts': 1},
                            {'case': 'alternate-port', 'reachable': False, 'peerContacts': 0}],
                  'revoked': 'permission-denied', 'streamOwners': 0, 'quarantinedConnections': 0,
                  'deploymentDeleted': True, 'drain': {'restarted': {'reachable': True, 'peerContacts': 1}},
                  'cleanShutdown': True}
        original = {'componentDigest': component, 'componentSize': 12345}
        built = {'packageAssembled': True, 'componentDigest': component, 'buildSeconds': 1.25,
                 'observationDigest': qualification.sha(json.dumps(original).encode())}
        files = {'result/result.json': result, 'artifact/BUILD-COMPLETE.json': built,
                 'artifact/build-observation.json': original}

        def read(name, expected_digest=None):
            value = files[name]
            if expected_digest is not None:
                self.assertEqual(expected_digest, qualification.sha(json.dumps(value).encode()))
            return value
        revision = {'releaseDigest': component, 'publicationId': 'one-publication'}
        consumption = {'cpuFuel': '21', 'peakMemoryBytes': '100', 'outboundRequests': 1, 'wallTimeMicros': '48'}
        restarted = result['drain']['restarted']
        restarted.update(resolvedRevision=revision, consumption=consumption)
        for name, ok in (('granted', True), ('alternate-port', False)):
            files['result/' + name + '.json'] = {
                'outcomeKnown': True, 'exitCode': 0, 'result': [ok], 'resolvedRevision': revision,
                'consumption': dict(consumption, outboundRequests=int(ok))}
        observed = cases.typescript(read)[0]
        self.assertEqual(observed['componentDigest'], component)
        self.assertEqual(observed['buildCosts'], {'componentBytes': 12345, 'authoringSeconds': 1.25})
        self.assertIsNone(observed['releasePreparation'])
        self.assertEqual(observed['invocationCosts']['after-restart']['peakGuestBytes'], 100)
        files['result/granted.json']['resolvedRevision'] = dict(revision, publicationId='another-publication')
        with self.assertRaisesRegex(ValueError, 'different invocation or revision'):
            cases.typescript(read)
        files['result/granted.json']['resolvedRevision'] = revision
        built['componentDigest'] = 'sha256:' + '0' * 64
        with self.assertRaisesRegex(ValueError, 'differs from the original assembled build'):
            cases.typescript(read)
        built['componentDigest'] = component
        result['cases'][1]['peerContacts'] = 1
        with self.assertRaisesRegex(ValueError, 'peer, grant or retirement'):
            cases.typescript(read)


if __name__ == '__main__':
    unittest.main()
