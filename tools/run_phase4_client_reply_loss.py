#!/usr/bin/env python3
"""Hold one command body or its reply on an owned loopback RPC connection."""
from __future__ import annotations

import argparse
from contextlib import suppress
import tempfile
import os
from pathlib import Path
import re
import socket
import sys
import threading
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.owned_test_process import ProcessFailure, run_owned


MAX_FRAME = 65_536
MAX_TRAFFIC = 512 * 1024
UNKNOWN_MARKERS = {b"LOST_RESPONSE_UNKNOWN", b"LOST_REJECTION_UNKNOWN"}


class FixtureError(RuntimeError):
    """A closed test-fixture failure, independent of the command outcome."""


def fixture_port(endpoint: str) -> int:
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})", endpoint)
    if match is None or int(match[1]) > 65_535:
        raise FixtureError("a numeric IPv4 loopback endpoint is required")
    return int(match[1])


def release_socket(connection: socket.socket, direction: int = socket.SHUT_RDWR):
    with suppress(OSError):
        connection.shutdown(direction)


def forward_request(client, node, problems):
    remaining = MAX_TRAFFIC
    try:
        while chunk := client.recv(MAX_FRAME):
            remaining -= len(chunk)
            if remaining < 0:
                problems.append("request exceeded the fixture byte limit")
                return
            node.sendall(chunk)
    except OSError:
        # A local shutdown can interrupt the last read or write.
        pass
    finally:
        release_socket(node, socket.SHUT_WR)


def hold_request(client, node, problems, held, key, *, ready=None):
    """Let the real node see stream headers, never the unary gRPC request body."""
    preface = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
    remaining = MAX_TRAFFIC
    selected = None
    data = bytearray()
    try:
        with client.makefile("rb") as frames:
            if frames.read(len(preface)) != preface:
                raise FixtureError("missing HTTP/2 preface")
            node.sendall(preface)
            while header := frames.read(9):
                if len(header) != 9:
                    raise FixtureError("incomplete HTTP/2 request frame")
                length = int.from_bytes(header[:3], "big")
                remaining -= length + 9
                if length > MAX_FRAME or remaining < 0:
                    raise FixtureError("request exceeded the fixture byte limit")
                body = frames.read(length)
                if len(body) != length:
                    raise FixtureError("incomplete HTTP/2 request body")
                stream = int.from_bytes(header[5:], "big") & 0x7fff_ffff
                kind, flags = header[3:5]
                if not stream:
                    if kind == 0:
                        raise FixtureError("DATA requires a stream")
                    node.sendall(header + body)
                    continue
                if selected is None and kind == 1:
                    selected = stream
                if stream != selected:
                    raise FixtureError("expected one request after headers")
                if kind == 0:
                    # Only the uncompressed unary method from these six fixtures.
                    if flags & 8 or held.is_set() and length:
                        raise FixtureError("unexpected additional or padded request")
                    if held.is_set():
                        # tonic may finish the stream with a separate empty DATA
                        # frame. Signalling twice would disconnect the live call.
                        continue
                    data.extend(body)
                    if len(data) >= 5 and len(data) == 5 + int.from_bytes(data[1:5], "big"):
                        if data[0] or key.encode("ascii") not in data[5:]:
                            raise FixtureError("unexpected request identity or encoding")
                        if ready is not None:
                            # The client may now initiate shutdown with its actual call still live.
                            ready.touch(mode=0o600, exist_ok=False)
                        held.set()
                    if flags & 1 and not held.is_set():
                        raise FixtureError("incomplete unary command")
                    continue
                # Preserve actual RST_STREAM on cancellation and flow control.
                node.sendall(header + body)
    except FixtureError as error:
        problems.append(str(error))
    except OSError:
        if not held.is_set():
            problems.append("client disconnected before the command arrived")
    finally:
        release_socket(node, socket.SHUT_WR)


