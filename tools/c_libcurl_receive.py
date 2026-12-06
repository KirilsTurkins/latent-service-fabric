"""Compare paused binary response callbacks in the signed and native libcurl clients."""
from concurrent.futures import ThreadPoolExecutor
import os
import socket

from tools.build_process import run_bounded_result
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT

BODY = bytes.fromhex('00ff41805a')
CASES = (
    ('receive-paused', 'D', {'ok': 'curl-0/http-200/resume-0/redelivered-1/reentered-1/accepted-5'}),
    ('receive-refused', 'F', {'err': 'curl-42/http-200/resume-23/redelivered-1/reentered-1/accepted-0'}),
)


def stock_reference(binary, cases, http_exchange):
    rows = []
    with socket.create_server(('127.0.0.1', 0)) as listener, ThreadPoolExecutor(max_workers=1) as peer:
        url = f'http://127.0.0.1:{listener.getsockname()[1]}/receive'
        for label, mode, expected in CASES:
            incoming = peer.submit(http_exchange, [listener], path='/receive', payload=BODY,
                                   callback_refusal=mode == 'F')
            result = run_bounded_result([str(binary), mode, url], binary.parent,
                                        {'PATH': os.defpath, 'LC_ALL': 'C', 'TZ': 'UTC'}, 15, 65536)
            value = result.stdout.decode('ascii').strip()
            signed = next(row for row in cases if row['case'] == label)
            require(result.returncode == 0 and value == next(iter(expected.values())) and
                    signed['value'] == [expected] and signed['contacts'] == 1, 'libcurl-receive-stock-result-' + label)
            wire = incoming.result(timeout=10)
            # Close times are measured independently in each process.
            for observation in (wire, signed['peer']):
                if mode == 'F':
                    require(observation['callbackRefusalClose'] in ('eof', 'reset'), 'libcurl-receive-refusal-closed')
                require(observation['requestLine'] == 'GET /receive HTTP/1.1' and observation['status'] == 200 and
                        not observation['authorizationPresent'] and observation['declaredLength'] == len(BODY) and
                        observation['responseBodyHex'] == BODY.hex(), 'libcurl-receive-stock-wire-' + label)
            rows.append({'case': label, 'value': value, 'peer': wire})
    return {'executable': file_identity(binary), 'application': file_identity(ROOT / 'tools/fixtures/c-libcurl/http-receive.h'),
            'cases': rows}
