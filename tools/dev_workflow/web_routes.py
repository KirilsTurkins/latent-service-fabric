"""Use the maintained route-set reconciler with a pinned Node and the local native client."""
from __future__ import annotations

from importlib import resources
from pathlib import Path
import secrets
import tempfile
import zipfile

from . import paths, process, state, tool_inventory, web_capture
from .client import successful
from .common import DevError, decode, digest, encode, require

MODULES = ('route-set', 'io', 'model', 'reconcile', 'audit-capacity', 'audit-diagnostics')


def materialize(tools, directory, *, site_only=False):
    for name in MODULES:
        item = 'tools/static-release/' + name + '.mjs'
        packaged = resources.files('tools.dev_workflow').joinpath('data/' + item)
        paths.write_new(directory / (name + '.mjs'),
                        (packaged if packaged.is_file() else Path(__file__).resolve().parents[2] / item).read_bytes())
    # Read the single native engine from the authenticated SDK, with no npm
    # installation, project module search path or ambient Node arguments.
    if site_only:
        return tools / 'sdk/bin/node'
    target = directory / 'node'
    with paths.opened(tools, 'sdk/managed.zip'), zipfile.ZipFile(tools / 'sdk/managed.zip') as archive:
        entry = archive.getinfo('node/bin/node')
        require(0 < entry.file_size <= 128 * 1024 * 1024 and archive.namelist().count(entry.filename) == 1,
                'different-web-routing-tool')
        paths.write_new(target, archive.read(entry))
    target.chmod(0o700)
    return target


def reconcile(root, cli, node, selection, tools, descriptor, publication, *, apply):
    prefix = root / 'browser'
    journal = prefix / 'route-journal.json'
    intent = {'schemaVersion': 'latent.static.route-set.v1', 'tenant': 'examples', 'publication': publication,
              'routes': [{'get': 'site-get', 'head': 'site-head', 'scheme': 'http',
                          'host': '127.0.0.1:' + str(selection['port']), 'path': '/', 'pathMatch': 'prefix'}]}
    if journal.exists():
        require(state.load(prefix, journal.name)['intent'] == intent, 'different-route-journal')
    elif not apply:
        return {'status': 'unplanned'}
    require(tool_inventory.check(tools, descriptor, 'linux-x86_64') == selection['inventory'],
            'web-route-tools-changed')
    with tempfile.TemporaryDirectory(dir=root) as temp:
        directory = Path(temp)
        executable = materialize(tools, directory, site_only=not selection['api'])

        def run(action, *extra):
            cmd = [str(executable), str(directory / 'route-set.mjs'), action, '--cli', str(cli.binary),
                   '--config', str(cli.config), '--profile', 'local', '--node', node, '--journal', str(journal),
                   '--maximum-writes', '2', *extra]
            result = process.run(cmd, directory, timeout=130, maximum=1048576)
            if result.returncode not in (0, 3, 4, 5) or not result.stdout:
                raise DevError('route-set-inspection-required', uncertain=journal.exists())
            value = decode(result.stdout, 1048576)
            require(value['schemaVersion'] == 'latent.static.route-result.v1', 'web-route-result')
            if result.returncode and apply:
                raise DevError('review-incomplete-route-set', uncertain=True)
            return {'status': value['status'], 'id': value['id']}

        if not journal.exists():
            state.atomic(prefix, 'route-intent.json', intent)
            require(run('plan', '--intent', str(prefix / 'route-intent.json'))['status'] == 'planned',
                    'web-routes-not-planned')
        return run('apply' if apply else 'status')


def mutate(root, cli, key, kind, requested, command, *, apply):
    """Persist the exact identity before sending. A pending write permits only lookup."""
    prefix = root / 'browser'
    name = key + '.json'
    if (prefix / name).exists():
        intent = state.load(prefix, name)
        require(intent['kind'] == kind and intent['request'] == requested, 'different-web-operation')
        if 'receipt' in intent:
            return intent['receipt']
        result = cli.call(kind, 'operation', intent['id'])
    else:
        if not apply:
            return None
        intent = {'kind': kind, 'id': 'web-' + secrets.token_hex(16), 'request': requested}
        state.atomic(prefix, name, intent)
        result = command(intent['id'])
    if result.get('category') != 'success' or not result.get('outcomeKnown'):
        raise DevError('web-operation-unconfirmed-inspect-original', uncertain=True)
    data = successful(result)
    receipt = data['operation' if kind == 'web' else 'receipt']
    require(receipt.get('operationId') == intent['id'], 'different-web-operation-receipt')
    if kind == 'web':
        require(receipt['publication']['tenant'] == 'examples' and receipt['expectedGeneration'] == '0',
                'different-site-publication')
    else:
        require(receipt['tenant'] == 'examples' and receipt['triggerId'] == key
                and receipt['action'] == 'TRIGGER_OPERATION_ACTION_APPLY'
                and receipt['expectedGeneration'] == '0' and receipt['expectedStateVersion'] == requested['stateVersion']
                and receipt['objectGeneration'] == receipt['stateVersion']
                and int(receipt['stateVersion']) == int(requested['stateVersion']) + 1, 'different-web-trigger')
    state.atomic(prefix, name, {**intent, 'receipt': receipt})
    return receipt


