"""Read the encrypted peer results produced alongside the installed socket programmes."""
from tools.sdk_network_cases import (by_case, counter, digest, go_recovery, recovery_stacks, refused_identity_audit, require,
                                     rust_recovery, rust_socket_profile, zero, source_resolution, build)


def client(name, component, exchanges, refusals):
    return {'client': name, 'componentDigest': digest(component), 'exchanges': exchanges,
            'verifiedRefusals': refusals}


def tls_recovery(value, primary, name, connections=6):
    rows = by_case(value['cases'])
    order = ['after-tls-rejection', 'trap-after-tls', 'fresh-after-trap']
    require(name in ('SSLSocket', 'SslStream', 'MailKit', 'node:tls'), 'unexpected TLS recovery profile')
    if name == 'node:tls':
        require(value['withoutGrants'] == 'permission-denied' and len(value['grants']) == 3
                and {grant['capability'] for grant in value['grants']} ==
                {'latent:runtime/activation@0.1.0', 'latent:clock/monotonic@0.1.0', 'latent:clock/wall@0.1.0'},
                'unexpected TypeScript recovery grants')
    if name in ('SslStream', 'MailKit'):
        order.insert(0, 'secure-random-before-grant')
    if name == 'MailKit':
        require(connections == 10, 'MailKit requires both certificate challenges')
    component = digest(value['component'])
    require(component != primary and value['cellCapacity'] == 1 and value['cleanShutdown'] is True
            and value['peerConnections'] == connections and list(rows) == order,
            'incomplete TLS tenant recovery')
    for phase in order:
        row = rows[phase]
        trapped = phase == 'trap-after-tls'
        require(all(zero(row[key]) for key in ('contacts', 'activeCells', 'queuedCalls', 'streamOwners',
                                               'quarantinedConnections'))
                and (row['exitCode'] == 4 and row['terminalState'] == 'guest_trap' if trapped else
                     row['exitCode'] == 0 and row['category'] == 'success'),
                'TLS tenant recovery failed')
    result = {'componentDigest': component, 'cases': order, 'cellCapacity': 1, 'peerConnections': connections,
              'foreignContacts': 0, 'cleanShutdown': True}
    if any('storeCleanupReports' in row for row in rows.values()):
        cleanup = {phase: rows[phase].get('storeCleanupReports') for phase in order}
        require(all(counts == {'reuse': 1, 'quarantine': 0} for counts in cleanup.values()),
                'TLS tenant Store retirement incomplete')
        result['storeCleanupReports'] = cleanup
    result.update(recovery_stacks(rows))
    return result


def standard(reports, path, stock, name, accepted):
    record = reports.read(path)
    expected = [*accepted, 'TLS peer rejected']
    challenge = record.get('trustChallenge')
    if challenge is not None:
        require(name in ('SSLSocket', 'SslStream', 'MailKit', 'node:tls'), 'unexpected TLS trust profile')
        original, alternate = challenge['trusted'], challenge['alternate']
        leaf, other = digest(original['leaf']), digest(alternate['leaf'])
        require(len({leaf, other, digest(original['root']), digest(alternate['root'])}) == 4
                and challenge['presented'] == [leaf, leaf, leaf, other, leaf] * 2,
                'TLS alternate issuer sequence')
        expected.extend(['TLS peer rejected', accepted[0]])
    require(record[stock] == record['signedComponent'] == expected, 'stock and signed TLS outcomes differ')
    result = client(name, record['component'], {'direct': ['TLSv1.3'], 'starttls': ['TLSv1.2']}, ['wrong-hostname'])
    if challenge is not None:
        result['verifiedRefusals'].append('same-host-untrusted-certificate')
        result['trustChallenge'] = challenge
        for key in ('foreignRecovery', 'untrustedPeerRecovery'):
            result[key] = tls_recovery(record[key], result['componentDigest'], name, 2 * len(expected))
        require(result['foreignRecovery']['componentDigest'] == result['untrustedPeerRecovery']['componentDigest'],
                'different TLS recovery components')
    elif 'foreignRecovery' in record:
        result['foreignRecovery'] = tls_recovery(record['foreignRecovery'], result['componentDigest'], name)
    if 'nodeStorage' in record:
        storage = record['nodeStorage']
        require(name == 'node:tls' and storage == {'kind': 'volatile-linux-shm', 'durabilityQualified': False}
                and storage['durabilityQualified'] is False, 'unexpected TLS node storage')
        result['nodeStorage'] = storage
    return result


