"""Build the released neon C HTTP client from captured sources and compare stock and signed calls."""
import argparse
from functools import partial
import os
from pathlib import Path
import secrets
import sys
import tempfile

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import c_capsule_build, c_neon_fixture as fixture, c_neon_peer, c_standard_client_node
from tools.build_process import run_bounded_result
from tools.phase2_operator_process import require, write_json
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import fresh

SOURCE = 'https://github.com/KirilsTurkins/latent-service-fabric'


def run(archive, native, installed, output):
    output = fresh(output)
    cases = []
    directories = [fresh(output / ('client-' + str(index))) for index in range(2)]
    projects = [fixture.project(directory / 'project') for directory in directories]
    with tempfile.TemporaryDirectory(prefix='lsf-neon-upstream-') as name:
        source, stock_build, config, sources, release = fixture.configured(
            archive, projects[0], Path(name), installed, fresh(output / 'configure'))
        for tag, app, directory in zip((80, 81), projects, directories):
            coordinate = 'outside/http-' + secrets.token_hex(7) + '/1'
            binary = directory / 'stock-client'
            with tempfile.TemporaryDirectory(prefix='lsf-neon-dependency-') as outside:
                wrapper, captured = fixture.capture(app, source, config, sources, Path(outside), coordinate, tag)
                command = ['cc', '-std=c11', '-O2', '-I' + str(source / 'src'), '-I' + str(wrapper),
                           str(fixture.FIXTURE / 'stock.c'), str(wrapper / 'request.c'),
                           str(stock_build / 'src/.libs/libneon.a'), '-o', str(binary)]
                result = run_bounded_result(command, directory, {'PATH': os.defpath}, 120, 1024 * 1024)
                (directory / 'stock-link.stderr').write_bytes(result.stderr)
                require(result.returncode == 0, 'neon-stock-client-link')
            reference = c_neon_peer.stock_cases(binary, tag)
            write_json(directory / 'stock.json', reference)
            cases.append({'captured': captured, 'stockBinary': file_identity(binary), 'stock': reference})
    for app, directory, case in zip(projects, directories, cases):
        artifact = c_capsule_build.build(app, directory / 'authoring', native / 'capsule_contracts',
                                         native / 'package', SOURCE, installed=installed)
        signed = c_standard_client_node.signed(artifact, native, fresh(directory / 'node'), case['stock'],
            name='neon', mode_for=lambda key: c_neon_peer.MODES.get(key, 'g'),
            exchange=partial(c_neon_peer.exchange, tag=case['captured']['messageTag']),
            denied='5/0/0/', writes_on_lost=2, measure_case='get')
        reuse = next(row for row in signed['cases'] if row['case'] == 'reuse')
        completed = [event['operation'] for event in reuse['operations']
                     if event.get('result') == 'AUDIT_OPERATION_RESULT_COMMITTED']
        require(reuse['peer']['requestPaths'] == ['/k', '/again']
                and reuse['consumption']['outboundRequests'] == 1
                and completed.count('connect') == completed.count('close') == 1
                and completed.count('write') >= 2 and completed.count('read') >= 2,
                'neon-two-requests-on-one-signed-connection')
        case['signed'] = signed
        write_json(directory / 'qualification.json', case)
    first, second = cases
    require(first['captured']['coordinate'] != second['captured']['coordinate']
            and first['captured']['lockDigest'] != second['captured']['lockDigest']
            and first['signed']['component']['sha256'] != second['signed']['component']['sha256'],
            'neon-independent-source-and-component-identities')
    write_json(output / 'qualification.json', {'status': 'passed', 'release': release, 'libraries': cases})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('archive', 'native', 'zig', 'wit-bindgen', 'wasm-tools', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    run(args.archive, args.native, {'zig': args.zig, 'wit-bindgen': args.wit_bindgen,
                                    'wasm-tools': args.wasm_tools}, args.output)


if __name__ == '__main__':
    main()
