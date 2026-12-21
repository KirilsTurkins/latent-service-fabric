"""Loopback HTTP/1.1 controls. Each response must come from the selected guest."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import time

from . import campaign, machine, product
from .http import TOKEN
from .plan import HTTP, file_id
from .run import server
from .windows import distribution

LIMIT = 65536
REPEATED = b"X-Tag: alpha\r\nX-Tag: beta\r\n"


def transport(directory, tls):
    if not tls:
        return {"mode": "loopback"}, None
    cert, key = directory / "cert.pem", directory / "key.pem"
    host = HTTP["host"]
    subprocess.run(["openssl", "req", "-new", "-x509", "-nodes", "-newkey", "rsa:2048",
                    "-days", "1", "-subj", "/CN=" + host, "-addext", "subjectAltName=DNS:" + host,
                    "-keyout", key, "-out", cert], check=True, timeout=15, stderr=subprocess.PIPE)
    key.chmod(0o600)
    cert.chmod(0o600)
    context = ssl.create_default_context(cafile=str(cert))
    return {"mode": "tls", "certificateFile": str(cert), "privateKeyFile": str(key)}, context


def connect(endpoint, context):
    sock = socket.create_connection(endpoint, timeout=5)
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if context:
            return context.wrap_socket(sock, server_hostname=HTTP["host"])
        return sock
    except BaseException:
        sock.close()
        raise


def request(path, data):
    method = "POST" if data else "GET"
    body = (f"Content-Type: application/octet-stream\r\nContent-Length: {len(data)}\r\n"
            if data else "")
    return (f"{method} {path} HTTP/1.1\r\nHost: {HTTP['host']}\r\n"
            f"Authorization: Bearer {TOKEN}\r\n{body}").encode() + REPEATED + b"\r\n" + data


def response(sock, start, expected, slow):
    data = bytearray(sock.recv(1))
    first = time.monotonic_ns() - start
    if slow:
        time.sleep(.015)
    size = None
    while size is None or len(data) < size:
        chunk = sock.recv(16384)
        if not chunk:
            raise ValueError("short HTTP response")
        data.extend(chunk)
        if len(data) > 16384 + 4 * LIMIT:
            raise ValueError("large response")
        if size is None:
            head, sep, _ = data.partition(b"\r\n\r\n")
            if not sep:
                continue
            status, *lines = bytes(head).split(b"\r\n")
            headers = {}
            for line in lines:
                k, value = line.split(b":", 1)
                headers.setdefault(k.lower(), []).append(value.strip())
            if not status.startswith(b"HTTP/1.1 200 "):
                raise ValueError("unexpected status " + repr(status[:64]))
            if headers.get(b"content-length") != [str(len(expected)).encode()]:
                raise ValueError("unexpected length")
            size = len(head) + 4 + len(expected)
    last = time.monotonic_ns() - start
    activation, = headers[b"x-activation"]
    if (not activation or headers.get(b"x-subject") != [b"web-user"]
            or headers.get(b"x-tag") != [b"alpha", b"beta"] or b"authorization" in headers
            or data.partition(b"\r\n\r\n")[2] != expected):
        raise ValueError("wrong identity, header sequence or content")
    return activation, first, last, len(data)


def batch(host, context, count, workers, payload, *, fresh=False, slow=False):
    data = bytes(range(256)) * (payload // 256) + bytes(range(payload % 256))
    message = request("/maximum" if slow else "/reflect", data)
    expected = b"\xff" * (4 * LIMIT) if slow else data

    def worker(_):
        results = []
        for _ in range(count if fresh else 1):
            start = time.monotonic_ns()
            with closing(connect(host.web, context)) as sock:
                elapsed = time.monotonic_ns() - start
                for index in range(1 if fresh else count):
                    sock.sendall(message)
                    results.append((*response(sock, start, expected, slow), elapsed if not index else 0))
                    start = time.monotonic_ns()
        return results

    before = machine.sample(host.owner, host.group)
    start = time.monotonic_ns()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = [value for group in pool.map(worker, range(workers)) for value in group]
    duration = time.monotonic_ns() - start
    usage = machine.delta(before, machine.sample(host.owner, host.group))
    identifiers, first, last, received, connection = zip(*rows)
    if len(set(identifiers)) != count * workers:
        raise ValueError("repeated activation")
    return {"activations": len(rows), "parallel": workers, "body_bytes": payload,
            "connections": workers * (count if fresh else 1), "slow": slow, "fresh": fresh,
            "request_bytes": len(rows) * len(message), "response_bytes": sum(received),
            "connection_us": distribution([t for t in connection if t]),
            "first_byte_us": distribution(first), "complete_us": distribution(last),
            "useful_per_second": len(rows) * 1e9 / duration, "server": usage}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("node", "capsules", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--engine", choices=["default", "latency"], default="default")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    identity, cpus, client = campaign.environment(args.output.parent, True)
    results = {"machine": identity, "node": file_id(args.node / "latentd"), "engine": args.engine,
               "component": file_id(args.capsules / "web-contract/component.wasm"), "admission": "enforced"}
    for tls in (False, True):
        with tempfile.TemporaryDirectory(dir=args.output.parent) as temp:
            path = Path(temp)
            settings, context = transport(path, tls)
            with server(args.node, args.capsules, path, web=True, cpus=cpus, enforce=True,
                        binaries=args.node, options=product.configuration(vars(args)),
                        web_profile=settings) as host, machine.affinity(client):
                samples = []
                for count, workers, payload, fresh, slow in [
                    (96, 1, 0, False, False), (96, 1, 32, False, False),
                    (48, 4, 32, False, False), (24, 1, 32, True, False),
                    (24, 1, LIMIT, False, False), (8, 2, 0, False, True),
                    (32, 1, 0, False, False),
                ]:
                    result = batch(host, context, 2 if args.smoke else count,
                                   workers, payload, fresh=fresh, slow=slow)
                    samples.append(result)
                    print(settings["mode"], result["activations"], workers, payload,
                          result["complete_us"], flush=True)
                campaign.verify_quiet(host)
                results[settings["mode"]] = samples
    with args.output.open("x") as stream:
        json.dump(results, stream)


if __name__ == "__main__":
    main()
