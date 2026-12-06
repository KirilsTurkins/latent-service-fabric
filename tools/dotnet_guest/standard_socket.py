"""Bind the reviewed WASI socket framework assembly to the normal NativeAOT invocation."""
from dataclasses import dataclass
import json
from pathlib import Path
import xml.etree.ElementTree as XML

from tools.build_observation import file_identity
from tools.dotnet_guest import http_errors
from tools.dotnet_guest.runtime import SOCKET_PROFILE
from tools.rust_capsule_project import digest, inventory, read_file, snapshot, write_json

ORIGINAL = 'sha256:6229c25341bef165bcb0123e4f6c9c46dd3694e875959a34459de993ac62c3b8'
ASSEMBLY = 'System.Net.Sockets.dll'
PATCH = 'latent.dotnet.wasi-standard-socket.v3'


@dataclass
class Port:
    originals: tuple
    assembly: Path
    retained: Path
    selected: dict
    targets: Path
    targets_digest: str
    receipt: Path
    methods: dict
    unchanged: int
    source_digest: str

    def recheck(self):
        for path in self.originals:
            http_errors.require_digest(path, ORIGINAL, 'socket-framework')
        for path in (self.assembly, self.retained):
            if file_identity(path, 'dotnet-standard-socket-derived') != self.selected:
                raise ValueError('dotnet-socket-derived-framework-drift')
        if digest(read_file(self.targets)) != self.targets_digest:
            raise ValueError('dotnet-socket-reference-target-drift')

    def finish(self, project, evidence):
        self.recheck()
        references = read_file(self.receipt, http_errors.MAX_RECEIPT).decode('utf-8-sig').splitlines()
        if references != [str(self.assembly)]:
            raise ValueError('dotnet-socket-reference-receipt')
        responses = list((project / 'obj').rglob('*.rsp'))
        if len(responses) > 64:
            raise ValueError('dotnet-socket-response-file-count')
        matches, size = [], 0
        for path in responses:
            raw = read_file(path, http_errors.MAX_RSP)
            size += len(raw)
            if size > 4 * http_errors.MAX_RSP:
                raise ValueError('dotnet-socket-response-files-size')
            inputs = [line[3:].strip('"') for line in raw.decode('utf-8-sig').splitlines() if line.startswith('-r:')]
            selected = [ref for ref in inputs if Path(ref).name == ASSEMBLY]
            if selected:
                if selected != references:
                    raise ValueError('dotnet-socket-ilc-reference-changed')
                matches.append(digest(raw))
        if len(matches) != 1:
            raise ValueError('dotnet-socket-ilc-reference-not-observed')
        patch = {'name': PATCH, 'profile': SOCKET_PROFILE,
                 'original': file_identity(self.originals[0], 'dotnet-wasi-socket-framework'), 'selected': self.selected,
                 'selection': {'sourceCaptureDigest': self.source_digest, 'targetsDigest': self.targets_digest,
                     'methods': self.methods, 'unchangedMethods': self.unchanged, 'nativeAotResponse': matches[0]}}
        write_json(evidence / 'standard-socket-framework.json', patch)
        return patch


def prepare(compiler, project, output):
    inputs = tuple(compiler.package_cache / http_errors.PACKAGE / folder / ASSEMBLY for folder in ('lib', 'native-hidden'))
    for path in inputs:
        http_errors.require_digest(path, ORIGINAL, 'socket-framework')
    owned = output / 'standard-socket'
    owned.mkdir(mode=0o700)
    assembly, result, targets = owned / ASSEMBLY, owned / 'rewrite.json', owned / 'StandardSocket.targets'
    source = compiler.sdk / 'tools/http-errors'
    targets.write_bytes(read_file(source / targets.name))
    compiler.run('standard-socket-framework', compiler.dotnet, compiler.http_error_tools / 'http-errors/HttpErrors.dll',
                 '--standard-socket', inputs[0], assembly, result)
    proof = json.loads(read_file(result, http_errors.MAX_RECEIPT))
    selected = file_identity(assembly, 'dotnet-standard-socket-derived')
    if (set(proof) != {'original', 'derived', 'methods', 'unchangedMethods'} or proof['original'] != ORIGINAL
            or proof['derived'] != selected['digest'] or type(proof['methods']) is not dict or len(proof['methods']) != 24
            or type(proof['unchangedMethods']) is not int or proof['unchangedMethods'] <= 0):
        raise ValueError('dotnet-socket-framework-rewrite-receipt')
    retained = compiler.commands.output / ('derived-standard-socket-' + ASSEMBLY)
    with retained.open('xb') as stream:
        stream.write(read_file(assembly))
    if compiler.isolation:
        compiler.isolation.protect_inputs(assembly, targets)
    references = owned / 'native-aot-references.txt'
    path = project / 'Capsule.csproj'
    document = XML.fromstring(read_file(path, http_errors.MAX_RECEIPT))
    properties = XML.SubElement(document, 'PropertyGroup')
    for name, value in (('OriginalPublic', inputs[0]), ('OriginalPrivate', inputs[1]), ('Assembly', assembly),
                        ('ReferenceReceipt', references)):
        XML.SubElement(properties, 'LsfStandardSocket' + name).text = http_errors.msbuild_literal(value)
    XML.SubElement(document, 'Import', Project=http_errors.msbuild_literal(targets))
    path.write_bytes(XML.tostring(document, encoding='utf-8', xml_declaration=True))
    port = Port(inputs, assembly, retained, selected, targets, digest(read_file(targets)), references,
                proof['methods'], proof['unchangedMethods'], digest(inventory(snapshot(source))))
    port.recheck()
    return port