def smtp_upgrade(signed, stock, versions, refusals):
    for case, protocol in versions.items():
        row, original = signed[case], stock[case]
        peer = row['peer']
        require(peer == original['peer'] and peer['contacts'] == 1 and peer['upgradeRequested'] is True
                and peer['negotiatedTls'] == protocol and peer['authenticatedGreeting'] is True
                and peer['dataCommitted'] is True and peer['messageBytes'] > 0 and peer['replyAfterCommit'] is True
                and list(row['value'][0]) == ['ok'], 'SMTP upgrade did not deliver on the requested TLS version')
    for case in refusals:
        row, original = signed[case], stock[case]
        require(row['peer'] == original['peer'] and row['peer']['upgradeRequested'] is True
                and row['peer']['authenticatedGreeting'] is False and row['peer']['dataCommitted'] is False
                and list(row['value'][0]) == ['err'], 'rejected SMTP peer accepted application data')


def curl_tls_recovery(record):
    from tools.sdk_network_cases import resource_recovery
    expected = {
        'starttlsNode': ('starttls-not-offered', 'starttls-refused', 'starttls-wrong-root',
                         'starttls-wrong-pin', 'starttls-reply-lost'),
        'httpsResponseNode': ('https-http-error', 'https-truncated-body', 'https-truncated-tls',
                              'https-callback-refusal', 'https-redirect-denied'),
    }
    if not any('foreignRecovery' in record.get(key, {}) for key in expected):
        return {}
    grants = {'latent:runtime/activation@0.1.0', 'latent:runtime-native/threads@0.1.0'}
    observed = {}
    for key, labels in expected.items():
        node = record.get(key, {})
        require('foreignRecovery' in node and node['component'] == record['component']
                and tuple(label for label in node['cases'] if label in labels) == labels
                and node['foreignRecovery']['withoutNativeStart']['code'] == 'permission-denied',
                'missing encrypted curl tenant control')
        cases = {'after-' + label: 'fresh:1' for label in labels}
        cases['after-revocation'] = 'binary:00ff4180'
        observed[key] = resource_recovery(node, cases, grants)
    require(len({row['componentDigest'] for row in observed.values()}) == 1, 'different curl recovery components')
    return {'encryptedTenantRecovery': observed}


def c(reports):
    record = reports.read('c-libcurl-guest-https/qualification.json')
    node = record.get('starttlsNode')
    if node is None:
        return []
    versions = {'starttls12': 'TLSv1.2', 'starttls13': 'TLSv1.3'}
    refusals = {'starttls-wrong-root': 'wrong-root', 'starttls-wrong-pin': 'wrong-pin'}
    relevant = set(versions) | set(refusals)
    rows = by_case(record['cases'])
    require(record['status'] == 'passed' and node['cleanShutdown'] is True and relevant <= set(node['cases'])
            and all(zero(rows[k]['streamOwnersAfter']) and zero(rows[k]['quarantinedConnectionsAfter']) for k in relevant),
            'libcurl STARTTLS owner retirement')
    smtp_upgrade(rows, by_case(record['nativeStarttlsReference']['cases']), versions, refusals)
    dns = rows.get('unchanged-easy-dns', {})
    if 'duringResolution' in dns:
        require(dns['duringResolution'] == dict(stream_occupied_slots=1, stream_owners=1,
                                                stream_opening_owners=1, stream_connections=0)
                and dns['dnsQueries'] == 2 and dns['contacts'] == 1 and zero(dns['streamOwnersAfter'])
                and zero(dns['quarantinedConnectionsAfter']), 'libcurl DNS opening retirement')
    return [{**client('libcurl', node['component']['sha256'], {'starttls': list(versions.values())},
                      list(refusals.values())), **curl_tls_recovery(record),
             **({'duringResolution': dns['duringResolution']} if 'duringResolution' in dns else {})}]


