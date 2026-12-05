"""Compare libcurl's paused application reads with the HTTP bytes received by one peer."""
from concurrent.futures import ThreadPoolExecutor
import select
import socket

from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT

BODY = b'A\x00B\xffCDE'
CASES = (
    ('upload-fixed', 'V', {'ok': 'curl-0/http-204/supplied-7/resumed-1'}),
    ('upload-chunked', 'W', {'ok': 'curl-0/http-204/supplied-7/resumed-1'}),
    ('upload-abort', 'Z', {'err': 'curl-42/http-0/supplied-3/resumed-1'}),
)


def chunked_body(wire):
    body = bytearray()
    for _ in range(len(BODY) + 1):
        field = wire.readline(16)
        require(field.endswith(b'\r\n') and 1 <= len(field[:-2]) <= 2
                and all(byte in b'0123456789abcdefABCDEF' for byte in field[:-2]),
                'libcurl-upload-chunk-size')
        size = int(field[:-2], 16)
        if size == 0:
            require(wire.readline(4) == b'\r\n', 'libcurl-upload-final-chunk')
            return bytes(body)
        require(size <= len(BODY) - len(body), 'libcurl-upload-chunk-bound')
        data = wire.read(size)
        require(len(data) == size and wire.read(2) == b'\r\n', 'libcurl-upload-chunk-bytes')
        body.extend(data)
    raise ValueError('libcurl-upload-missing-final-chunk')


def exchange(peers, mode):
    require(select.select(peers, [], [], 10)[0] == [peers[0]], 'libcurl-upload-original-peer')
    connection, _ = peers[0].accept()
    with connection:
        connection.settimeout(6)
        with connection.makefile('rb') as wire:
            request = wire.readline(128)
            if not request and mode == 'Z':
                return {'framing': 'none', 'bodyHex': '', 'completed': False, 'contacts': 1}
            require(request == b'PUT /upload HTTP/1.1\r\n', 'libcurl-upload-method-and-path')
            headers = []
            for _ in range(16):
                line = wire.readline(256)
                if line == b'\r\n':
                    break
                require(line.endswith(b'\r\n'), 'libcurl-upload-header-line')
                headers.append(line[:-2].lower())
            else:
                raise ValueError('libcurl-upload-header-count')
            sized = b'content-length: 7' in headers
            chunked = b'transfer-encoding: chunked' in headers
            require(sized == (mode != 'W') and chunked == (mode == 'W'), 'libcurl-upload-framing')
            data = chunked_body(wire) if chunked else wire.read(len(BODY))
            if mode == 'Z':
                require(BODY[:3].startswith(data) and wire.read(1) == b'', 'libcurl-upload-abort-prefix')
            else:
                require(data == BODY, 'libcurl-upload-binary-body')
                connection.sendall(b'HTTP/1.1 204 No Content\r\nConnection: close\r\n\r\n')
                connection.shutdown(socket.SHUT_WR)
                require(wire.read(1) == b'', 'libcurl-upload-peer-close')
            return {'framing': 'chunked' if chunked else 'content-length', 'bodyHex': data.hex(),
                    'completed': mode != 'Z', 'contacts': 1}


def stock_reference(source, work, cases):
    from tools.c_libcurl_configure import build_reference
    binary, library, invoke = build_reference(source, work, 'upload-reference')
    observations = []
    with socket.create_server(('127.0.0.1', 0)) as peer, ThreadPoolExecutor(max_workers=1) as worker:
        for label, mode, expected in CASES:
            incoming = worker.submit(exchange, [peer], mode)
            result = invoke(label, [binary, mode, 'http://127.0.0.1:' + str(peer.getsockname()[1]) + '/upload'], 10)
            value = result.decode('ascii').strip()
            wire = incoming.result(timeout=10)
            signed = next(row for row in cases if row['case'] == label)
            require(signed['value'] == [expected] and value == next(iter(expected.values())),
                    'libcurl-upload-stock-api-' + label)
            require(wire == signed['peer'], 'libcurl-upload-stock-wire-' + label)
            observations.append({'case': label, 'value': value, 'peer': wire})
    return {'library': file_identity(library), 'executable': file_identity(binary),
            'application': file_identity(ROOT / 'tools/fixtures/c-libcurl/http-upload.h'), 'cases': observations}
