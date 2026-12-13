"""Build the same external mail library at two coordinates and invoke both signed packages."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import go_smtp_delivery_reference as reference
from tools import qualify_go_published_smtp as compiler
from tools import qualify_installed_go_smtp as standalone
from tools.application_dependencies import verify_inputs
from tools.go_dependency_authoring import current_application
from tools.installed_smtp_tls_peer import DELIVERIES
from tools.phase2_operator_process import require, write_json
from tools.rust_capsule_project import ROOT, fresh, read_file


COORDINATES = (('original', 'outside.example.test/mail-client'), ('renamed', 'owner.invalid/renamed-smtp'))


def observation(compiled, signed, stock):
    graph = compiled['dependencyClosure']
    library = graph['outsideLibrary']
    require(signed['compile'] == compiled and compiled['componentDigest'] == signed['componentDigest']
            and signed['status'] == 'passed' and signed['cleanShutdown'] and signed['deploymentDeleted']
            and signed['acceptedConnections'] == 2 + len(DELIVERIES) and signed['alternateConnections'] == 0
            and signed['streamOwners'] == signed['quarantinedConnections'] == 0, 'outside-SMTP-signed-package')
    require([row['case'] for row in signed['cases']] ==
            ['missing-grant', 'http-get-only', 'allowed', 'alternate', 'fresh-allowed',
             *(label for label, _, _ in DELIVERIES), 'revoked'],
            'outside-SMTP-complete-observation')
    denied = [row for row in signed['cases'] if row['case'] in ('missing-grant', 'revoked')]
    require(all(int(row['consumption']['cpuFuel']) == row['consumption']['outboundRequests'] == 0 for row in denied),
            'outside-SMTP-protected-denial-before-guest')
    actual = [row for row in signed['cases'] if 'peerSession' in row]
    require(len(actual) == len(stock['cases']) == len(DELIVERIES) and
            all(native['case'] == row['case'] and native['value'] == row['value']
                and native['connections'] == row['peerContacts'][0] and row['peerContacts'][1] == 0
                and native['peerSession'] == row['peerSession']
                for native, row in zip(stock['cases'], actual)), 'outside-SMTP-stock-signed-delivery')
    cases = [{k: row[k] for k in ('case', 'value', 'errorCode', 'exitCode', 'peerContacts')} |
             {'chargedRequests': row['consumption']['outboundRequests']} for row in signed['cases']]
    return {'library': library, 'component': signed['componentDigest'], 'componentBytes': signed['componentBytes'],
            'nativeBinaries': signed['nativeBinaries'], 'runtimeLimits': signed['runtimeLimits'],
            'nativeGraphDigest': graph['nativeGraphDigest'], 'dependencyLockDigest': graph['lockDigest'],
            'moduleSources': graph['moduleSources'], 'transitiveEdges': graph['transitiveEdges'],
            'authoringObservationDigest': compiled['authoringObservationDigest'], 'cases': cases,
            'stock': stock, 'lostDeliveryJournal': signed['lostDeliveryJournal'],
            'acceptedConnections': signed['acceptedConnections'], 'alternateConnections': signed['alternateConnections'],
            'streamOwners': signed['streamOwners'], 'quarantinedConnections': signed['quarantinedConnections'],
            'cleanShutdown': signed['cleanShutdown']}


def compare(former, renamed):
    require(former['library']['sourceDigest'] == renamed['library']['sourceDigest']
            and former['moduleSources'] == renamed['moduleSources'] and former['nativeBinaries'] == renamed['nativeBinaries']
            and former['runtimeLimits'] == renamed['runtimeLimits'] and former['cases'] == renamed['cases']
            and former['stock']['cases'] == renamed['stock']['cases'],
            'outside-SMTP-renamed-behavior')
    for key in ('module', 'artifact', 'entrySourceDigest', 'moduleManifestDigest'):
        require(former['library'][key] != renamed['library'][key], 'outside-SMTP-independent-' + key)


def qualify(native, output, reviewed_project=None, *, reference_go=None, frontend=None):
    reference_go = reference_go or shutil.which('go')
    require(reference_go is not None, 'outside-SMTP-stock-Go-missing')
    reference_go = Path(reference_go).resolve(strict=True)
    native = native.resolve(strict=True)
    if frontend is not None:
        frontend = frontend.absolute()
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
        if reviewed is None:
            reviewed = verify_inputs(fixture / 'project', 'go')
            require(reviewed is not None, 'outside-SMTP-captured-downloads-for-renamed-build')
        stock = reference.observe(fixture / 'project', reference_go, output / (label + '-stock.json'))
        recovery = None
        if label == 'original':
            from tools.go_smtp_tenant_recovery import build
            recovery = build(output, native, reference_go)
        signed = standalone.run(fixture, native / 'latent', native / 'latentd', native / 'capsule_authoring',
                                output / (label + '-signed'), outside_module=module, guest_delivery=True,
                                recovery=recovery, frontend=frontend)
        results[label] = observation(compiled, signed, stock)
        if label == 'original':
            # Use the same signed input and the original compiler output for the
            # provider lifecycle. A separate node keeps TLS peer counts distinct.
            lifecycle = standalone.run(fixture, native / 'latent', native / 'latentd', native / 'capsule_authoring',
                                       output / 'lifecycle-signed', outside_module=module, rotate_provider=True,
                                       frontend=frontend)
            require(lifecycle['compile'] == compiled and lifecycle['nativeBinaries'] == signed['nativeBinaries']
                    and lifecycle['componentDigest'] == signed['componentDigest'], 'outside-SMTP-lifecycle-inputs')
            results[label]['lifecycleDigest'] = standalone.file_digest(output / 'lifecycle-signed/result.json')
    compare(results['original'], results['renamed'])
    write_json(output / 'result.json', {'status': 'passed', 'variants': results})
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, required=True)
    parser.add_argument('--frontend', type=Path, help='Linux developer frontend for all operator commands')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reference-go', type=Path, help='stock compiler from the authenticated Go archive')
    parser.add_argument('--reviewed-project', type=Path, help='use the verified download closure of the published client')
    args = parser.parse_args()
    for label, result in qualify(args.native, args.output, args.reviewed_project, reference_go=args.reference_go,
                                 frontend=args.frontend).items():
        print(label, result['component'], len(result['cases']))
