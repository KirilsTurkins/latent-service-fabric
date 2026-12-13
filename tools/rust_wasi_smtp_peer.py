"""Observe the unmodified SMTP client on native and signed sockets with one local peer."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import os
import select
import shutil
import socket
import ssl
import subprocess

from tools.build_observation import build_environment
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import fresh

CASES = (('accepted', 'accepted'), ('recipient-refused', 'rejected'),
         ('lost-final-reply', 'lost'), ('fresh-delivery', 'accepted'))
# lettre 0.11.26 bounds the whole response, including continuation lines.
RESPONSE_BYTES = 100_000
PARSER_CASES = (('exact-limit', 'exact'), ('overlong-line', 'overlong'),
                ('aggregate-limit', 'aggregate'), ('unterminated', 'partial'),
                ('fresh-delivery', 'accepted'))
TLS_MESSAGE = b'Subject: ordinary client\r\n\r\nmessage\r\n'
TLS_CASES = (
    ('tls12', 'accepted', '2', 'valid'), ('tls13', 'accepted', '3', 'valid'),
    ('not-offered', 'not-offered', '3', 'valid'), ('refused', 'refused', '3', 'valid'),
    ('wrong-name', 'trust-refused', '3', 'wrong'),
    ('wrong-root', 'trust-refused', '2', 'alternate'), ('restored', 'accepted', '2', 'valid'),
    ('lost-after-data', 'response-lost', '3', 'valid'),
    ('fresh', 'accepted', '3', 'valid'),
)

EXPECTED = {'accepted': {'ok': '250'}, 'rejected': {'err': 'permanent error (550): recipient refused'},
            'lost': {'err': 'response error: incomplete response'}, 'exact': {'ok': '250'},
            'partial': {'err': 'response error: incomplete response'},
            'overlong': {'err': 'response error: SMTP response too large'},
            'aggregate': {'err': 'response error: SMTP response too large'}}


def greeting(disposition):
    if disposition == 'aggregate':
        return (b'220-' + b'a' * 49994 + b'\r\n') * 2
    if disposition == 'overlong':
        return b'220 ' + b'a' * (RESPONSE_BYTES - 4)
    if disposition == 'partial':
        return b'220-' + b'a' * 16380 + b'\r\n220 incomplete\r'
    if disposition == 'exact':
        return b'220 ' + b'a' * (RESPONSE_BYTES - 6) + b'\r\n'
    return b'220 mx.example.test ESMTP\r\n'


def exchange(peers, disposition, *, gate=None):
    require(disposition in EXPECTED and select.select(peers, [], [], 10)[0] == [peers[0]],
            'rust-smtp-authorized-peer')
    connection, _ = peers[0].accept()
    commands = []
    with connection, connection.makefile('rb') as wire:
        connection.settimeout(4)

        def expect(text):
            require(wire.readline(512) == text.encode('ascii') + b'\r\n', 'rust-smtp-command-' + text[:20])
            commands.append(text)

        banner = greeting(disposition)
        if gate is not None and gate.prefix_bytes is not None:
            require(gate.prefix_bytes == len(banner) - 1, 'rust-smtp-greeting-prefix')
            connection.sendall(banner[:-1])
            gate.hold_reply()
            connection.sendall(banner[-1:])
            gate = None
        else:
            connection.sendall(banner)
        if disposition in ('overlong', 'aggregate', 'partial'):
            connection.shutdown(socket.SHUT_WR)
            require(wire.read(1) == b'', 'rust-smtp-rejected-greeting-contact')
            return {'commands': [], 'deliveries': 0, 'confirmed': False, 'greetingBytes': len(banner)}
        expect('EHLO [127.0.0.1]')
        connection.sendall(b'250 mx.example.test\r\n')
        expect('MAIL FROM:<sender@example.test>')
        connection.sendall(b'250 accepted\r\n')
        expect('RCPT TO:<recipient@example.test>')
        if disposition == 'rejected':
            connection.sendall(b'550 recipient refused\r\n')
        else:
            connection.sendall(b'250 accepted\r\n')
            expect('DATA')
            connection.sendall(b'354 send DATA\r\n')
            for line in ('Subject: ordinary client', '', '...message', '.'):
                expect(line)
            if disposition in ('accepted', 'exact'):
                if gate is not None:
                    gate.hold_reply()
                connection.sendall(b'250 enqueued\r\n')
        if disposition != 'lost':
            expect('QUIT')
            connection.sendall(b'221 closing\r\n')
    return {'commands': commands, 'deliveries': int(disposition != 'rejected'),
            'confirmed': disposition in ('accepted', 'exact'), 'greetingBytes': len(banner)}


def stock_tls_cases(binary, materials):
    from tools.c_libcurl_starttls import session
    rows = []
    with socket.create_server(('127.0.0.1', 0), backlog=3) as listener, ThreadPoolExecutor(max_workers=1) as pool:
        for label, mode, version, material in TLS_CASES:
            pending = pool.submit(session, [listener], mode, version, materials[material],
                                  greeting=b'EHLO [127.0.0.1]', message=TLS_MESSAGE)
            result = subprocess.run([binary, str(listener.getsockname()[1])], capture_output=True, timeout=16, check=True)
            kind, _, value = result.stdout.decode('utf-8').strip().partition(':')
            peer = pending.result(timeout=12)
            require(kind == ('ok' if mode == 'accepted' else 'err') and (value == '250' if kind == 'ok' else bool(value))
                    and peer['dataCommitted'] == (mode in ('accepted', 'response-lost'))
                    and peer['replyAfterCommit'] == (mode == 'accepted')
                    and not select.select([listener], [], [], 0.1)[0], 'rust-starttls-stock-result-' + label)
            if label == 'wrong-name':
                require('not valid for name "mail.sdk.test"' in value, 'rust-starttls-certificate-identity')
            elif label == 'wrong-root':
                # Both fixture roots have the same subject. A verifier that tries
                # the trusted key for the replacement leaf reports BadSignature.
                require(any('invalid peer certificate: ' + reason in value
                            for reason in ('BadSignature', 'UnknownIssuer')), 'rust-starttls-certificate-issuer')
            rows.append({'case': label, 'value': {kind: value}, 'peer': peer})
    return rows


def tls_materials(directory):
    from tools.run_oci_registry_tests import tls_certificates
    valid, wrong, alternate = directory / 'valid', directory / 'wrong', directory / 'alternate'
    valid.mkdir(mode=0o700)
    wrong.mkdir(mode=0o700)
    alternate.mkdir(mode=0o700)
    tls_certificates(valid, dns_names=('mail.sdk.test',))
    tls_certificates(wrong, dns_names=('wrong.sdk.test',), authority=valid)
    tls_certificates(alternate, dns_names=('mail.sdk.test',))
    return {'valid': valid, 'wrong': wrong, 'alternate': alternate}


def issuer_digests(materials):
    def fingerprint(name):
        pem = (materials[name] / 'ca.pem').read_text(encoding='ascii')
        return 'sha256:' + hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()

    roots = {key: fingerprint(key) for key in ('valid', 'alternate')}
    require(roots['valid'] != roots['alternate'], 'rust-starttls-distinct-roots')
    return roots


def stock(work: Path, application: Path, outside: Path, package: str, cargo: Path, *,
          cache: Path, target: Path, tls=None, diagnostics: Path | None = None, parser=False):
    from tools.rust_capsule_build import Commands

    work.mkdir(mode=0o700)
    project = work / 'source'
    project.mkdir()
    for name in ('Cargo.toml', 'Cargo.lock', 'rust-toolchain.toml'):
        shutil.copyfile(application / name, project / name)
    for name in ('src', 'wit', 'vendor'):
        shutil.copytree(application / name, project / name)
    shutil.copytree(outside, work / 'outside-developer-library')
    binary_source = project / 'src/bin/smtp-reference.rs'
    binary_source.parent.mkdir()
    binary_source.write_text(
        'fn main() {\n    let port = std::env::args().nth(1).unwrap().parse::<u16>().unwrap();\n'
        '    match ' + package.replace('-', '_') + '::submit(port) {\n'
        '        Ok(code) => println!("ok:{code}"),\n'
        '        Err(reason) => println!("err:{reason}"),\n    }\n}\n', encoding='utf-8')
    toolchain = cargo.parent.resolve(strict=True)
    env = build_environment(work)
    # Cargo invokes rustc from PATH by default. A rustup proxy can try to install
    # guest components while native dependency build scripts run concurrently.
    env.update(CARGO_HOME=str(cache), CARGO_INCREMENTAL='0', CARGO_TARGET_DIR=str(target),
               RUSTC=str(toolchain / 'rustc'), RUSTDOC=str(toolchain / 'rustdoc'), RUSTUP_AUTO_INSTALL='0',
               PATH=os.pathsep.join((str(toolchain), env['PATH'])))
    commands = Commands(project, fresh(diagnostics) if diagnostics is not None else work, env)
    commands.run('stock-fetch', cargo, 'fetch', '--locked', '--target', 'x86_64-unknown-linux-gnu')
    commands.run('stock-build', cargo, 'build', '--locked', '--offline', '--release', '--bin', 'smtp-reference')
    require((application / 'Cargo.lock').read_bytes() == (project / 'Cargo.lock').read_bytes()
            and (outside / 'src/lib.rs').read_bytes() == (work / 'outside-developer-library/src/lib.rs').read_bytes(),
            'rust-smtp-stock-original-inputs')
    binary = target / 'release/smtp-reference'
    if tls is not None:
        rows = stock_tls_cases(binary, tls)
    else:
        rows = []
        with socket.create_server(('127.0.0.1', 0), backlog=3) as sock, ThreadPoolExecutor(max_workers=1) as pool:
            for label, disposition in (CASES + PARSER_CASES if parser else CASES):
                pending = pool.submit(exchange, [sock], disposition)
                result = subprocess.run([binary, str(sock.getsockname()[1])], capture_output=True, timeout=12, check=True)
                kind, _, message = result.stdout.decode('utf-8').strip().partition(':')
                require({kind: message} == EXPECTED[disposition], 'rust-smtp-stock-result-' + label)
                peer = pending.result(timeout=8)
                require(not select.select([sock], [], [], 0.1)[0], 'rust-smtp-stock-no-reconnect')
                rows.append({'case': label, 'value': {kind: message}, 'peer': peer})
    return {'lock': file_identity(project / 'Cargo.lock'), 'source': file_identity(outside / 'src/lib.rs'),
            'binary': file_identity(binary), 'cases': rows[:len(CASES)] if parser else rows,
            **({'parserCases': rows[len(CASES):]} if parser else {})}
