"""Two ephemeral client identities for the installed SMTP provider campaign."""
import hashlib
import os
import ssl
import subprocess
import time

from tools.dev_workflow.secret_fixture import PROVIDER, SERVICE
from tools.node_startup_observation import observe as startup_observation
from tools.phase2_operator_process import Process, read_json, require, write_json
from tools.run_oci_registry_tests import openssl_path
from tools.static_api.node import policy

FIRST = 'smtp-first'
SECOND = 'smtp-second'


def install(directory, providers, consumer):
    # Only the node's private temporary directory ever contains the client
    # keys. References are passed to the guest independently of TCP grants.
    root = directory / 'client-identities'
    root.mkdir(mode=0o700)
    for name in (FIRST, SECOND):
        key = directory / (name + '.key')
        certificate = directory / (name + '.pem')
        algorithm = (['ed25519'] if name == FIRST else ['ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1'])
        subprocess.run([openssl_path(), 'req', '-new', '-x509', '-newkey', *algorithm,
                        '-nodes', '-days', '1',
                        '-subj', '/CN=' + name, '-addext', 'basicConstraints=critical,CA:FALSE',
                        '-addext', 'keyUsage=critical,digitalSignature', '-addext', 'extendedKeyUsage=clientAuth',
                        '-keyout', str(key), '-out', str(certificate)],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=15, check=True)
        try:
            with os.fdopen(os.open(root / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as bundle:
                bundle.write(certificate.read_bytes())
                bundle.write(key.read_bytes())
        finally:
            key.unlink(missing_ok=True)
    providers['secrets'] = {'identity': {'id': 'secrets', 'tenant': 'examples', 'service': SERVICE, 'epoch': 1},
                            'directory': str(root),
                            'references': [{'reference': name, 'file': name} for name in (FIRST, SECOND)]}
    providers['bindings'].append({'name': 'smtp-client-key', 'tenant': 'examples', 'consumerService': consumer,
        'providerService': SERVICE, 'contract': PROVIDER[0], 'providerBinding': 'smtp-key-installed'})


def check_refusal(result):
    failure = {'owner': 'platform', 'reason': 'unavailable'}
    lines = result.stderr.splitlines()
    observed = startup_observation(result.stderr)
    require(result.returncode == 1 and not result.stdout and len(lines) == 2
            and lines[-1] == b'latentd: startup: unavailable'
            and observed['status'] == 'observed' and observed['report']['terminalFailure'] == failure
            and {'stage': 'providerCatalog', 'failure': failure} in observed['report']['observations'],
            'smtp-client-protected-input-startup-refusal')
    return {'stage': 'providerCatalog', 'code': 'unavailable', 'exitStatus': 1}


def startup_refusals(client, binary, config):
    """Run the actual node against one changed input at a time in its private fixture."""
    directory = config.parent
    active = directory / 'client-identities' / FIRST
    saved = directory / 'original-private-bundle'
    refusals = {}
    active.rename(saved)
    try:
        for case in ('missing', 'group-writable', 'symlink', 'oversized'):
            if case == 'symlink':
                active.symlink_to(saved)
            elif case != 'missing':
                # Only a synthetic placeholder ever gets a writable group mode.
                active.write_bytes(b'x' * (4097 if case == 'oversized' else 1))
                active.chmod(0o620 if case == 'group-writable' else 0o600)
            # Startup commits supply-chain state before opening the secret store.
            # Reusing it would test recovery instead of the next changed input.
            settings = read_json(config)
            settings['dataDirectory'] = 'refusal-' + case
            trial = directory / ('refusal-' + case + '.json')
            write_json(trial, settings)
            node = Process([str(binary), 'serve', '--config', str(trial)], directory,
                           dict(client.environment, HOME=str(directory)), client.cancellation, maximum=32768)
            try:
                result = node.complete(min(client.deadline, time.monotonic() + 30))
                require(node.owner.finished, 'smtp-client-refused-node-not-reaped')
                refusals[case] = check_refusal(result)
            finally:
                node.close()
            active.unlink(missing_ok=True)
    finally:
        saved.replace(active)
    return refusals


def replace_installed_inputs(directory):
    """Neither an edit to a file nor a new inode may change a live secret generation."""
    root = directory / 'client-identities'
    for name in (FIRST, SECOND):
        source = root / name
        before = source.stat()
        replacement = directory / 'public-placeholder'
        with os.fdopen(os.open(replacement, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as stream:
            stream.write(b'no-client-identity')
        replacement.replace(source)
        require(not os.path.samestat(before, source.stat()), 'smtp-client-original-file-still-installed')


def grant(client, node, publication, consumer, reference):
    capability, profile, operation, kind = PROVIDER
    require(reference in (FIRST, SECOND), 'smtp-client-identity-unknown')
    if reference == FIRST:
        record = next(row for row in node.startup_record['providers'] if row['id'] == 'secrets')
        require(record['profile'] == profile and record['capability'] == capability
                and int(record['configurationEpoch']) == 1, 'smtp-client-secret-provider')
        policy(client, 'provider-binding', 'smtp-key-installed', {'formatVersion': 1, 'tenant': 'examples',
            'capability': capability, 'providerProfile': profile, 'configurationDigest': record['configurationDigest'],
            'configurationEpoch': 1, 'restriction': {'operations': [operation]}})
    name = 'smtp-key-' + reference
    policy(client, 'policy', name, {'formatVersion': 1, 'tenant': 'examples', 'rules': [{
        'id': 'identity', 'effect': 'allow', 'principals': [{'kind': 'administrator', 'subject': 'workflow-operator'}],
        'services': [consumer], 'publications': [publication], 'capability': capability, 'operations': [operation],
        'resources': {'kind': kind, 'references': [reference]},
        # LocalSecretProvider prepays the configured maximum value and its
        # disclosure metadata before looking up the actual bundle.
        'ceiling': {'operations': 1, 'inputBytes': 4096, 'outputBytes': 16384 + 1024, 'wallTimeMillis': 5000}}]})
    return {'capability': capability, 'policy': name}


def trust(peer, directory, reference, *, after_noop=None):
    # A new SSL context has no session cache shared with the old identity.
    require(not peer.clients and peer.pending_trust is None and reference in (FIRST, SECOND),
            'smtp-client-rotation-not-idle')
    server = directory.parent / 'smtp-certificates'
    cert = directory / (reference + '.pem')
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.options |= ssl.OP_NO_TICKET | ssl.OP_NO_RENEGOTIATION
    context.load_cert_chain(server / 'server.pem', server / 'server.key')
    context.load_verify_locations(cafile=str(cert))
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    context.verify_mode = ssl.CERT_REQUIRED
    fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text(encoding='ascii'))).hexdigest()
    if after_noop is None:
        peer.context = context
    else:
        require(reference == SECOND and after_noop != fingerprint and peer.context.verify_mode == ssl.CERT_REQUIRED,
                'smtp-client-rotation-needs-current-identity')
        peer.pending_trust = (after_noop, fingerprint, context)
    return fingerprint


def exercise(peer, alternate, directory, observe, replace):
    def call(label, reference, expected, *, mode=0, port=None, contacts=1):
        before = len(peer.sessions)
        observe(label, port or peer.port, [expected], None, [contacts, 0], mode,
                {'serverName': peer.server_name, 'rootPEM': peer.root_pem, 'identity': reference})
        require(len(peer.sessions) == before + contacts, 'smtp-client-connection-count')
        if not contacts:
            return
        session = peer.sessions[-1]
        if expected == 'authenticated':
            require(session.get('clientCertificate') == current and session['upgraded']
                    and session['version'] == ('TLSv1.2' if mode else 'TLSv1.3')
                    and session['noop'] and session['quit'] and not session['handshakeRefused'],
                    'smtp-client-verified-identity')
        else:
            require(session['handshakeRefused'] and not session['noop'] and not session['quit']
                    and 'clientCertificate' not in session, 'smtp-client-old-key-accepted')

    current = trust(peer, directory, FIRST)
    call('ungranted-identity', SECOND, 'identity-denied', contacts=0)
    call('ungranted-port', FIRST, 'session-refused', port=alternate.port, contacts=0)
    call('first-identity', FIRST, 'authenticated')
    replacement = trust(peer, directory, SECOND, after_noop=current)
    call('first-tls12', FIRST, 'authenticated', mode=1)
    require(peer.pending_trust is None and peer.sessions[-1].get('nextClientCertificate') == replacement,
            'smtp-client-live-rotation-not-observed')
    previous, current = current, replacement
    call('retired-identity', FIRST, 'session-refused')
    replace(SECOND)
    call('superseded-grant', FIRST, 'identity-denied', contacts=0)
    call('second-identity', SECOND, 'authenticated')
    call('second-tls12', SECOND, 'authenticated', mode=1)
    return {'previousCertificate': previous, 'currentCertificate': current,
            'liveRotation': {'boundary': 'authenticated-noop-before-reply', 'original': 'Ed25519',
                             'replacement': 'ECDSA-P256'},
            'guestVisible': True, 'sessions': peer.sessions}
