"""Restore the WASI SslStream client using the shared guest Mbed TLS implementation."""
from dataclasses import dataclass
import json
from pathlib import Path
import xml.etree.ElementTree as XML

from tools import guest_tls_library as library
from tools.dotnet_guest import http_errors
from tools.build_observation import file_identity
from tools.rust_capsule_project import digest, read_file, write_json

PROFILE = 'mbedtls-x509-client-v1'
CA_PATH = 'tls/ca.der'
ASSEMBLY = 'System.Net.Security.dll'
ORIGINAL = 'sha256:cc7c586ae911b6955f59066c0232e15d37be642f0989b3a0bd85716e68417dca'


@dataclass
class Port:
    originals: tuple
    files: dict
    receipt: Path
    assembly: Path
    helper: Path
    observation: dict

    def finish(self, project, evidence):
        for path in self.originals:
            http_errors.require_digest(path, ORIGINAL, 'guest-tls-framework')
        for path, expected in self.files.items():
            if digest(read_file(path)) != expected:
                raise ValueError('dotnet-guest-tls-compiler-input-drift')
        selected = [str(self.assembly), str(self.helper)]
        if read_file(self.receipt).decode('utf-8-sig').splitlines() != selected:
            raise ValueError('dotnet-guest-tls-references')
        response = []
        paths = list((project / 'obj').rglob('*.rsp'))
        if len(paths) > 64:
            raise ValueError('dotnet-guest-tls-response-file-count')
        size = 0
        for path in paths:
            raw = read_file(path, http_errors.MAX_RSP)
            size += len(raw)
            if size > 4 * http_errors.MAX_RSP:
                raise ValueError('dotnet-guest-tls-response-files-size')
            refs = [row[3:].strip('"') for row in raw.decode('utf-8-sig').splitlines() if row.startswith('-r:')]
            filtered = [name for name in refs if Path(name).name in {self.assembly.name, self.helper.name}]
            if filtered:
                if sorted(filtered) != sorted(selected):
                    raise ValueError('dotnet-guest-tls-ilc-references')
                response.append(digest(raw))
        if len(response) != 1:
            raise ValueError('dotnet-guest-tls-ilc-input-missing')
        self.observation['nativeAotReferenceResponse'] = response[0]
        patch = {'name': 'latent.dotnet.wasi-standard-tls.v1', 'profile': PROFILE,
                 'original': file_identity(self.originals[0], 'dotnet-wasi-security-framework'),
                 'selected': file_identity(self.assembly, 'dotnet-guest-tls-framework'), 'selection': self.observation}
        write_json(evidence / 'standard-tls-framework.json', patch)
        return patch


def prepare(compiler, project, output, archive, ca):
    owned = output / 'guest-tls'
    owned.mkdir()
    vendor = compiler.sdk.parent.parent
    source = compiler.sdk / 'tools/guest-tls'
    originals = tuple(compiler.package_cache / http_errors.PACKAGE / scope / ASSEMBLY
                      for scope in ('lib', 'native-hidden'))
    for path in originals:
        http_errors.require_digest(path, ORIGINAL, 'guest-tls-framework')
    ca = library.certificate(ca)
    clang = compiler.wasi_sdk / 'bin/clang'

    def run(stage, tool, *args, cwd=None):
        if tool != 'clang':
            raise ValueError('dotnet-guest-tls-native-tool')
        return compiler.run(stage, clang, *args, cwd=cwd)

    work = owned / 'mbedtls'
    objects, detail = library.prepare(archive, work, run, root=vendor, guest_wall_clock=True)
    upstream = work / 'source' / library.RELEASE
    library.write_ca_header(work / 'ca.h', ca)
    platform = owned / 'platform.o'
    run('guest-tls-platform', 'clang', '-target', 'wasm32-wasip1', '-std=c11', '-O2',
        '-ffunction-sections', '-fdata-sections', '-DMBEDTLS_CONFIG_FILE="' + str(work / 'guest-tls-config.h') + '"',
        '-I', work, '-I', upstream, '-I', upstream / 'include', '-I', vendor / 'sdk/guest-tls',
        '-c', source / 'platform.c', '-o', platform)
    native = owned / 'guest-tls.o'
    run('guest-tls-link', 'clang', '-target', 'wasm32-wasip1', '-nostdlib', '-Wl,-r', '-o', native, platform, *objects)
    (compiler.commands.output / 'mbedtls-LICENSE.txt').write_bytes(read_file(upstream / 'LICENSE'))
    cecil = compiler.http_error_tools / 'http-errors/Mono.Cecil.dll'
    http_errors.require_digest(cecil, http_errors.CECIL_DIGEST, 'guest-tls-cecil')
    for name in ('GuestTls', 'Rewrite'):
        compiler.run('guest-tls-managed-' + name.lower(), compiler.dotnet, 'build', source / (name + '.csproj'),
                     '-c', 'Release', '--output', owned / name, '--artifacts-path', owned / ('artifacts-' + name),
                     '-p:LsfCecilPath=' + str(cecil), '-p:RestoreConfigFile=' + str(compiler.sdk / 'nuget.config'),
                     '-p:NuGetAudit=false', '-nodeReuse:false')
    helper = owned / 'GuestTls/Lsf.GuestTls.dll'
    assembly = owned / ASSEMBLY
    proof = owned / 'rewrite.json'
    compiler.run('guest-tls-framework', compiler.dotnet, owned / 'Rewrite/Rewrite.dll', originals[0],
                 helper, assembly, proof)
    receipt = json.loads(read_file(proof))
    files = {path: digest(read_file(path)) for path in (native, helper, assembly, source / 'GuestTls.targets')}
    if (receipt['original'] != ORIGINAL or receipt['derived'] != files[assembly] or receipt['helper'] != files[helper]
            or len(set(receipt['methods'])) != len(receipt['methods']) or len(receipt['methods']) != 73):
        raise ValueError('dotnet-guest-tls-derived-framework')
    references = owned / 'ilc-references.txt'
    project_file = project / 'Capsule.csproj'
    document = XML.fromstring(read_file(project_file))
    props = XML.SubElement(document, 'PropertyGroup')
    for name, value in (('OriginalPublic', originals[0]), ('OriginalPrivate', originals[1]), ('Assembly', assembly),
                        ('Helper', helper), ('Object', native), ('ReferenceReceipt', references)):
        XML.SubElement(props, 'LsfGuestTls' + name).text = http_errors.msbuild_literal(value)
    XML.SubElement(document, 'Import', Project=http_errors.msbuild_literal(source / 'GuestTls.targets'))
    project_file.write_bytes(XML.tostring(document, encoding='utf-8', xml_declaration=True))
    if compiler.isolation is not None:
        compiler.isolation.protect_inputs(*files)
    detail.update(trustAnchorDigest=digest(ca), nativeObject=files[native], helper=files[helper],
                  derivedFramework=files[assembly], frameworkMethods=receipt['methods'])
    return Port(originals, files, references, assembly, helper, detail)
