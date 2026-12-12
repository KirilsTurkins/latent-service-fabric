"""Qualify published Nodemailer byte encoders in stock Node and an admitted TypeScript capsule."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.application_dependencies import prepare
from tools.build_process_signals import owned_cancellation
from tools.phase2_operator_process import require, stopped_record, write_json as write_private_json
from tools.phase2_operator_scenario import connect, stop
from tools.qualify_stream_reachability import RUNTIME_PROVIDERS, runtime_grants, runtime_node_configuration
from tools.qualify_typescript_dependencies import prepared_native, stage_native
from tools.rust_capsule_node import RecordingClient, call, delete_all, deploy, selected_revision
from tools.rust_capsule_project import ROOT, digest, fresh, read_file, read_json, write_json
from tools.typescript_application_dependencies import resolve
from tools.typescript_dependency_authoring import edit, review, status
from tools.typescript_guest import path_profile, stream_profile
from tools.typescript_guest.build import build
from tools.typescript_guest.project import create
from tools.typescript_guest.runtime_profile import IMPORT_PROFILE

FIXTURE = ROOT / 'tools/fixtures/typescript-nodemailer-mime'
ARCHIVE = 'sha256:f5ba09e7ff0194271f034df3fd157b52447754dbe3229f335b48bc5ea7de7001'
ENTRIES = {
    'mime-funcs/index.js': 'sha256:d05613464f8dfb91a544fa61a07a18ba5da3f5c989ae8e311909480ab72e5f79',
    'mime-funcs/mime-types.js': 'sha256:44f91f610dccc452d10a0b19dcc0a34b9efd564a54ef36b62fa7fc9839c00cac',
    'shared/objects.js': 'sha256:c9b2591c189c9b37c428eb10fd7176639279f8bb2d6835f86acf4436ba6de145',
    'dkim/relaxed-body.js': 'sha256:9c6329dd8ff0b4e6ab4bb473cc49971e4bfa9e52629d6238fbf8cbd2dc84e780',
    'smtp-connection/data-stream.js': 'sha256:dd38616960acd6f1e1295b031953033bb3c19dbeaac77523b42c2c8f37ab6ec5',
    'base64/index.js': 'sha256:01e37e5a7c0688e501dcf04862bd4d150aed33748432d43eff5037b4c6b4a8b5',
    'qp/index.js': 'sha256:24d08a19a3e406c4195fb8e564f8af0666aee702b9a83a1bfdef7e5bf3d76032',
    'errors.js': 'sha256:61ad7b7b37a5d859567b0a4ff377eb8015ae5aa4bfce90a6a1c59574f4c1277b',
    'fetch/cookies.js': 'sha256:9242806465673bac960e1b2bac99b7f5018246a58b473a311d5fbe35c22b5383',
    'fetch/index.js': 'sha256:3369592507c6c8cb294b79c915391ba3033eaf51fecf3fff238dcadd75332f5e',
    'package-info.js': 'sha256:bfcbd00791675780c530681641e427a67bf4eccc2eb1c58eef20316ee236e72c',
    'punycode/index.js': 'sha256:b6ff42bda2f95617684c828c68dd17618af1a3b4ce541f442dadf919da907a97',
    'shared/index.js': 'sha256:d999c1058825a259f4a70ae47fd5f6babb8dcc9b40df48c2c03eecf6298888bc',
    'shared/url.js': 'sha256:327b913e718728dfc5f6b99df7e52469351ca90f98391580378d6726cf3f2a3d',
}
CASES = (
    ('formatted-delivery', 27, 0), ('published-domain-normalization', 28, 0),
    ('immediate-domain-turns', 29, 0),
    ('promise-timer-cancellation', 30, 0),
    ('callback-timer-refresh', 31, 0),
    ('base64-split', 0, 0), ('base64-single', 0, 1), ('base64-empty', 0, 2),
    ('quoted-split', 1, 0), ('quoted-single', 1, 1), ('quoted-empty', 1, 2),
    ('nested-events', 2, 0), ('passthrough', 3, 0), ('write-byte-limit', 4, 0),
    ('write-record-limit', 5, 0), ('read-record-limit', 6, 0),
    ('smtp-data-split', 7, 0), ('smtp-data-joined', 7, 1), ('smtp-data-empty', 7, 2),
    ('pipeline-error', 8, 0), ('observer-capacity', 9, 0), ('attachment-mime-types', 10, 0),
    ('promise-mail-variadic', 11, 0), ('promise-mail-array', 11, 1),
    ('promise-abort-before', 12, 0), ('promise-abort-pending', 12, 1),
    ('promise-end-false', 13, 0), ('promise-upstream-error', 14, 0), ('shared-observer-limit', 15, 0),
    ('dkim-body-split', 16, 0), ('dkim-body-joined', 16, 1), ('dkim-empty', 16, 2),
    ('hash-hmac-and-kdf', 17, 0), ('crypto-stream', 18, 0), ('random-without-capability', 19, 0),
    ('zlib-formats', 20, 0), ('compressed-dkim-members', 21, 0), ('compressed-dkim-joined', 21, 1),
    ('compressed-dkim-bytewise', 21, 2), ('zlib-refusals', 22, 0),
    ('file-attachment-bytewise', 23, 0), ('file-attachment-range', 23, 1),
    ('file-descriptor-position', 24, 0), ('file-missing', 25, 0), ('file-capacity', 26, 0), ('fresh', 0, 0),
)


def application(directory):
    app = create(directory, 'greeting', 'my-mime', runtime_profile=IMPORT_PROFILE)
    (app / 'src/main.ts').write_bytes(read_file(FIXTURE / 'main.ts'))
    (app / 'wit/world.wit').write_bytes(read_file(FIXTURE / 'world.wit'))
    project = read_json(app / 'capsule-project.json')
    project['world'] = 'examples:mime-encoders/service@1.0.0'
    project['limits']['outboundRequests'] = 0
    (app / 'capsule-project.json').write_text(json.dumps(project, indent=2) + '\n', encoding='utf-8')
    content = app / 'assets'
    content.mkdir()
    (content / 'meeting.bin').write_bytes(bytes((0, 255, 13, 10, 65, 66, 67, 128, 9)))
    write_json(app / 'capsule-resources.json', {'schemaVersion': 'lsf.packaged-resources.v1', 'resources': [
        {'path': 'attachments/meeting.bin', 'source': 'assets/meeting.bin', 'mediaType': 'application/octet-stream'}]})
    capture_nodemailer(app)
    return app


def capture_nodemailer(app):
    edit(app, 'add', identity='nodemailer', version='10.6.3')
    lock = read_json(FIXTURE / 'application-native-lock.json')
    name = read_json(app / 'package.json')['name']
    lock['name'] = lock['packages']['']['name'] = name
    write_json(app / 'package-lock.json', lock)
    candidate = app / 'target/npm-review.json'
    candidate.parent.mkdir(exist_ok=True)
    acquired = resolve(app, candidate)
    archives = [row['original'] for row in acquired['artifacts'] if row['format'] == 'file']
    require(archives == [{'digest': ARCHIVE, 'size': 416056}] and acquired['transformations'] == [],
            'mime-original-release-required')
    review(app, candidate, digest(read_file(candidate)))
    require(status(app)['status'] == 'verified', 'mime-reviewed-package-closure')


def reference(app, out):
    work = fresh(out / 'stock')
    closure = prepare(app, work, work, 'typescript')
    require(closure is not None, 'mime-stock-captured-inputs')
    entry = work / 'dependencies/npm'
    attachments = entry / 'attachments'
    attachments.mkdir()
    (attachments / 'meeting.bin').write_bytes(read_file(app / 'assets/meeting.bin'))
    (entry / 'main.mts').write_bytes(read_file(app / 'src/main.ts'))
    runner = entry / 'compare.mjs'
    runner.write_text("import {api} from './main.mts';\nconst rows = {};\n" +
        'for (const [label, mode, layout] of ' + json.dumps(CASES) +
        ') rows[label] = JSON.parse(await api.run(mode, layout));\nconsole.log(JSON.stringify(rows));\n',
        encoding='utf-8')
    node = shutil.which('node')
    require(node is not None and subprocess.check_output([node, '--version'], timeout=10).strip() == b'v24.22.3',
            'mime-stock-node-version')
    result = subprocess.run([node, runner], cwd=entry, capture_output=True, timeout=30, check=True)
    rows = json.loads(result.stdout)
    require(set(rows) == {case[0] for case in CASES}, 'mime-stock-case-inventory')
    require(rows['immediate-domain-turns'] == ['sync', 'xn--bcher-kva.example/42', 'microtask', 'second', 'nested'],
            'mime-immediate-order')
    require(rows['promise-timer-cancellation'] == {'cancelled': ['AbortError', 'ABORT_ERR', 'discard'],
            'labels': ['smtp', 'smtp'], 'value': 'xn--bcher-kva.example'}, 'mime-promise-timers')
    require(rows['callback-timer-refresh'] == {'values': ['xn--bcher-kva.example'] * 2 + ['tick'] * 2,
            'aliases': True}, 'mime-callback-timers')
    require(rows['base64-split']['text'] == rows['base64-single']['text'] == 'AAECAwcJDQog\r\nLj1+f/7/' and
            rows['quoted-split']['text'] == rows['quoted-single']['text'] and
            rows['nested-events'] == {'order': ['first', 'first', 'once', 'last', 'last'], 'remaining': 2} and
            rows['passthrough'] == {'chunks': [1, 2, 3, 4], 'ended': True}, 'mime-stock-observables')
    require(all(rows[label]['overflow'] == 'accepted' for label, mode, _ in CASES if mode in (4, 5, 6)),
            'mime-stock-original-capacity')
    wire = rows['smtp-data-split']
    require(wire == rows['smtp-data-joined'] and wire['returnedDestination'] and wire['finishedCount'] == 1
            and wire['cleanups'] == 0 and wire['output'] == len(wire['wire'].encode('latin1'))
            and wire['wire'].startswith('Subject: =?UTF-8?') and wire['wire'].endswith('\r\n..agenda\r\nTuesday\r\nEnd\r\n.\r\n')
            and rows['smtp-data-empty']['wire'] == '\r\n.\r\n', 'mime-stock-smtp-data')
    require(rows['pipeline-error'] == {'message': 'mail part unavailable', 'callbacks': 1, 'closed': [True]*3}
            and rows['observer-capacity'] == {'overflow': 'accepted', 'callbacks': 0, 'listenersRestored': True},
            'mime-stock-stream-lifecycle')
    attachment = rows['attachment-mime-types']
    require(attachment['mime'][0] == 'application/pdf' and attachment['mime'][2] == 'image/png'
            and attachment['joined'] == 'mail/Invoice.PDF' and attachment['suffix'] == 'Invoice'
            and attachment['identity'], 'mime-stock-path-and-attachment-types')
    for case in ('promise-mail-variadic', 'promise-mail-array'):
        result = rows[case]
        require(result['aliases'] and result['fulfilled'] and result['wire'] == '..part\r\nnext\r\n.\r\n'
                and result['input'] == 11 and result['output'] == len(result['wire']), 'mime-stock-' + case)
    for case in ('promise-abort-before', 'promise-abort-pending'):
        require(rows[case] == {'values': ['AbortError', 'AbortError'], 'sourceClosed': True, 'destinationClosed': True},
                'mime-stock-' + case)
    require(rows['promise-end-false'] == {'value': 'first second', 'open': True, 'ended': True}
            and rows['promise-upstream-error'] == {'message': 'mail bytes failed', 'closed': [True] * 3}
            and rows['shared-observer-limit'] == {'result': 'accepted'}, 'mime-stock-promise-lifecycle')
    formats = rows['zlib-formats']
    require(formats == {**dict.fromkeys(('gzip', 'wrapped', 'raw', 'auto'), 'Meeting notes\r\n'),
                        'reopened': ['Mail'] * 3}, 'mime-stock-zlib-formats')
    require(rows['compressed-dkim-members'] == rows['compressed-dkim-joined'] == rows['compressed-dkim-bytewise']
            and rows['compressed-dkim-members']['text'] == 'Meeting notes\r\nAgenda items\r\n'
            and rows['zlib-refusals'] == {'crc': 'Z_DATA_ERROR', 'adler': 'Z_DATA_ERROR',
                                          'truncated': 'Z_BUF_ERROR', 'limited': 'ERR_BUFFER_TOO_LARGE'},
            'mime-stock-compressed-messages')
    require(rows['file-descriptor-position'] == {'first': 2, 'at': '0d0a4142', 'next': '0d0a4142438009',
                'reopened': '00ff0d0a4142438009', 'closed': 'EBADF', 'available': True}
            and rows['file-missing'] == {'sync': 'ENOENT', 'stream': 'ENOENT', 'callback': 'ENOENT'}
            and rows['file-capacity'] == {'opened': 33, 'failure': '', 'reusable': True}
            and rows['file-attachment-bytewise']['encoded'] == 'AP8NCkFCQ4AJ'
            and rows['file-attachment-range']['encoded'] == '/w0KQUJD', 'mime-stock-packaged-file-semantics')
    require(rows['formatted-delivery']['format'] == 'mail delivered 2 ["to"] %'
            and '[Circular *1]' in rows['formatted-delivery']['cycle']
            and rows['formatted-delivery']['custom'] == 'mail-detail', 'mail-stock-inspection')
    require(rows['published-domain-normalization'] == {'ascii': 'xn--bcher-kva.example',
            'unicode': 'bücher.example', 'ordinary': 'mail.example'}, 'mail-stock-domain-normalization')
    closure.check_unchanged()
    import base64
    import hashlib
    canonical = b'Meeting notes\r\nAgenda items\r\n'
    require(rows['dkim-body-split'] == rows['dkim-body-joined']
            and rows['dkim-body-split']['canonical'] == canonical.decode()
            and rows['dkim-body-split']['digest'] == base64.b64encode(hashlib.sha256(canonical).digest()).decode()
            and rows['dkim-empty']['digest'] == base64.b64encode(hashlib.sha256(b'').digest()).decode()
            and rows['random-without-capability']['status'] == 'available', 'mime-stock-dkim-and-crypto')
    write_json(out / 'stock-results.json', rows)
    return rows


def expected_guest(label, mode, stock):
    if mode == 15:
        return {'result': 'ERR_LSF_RESOURCE_EXHAUSTED'}
    if mode == 9:
        return {'overflow': 'ERR_LSF_RESOURCE_EXHAUSTED', 'callbacks': 0, 'listenersRestored': True}
    if mode in (4, 5):
        count = 1 if mode == 4 else 64
        return {'overflow': 'ERR_LSF_RESOURCE_EXHAUSTED', 'seen': count, 'callbacks': count}
    if mode == 6:
        return {'overflow': 'ERR_LSF_RESOURCE_EXHAUSTED', 'size': 64, 'last': 63}
    if mode == 26:
        return {'opened': 32, 'failure': 'EMFILE', 'reusable': True}
    if mode == 19:
        return {'empty': 0, 'status': 'ERR_LSF_RANDOM_UNAVAILABLE'}
    return stock[label]


def execute(artifact, native, expected, out, cases):
    surface = read_json(artifact / 'surface.json')
    capabilities = {row[0] for row in RUNTIME_PROVIDERS.values()}
    require(set(surface['imports']) == capabilities, 'mime-only-clock-and-scheduler')
    bundle = read_json(artifact / 'bundle-selected-inputs.json')
    prefix = 'dependencies/npm/node_modules/nodemailer/dist/esm/'
    linked = {row['path'][len(prefix):]: row['digest'] for row in bundle['capturedInputs']
              if row['path'].startswith(prefix)}
    require(linked == ENTRIES and bundle['standardStreamsModules'] == ['node:events', 'node:stream', 'node:stream/promises'],
            'mime-original-encoders-and-runtime')
    manifest = read_json(artifact / 'deployment.json')
    service = manifest['spec']['service']
    require(manifest['spec']['resources']['outboundRequests'] == 0, 'mime-zero-outbound-budget')
    component = digest(read_file(artifact / 'component.wasm', 64 * 1024 * 1024))
    with tempfile.TemporaryDirectory(prefix='mime-node-') as tmp, owned_cancellation() as cancellation, ExitStack() as owners:
        work = Path(tmp)
        signed = work / 'signed'
        subprocess.run([native['capsule_authoring'], 'demo-sign', signed, artifact],
                       check=True, capture_output=True, timeout=90)
        releases = read_json(signed / 'release-set.json')['releases']
        require(len(releases) == 1 and releases[0]['componentDigest'] == component, 'mime-signed-component')
        directory, base = runtime_node_configuration(work, signed, service)
        # The complete mail runtime and its initial heap exceed the default 16 MiB component limit.
        component_limits = {'maximumComponentBytes': 32 * 1024 * 1024}
        config = directory / 'mail-runtime.json'
        write_private_json(config, {**read_json(base), 'limits': component_limits})
        client = RecordingClient(native['latent'], work, cancellation, time.monotonic() + 360,
                                 evidence=work / 'controls', invocation_timeout_millis=120000, control_timeout_millis=125000)
        node = connect(client, native['latentd'], directory, config, 'examples', 0)
        owners.callback(node.close)
        operator = read_json(client.config)
        operator['profiles'][0]['limits'] = component_limits
        client.config = work / 'mail-client.json'
        write_private_json(client.config, operator)
        descriptors = {row['capability']: row for row in node.startup_record['providers']}
        require(set(descriptors) == capabilities, 'mime-no-installed-network-provider')
        source = signed / manifest['metadata']['name']
        published = client.call('release', 'publish-package', source/'package', '--evidence', source/'evidence/index.json',
                                '--operation-id', 'mime-publish', '--expected-generation', '0')
        publication = published['data']['operation']['publication']['id']
        require(published['data']['release']['digest'] == component, 'mime-original-release')
        target = deploy(client, artifact/'deployment.json', publication)
        denied = call(client, target, 'mime-encoders', 'run', [0, 0], 'mime-missing-runtime')
        require(denied['exitCode'] == 4 and denied['response']['error']['code'] == 'permission-denied',
                'mime-missing-runtime-grant')
        grants = runtime_grants(client, descriptors, service, publication)
        target = deploy(client, artifact/'deployment.json', publication, grants=grants, generation=target['generation'])
        revision = selected_revision(client, target)
        rows = []
        for label, mode, layout in cases:
            result = call(client, target, 'mime-encoders', 'run', [mode, layout], 'mime-' + label)
            response = result['response']
            actual = result['decoded']
            row = {'case': label, 'value': actual, 'consumption': response['data'].get('consumption'),
                   'exitCode': result['exitCode'], 'outcomeKnown': response['outcomeKnown'],
                   'resolvedRevision': response['data'].get('resolvedRevision'), 'error': response.get('error')}
            write_json(out / (label + '.json'), row)
            require(result['processReaped'] and result['exitCode'] == 0 and response['outcomeKnown'] and
                    isinstance(actual, list) and len(actual) == 1 and json.loads(actual[0]) == expected_guest(label, mode, expected)
                    and int(row['consumption']['outboundRequests']) == 0 and row['resolvedRevision'] == revision,
                    'mime-signed-' + label)
            rows.append(row)
        delete_all(client, [target['name']])
        stop(client, node)
        require(stopped_record(node)['record']['clean'], 'mime-clean-close')
    return {'component': component, 'package': 'nodemailer@10.6.3', 'archive': ARCHIVE,
            'linkedSources': linked, 'runtime': read_json(artifact / stream_profile.RECEIPT),
            'paths': read_json(artifact / path_profile.RECEIPT),
            'surface': surface, 'missingRuntimeGrant': 'permission-denied', 'signed': rows, 'cleanShutdown': True}


def qualify(output, tools, engine, splicer, native, *, native_identities=None):
    out = fresh(output)
    native = stage_native(native, out / 'selected-native', native_identities)
    app = application(out / 'project')
    stock = reference(app, out)
    artifact = out / 'build'
    build(app, artifact, native['capsule_contracts'], native['package'],
          'https://github.com/KirilsTurkins/latent-service-fabric', tools=tools,
          runtime_engine=engine/'engine.wasm', runtime_engine_receipt=engine/'engine-input.json',
          runtime_splicer=splicer/'splicer', runtime_splicer_receipt=splicer/'splicer-input.json')
    # Each fresh node publishes the same signed component within its audit journal budget.
    batches = [execute(artifact, native, stock, out, CASES[offset:offset + 11]) for offset in range(0, len(CASES), 11)]
    identity = {key: value for key, value in batches[0].items() if key != 'signed'}
    for batch in batches[1:]:
        require(identity == {key: value for key, value in batch.items() if key != 'signed'}, 'mime-independent-node-component')
    result = dict(identity, signed=[row for batch in batches for row in batch['signed']],
                  nodeBatches=[[row['case'] for row in batch['signed']] for batch in batches])
    write_json(out / 'qualification.json', result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('output', 'tools', 'engine', 'splicer', 'prepared-qualification'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    binaries, identity = prepared_native(args.prepared_qualification)
    result = qualify(args.output, args.tools, args.engine, args.splicer, binaries,
                     native_identities=identity['nativeProducts'])
    write_json(args.output / 'native-inputs.json', identity)
    print(json.dumps({'component': result['component'], 'signedCases': len(result['signed'])}))
