"""Stock and signed CLR cancellation callbacks using the original connected stream."""
import select
import socket
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from tools.dotnet_guest.runtime import ACTIVATION, WALL
from tools.dotnet_mailkit_message_peer import MESSAGES, message_exchange
from tools.dotnet_task_runtime_probe import OPERATIONS
from tools.phase2_operator_process import require
from tools.qualify_c_stream_authority import install_policy

HEAP_CAPTURES = {'heap-empty': 'empty task capture released', 'heap-held': '262144-byte task capture released'}


def heap_peer(connection, mode):
    def observe(phase):
        # Read exactly one fixed-size frame; a TCP write can arrive in pieces.
        frame = bytearray()
        while len(frame) < 25:
            part = connection.recv(25 - len(frame))
            require(part, 'managed-heap-short-frame')
            frame.extend(part)
        require(frame[0] == ord(phase), 'managed-heap-phase')
        allocated, live, collections = struct.unpack_from('<qqq', frame, 1)
        require(allocated > 0 and live > 0 and collections > 0, 'managed-heap-positive-counters')
        return {'totalAllocatedBytes': allocated, 'managedBytes': live, 'gen0Collections': collections}

    before, held = observe('B'), observe('H')
    length = 256 * 1024 if mode == 'heap-held' else 0
    require(held['totalAllocatedBytes'] - before['totalAllocatedBytes'] >= length
            and held['managedBytes'] >= length and held['gen0Collections'] > before['gen0Collections'],
            'managed-heap-allocation-and-collection')
    connection.sendall(b'P')
    released = observe('F')
    require(released['totalAllocatedBytes'] >= held['totalAllocatedBytes']
            and released['gen0Collections'] > held['gen0Collections'], 'managed-heap-release-collection')
    connection.sendall(b'A')
    require(connection.recv(1) == b'', 'managed-heap-complete')
    return {'request': 'BHF', 'reply': 'PA', 'captureBytes': length,
            'before': before, 'held': held, 'released': released}


EVENT_WAITS = {
    'event-timeout': 'timed out, same event signalled by peer',
    'event-cancel': 'cancelled with original token, same event signalled by peer',
    'event-nested': 'two waiters on one event, same event signalled by peer',
}


SEMAPHORE_WAITS = {
    'semaphore-handoff': 'two permits handed to two pending callers',
    'semaphore-timeout': 'timed out, independent caller received one permit',
    'semaphore-cancel': 'cancelled with original token, independent caller received one permit',
}

SPIN_WAITS = {
    'acquire-worker': 'producer completed during CPU polling',
    'acquire-nested': 'nested producer completed during CPU polling',
    'threadlocal-nested': 'independent root and nested thread-local values',
    'threadlocal-factory': 'thread-local factory retried and disposal preserved',
    'spin-worker': 'queued worker published',
    'spin-nested': 'nested queued workers published',
    'spin-conditions': 'zero timeout, deadline and original predicate exception',
}

ASYNC_CANCELLATION = {
    'cancel-async-reentrant': 'reentrant, callbacks=LNUF, caller=caller',
    'cancel-async-errors': 'two original errors, callbacks=LNUF, caller=caller',
    'cancel-async-linked': 'linked, callbacks=LNUF, caller=caller',
}
FLUSHES = dict.fromkeys(('flush-queued', 'flush-delayed'), 'queued original connection flush')
MODES = ('constructor', 'rearm', 'context', 'periodic-cancel', 'periodic-coalesce', 'wait-timeout', 'wait-cancel', *FLUSHES,
         *ASYNC_CANCELLATION, *HEAP_CAPTURES, *EVENT_WAITS, *SEMAPHORE_WAITS, *SPIN_WAITS)
COMPLETED = 'one cancellation callback on the original connection'
CONTEXT = 'tasks=A/B/empty, callbacks=B/A, caller=root'


