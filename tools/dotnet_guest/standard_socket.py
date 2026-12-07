"""Bind the reviewed WASI socket framework assembly to the normal NativeAOT invocation."""
from dataclasses import dataclass
import json
from pathlib import Path
import xml.etree.ElementTree as XML

from tools.build_observation import file_identity
from tools.dotnet_guest import http_errors
from tools.dotnet_guest.runtime import MANAGED_SOCKET_PROFILE, SOCKET_PROFILE
from tools.rust_capsule_project import digest, inventory, read_file, snapshot, write_json

ORIGINAL = 'sha256:6229c25341bef165bcb0123e4f6c9c46dd3694e875959a34459de993ac62c3b8'
ASSEMBLY = 'System.Net.Sockets.dll'
PATCH = 'latent.dotnet.wasi-standard-socket.v4'
MANAGED_PATCH = 'latent.dotnet.wasi-managed-standard-socket.v1'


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
    framework_digest: str = ORIGINAL
    patch_name: str = PATCH
    evidence_file: str = 'standard-socket-framework.json'
    public_name: str | None = None
    added_methods: dict | None = None
    profile: str = SOCKET_PROFILE

    def recheck(self):
        for path in self.originals:
            http_errors.require_digest(path, self.framework_digest, 'socket-framework')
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
            selected = [ref for ref in inputs if Path(ref).name == self.assembly.name]
            if selected:
                if selected != references:
                    raise ValueError('dotnet-socket-ilc-reference-changed')
                matches.append(digest(raw))
        if len(matches) != 1:
            raise ValueError('dotnet-socket-ilc-reference-not-observed')
        patch = {'name': self.patch_name, 'profile': self.profile,
                 'original': file_identity(self.originals[0], 'dotnet-wasi-socket-framework'), 'selected': self.selected,
                 'selection': {'sourceCaptureDigest': self.source_digest, 'targetsDigest': self.targets_digest,
                     'methods': self.methods, 'unchangedMethods': self.unchanged, 'nativeAotResponse': matches[0]}}
        if self.public_name is not None:
            patch['selection']['guestHostName'] = self.public_name
        if self.added_methods is not None:
            patch['selection']['addedMethods'] = self.added_methods
        write_json(evidence / self.evidence_file, patch)
        return patch


def prepare(compiler, project, output, *, managed=False):
    inputs = tuple(compiler.package_cache / http_errors.PACKAGE / folder / ASSEMBLY for folder in ('lib', 'native-hidden'))
    for path in inputs:
        http_errors.require_digest(path, ORIGINAL, 'socket-framework')
    owned = output / 'standard-socket'
    owned.mkdir(mode=0o700)
    assembly, result, targets = owned / ASSEMBLY, owned / 'rewrite.json', owned / 'StandardSocket.targets'
    source = compiler.sdk / 'tools/http-errors'
    targets.write_bytes(read_file(source / targets.name))
    compiler.run('standard-socket-framework', compiler.dotnet, compiler.http_error_tools / 'http-errors/HttpErrors.dll',
                 '--managed-standard-socket' if managed else '--standard-socket', inputs[0], assembly, result)
    proof = json.loads(read_file(result, http_errors.MAX_RECEIPT))
    selected = file_identity(assembly, 'dotnet-standard-socket-derived')
    expected = {'original', 'derived', 'methods', 'unchangedMethods'}
    if managed:
        expected.add('addedMethods')
    if (set(proof) != expected or proof['original'] != ORIGINAL or proof['derived'] != selected['digest']
            or type(proof['methods']) is not dict or len(proof['methods']) != (39 if managed else 33)
            or managed and (type(proof['addedMethods']) is not dict or len(proof['addedMethods']) != 2)
            or type(proof['unchangedMethods']) is not int or proof['unchangedMethods'] <= 0):
        raise ValueError('dotnet-socket-framework-rewrite-receipt')
    retained = compiler.commands.output / ('derived-standard-socket-' + ASSEMBLY)
    with retained.open('xb') as stream:
        stream.write(read_file(assembly))
    if compiler.isolation:
        compiler.isolation.protect_inputs(assembly, targets)
    references = bind_framework(project, owned, inputs, assembly, targets, 'LsfStandardSocket')
    port = Port(inputs, assembly, retained, selected, targets, digest(read_file(targets)), references,
                proof['methods'], proof['unchangedMethods'], digest(inventory(snapshot(source))),
                patch_name=MANAGED_PATCH if managed else PATCH, added_methods=proof.get('addedMethods'),
                profile=MANAGED_SOCKET_PROFILE if managed else SOCKET_PROFILE)
    port.recheck()
    return port