def lettre_exchange(signed, rows, stock, versions):
    refusals = ['wrong-hostname']
    failed = ['wrong-name']
    delivered = versions.copy()
    extra = {}
    if 'issuerDigests' in signed or any(key in rows or key in stock for key in ('wrong-root', 'restored')):
        roots = signed.get('issuerDigests', {})
        require(set(roots) == {'valid', 'alternate'} and digest(roots['valid']) != digest(roots['alternate']),
                'lettre STARTTLS issuers')
        require('wrong-root' in rows and 'restored' in rows and 'wrong-root' in stock and 'restored' in stock
                and list(rows).index('wrong-root') + 1 == list(rows).index('restored')
                and list(stock).index('wrong-root') + 1 == list(stock).index('restored')
                and rows['wrong-root']['value'] == [stock['wrong-root']['value']],
                'lettre STARTTLS issuer recovery')
        extra['issuerDigests'] = roots
        failed.append('wrong-root')
        refusals.append('wrong-root')
        delivered['restored'] = 'TLSv1.2'
    smtp_upgrade(rows, stock, delivered, failed)
    return refusals, extra


def rust(reports):
    clients = []
    versions = {'tls12': 'TLSv1.2', 'tls13': 'TLSv1.3'}
    for variant in ('first', 'renamed'):
        base = 'rust-wasi-starttls/' + variant
        record = reports.read(base + '/result.json')
        composition = reports.read(base + '/authoring/rust-wasi-socket-composition.json',
                                   record['composition']['sha256'])
        signed = record['signed']
        rows = by_case(signed['cases'])
        require(signed['status'] == 'passed' and signed['cleanShutdown'] is True
                and all(zero(row['finalOwners']) and zero(row['quarantined']) for row in rows.values()),
                'lettre STARTTLS owner retirement')
        refused, exchange = lettre_exchange(signed, rows, by_case(record['stock']['cases']), versions)
        clients.append({**client('lettre', signed['component']['sha256'], {'starttls': list(versions.values())},
                                  refused), **exchange,
                        **rust_socket_profile(composition, signed, rows, encrypted=True),
                        **rust_recovery(signed, encrypted=True)})
    return clients


def operator_audit(summary, journal):
    """Reconstruct counts from the original node journal, independently of the frontend."""
    expected = {}
    for event in journal['events'][::2]:
        row = expected.setdefault(event['operation'], dict.fromkeys((
            'attempts', 'committed', 'rejected', 'notStarted', 'unknown', 'unpairedAttempts', 'unpairedOutcomes'), 0))
        row['attempts'] += 1
        row['committed'] += 1
    unknown = journal['scopeUnknownOutcomes']
    expected['write']['committed'] -= unknown
    expected['write']['unknown'] = unknown
    coverage = summary['coverage']
    require(summary['executionPermission'] is False and summary['scope'] == 'tenant'
            and summary['operations'] == expected and coverage['timeFiltered'] is True
            and 1 <= coverage['pages'] <= 64 and coverage['scanned'] >= len(journal['events'])
            and coverage['unknownOutcomes'] == unknown, 'Go operator audit does not match the journal')
    return {'operations': expected, 'pages': coverage['pages']}


