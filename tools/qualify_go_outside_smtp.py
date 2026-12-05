"""Build the same external mail library at two coordinates and invoke both signed packages."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import qualify_go_published_smtp as compiler
from tools import qualify_installed_go_smtp as standalone
from tools.application_dependencies import verify_inputs
from tools.go_dependency_authoring import current_application
from tools.phase2_operator_process import require, write_json
from tools.rust_capsule_project import ROOT, fresh, read_file


COORDINATES = (('original', 'outside.example.test/mail-client'), ('renamed', 'owner.invalid/renamed-smtp'))


def observation(compiled, signed):
    graph = compiled['dependencyClosure']
    library = graph['outsideLibrary']
    require(signed['compile'] == compiled and compiled['componentDigest'] == signed['componentDigest']
            and signed['status'] == 'passed' and signed['cleanShutdown'] and signed['deploymentDeleted']
            and signed['acceptedConnections'] == 2 and signed['alternateConnections'] == 0
            and signed['streamOwners'] == signed['quarantinedConnections'] == 0, 'outside-SMTP-signed-package')
    require([row['case'] for row in signed['cases']] ==
            ['missing-grant', 'http-get-only', 'allowed', 'alternate', 'fresh-allowed', 'revoked'],
            'outside-SMTP-complete-observation')
    cases = [{k: row[k] for k in ('case', 'value', 'errorCode', 'exitCode', 'peerContacts')} |
             {'chargedRequests': row['consumption']['outboundRequests']} for row in signed['cases']]
    return {'library': library, 'component': signed['componentDigest'], 'componentBytes': signed['componentBytes'],
            'nativeBinaries': signed['nativeBinaries'], 'runtimeLimits': signed['runtimeLimits'],
            'nativeGraphDigest': graph['nativeGraphDigest'], 'dependencyLockDigest': graph['lockDigest'],
            'moduleSources': graph['moduleSources'], 'transitiveEdges': graph['transitiveEdges'],
            'authoringObservationDigest': compiled['authoringObservationDigest'], 'cases': cases,
            'acceptedConnections': signed['acceptedConnections'], 'alternateConnections': signed['alternateConnections'],
            'streamOwners': signed['streamOwners'], 'quarantinedConnections': signed['quarantinedConnections'],
            'cleanShutdown': signed['cleanShutdown']}


def compare(former, renamed):
    require(former['library']['sourceDigest'] == renamed['library']['sourceDigest']
            and former['moduleSources'] == renamed['moduleSources'] and former['nativeBinaries'] == renamed['nativeBinaries']
            and former['runtimeLimits'] == renamed['runtimeLimits'] and former['cases'] == renamed['cases'],
            'outside-SMTP-renamed-behavior')
    for key in ('module', 'artifact', 'entrySourceDigest', 'moduleManifestDigest'):
        require(former['library'][key] != renamed['library'][key], 'outside-SMTP-independent-' + key)


def qualify(native, output, reviewed_project=None):
    native = native.resolve(strict=True)
    output = fresh(output.resolve())
    reviewed = None
    if reviewed_project is not None:
        reviewed = verify_inputs(reviewed_project, 'go')
        require(reviewed is not None, 'outside-SMTP-reviewed-downloads-missing')
        current_application(reviewed_project, reviewed.lock)
        original = ROOT / 'sdk/go-guest/runtime/published-smtp-conformance'
        require(all(read_file(reviewed_project / name, 16 * 1024 * 1024) ==
                    read_file(original / name, 16 * 1024 * 1024) for name in ('go.mod', 'go.sum')),
                'outside-SMTP-reviewed-module-declarations')
    results = {}
    for label, module in COORDINATES:
        fixture = output / label
        compiled = compiler.qualify(fixture, native / 'capsule_contracts', packager=native / 'package',
                                    outside_module=module, reviewed_downloads=reviewed)
        signed = standalone.run(fixture, native / 'latent', native / 'latentd', native / 'capsule_authoring',
                                output / (label + '-signed'), outside_module=module)
        results[label] = observation(compiled, signed)
    compare(results['original'], results['renamed'])
    write_json(output / 'result.json', {'status': 'passed', 'variants': results})
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reviewed-project', type=Path, help='use the verified download closure of the published client')
    args = parser.parse_args()
    for label, result in qualify(args.native, args.output, args.reviewed_project).items():
        print(label, result['component'], len(result['cases']))
