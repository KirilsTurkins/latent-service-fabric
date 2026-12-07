"""Observe an owned Linux process before, during and after its single TCP connection."""
import os
from pathlib import Path
import socket
import sys
import tempfile
import time

from tools import sdk_client_residency as live, sdk_network_residency as receipts
from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import Process, require
from tools.phase3_resource_identity import file_identity
from tools.phase3_resource_os import Probe


CHILD = """import socket, sys, time
from pathlib import Path
def until_file(name):
    deadline = time.monotonic() + 8
    while not Path(name).exists():
        if time.monotonic() >= deadline:
            raise TimeoutError(name)
        time.sleep(0.01)

Path('ready').touch()
until_file('start')
with socket.create_connection(('127.0.0.1', int(sys.argv[1])), timeout=8) as peer:
    retained = bytearray(1024 * 1024)
    peer.sendall(b'x')
    if peer.recv(1) != b'y':
        raise ValueError('unexpected reference reply')
Path('closed').touch()
until_file('observed')
"""


def wait_for(path, process):
    until = time.monotonic() + 8
    while not path.exists():
        require(not process.owner.exited() and time.monotonic() < until, 'sdk-residency-reference-readiness')
        time.sleep(0.01)


def run():
    with tempfile.TemporaryDirectory(prefix='lsf-socket-residency-') as name, owned_cancellation() as cancellation, \
            socket.create_server(('127.0.0.1', 0)) as listener:
        directory = Path(name)
        executable = Path(sys.executable).resolve()
        original = file_identity(executable)
        environment = {'PATH': os.defpath, 'LC_ALL': 'C', 'LD_LIBRARY_PATH': str(Path(sys.base_prefix) / 'lib')}
        process = Process([str(executable), '-I', '-B', '-c', CHILD, str(listener.getsockname()[1])],
                          directory, environment, cancellation)
        try:
            wait_for(directory / 'ready', process)
            probe = Probe(process, original)
            before = live.process_metrics(probe)
            (directory / 'start').touch()
            listener.settimeout(8)
            with listener.accept()[0] as peer:
                peer.settimeout(8)
                require(peer.recv(1) == b'x', 'sdk-residency-reference-request')
                connected = live.process_metrics(probe)
                require(connected['tcpConnections'] == before['tcpConnections'] + 1,
                        'sdk-residency-reference-connected')
                peer.sendall(b'y')
            wait_for(directory / 'closed', process)
            after = live.process_metrics(probe)
            require(after['tcpConnections'] == before['tcpConnections'], 'sdk-residency-reference-retired')
            result = receipts.report('original-socket', [('before', before), ('connected', connected), ('after', after)],
                                     original['sha256'], None)
            require(result['node']['processId'] == process.owner.process.pid
                    and result['checkpoints'][1]['rootRssBytes'] > 0, 'sdk-residency-reference-original-process')
            (directory / 'observed').touch()
            require(process.complete(time.monotonic() + 8).returncode == 0, 'sdk-residency-reference-process-exit')
            return result
        finally:
            process.close()
