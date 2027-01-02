"""Read bounded artifact ranges and identify the exact Git inputs for SDK checks."""
from __future__ import annotations

import hashlib
import io
import json
import subprocess
import urllib.error
import urllib.request

from tools.phase2_operator_process import require
from tools.phase3_resource_profile import digest as identity_digest
from tools.rust_capsule_project import ROOT

REPOSITORY = 'KirilsTurkins/latent-service-fabric'


def api(path):
    raw = subprocess.check_output(['gh', 'api', 'repos/' + REPOSITORY + '/' + path], timeout=30)
    require(len(raw) <= 4*1024**2, 'java-replay-api-bound')
    return json.loads(raw)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Ranges(io.RawIOBase):
    def __init__(self, url, size):
        self.url, self.size, self.position, self.transferred, self.requests = url, size, 0, 0, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        require(whence in (0, 1, 2), 'java-replay-seek-kind')
        self.position = offset if whence == 0 else self.position + offset if whence == 1 else self.size + offset
        require(0 <= self.position <= self.size, 'java-replay-seek-bound')
        return self.position

    def read(self, count=-1):
        if count == -1:
            count = self.size-self.position
        require(0 <= count <= 8*1024**2, 'java-replay-range-bound')
        count = min(count, self.size-self.position)
        if not count:
            return b''
        self.requests += 1
        self.transferred += count
        require(self.requests <= 4096 and self.transferred <= 2*self.size, 'java-replay-transfer-bound')
        end = self.position + count - 1
        request = urllib.request.Request(self.url, headers={'Range': f'bytes={self.position}-{end}'})
        with urllib.request.urlopen(request, timeout=30) as response:
            require(response.status == 206 and response.headers['Content-Range'] ==
                    f'bytes {self.position}-{end}/{self.size}', 'java-replay-range-response')
            raw = response.read(count+1)
        require(len(raw) == count, 'java-replay-range-length')
        self.position += count
        return raw


def git_source_identity(revision):
    """The exact frozen explicit native inputs, never the current checkout."""
    raw = subprocess.check_output(['git', 'ls-tree', '-rz', revision, '--', 'Cargo.toml', 'Cargo.lock',
        'rust-toolchain.toml', '.cargo/config.toml', 'apps', 'crates', 'sdk/rust',
        'tools/optimization-workloads'], cwd=ROOT, timeout=30)
    require(len(raw) < 4*1024**2, 'java-replay-native-tree-bound')
    entries = []
    for item in raw.rstrip(b'\0').split(b'\0'):
        metadata, name = item.split(b'\t')
        mode, kind, oid = metadata.decode('ascii').split()
        require(mode in ('100644', '100755') and kind == 'blob', 'java-replay-native-regular-source')
        entries.append((name.decode('utf-8'), oid))
    require(0 < len(entries) <= 16384, 'java-replay-native-file-bound')
    data = subprocess.run(['git', 'cat-file', '--batch'], input=''.join(oid+'\n' for _,oid in entries).encode(),
        stdout=subprocess.PIPE, check=True, cwd=ROOT, timeout=60).stdout
    require(len(data) <= 128*1024**2, 'java-replay-native-byte-bound')
    rows, position = [], 0
    for name, oid in entries:
        line, start = data.index(b'\n', position), position
        header = data[start:line].decode('ascii').split()
        require(len(header) == 3 and header[:2] == [oid, 'blob'], 'java-replay-Git-blob-header')
        size = int(header[2]); position = line+1
        require(0 <= size <= 128*1024**2 and position+size < len(data), 'java-replay-Git-blob-bound')
        payload = data[position:position+size]
        require(hashlib.sha1(b'blob '+str(size).encode()+b'\0'+payload).hexdigest() == oid,
                'java-replay-Git-blob-identity')
        rows.append({'path': name, 'sha256': 'sha256:'+hashlib.sha256(payload).hexdigest(), 'bytes': size})
        position += size+1
    require(position == len(data), 'java-replay-Git-batch-trailing')
    rows.sort(key=lambda row: row['path'])
    return {'sha256': identity_digest(rows), 'files': len(rows), 'bytes': sum(row['bytes'] for row in rows),
        'scope': 'explicit-apps-crates-rust-sdk-workloads-and-workspace-inputs',
        'hermetic': False, 'implicitCompilerInputs': 'not-attested'}
