"""A bounded open-loop HTTP/1.1 driver for the private benchmark listener."""
from __future__ import annotations

from collections import Counter, deque
import contextlib
import select
import socket
from time import monotonic_ns

from . import machine
from .http import CONNECTIONS, TOKEN
from .plan import HTTP, LOAD
from .windows import NS, Offer, distribution, window


def request():
    return (f"{HTTP['method']} {HTTP['path']} HTTP/1.1\r\nHost: {HTTP['host']}\r\n"
            f"Authorization: Bearer {TOKEN}\r\nContent-Type: {HTTP['content_type']}\r\n"
            f"Content-Length: {len(HTTP['body'])}\r\n\r\n{HTTP['body']}").encode("ascii")


def validate(data, activations):
    if len(data) > 16_384:
        return "invalid-response"
    head, sep, body = data.partition(b"\r\n\r\n")
    if not sep:
        return None
    status, *lines = head.split(b"\r\n")
    fields = {}
    for line in lines:
        key, colon, value = line.partition(b":")
        name = key.lower()
        if not colon or not name or name in fields:
            return "invalid-response"
        fields[name] = bytes(value.strip())
    length = fields.get(b"content-length", b"")
    if not length.isdigit() or len(length) > 5 or int(length) > 8192 or b"transfer-encoding" in fields:
        return "invalid-response"
    if len(body) < int(length):
        return None
    if len(body) != int(length):
        return "invalid-response"
    if status.split()[1:2] in ([b"503"], [b"429"], [b"504"]):
        return "refused"
    activation = fields.get(b"x-app-activation")
    if (status.split()[:2] != [b"HTTP/1.1", b"200"] or body != HTTP["expected"].encode()
            or fields.get(b"content-type") != HTTP["content_type"].encode()
            or fields.get(b"cache-control") != HTTP["cache_control"].encode()
            or fields.get(b"x-app-principal") != b"web-user"
            or not activation or len(activation) > 256 or activation in activations):
        return "invalid-response"
    activations.add(activation)
    return "success"


class Pool:
    def __init__(self, address):
        self.address = address
        self.idle = deque()
        self.pending = {}
        self.activations = set()
        self.request = request()
        self.connections = 0

    def open(self):
        sock = socket.create_connection(self.address, timeout=1)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setblocking(False)
        self.idle.append(sock)
        self.connections += 1

    def close(self):
        for sock in (*self.idle, *self.pending):
            sock.close()

    def phase(self, rate, count, burst):
        index = 0
        width = NS // rate if rate else 0
        first, results = [], []
        origin = monotonic_ns()
        cutoff = origin + count * width + 10 * NS
        while index < count or self.pending:
            now = monotonic_ns()
            if now > cutoff:
                raise TimeoutError("HTTP trial bound exceeded")
            offset = (index // burst) * burst * width if rate else now - origin
            if index < count and now >= origin + offset and (rate or not self.pending):
                deadline = offset + NS
                if deadline <= now - origin or not self.idle:
                    outcome = "client-deadline-before-dispatch" if deadline <= now - origin else "client-overload"
                    results.append(Offer(index, offset, None, now - origin, deadline, outcome))
                else:
                    sock = self.idle.popleft()
                    start = monotonic_ns() - origin
                    self.pending[sock] = (index, offset, start, deadline, bytearray())
                    try:
                        if sock.send(self.request) != len(self.request):
                            raise OSError("incomplete request")
                    except OSError:
                        self.pending.pop(sock)
                        sock.close()
                        results.append(Offer(index, offset, start, monotonic_ns() - origin,
                                             deadline, "transport-failure"))
                        self.open()
                index += 1
                continue
            expiry = min((entry[3] for entry in self.pending.values()), default=now - origin + NS)
            wait_ns = expiry
            if rate and index < count:
                # The sender shares a thread with the HTTP receiver. Poll
                # readable connections during the same final 100 us used by
                # the RPC pacer, without sleeping past a scheduled arrival.
                wait_ns = min(wait_ns, offset - 100_000)
            ready, _, _ = select.select(list(self.pending), [], [], max(0, origin + wait_ns - monotonic_ns()) / NS)
            if not ready and expiry > monotonic_ns() - origin:
                continue
            ready = set(ready)
            for sock, (seq, planned, start, deadline, data) in tuple(self.pending.items()):
                if sock in ready:
                    try:
                        chunk = sock.recv(16385)
                    except OSError:
                        chunk = b""
                    if chunk and not data:
                        first.append(monotonic_ns() - origin - planned)
                    data.extend(chunk)
                    outcome = validate(bytes(data), self.activations) if chunk else "lost-response"
                    if outcome is None:
                        continue
                elif monotonic_ns() - origin >= deadline:
                    outcome = "client-timeout"
                else:
                    continue
                del self.pending[sock]
                results.append(Offer(seq, planned, start, monotonic_ns() - origin, deadline, outcome))
                if outcome != "success" or b"\r\nconnection: close" in data.lower():
                    sock.close()
                    self.open()
                else:
                    self.idle.append(sock)
        return results, distribution(first)


def post(server, rate, count, *, warmup=300, burst=1):
    if (not 0 <= rate <= LOAD["max_rate"] or not 1 <= burst <= CONNECTIONS or not 0 < count <= 30000
            or not 1 <= warmup <= 1000 or (rate and count > 80 * rate)):
        raise ValueError("invalid HTTP load")
    import resource
    before = machine.sample(server.owner, server.group)
    start = resource.getrusage(resource.RUSAGE_SELF)
    with contextlib.closing(Pool(server.web)) as client:
        for _ in range(CONNECTIONS):
            client.open()
        warm, _ = client.phase(1200, warmup, 1)
        if any(event.outcome != "success" for event in warm):
            raise ValueError(f"HTTP warm-up failed {Counter(item.outcome for item in warm)}")
        rows, first = client.phase(rate, count, burst)
    end = resource.getrusage(resource.RUSAGE_SELF)
    usage = machine.delta(before, machine.sample(server.owner, server.group))
    result = window(rows, count, rate, LOAD["warm_objective_us"]["http"], burst=burst)
    result.update(case="http", server=usage, warmup=warmup, burst=burst,
                  driver={"cpu_ns": int((end.ru_utime + end.ru_stime - start.ru_utime - start.ru_stime) * NS),
                          "peak_rss_bytes": end.ru_maxrss * 1024, "connections": client.connections},
                  first_byte_us=first, unique_activations=len(client.activations) - warmup)
    return result