def withhold_reply(node, client, held):
    remaining = MAX_TRAFFIC
    selected = None
    with node.makefile("rb") as frames:
        while header := frames.read(9):
            if len(header) != 9:
                raise FixtureError("incomplete HTTP/2 frame header")
            length = int.from_bytes(header[:3], "big")
            remaining -= 9 + length
            if length > MAX_FRAME or remaining < 0:
                raise FixtureError("response exceeded the fixture byte limit")
            body = frames.read(length)
            if len(body) != length:
                raise FixtureError("incomplete HTTP/2 frame body")
            stream = int.from_bytes(header[5:], "big") & 0x7fff_ffff
            if not stream:
                client.sendall(header + body)
                continue
            if selected is None:
                selected = stream
            if stream != selected:
                raise FixtureError("the fixture supports one dispatched RPC")
            if header[3] == 0 and length:
                held.set()


def run(endpoint: str, participant: list[str], timeout: int, *, environment=None, directory=None,
        required_marker=None, on_retired=None, hold_key=None, shutdown=False):
    port = fixture_port(endpoint)
    if not participant or not 1 <= timeout <= 30:
        raise FixtureError("supply one client process and a timeout from 1 to 30 seconds")
    held = threading.Event()
    reply = held if hold_key is None else threading.Event()
    sockets: list[socket.socket] = []
    problems: list[str] = []
    deadline = time.monotonic() + timeout
    if shutdown and hold_key is None:
        raise FixtureError("shutdown requires an observable command barrier")
    with tempfile.TemporaryDirectory(dir=directory) as signals, socket.socket() as listener:
        ready = Path(signals).absolute() / "command-held" if shutdown else None
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(timeout)

        def proxy():
            try:
                client, _ = listener.accept()
                with client:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise FixtureError("the loopback connection did not arrive in time")
                    relay(client, remaining)
            except FixtureError as error:
                problems.append(str(error))
            except OSError:
                if not held.is_set():
                    problems.append("the original reply was unavailable")

        def relay(client, remaining):
            with socket.create_connection(("127.0.0.1", port), remaining) as node:
                client.settimeout(remaining)
                sockets.extend((client, node))
                if hold_key is None:
                    request = threading.Thread(target=forward_request, args=(client, node, problems))
                else:
                    request = threading.Thread(target=hold_request, args=(client, node, problems, held, hold_key),
                                               kwargs={"ready": ready})
                request.start()
                try:
                    withhold_reply(node, client, reply)
                finally:
                    release_socket(client)
                    release_socket(node)
                    request.join()

        worker = threading.Thread(target=proxy)
        worker.start()
        try:
            child = dict(os.environ if environment is None else environment,
                         LSF_401_ENDPOINT=f"127.0.0.1:{listener.getsockname()[1]}")
            child.pop("LSF_401_DRAIN_SIGNAL", None)
            if ready is not None:
                child["LSF_401_DRAIN_SIGNAL"] = str(ready)
            result = run_owned(participant, cwd=directory or Path.cwd(), env=child, timeout=timeout)
            boundary_observed = held.is_set()
        finally:
            release_socket(listener)
            for connection in sockets:
                release_socket(connection)
            worker.join()
    if problems:
        raise FixtureError(problems[0])
    if result.returncode or not result.cleaned:
        raise FixtureError("the client probe failed or did not retire")
    if required_marker is not None and result.output.splitlines().count(required_marker.encode()) != 1:
        raise FixtureError("the participant did not confirm the requested local operation")
    observed_markers = [line for line in result.output.splitlines() if line in UNKNOWN_MARKERS]
    if hold_key is not None and reply.is_set():
        raise FixtureError("node answered a command whose body was withheld")
    if not boundary_observed or len(observed_markers) != 1:
        raise FixtureError("the requested boundary and unknown outcome were not both observed")
    # The caller still looks up the original command on the real node.
    marker, = observed_markers
    if on_retired is not None:
        on_retired(result)
    return marker.decode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", required=True, help="numeric loopback node endpoint")
    parser.add_argument("--timeout", type=int, default=25)
    parser.add_argument("participant", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    participant = args.participant[1:] if args.participant[:1] == ["--"] else args.participant
    try:
        print(run(args.node, participant, args.timeout))
    except (FixtureError, ProcessFailure) as error:
        parser.exit(1, f"reply-loss fixture: {error}\n")


if __name__ == "__main__":
    main()
