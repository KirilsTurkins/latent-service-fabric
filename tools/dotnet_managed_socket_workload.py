"""Stock and signed CLR cancellation callbacks using the original connected stream."""
import select
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from tools.dotnet_guest.runtime import ACTIVATION, WALL
from tools.dotnet_task_runtime_probe import OPERATIONS
from tools.phase2_operator_process import require
from tools.qualify_c_stream_authority import install_policy

MODES = ('constructor', 'rearm', 'context', 'periodic-cancel', 'periodic-coalesce', 'wait-timeout', 'wait-cancel')
COMPLETED = 'one cancellation callback on the original connection'
CONTEXT = 'tasks=A/B/empty, callbacks=B/A, caller=root'


def timed_peer(listener):
    require(select.select([listener], [], [], 12)[0] == [listener], 'managed-socket-timer-contact')
    connection, _ = listener.accept()
    with connection:
        connection.settimeout(8)
        require(connection.recv(1) == b'O', 'managed-socket-start')
        started = time.monotonic()
        connection.sendall(b'G')
        require(connection.recv(1) == b'T', 'managed-socket-timer-callback')
        elapsed = time.monotonic() - started
        require(0.15 <= elapsed < 8, 'managed-socket-finite-cancellation')
        connection.sendall(b'P')
        require(connection.recv(1) == b'F', 'managed-socket-task-resumed')
        connection.sendall(b'A')
        require(connection.recv(1) == b'', 'managed-socket-single-callback-eof')
    return {'request': 'OTF', 'reply': 'GPA', 'elapsedSeconds': elapsed}


def reference(dotnet, binary, name, exchange):
    cases = {}
    for mode in ('smtp', *MODES):
        with socket.create_server(('127.0.0.1', 0), backlog=3) as listener, ThreadPoolExecutor(1) as peer:
            observed = peer.submit(exchange if mode == 'smtp' else timed_peer, listener)
            result = subprocess.check_output([dotnet, binary, str(listener.getsockname()[1]), name, mode],
                                             text=True, timeout=16).strip()
            expected = {'smtp': 'accepted NOOP and QUIT', 'context': CONTEXT,
                        'periodic-cancel': 'cancelled one waiter, resumed and disposed',
                        'periodic-coalesce': 'coalesced ticks and disposed pending waiter',
                        'wait-timeout': 'one wait timed out, original reply received',
                        'wait-cancel': 'one wait cancelled, original reply received'}.get(mode, COMPLETED)
            require(result == expected,
                    'managed-socket-stock-' + mode)
            cases[mode] = {'result': result, 'commands' if mode == 'smtp' else 'observation': observed.result(timeout=12)}
    return dict(cases['smtp'], entryPoints=cases)


def scenarios(port, alternate, stock):
    return [('allowed', f'smtp:{port}', stock['result']),
            *((mode, f'{mode}:{port}', stock['entryPoints'][mode]['result']) for mode in MODES),
            ('alternate', f'rearm:{alternate}', None), ('fresh', f'smtp:{port}', stock['result'])]


def grants(client, node, publication, service):
    providers = {row['capability']: row for row in node.startup_record['providers']}
    ceiling = {'operations': 4096, 'inputBytes': 0, 'outputBytes': 32768, 'wallTimeMillis': 5000}
    wall = install_policy(client, providers[WALL], 'wall-tasks-installed', 'managed-socket-wall',
                          publication, {'kind': 'clock'}, ['now-unix-millis'], ceiling, service=service)
    activation = install_policy(client, providers[ACTIVATION], 'activation-tasks-installed', 'managed-socket-activation',
                                publication, {'kind': 'clock'}, OPERATIONS, ceiling, service=service)
    return wall, activation
