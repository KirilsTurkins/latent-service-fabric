"""Compare paused binary response callbacks in the signed and native libcurl clients."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import tempfile
import os
import socket

from tools.build_process import run_bounded_result
from tools.phase2_operator_process import require
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import ROOT

# Gross process and guest ceilings cover different allocations. These are independent observations.
ALLOCATION_CASES = (
    ('copied-4mib', 'Y', 'copy-0/source-4194304', 'copy-0/source-4194304'),
    ('held-8mib', 'H', 'held/source-8388608', 'held/source-8388608'),
    ('copy-8mib', 'Q', 'copy-0/source-8388608', None),
    ('copy-18mib', 'R', 'copy-27/source-18874368', None),
    ('fresh-copy-after-exhaustion', 'Y', 'copy-0/source-4194304', 'copy-0/source-4194304'),
)


def allocation_marker(mode):
    return b'C\0\xff' + mode.encode('ascii')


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


def stock_allocation_reference(binary, cases, post_exchange):
    # Linux accounts both heap and anonymous allocations against this process's data limit.
    prlimit = shutil.which('prlimit')
    require(prlimit is not None, 'libcurl-stock-linux-data-limit-utility')
    limit = 32 * 1024 * 1024
    rows = []
    with tempfile.TemporaryDirectory() as work, socket.create_server(('127.0.0.1', 0)) as listener, \
            ThreadPoolExecutor(max_workers=1) as peer:
        url = f'http://127.0.0.1:{listener.getsockname()[1]}/submit'
        for label, mode, native_result, signed_result in ALLOCATION_CASES:
            incoming = peer.submit(post_exchange, [listener], Path(work) / label, allocation_marker(mode), 'created')
            result = run_bounded_result([prlimit, f'--data={limit}:{limit}', '--', str(binary), mode, url],
                                        binary.parent, {'PATH': os.defpath, 'LC_ALL': 'C'}, 15, 65536)
            value = native_result + '/send-0/http-201'
            require(result.returncode == 0 and result.stdout.decode('ascii').strip() == value,
                    'libcurl-stock-original-allocation-result-' + label)
            wire = incoming.result(timeout=12)
            signed = next(row for row in cases if row['case'] == label)
            if signed_result is None:
                require(signed['error'] == 'resource-exhausted' and signed['contacts'] == 0,
                        'libcurl-original-activation-memory-refusal-' + label)
            else:
                require(signed['value'] == [{'ok': signed_result + '/send-0/http-201'}] and
                        signed['contacts'] == 1 and signed['peer'] == wire,
                        'libcurl-signed-stock-allocation-and-recovery-' + label)
            rows.append({'case': label, 'value': value, 'peer': wire})
    return {'executable': file_identity(binary), 'application': file_identity(ROOT / 'tools/fixtures/c-libcurl/http-allocation.h'),
            'linuxDataLimitBytes': limit, 'cases': rows}
