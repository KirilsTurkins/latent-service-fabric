"""Build published hiredis and two outside C libraries, then compare stock and signed executions."""
import argparse
from pathlib import Path
import secrets
import sys
import tempfile

if __package__ in ('', None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import c_capsule_build, c_hiredis_fixture as fixture, c_hiredis_node, c_hiredis_peer, c_hiredis_process_reference
from tools.sdk_resolution_cost import installed_cost
from tools.phase2_operator_process import require, write_json
from tools.phase3_resource_identity import file_identity
from tools.rust_capsule_project import fresh

SOURCE = 'https://github.com/KirilsTurkins/latent-service-fabric'


def run(archive, native, installed, output):
    output = fresh(output)
    reference = c_hiredis_process_reference.run()
    rows = []
    for index, tag in enumerate((80, 81)):
        directory = fresh(output / ('client-' + str(index)))
        app = fixture.project(directory / 'project')
        binary = directory / 'stock-client'
        coordinate = 'outside/redis-' + secrets.token_hex(7) + '/1'
        with tempfile.TemporaryDirectory(prefix='lsf-published-hiredis-') as name:
            original = Path(name)
            library = original / 'library'
            release = fixture.upstream(archive, library)
            captured = fixture.capture(app, library, original / 'outside', coordinate, tag, binary)
        stock = c_hiredis_peer.stock_cases(binary, tag)
        write_json(directory / 'stock.json', stock)
        artifact = c_capsule_build.build(app, directory / 'authoring', native / 'capsule_contracts',
                                         native / 'package', SOURCE, installed=installed)
        captured['sourceResolution'] = installed_cost(artifact, captured['sourceResolution'])
        signed = c_hiredis_node.signed(artifact, native, fresh(directory / 'node'), tag, stock)
        row = {'release': release, 'captured': captured, 'stockBinary': file_identity(binary),
               'stock': stock, 'signed': signed}
        write_json(directory / 'qualification.json', row)
        rows.append(row)
    require(rows[0]['captured']['coordinate'] != rows[1]['captured']['coordinate']
            and rows[0]['captured']['lockDigest'] != rows[1]['captured']['lockDigest']
            and rows[0]['signed']['component']['sha256'] != rows[1]['signed']['component']['sha256'],
            'hiredis-independent-library-and-component-identities')
    write_json(output / 'qualification.json', {'status': 'passed', 'libraries': rows,
                                                'processResidencyReference': reference})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('archive', 'native', 'zig', 'wit-bindgen', 'wasm-tools', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    run(args.archive, args.native, {'zig': args.zig, 'wit-bindgen': args.wit_bindgen,
                                    'wasm-tools': args.wasm_tools}, args.output)
    print('Passed seven stock and eleven signed hiredis cases for each of two libraries.')


if __name__ == '__main__':
    main()