def go_client_identity(reports):
    """Keep the secret-enabled component distinct from both outside mail clients."""
    record = reports.read('mtls/installed/result.json')
    build = reports.read('mtls/fixture/GO-SMTP-PUBLISHED-COMPILE.json')
    closure = build['dependencyClosure']
    component = digest(build['componentDigest'])
    require(record['status'] == 'passed' and record['compile'] == build
            and record['componentDigest'] == component and build['authoringPackageAssembled'] is True
            and build['profile'] == 'go-component-activation-v7'
            and closure['guestClientAuthentication'] == 'crypto/tls.X509KeyPair via protected secret reader'
            and record['cleanShutdown'] is True and record['deploymentDeleted'] is True
            and zero(record['streamOwners']) and zero(record['quarantinedConnections'])
            and zero(record['alternateConnections']) and record['acceptedConnections'] == 5,
            'Go client identity component or cleanup')
    reports.read('mtls/fixture/project/latent.dependencies.lock.json', closure['lockDigest'])
    reports.read('mtls/fixture/authoring/build-observation.json', build['authoringObservationDigest'])
    rotation = record['guestClientAuthentication']
    previous, current = (digest('sha256:' + rotation[key]) for key in ('previousCertificate', 'currentCertificate'))
    require(previous != current and rotation['guestVisible'] is True, 'Go client certificate rotation')
    rows = by_case(record['cases'])
    accepted = {'first-identity': (previous, 'TLSv1.3'), 'first-tls12': (previous, 'TLSv1.2'),
                'second-identity': (current, 'TLSv1.3'), 'second-tls12': (current, 'TLSv1.2')}
    denied = {'missing-grant': None, 'http-get-only': 'session-refused', 'ungranted-identity': 'identity-denied',
              'ungranted-port': 'session-refused', 'retired-identity': 'session-refused',
              'superseded-grant': 'identity-denied', 'revoked': None}
    require(list(rows) == ['missing-grant', 'http-get-only', 'ungranted-identity', 'ungranted-port',
            'first-identity', 'first-tls12', 'retired-identity', 'superseded-grant', 'second-identity',
            'second-tls12', 'revoked'], 'Go client identity sequence')
    sessions = []
    for label, row in rows.items():
        contacts = int(label in accepted or label == 'retired-identity')
        value = denied.get(label, 'authenticated')
        require(row['peerContacts'] == [contacts, 0] and row['consumption']['outboundRequests'] == contacts
                and row['value'] == ([value] if value else None)
                and row['errorCode'] == (None if value else 'permission-denied')
                and row['exitCode'] == (0 if value else 4), 'Go client authentication grant or contact')
        if not contacts:
            continue
        session = row['peerSession']
        sessions.append(session)
        require(session['upgraded'] is True and session['failure'] is None, 'Go client TLS exchange')
        if label == 'retired-identity':
            require(session['handshakeRefused'] is True and session['version'] is None
                    and 'clientCertificate' not in session and session['noop'] is session['quit'] is False,
                    'retired Go client reached SMTP')
        else:
            key, version = accepted[label]
            require('sha256:' + session['clientCertificate'] == key and session['version'] == version
                    and session['handshakeRefused'] is False and session['noop'] is session['quit'] is True,
                    'Go client certificate did not match the authorized identity')
    require(sessions == rotation['sessions'], 'unexpected Go client sessions')
    live = rotation.get('liveRotation')
    if 'liveRotation' in rotation or any('nextClientCertificate' in session for session in sessions):
        require(live == {'boundary': 'authenticated-noop-before-reply', 'original': 'Ed25519',
                         'replacement': 'ECDSA-P256'}
                and [index for index, session in enumerate(sessions) if 'nextClientCertificate' in session] == [1]
                and 'sha256:' + sessions[1]['nextClientCertificate'] == current,
                'Go client trust handoff did not precede the original reply')
    recovery = go_recovery(record)
    audit = {}
    if 'protectedInputs' in record:
        controls = record['protectedInputs']
        refusal = {'stage': 'providerCatalog', 'code': 'unavailable', 'exitStatus': 1}
        cases = ('missing', 'group-writable', 'symlink', 'oversized')
        require(live and controls == {'refusals': dict.fromkeys(cases, refusal),
                                      'replacedAfterStartup': 2, 'secretEpoch': 1}
                and type(controls['secretEpoch']) is type(controls['replacedAfterStartup']) is int
                and all(type(row['exitStatus']) is int for row in controls['refusals'].values()),
                'Go client protected input generation')
        audit['protectedInputs'] = controls
    if 'retiredHandshake' in record or 'mtls/installed/retired-handshake.json' in getattr(reports, 'members', {}):
        journal = reports.read('mtls/installed/retired-handshake.json')
        observed = refused_identity_audit(journal)
        require(record['retiredHandshake'] == observed and record['finalAudit']['audit_unknown_outcomes']
                == str(observed['unknownOutcomes']), 'Go identity final audit mismatch')
        audit['retiredHandshake'] = observed
    if 'operatorAudit' in record or 'mtls/installed/operator-audit.json' in getattr(reports, 'members', {}):
        require('retiredHandshake' in audit and record['operatorAudit'] == reports.read('mtls/installed/operator-audit.json'),
                'Go operator audit missing its journal or summary')
        audit['operatorAudit'] = operator_audit(record['operatorAudit'], journal)
    if recovery:
        original = reports.read('outside/original-signed/result.json')
        if 'operatorAudit' in audit or 'packagedOperator' in record:
            require('operatorAudit' in audit and record['packagedOperator'] == original['packagedOperator']
                    and record['operatorCommands'] == ['prepare', 'grant', 'inspect', 'inspect', 'audit', 'revoke'],
                    'Go packaged audit operator changed')
            audit['operatorAudit']['build'] = digest(record['packagedOperator']['build'])
        require(original['nativeBinaries'] == record['nativeBinaries']
                and all(record['foreignRecovery'][key] == original['foreignRecovery'][key]
                        for key in ('component', 'resourceLock')), 'Go SMTP recovery build changed')
    return {**client('go-smtp', component, {'mutualStarttls': ['TLSv1.2', 'TLSv1.3']}, list(denied)), **recovery,
            **({'liveRotation': live} if live else {}), **audit,
            'guestVisible': True, 'previousCertificate': previous, 'currentCertificate': current,
            'sourceDigest': digest(build['sourceDigest']), 'lockDigest': digest(closure['lockDigest'])}


