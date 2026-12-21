"""An optional loopback link for the local registry fixture. TLS stays end to end."""
from contextlib import contextmanager
import errno
import select
import socket
import socketserver
from threading import BoundedSemaphore, Lock, Thread
import time
from urllib.parse import urlsplit


class Link(socketserver.ThreadingTCPServer):
    daemon_threads = False
    request_queue_size = 16

    def __init__(self, origin):
        address = urlsplit(origin)
        if not (address.scheme == "https" and address.hostname == "127.0.0.1" and address.port):
            raise ValueError("the loopback TLS registry is required")
        self.registry = ("127.0.0.1", address.port)
        self.available = BoundedSemaphore(16)
        self.lock = Lock()
        self.counters = dict(connections=0, client_bytes=0, registry_bytes=0)
        super().__init__(("127.0.0.1", 0), Relay)

    def verify_request(self, request, client_address):
        return client_address[0] == "127.0.0.1" and self.available.acquire(False)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.available.release()

    def charge(self, key, amount):
        with self.lock:
            self.counters[key] += amount

    def snapshot(self):
        with self.lock:
            return dict(self.counters)


class Relay(socketserver.BaseRequestHandler):
    def handle(self):
        self.server.charge("connections", 1)
        self.request.settimeout(5)
        try:
            with socket.create_connection(self.server.registry, timeout=5) as peer:
                self.transfer(peer)
        except (ConnectionError, TimeoutError):
            # A stopped client may abandon its HTTP/2 connection. Success
            # is determined by the actual CLI and verified downloaded files.
            return

    def transfer(self, peer):
        routes = {peer: (self.request, "registry_bytes"), self.request: (peer, "client_bytes")}
        deadline = time.monotonic() + 30
        while routes and time.monotonic() < deadline:
            ready, _, _ = select.select(list(routes), [], [], 1)
            for source in ready:
                target, label = routes[source]
                block = source.recv(16384)
                if not block:
                    del routes[source]
                    try:
                        target.shutdown(socket.SHUT_WR)
                    except OSError as error:
                        if error.errno != errno.ENOTCONN:
                            raise
                    continue
                # One deterministic delay per read plus the byte charge on
                # this connection. The number of TLS records can differ.
                time.sleep(0.003 + len(block) / (2 * 1024**2))
                target.sendall(block)
                self.server.charge(label, len(block))


@contextmanager
def shape(origin):
    with Link(origin) as link:
        worker = Thread(target=link.serve_forever, args=(.05,), name="lsf-loopback-link")
        worker.start()
        try:
            yield f"https://127.0.0.1:{link.server_address[1]}", link
        finally:
            link.shutdown()
            worker.join()
