"""Real terminal input for two fresh-shell invocations on a disposable test host."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time

from tools.dev_workflow.common import require


QUESTIONS = {
    'download': 'Download and verify ',
    'workspace': 'Install and retire disposable ',
    'distribution': 'Import the verified private WSL2 distribution',
    'build': 'Build examples/hello with the verified ',
    'fixture': ('Create expiring signed test fixtures for reviewed builds on a private loopback node',
                'Allow provider-free trusted-local tests on a private loopback node'),
    'remote': 'Contact the configured SSH host and transfer private project inputs',
}


def approve(data, allowed, answered):
    """Stop when the reviewed prompt sequence differs, without echoing unexpected content."""
    marker = b'? [y/N]'
    if data.count(marker) == len(answered):
        return False
    require(data.count(marker) == len(answered) + 1 and len(answered) < len(allowed), 'unexpected prompt count')
    line = data.rsplit(marker, 1)[0].splitlines()[-1].strip().decode('utf-8')
    match = next((name for name, prefix in QUESTIONS.items() if line.startswith(prefix)), None)
    require(match in allowed and match not in answered, 'unexpected approval question')
    answered.append(match)
    return True


def posix(argv, allowed, timeout, env, cwd):
    import pty
    import select
    import signal
    master, slave = pty.openpty()
    deadline = time.monotonic() + timeout
    data, answered = b'', []
    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        try:
            while True:
                ready = select.select([master], [], [], 0.1)[0]
                if ready:
                    data += os.read(master, 8192)
                    if approve(data, allowed, answered):
                        os.write(master, b'y\n')
                elif proc.poll() is not None:
                    break
                require(len(data) <= 262144 and time.monotonic() < deadline, 'terminal bound exceeded')
            require(proc.returncode == 0, 'interactive command failed')
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=15)
    finally:
        os.close(slave)
        os.close(master)
    return data, answered


def console(argv, allowed, timeout):
    """Use a separate hidden console. Never read or write the caller's console."""
    import ctypes as c
    from ctypes import wintypes as w

    class Coord(c.Structure):
        _fields_ = [('x', c.c_short), ('y', c.c_short)]

    class Buffer(c.Structure):
        _fields_ = [('size', Coord), ('cursor', Coord), ('attr', w.WORD),
                    ('window', w.SMALL_RECT), ('maximum', Coord)]

    class Key(c.Structure):
        _fields_ = [('type', w.WORD), ('down', w.BOOL), ('repeat', w.WORD), ('virtual', w.WORD),
                    ('scan', w.WORD), ('char', w.WCHAR), ('state', w.DWORD)]

    kernel = c.WinDLL('kernel32', use_last_error=True)
    pids = (w.DWORD * 2)()
    require(kernel.GetConsoleProcessList(pids, 2) == 1 and pids[0] == os.getpid(),
            'the probe needs its own isolated console')
    require(c.sizeof(Key) == 20, 'unsupported Windows key layout')
    with open('CONIN$', 'rb', buffering=0) as source, open('CONOUT$', 'wb', buffering=0) as target:
        # CONOUT$ opened by Python for writes does not grant buffer reads.
        open_console = kernel.CreateFileW
        open_console.restype = w.HANDLE
        raw = open_console('CONOUT$', 0xc0000000, 3, None, 3, 0, None)
        screen = w.HANDLE(raw)
        raw_input = open_console('CONIN$', 0xc0000000, 3, None, 3, 0, None)
        injector = w.HANDLE(raw_input)
        try:
            info, count = Buffer(), w.DWORD()
            require(kernel.GetConsoleScreenBufferInfo(screen, c.byref(info)), 'isolated console unavailable')
            require(info.cursor.x == 0 and info.cursor.y == 0, 'fresh console required')
            width = max(info.size.x, 280)
            require(kernel.SetConsoleScreenBufferSize(screen, Coord(width, max(info.size.y, 800))),
                    'cannot size the isolated test console')
            data, answered = b'', []
            deadline = time.monotonic() + timeout
            proc = subprocess.Popen(argv, stdin=source, stdout=target, stderr=target)
            try:
                while True:
                    status = proc.poll()
                    require(kernel.GetConsoleScreenBufferInfo(screen, c.byref(info)), 'test console closed')
                    size = info.cursor.y * width + info.cursor.x
                    require(0 <= size <= 262144 and time.monotonic() < deadline, 'terminal bound exceeded')
                    if size:
                        buffer = c.create_unicode_buffer(size + 1)
                        require(kernel.ReadConsoleOutputCharacterW(screen, buffer, size, Coord(0, 0), c.byref(count))
                                and count.value == size, 'test console read failed')
                        data = '\n'.join(buffer[i:i + width].rstrip() for i in range(0, size, width)).encode()
                        if approve(data, allowed, answered):
                            keys = (Key * 4)(*(Key(1, down, 1, code, 0, char, 0)
                                for char, code in [('y', 89), ('\r', 13)] for down in (1, 0)))
                            require(kernel.WriteConsoleInputW(injector, keys, 4, c.byref(count)) and count.value == 4,
                                    'test console input failed')
                    if status is not None:
                        require(status == 0, 'interactive command failed')
                        break
                    time.sleep(0.08)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=15)
        finally:
            kernel.CloseHandle(injector)
            kernel.CloseHandle(screen)
    return data, answered


def interactive(argv, allowed, timeout, env, cwd):
    if os.name == 'posix':
        return posix(argv, allowed, timeout, env, cwd)
    config = subprocess.STARTUPINFO()
    config.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    config.wShowWindow = subprocess.SW_HIDE
    import json
    # Spawn our own qualification archive with an isolated console, never attach
    # to the operator's active terminal. Only the vetted fixture commands qualify.
    command = [sys.executable, '-I', '-B', str(Path(sys.argv[0]).resolve()), 'terminal', *argv]
    params = json.dumps([allowed, timeout]).encode()
    report = subprocess.run(command, cwd=cwd, env=env, startupinfo=config, timeout=timeout + 30,
        input=params, creationflags=subprocess.CREATE_NEW_CONSOLE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(report.returncode == 0, 'fresh Windows shell failed')
    data, answered = json.loads(report.stdout)
    return data.encode(), answered


def child(arguments):
    import json
    allowed, timeout = json.loads(sys.stdin.buffer.read(2048))
    # Do not expose a general input injector through the probe entry point.
    require(Path(arguments[0]).name.lower() == 'lsf.exe' and arguments[1] in ('new', 'run') and
            set(allowed) <= set(QUESTIONS) and 1 <= timeout <= 2400, 'unsupported console job')
    data, answered = console(arguments, allowed, timeout)
    sys.stdout.buffer.write(json.dumps([data.decode(), answered]).encode())