def go(reports):
    clients = []
    for variant in ('original', 'renamed'):
        record = reports.read('outside/' + variant + '-signed/result.json')
        stock = by_case(reports.read('outside/' + variant + '-stock.json')['cases'])
        rows = by_case(record['cases'])
        require(record['cleanShutdown'] is True and zero(record['streamOwners']) and zero(record['quarantinedConnections']),
                'Go SMTP owner retirement')
        for label in ('delivery-accepted', 'delivery-fresh'):
            peer = rows[label]['peerSession']
            require(peer == stock[label]['peerSession'] and peer['transport'] == 'tcp' and peer['upgraded'] is True
                    and peer['version'] == 'TLSv1.3' and peer['acknowledged'] is True and peer['committedBytes'] > 0,
                    'Go SMTP upgrade did not deliver over TLS')
        observed = client('go-smtp', record['componentDigest'], {'starttls': ['TLSv1.3']}, [])
        if 'guestTrustRotation' in record or 'delivery-retired-root' in rows:
            from tools.installed_smtp_tls_peer import check_retired_root
            rotation = record['guestTrustRotation']
            previous, current = digest(rotation['previousRoot']), digest(rotation['currentRoot'])
            retired = rows['delivery-retired-root']
            require(previous != current and retired['value'] == ['published-smtp-error']
                    and retired['peerContacts'] == [1, 0] and retired['consumption']['outboundRequests'] == 1
                    and retired['peerSession'] == stock['delivery-retired-root']['peerSession'],
                    'Go SMTP retired trust root')
            check_retired_root(retired['peerSession'])
            observed['verifiedRefusals'].append('retired-root')
            observed['guestTrustRotation'] = {'previousRoot': previous, 'currentRoot': current}
        clients.append(observed)
    if any(path.startswith('mtls/') for path in getattr(reports, 'members', {})):
        clients.append(go_client_identity(reports))
    return clients


def java_smtp_calls(reports):
    """Keep the original invocation measurements for the two different operations."""
    calls = {}
    revision = None
    for i, (name, expected) in enumerate((('denied', {'err': 'permission-denied'}), ('send', {'ok': 'delivered'}))):
        record = reports.read(f'java-smtp/transport/node/case-{i}.json')
        response = record['response']
        data = response['data']
        require(record['activation'] == 'java-mail-' + str(i) and record['processReaped'] is True
                and response['requestDispatched'] is True and response['outcomeKnown'] is True
                and record['decoded'] == [expected] and data['resolvedRevision']
                and (i == 0 or data['resolvedRevision'] == revision), 'Java SMTP invocation mismatch')
        revision = data['resolvedRevision']
        usage = data['consumption']
        sample = {key: counter(usage[key]) for key in ('cpuFuel', 'peakMemoryBytes', 'outboundRequests')}
        sample['clientNanos'] = counter(record['elapsedNanos'])
        require(sample['outboundRequests'] == i and min(sample[key] for key in
                ('clientNanos', 'cpuFuel', 'peakMemoryBytes')) > 0, 'Java SMTP usage mismatch')
        calls[name] = sample
    return calls


