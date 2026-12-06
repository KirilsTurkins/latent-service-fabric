"""Observe the unmodified SMTP client on native and signed sockets with one local peer."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import select
import shutil
import socket
import subprocess

from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity

CASES = (('accepted', 'accepted'), ('recipient-refused', 'rejected'),
         ('lost-final-reply', 'lost'), ('fresh-delivery', 'accepted'))
EXPECTED = {'accepted': {'ok': '250'}, 'rejected': {'err': 'permanent error (550): recipient refused'},
            'lost': {'err': 'response error: incomplete response'}}


def exchange(peers, disposition):
    require(disposition in EXPECTED and select.select(peers, [], [], 10)[0] == [peers[0]],
            'rust-smtp-authorized-peer')
    connection, _ = peers[0].accept()
    commands = []
    with connection, connection.makefile('rb') as wire:
        connection.settimeout(4)

        def expect(text):
            require(wire.readline(512) == text.encode('ascii') + b'\r\n', 'rust-smtp-command-' + text[:20])
            commands.append(text)

        connection.sendall(b'220 mx.example.test ESMTP\r\n')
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
            for line in ('Subject: ordinary client', '', '...message', '', '.'):
                expect(line)
            if disposition == 'accepted':
                connection.sendall(b'250 enqueued\r\n')
        if disposition != 'lost':
            expect('QUIT')
            connection.sendall(b'221 closing\r\n')
    return {'commands': commands, 'deliveries': int(disposition != 'rejected'),
            'confirmed': disposition == 'accepted'}


def stock(work: Path, application: Path, outside: Path, package: str, cargo: Path, *, cache: Path, target: Path):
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
    env = dict(os.environ)
    env.update(CARGO_HOME=str(cache), CARGO_INCREMENTAL='0', CARGO_TARGET_DIR=str(target))
    commands = Commands(project, work, env)
    commands.run('stock-fetch', cargo, 'fetch', '--locked', '--target', 'x86_64-unknown-linux-gnu')
    commands.run('stock-build', cargo, 'build', '--locked', '--offline', '--release', '--bin', 'smtp-reference')
    require((application / 'Cargo.lock').read_bytes() == (project / 'Cargo.lock').read_bytes()
            and (outside / 'src/lib.rs').read_bytes() == (work / 'outside-developer-library/src/lib.rs').read_bytes(),
            'rust-smtp-stock-original-inputs')
    binary = target / 'release/smtp-reference'
    rows = []
    with socket.create_server(('127.0.0.1', 0), backlog=3) as sock, ThreadPoolExecutor(max_workers=1) as pool:
        for label, disposition in CASES:
            pending = pool.submit(exchange, [sock], disposition)
            result = subprocess.run([binary, str(sock.getsockname()[1])], capture_output=True, timeout=12, check=True)
            kind, _, message = result.stdout.decode('utf-8').strip().partition(':')
            require({kind: message} == EXPECTED[disposition], 'rust-smtp-stock-result-' + label)
            peer = pending.result(timeout=8)
            require(not select.select([sock], [], [], 0.1)[0], 'rust-smtp-stock-no-reconnect')
            rows.append({'case': label, 'value': {kind: message}, 'peer': peer})
    return {'lock': file_identity(project / 'Cargo.lock'), 'source': file_identity(outside / 'src/lib.rs'),
            'binary': file_identity(binary), 'cases': rows}