def observe_peer(listener, mode, gate=None):
    require(select.select([listener], [], [], 12)[0] == [listener], 'managed-socket-timer-contact')
    connection, _ = listener.accept()
    with connection:
        connection.settimeout(8)
        if mode in HEAP_CAPTURES:
            return heap_peer(connection, mode)
        require(connection.recv(1) == b'O', 'managed-socket-start')
        started = time.monotonic()
        connection.sendall(b'G')
        marker = b'Q' if mode in ASYNC_CANCELLATION else b'T'
        require(connection.recv(1) == marker, 'managed-socket-callback')
        elapsed = time.monotonic() - started
        if gate is not None:
            gate.hold_reply()
        if mode not in ASYNC_CANCELLATION and mode not in FLUSHES and mode not in ('semaphore-handoff', 'spin-worker', 'spin-nested', 'threadlocal-nested', 'threadlocal-factory', 'acquire-worker', 'acquire-nested'):
            require(0.15 <= elapsed < 8, 'managed-socket-finite-cancellation-ms-' + str(round(elapsed * 1000)))
        connection.sendall(b'P')
        require(connection.recv(1) == b'F', 'managed-socket-task-resumed')
        connection.sendall(b'A')
        require(connection.recv(1) == b'', 'managed-socket-single-callback-eof')
    return {'request': 'O' + marker.decode('ascii') + 'F', 'reply': 'GPA', 'elapsedSeconds': elapsed}


def apm_peer(listener):
    require(select.select([listener], [], [], 12)[0] == [listener], 'managed-apm-contact')
    connection, _ = listener.accept()
    with connection:
        connection.settimeout(8)
        require(connection.recv(1) == b'P', 'managed-apm-original-stream')
        connection.sendall(b'A')
        require(connection.recv(1) == b'', 'managed-apm-close')
    return {'request': 'P', 'reply': 'A'}


def reference(dotnet, binary, name, exchange):
    cases = {}
    for mode in ('smtp', 'smtp-host', 'apm', *MESSAGES, *MODES):
        with socket.create_server(('127.0.0.1', 0), backlog=3) as listener, ThreadPoolExecutor(1) as peer:
            smtp = mode in ('smtp', 'smtp-host')
            if smtp:
                observed = peer.submit(exchange, listener)
            elif mode in MESSAGES:
                observed = peer.submit(message_exchange, listener, mode, name)
            elif mode == 'apm':
                observed = peer.submit(apm_peer, listener)
            else:
                observed = peer.submit(observe_peer, listener, mode)
            operation = 'host-message' if mode in MESSAGES else mode
            result = subprocess.check_output([dotnet, binary, str(listener.getsockname()[1]), name, operation],
                                             text=True, timeout=16).strip()
            expected = {'smtp': 'accepted NOOP and QUIT', 'smtp-host': 'accepted NOOP and QUIT',
                        'apm': 'callback and state preserved', 'context': CONTEXT,
                        'periodic-cancel': 'cancelled one waiter, resumed and disposed',
                        'periodic-coalesce': 'coalesced ticks and disposed pending waiter',
                        'wait-timeout': 'one wait timed out, original reply received',
                        'wait-cancel': 'one wait cancelled, original reply received',
                        **MESSAGES, **FLUSHES, **ASYNC_CANCELLATION, **HEAP_CAPTURES, **EVENT_WAITS, **SEMAPHORE_WAITS, **SPIN_WAITS}.get(mode, COMPLETED)
            require(result == expected,
                    'managed-socket-stock-' + mode)
            cases[mode] = {'result': result, 'commands' if smtp else 'observation': observed.result(timeout=12)}
    return dict(cases['smtp'], entryPoints=cases)


def scenarios(port, alternate, stock):
    return [('allowed', f'smtp:{port}', stock['result']),
            *((mode, f'{mode}:{port}', stock['entryPoints'][mode]['result']) for mode in ('smtp-host', 'apm', *MODES)),
            *((case, f'host-message:{port}', stock['entryPoints'][case]['result']) for case in MESSAGES),
            ('denied-host', f'host-message:{alternate}', None), ('denied-apm', f'apm:{alternate}', None),
            ('alternate', f'rearm:{alternate}', None), ('fresh', f'smtp:{port}', stock['result'])]


def grants(client, node, publication, service):
    providers = {row['capability']: row for row in node.startup_record['providers']}
    ceiling = {'operations': 4096, 'inputBytes': 0, 'outputBytes': 32768, 'wallTimeMillis': 5000}
    wall = install_policy(client, providers[WALL], 'wall-tasks-installed', 'managed-socket-wall',
                          publication, {'kind': 'clock'}, ['now-unix-millis'], ceiling, service=service)
    activation = install_policy(client, providers[ACTIVATION], 'activation-tasks-installed', 'managed-socket-activation',
                                publication, {'kind': 'clock'}, OPERATIONS, ceiling, service=service)
    return wall, activation