def publish(root, cli, selection, *, apply):
    site = root / 'test-signing' / paths.relative(selection['name'])
    intent = {k: selection[k] for k in ('packageDigest', 'manifestDigest', 'assetsDigest')}
    receipt = mutate(root, cli, 'publish-static', 'web', intent, lambda op:
        cli.control('typescript', 'web', 'publish', site / 'package', '--evidence', site / 'evidence/index.json',
                    '--operation-id', op, '--expected-generation', '0'), apply=apply)
    if not receipt:
        return None
    publication = receipt['publication']['id']
    data = successful(cli.call('web', 'get', '--publication', publication))
    require(data['record']['publication'] == receipt['publication'] and
            data['eligibility'] == 'RELEASE_LIVE_ELIGIBILITY_ELIGIBLE'
            and data['eligibilityReason'] == 'RELEASE_ELIGIBILITY_REASON_VERIFIED', 'web-publication-ineligible')
    return publication


def api_target(root, cli, descriptor):
    deployed = state.load(root, 'last-deployment.json')
    route = deployed['deployment']
    value = successful(cli.call('deployment', 'get', route))['deployment']
    require(value['generation'] == deployed['generation'], 'api-deployment-changed')
    routing = successful(cli.call('route', 'get'))['snapshot']
    selected = [s for s in routing['services'] if s['routeId'] == route]
    require(len(selected) == 1 and len(selected[0]['revisions']) == 1, 'expected-one-owned-api-revision')
    revision = selected[0]['revisions'][0]['revisionId']
    return {'service': descriptor['service'], 'contract': web_capture.CONTRACT, 'function': 'handle', 'route': route,
            'publication': deployed['publication'], 'revision': revision, 'deploymentGeneration': int(deployed['generation'])}


def observe(cli, name):
    result = cli.call('trigger', 'get', name)
    require(result['category'] in ('success', 'not-found') and result['outcomeKnown']
            and result['data']['durability'] == 'confirmed', 'inspect-trigger-state')
    return result['data']


def api(root, cli, selection, descriptor, *, apply):
    target = api_target(root, cli, descriptor)
    # Own the entire prefix, including undeclared methods, before exposing a
    # fallback. The generated handler answers all unmatched requests itself.
    for method in web_capture.METHODS:
        name = 'api-' + method.lower()
        doc = {'apiVersion': 'latent.dev/v1alpha1', 'kind': 'HttpTrigger',
               'metadata': {'name': name, 'tenant': 'examples'}, 'spec': {'target': target,
               'configuration': {'profile': web_capture.API_PROFILE, 'scheme': 'http',
                   'host': '127.0.0.1:' + str(selection['port']), 'path': '/api', 'pathMatch': 'prefix', 'method': method}}}
        current = observe(cli, name)
        pending = root / 'browser' / (name + '.json')
        if pending.exists():
            version = state.load(pending.parent, pending.name)['request']['stateVersion']
        else:
            require(current['trigger'] is None, 'api-trigger-already-owned')
            version = current['stateVersion']
        expected = {'stateVersion': version, 'manifest': digest(encode(doc))}
        receipt = mutate(root, cli, name, 'trigger', expected, lambda op:
            cli.control('typescript', 'trigger', 'apply', '-', '--operation-id', op,
                        '--expected-generation', '0', '--expected-state-version', version, stdin=encode(doc)), apply=apply)
        if not receipt:
            return None
        actual = observe(cli, name)['trigger']
        require(actual and actual['generation'] == receipt['objectGeneration'], 'api-generation-changed')
        manifest = actual['manifest']
        observed = manifest['spec']['target']
        require(manifest['metadata'] == doc['metadata'] and manifest['kind'] == doc['kind']
                and manifest['spec']['configuration'] == doc['spec']['configuration']
                and {**observed, 'deploymentGeneration': int(observed['deploymentGeneration'])} == target,
                'api-route-changed')
    return target
