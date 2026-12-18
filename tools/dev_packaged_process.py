"""Standalone qualification conductor; installed applications import none of this."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

MAX_COMMANDS = 360


class ProbeFailure(Exception):
    pass


def require(value, code):
    if not value:
        raise ProbeFailure(code)


def digest(path):
    with Path(path).open('rb') as stream:
        return 'sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest()


def read_json(path, maximum=2 * 1024 * 1024):
    path = Path(path)
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= maximum, 'bounded-input-required')
    return json.loads(path.read_bytes())


def write_json(path, value):
    raw = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()
    require(len(raw) <= 16 * 1024 * 1024, 'public-receipt-byte-limit')
    Path(path).write_bytes(raw)


def environment(temporary):
    # The packaged frontend may use documented OS utilities, but cannot find a
    # host SDK, source checkout, Python installation or ambient cloud credential.
    env = {name: os.environ[name] for name in ('SystemRoot', 'WINDIR', 'LOCALAPPDATA', 'USERPROFILE', 'HOME')
           if name in os.environ}
    env.update(TEMP=str(temporary), TMP=str(temporary), TMPDIR=str(temporary), LANG='C.UTF-8',
               GH_CONFIG_DIR=str(Path(temporary) / 'empty-gh'), GH_PROMPT_DISABLED='1',
               GH_NO_UPDATE_NOTIFIER='1', GH_HOST='github.com')
    env['PATH'] = str(Path(os.environ['SystemRoot']) / 'System32') if os.name == 'nt' else '/usr/bin:/bin'
    return env


def windows_process_cost(child):
    """Read only the exact finished frontend handle. A WSL build runs elsewhere."""
    if os.name != 'nt' or child.poll() is None:
        return None
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('faults', wintypes.DWORD),
                    ('peakWorkingSet', ctypes.c_size_t), ('workingSet', ctypes.c_size_t),
                    ('peakPaged', ctypes.c_size_t), ('paged', ctypes.c_size_t),
                    ('peakNonPaged', ctypes.c_size_t), ('nonPaged', ctypes.c_size_t),
                    ('pagefile', ctypes.c_size_t), ('peakPagefile', ctypes.c_size_t)]

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    get_times = kernel.GetProcessTimes
    get_times.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    get_times.restype = wintypes.BOOL
    handle = wintypes.HANDLE(int(child._handle))
    times = [wintypes.FILETIME() for _ in range(4)]
    if not get_times(handle, *(ctypes.byref(stamp) for stamp in times)):
        return {'available': False, 'error': ctypes.get_last_error()}
    def ticks(stamp):
        return stamp.dwLowDateTime | (stamp.dwHighDateTime << 32)
    started, exited, system, user = map(ticks, times)
    result = {'available': True, 'scope': 'windows-direct-process', 'user100ns': user,
              'system100ns': system, 'elapsed100ns': exited - started if exited >= started else None}
    memory = Counters()
    memory.size = ctypes.sizeof(memory)
    get_memory = kernel.K32GetProcessMemoryInfo
    get_memory.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    get_memory.restype = wintypes.BOOL
    if get_memory(handle, ctypes.byref(memory), memory.size):
        result.update(pageFaults=memory.faults, peakWorkingSetBytes=memory.peakWorkingSet)
    else:
        result.update(memoryError=ctypes.get_last_error())
    return result


class Command:
    """Bound stdout, stderr and ownership to the actual process handle we created."""
    def __init__(self, argv, cwd, env, *, input_bytes=None):
        self.started = time.monotonic()
        self.argv = [str(item) for item in argv]
        self.limit = threading.Event()
        self.lock = threading.Lock()
        self.outputs = [bytearray(), bytearray()]
        require(input_bytes is None or isinstance(input_bytes, bytes) and len(input_bytes) <= 2 * 1024 * 1024,
                'conductor-input-byte-limit')
        with tempfile.TemporaryFile() as source:
            if input_bytes is not None:
                source.write(input_bytes)
                source.seek(0)
            self.child = subprocess.Popen(self.argv, cwd=cwd, env=env,
                stdin=subprocess.DEVNULL if input_bytes is None else source,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.threads = []
        for index, stream, maximum in ((0, self.child.stdout, 4 * 1024 * 1024),
                                       (1, self.child.stderr, 256 * 1024)):
            thread = threading.Thread(target=self.collect, args=(index, stream, maximum), daemon=True)
            thread.start()
            self.threads.append(thread)

    def collect(self, index, stream, maximum):
        with stream:
            while chunk := stream.read1(65536):
                with self.lock:
                    if len(self.outputs[index]) + len(chunk) > maximum:
                        self.limit.set()
                        return
                    self.outputs[index].extend(chunk)

    def raw(self, index=0):
        with self.lock:
            return bytes(self.outputs[index])

    def events(self):
        lines = self.raw().split(b'\n')[:-1]
        return [json.loads(line) for line in lines if line.strip()]

    def until(self, predicate, seconds, *, after=0):
        require(0 < seconds <= 1800, 'conductor-command-deadline-limit')
        deadline = time.monotonic() + seconds
        while True:
            require(not self.limit.is_set(), 'conductor-output-limit')
            for event in self.events()[after:]:
                if predicate(event):
                    return event
            require(self.child.poll() is None, 'foreground-ended-before-required-event')
            require(time.monotonic() < deadline, 'conductor-event-deadline')
            time.sleep(0.1)

    def finish(self, seconds):
        require(0 < seconds <= 1800, 'conductor-command-deadline-limit')
        deadline = time.monotonic() + seconds
        while self.child.poll() is None:
            require(not self.limit.is_set(), 'conductor-output-limit')
            require(time.monotonic() < deadline, 'conductor-command-deadline')
            time.sleep(0.1)
        for thread in self.threads:
            thread.join(2)
        require(not any(thread.is_alive() for thread in self.threads), 'conductor-pipe-owner-unconfirmed')
        require(not self.limit.is_set(), 'conductor-output-limit')
        return self.child.returncode

    def abort_controller(self):
        # Killing this handle proves only controller termination. Guest/node
        # ownership must still be reconciled through the public down/status API.
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait(timeout=5)
        deadline = time.monotonic() + 2
        for thread in self.threads:
            thread.join(max(0, deadline - time.monotonic()))
        require(not any(thread.is_alive() for thread in self.threads), 'conductor-pipe-owner-unconfirmed')

    def receipt(self):
        return {'argv': self.argv, 'exitCode': self.child.poll(),
            'windowsProcess': windows_process_cost(self.child),
            'seconds': round(time.monotonic() - self.started, 3),
            'stdoutBytes': len(self.raw()), 'stderrBytes': len(self.raw(1)),
            'stdoutSha256': hashlib.sha256(self.raw()).hexdigest(),
            'stderrSha256': hashlib.sha256(self.raw(1)).hexdigest(), 'outputLimitExceeded': self.limit.is_set()}


class BinaryTransfer(Command):
    """Keep binary output off the frontend JSON channel and out of observation files."""

    def __init__(self, *args, destination, maximum, purpose, **kwargs):
        require(0 < maximum <= 640 * 1024**2, 'binary-transfer-ceiling')
        self.destination, self.maximum, self.purpose = destination, maximum, purpose
        self.bytes, self.checksum = 0, hashlib.sha256()
        super().__init__(*args, **kwargs)

    def collect(self, index, stream, maximum):
        if index:
            return super().collect(index, stream, maximum)
        try:
            with stream:
                while chunk := stream.read1(65536):
                    if self.bytes + len(chunk) > self.maximum or self.destination.write(chunk) != len(chunk):
                        self.limit.set()
                        return
                    self.bytes += len(chunk)
                    self.checksum.update(chunk)
        except OSError:
            self.limit.set()

    def receipt(self):
        return {**super().receipt(), 'stdoutBytes': self.bytes, 'stdoutSha256': self.checksum.hexdigest(),
                'purpose': self.purpose, 'transferLimit': self.maximum}