def java_smtp(reports, encrypted, raw):
    """Keep the published transport distinct from both JSSE and the timed socket adapter."""
    path = 'java-smtp/transport/result.json'
    if path not in reports.members:
        return {}
    from tools.qualify_java_angus_reader import JARS
    result = reports.read(path)
    component = digest(result['component'])
    delivered = result['jdk25']['result'] == 'delivered'
    dialogue = ['EHLO client.example.test', 'NOOP']
    if delivered:
        dialogue += ['MAIL FROM:<sender@example.test>', 'RCPT TO:<receiver@example.test>', 'DATA', 'message-accepted']
    dialogue.append('QUIT')
    require(len(encrypted) == len(raw) == 1
            and component not in {encrypted[0]['componentDigest'], raw[0]['componentDigest']}
            and result['transport'] == 'org.eclipse.angus.mail.smtp.SMTPTransport'
            and result['protocol'] == 'SMTP over TCP'
            and result['dialogue'] == dialogue
            and result['jdk25']['jars'] == {key: 'sha256:' + value for key, value in JARS.items()}
            and result['jdk25']['result'] in ('connected', 'delivered')
            and result['signedComponent'] == ['permission-denied', result['jdk25']['result']]
            and type(result['deniedContacts']) is int and result['deniedContacts'] == 0,
            'Java SMTP connection mismatch')
    metadata = {}
    root = 'java-smtp/transport/authoring'
    if resolution := source_resolution(reports.read, root, result, 'java', component):
        profile = reports.read(root + '/java-socket-profile.json')
        require(profile['implicitGrant'] is False, 'Java SMTP requires an explicit grant')
        metadata = {**build(reports.read, root, component, result['componentBytes']),
                    'sourceResolution': resolution, 'profile': profile['profile'],
                    'optimization': profile['teaVMOptimization'],
                    'initializerIndex': digest(profile['serviceInitializersDigest']),
                    'providerMetadata': digest(profile['serviceMarkersDigest'])}
        if delivered:
            metadata['invocations'] = java_smtp_calls(reports)
    return {'smtpTransport': {**metadata, 'client': result['transport'], 'componentDigest': component,
                              'jars': result['jdk25']['jars'], 'dialogue': result['dialogue'],
                              'deniedContacts': result['deniedContacts'], 'transport': 'tcp',
                              'encrypted': False, 'delivery': delivered}}


def mail_delivery(reports, encrypted):
    """Keep the cleartext envelope independent from TLS coverage."""
    path = 'tls/node/smtp/result.json'
    if path not in reports.members:
        return {}
    record = reports.read(path)
    require(len(encrypted) == 1 and encrypted[0]['client'] == 'node:tls'
            and encrypted[0]['componentDigest'] != digest(record['component'])
            and encrypted[0].get('nodeStorage') == record.get('nodeStorage')
            and record['stockNode'] == record['signedComponent'] == ['250 2.0.0 accepted'],
            'TypeScript mail delivery mismatch')
    return {'smtpDelivery': {'client': 'nodemailer', 'componentDigest': record['component'],
                             'transport': 'tcp', 'encrypted': False,
                             'response': record['signedComponent'][0],
                             **({'nodeStorage': record['nodeStorage']} if 'nodeStorage' in record else {})}}


def observations(language, reports):
    published = {'c': ('c-libcurl-guest-https/qualification.json', c),
                 'rust': ('rust-wasi-starttls/first/result.json', rust),
                 'go': ('outside/original-stock.json', go)}
    if language in published:
        path, read = published[language]
        return read(reports) if path in reports.members else []
    echo = ['TLSv1.3:pong', 'TLSv1.2:pong']
    rows = {
        'java': [('java-guest-tls/node/result.json', 'stockJdk', 'SSLSocket', echo)],
        'typescript': [('tls/node/result.json', 'stockNode', 'node:tls', echo)],
        'dotnet': [('dotnet-guest-tls/node/result.json', 'stockDotnet', 'SslStream', echo),
                   ('dotnet-mailkit-tls/node/result.json', 'stockMailKit', 'MailKit',
                    ['accepted queued sdk-1', 'accepted queued sdk-1'])],
    }
    return [standard(reports, path, stock, name, accepted)
            for path, stock, name, accepted in rows[language] if path in reports.members]