def bind_framework(project, owned, inputs, assembly, targets, prefix):
    references = owned / 'native-aot-references.txt'
    path = project / 'Capsule.csproj'
    document = XML.fromstring(read_file(path, http_errors.MAX_RECEIPT))
    properties = XML.SubElement(document, 'PropertyGroup')
    for name, value in (('OriginalPublic', inputs[0]), ('OriginalPrivate', inputs[1]), ('Assembly', assembly),
                        ('ReferenceReceipt', references)):
        XML.SubElement(properties, prefix + name).text = http_errors.msbuild_literal(value)
    XML.SubElement(document, 'Import', Project=http_errors.msbuild_literal(targets))
    path.write_bytes(XML.tostring(document, encoding='utf-8', xml_declaration=True))
    return references

# These original assemblies belong to the same pinned runtime pack as System.Net.Sockets.
HOST_FRAMEWORKS = (
    ('System.Net.NetworkInformation.dll', 'sha256:015bd083cd416be157b544210a3a03d891fc819debd1cc81fdf4ed54becf6df7',
     'NetworkProperties', 'network-properties'),
    ('System.Net.NameResolution.dll', 'sha256:f22a81156e6d1388c15d43f6248422f56a810082341e8a5f6adb67c7d7dede1e',
     'DnsHostName', 'dns-host-name'),
)


def prepare_guest_host(compiler, project, output, name):
    from tools.dotnet_guest.project import public_host_name
    public_host_name(name)
    ports = []
    source = compiler.sdk / 'tools/http-errors'
    template = read_file(source / 'StandardSocket.targets').decode('utf-8')
    source_digest = digest(inventory(snapshot(source)))
    for filename, original, selector, slug in HOST_FRAMEWORKS:
        inputs = tuple(compiler.package_cache / http_errors.PACKAGE / folder / filename for folder in ('lib', 'native-hidden'))
        for path in inputs:
            http_errors.require_digest(path, original, slug)
        owned = output / slug
        owned.mkdir(mode=0o700)
        selected_path, result, targets = owned / filename, owned / 'rewrite.json', owned / (selector + '.targets')
        prefix = 'Lsf' + selector
        targets.write_text(template.replace('StandardSocket', selector).replace('System.Net.Sockets', Path(filename).stem)
                           .replace('standard-socket-port', slug + '-port'), encoding='utf-8')
        compiler.run('standard-' + slug, compiler.dotnet, compiler.http_error_tools / 'http-errors/HttpErrors.dll',
                     '--guest-host-name', inputs[0], selected_path, result, name)
        selected = file_identity(selected_path, 'dotnet-standard-socket-derived')
        proof = json.loads(read_file(result, http_errors.MAX_RECEIPT))
        if (set(proof) != {'original', 'derived', 'methods', 'addedMethods', 'unchangedMethods', 'guestHostName'}
                or proof['original'] != original or proof['derived'] != selected['digest'] or proof['guestHostName'] != name
                or type(proof['methods']) is not dict or len(proof['methods']) != 1
                or type(proof['addedMethods']) is not dict or bool(proof['addedMethods']) != (selector == 'NetworkProperties')
                or type(proof['unchangedMethods']) is not int or proof['unchangedMethods'] <= 0):
            raise ValueError('dotnet-guest-host-name-framework-receipt')
        retained = compiler.commands.output / ('derived-' + slug + '-' + filename)
        with retained.open('xb') as stream:
            stream.write(read_file(selected_path))
        if compiler.isolation:
            compiler.isolation.protect_inputs(selected_path, targets)
        references = bind_framework(project, owned, inputs, selected_path, targets, prefix)
        port = Port(inputs, selected_path, retained, selected, targets, digest(read_file(targets)), references,
                    proof['methods'], proof['unchangedMethods'], source_digest, original,
                    'latent.dotnet.wasi-' + slug + '.v1', slug + '-framework.json', name, proof['addedMethods'])
        port.recheck()
        ports.append(port)
    return ports
