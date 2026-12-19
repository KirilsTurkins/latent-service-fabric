"""Linux owner of a private browser package, loopback listener and route journal."""
from __future__ import annotations

import base64
import http.client
from pathlib import Path
import time

from tools import static_site
from . import (helper, node_test_profile, paths, project, service, state, tool_install, tool_inventory,
               web_assembly as assembly, web_capture as web, web_routes as routes)
from .common import digest, encode, integer, members, require


def prepare(root, args, descriptor, tools):
    members(args, {'action', 'descriptor', 'manifest', 'assets', 'site', 'port', 'fixtures', 'consent'}, {'prior'})
    require(args['consent'] is (args['action'] == 'prepare') and root.name.startswith('test-') and descriptor['language'] == 'typescript'
            and descriptor['tenant'] == 'examples', 'disposable-web-workspace-required')
    site = web.Site.parse(args['manifest'].encode())
    require(site.spec.service == descriptor['service'] and descriptor['name'] == site.spec.name,
            'web-application-owner-mismatch')
    from . import site_tools
    require(bool(site.routes) == (descriptor['schemaVersion'] != site_tools.SCHEMA), 'different-web-tool-profile')
    if site.routes:
        require(state.load(root, 'project.json')['descriptor'] == descriptor, 'web-build-changed')
    fixtures = args['fixtures']
    require((site.fixture and set(fixtures) == {'http'}) or (not site.fixture and not fixtures),
            'web-fixture-not-declared')
    if site.fixture:
        from .compact_requirements import http
        require(fixtures['http'] == http({'method': 'GET', 'path': '/health'}, fixtures['http']['port']),
                'only-the-local-status-fixture-is-supported')
    port = integer(args['port'], 1024, 65535)
    raw = args['assets']
    require(isinstance(raw, dict) and 0 < len(raw) <= static_site.MAX_ASSETS, 'web-asset-count')
    public, size = {}, 0
    for name, value in raw.items():
        web.validate_name(name)
        require(isinstance(value, str) and len(value) <= 12 * 1024 * 1024, 'encoded-web-asset-too-large')
        data = base64.b64decode(value, validate=True)
        size += len(data)
        require(len(data) <= static_site.MAX_ASSET_BYTES and size <= static_site.MAX_TREE_BYTES, 'web-asset-size')
        public[name] = data
    identity = web.identity(site, public)
    require(identity == args['site'], 'different-web-assets')
    inventory = tool_inventory.check(tools, descriptor, 'linux-x86_64')
    require(inventory, 'verified-web-sdk-required')
    intent = {'identity': identity, 'port': port, 'inventory': inventory, 'api': bool(site.routes),
              'descriptor': digest(encode(descriptor)), 'routes': site.plan()}
    if (root / 'web-intent.json').exists():
        require(state.load(root, 'web-intent.json') == intent, 'use-a-fresh-web-revision')
        selection = state.load(root, 'web-package.json')
    else:
        require(not (root / 'browser').exists(), 'unowned-site-directory')
        state.atomic(root, 'web-intent.json', intent)
        cli = helper.client(root)[0]
        if args.get('prior'):
            from . import web_reuse
            package = web_reuse.assets(root, args['prior'], intent)
        else:
            package = assembly.assemble(root / 'browser', cli.binary, site, public, inventory)
        selection = {**intent, **package}
        state.atomic(root, 'web-package.json', selection)
    if args['action'] == 'build':
        return {'site': identity, 'package': selection['packageDigest'], 'api': selection['api']}
    profile = node_test_profile.prepare(root, descriptor, consent=True, admission='signed-fixture', tool_root=tools,
                                        fixtures=fixtures or None, web=selection)
    return {'site': identity, 'package': selection['packageDigest'], 'api': selection['api'],
            'port': port, 'expires': profile['signing']['expiresAtUnixSeconds']}


def probe(port, method, path, *, maximum):
    """Use a direct socket to the leased node only. Never follow redirects or use proxy settings."""
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=130)
    try:
        connection.request(method, path, headers={'Host': '127.0.0.1:' + str(port), 'Connection': 'close'})
        response = connection.getresponse()
        raw = response.read(maximum + 1)
        require(len(raw) <= maximum, 'web-response-limit')
        return response.status, response.getheader('Content-Type', ''), raw
    finally:
        connection.close()


def inspect(root, args, descriptor, tools, *, apply):
    members(args, {'action', 'descriptor', 'site'})
    selection = state.load(root, 'web-package.json')
    require(selection['identity'] == args['site'] and selection['descriptor'] == digest(encode(descriptor)),
            'different-owned-web-application')
    status = service.request(root, 'status')
    require(status.get('state') == 'ready', 'start-original-web-node-first')
    node = state.load(root / 'runtime/config', 'node.json')
    profile = state.load(root, 'test-profile.json')
    require(profile['signing']['web'] == selection and time.time() < profile['signing']['expiresAtUnixSeconds']
            and digest(encode(node)) == profile['configurationSha256']
            and node['httpIngress'] == assembly.ingress(selection['port']), 'different-web-node-or-expired-trust')
    cli, journal = helper.client(root)
    require(not journal.read()['pending'], 'inspect-original-api-operation')
    publication = routes.publish(root, cli, selection, apply=apply)
    if not publication:
        return {'stage': 'unpublished', 'ready': False}
    target = routes.api(root, cli, selection, descriptor, apply=apply) if selection['api'] else None
    if selection['api'] and not target:
        return {'stage': 'partial', 'ready': False, 'sitePublication': publication}
    result = routes.reconcile(root, cli, node['nodeId'], selection, tools, descriptor, publication, apply=apply)
    summary = {'stage': result['status'], 'ready': False, 'sitePublication': publication, 'api': target,
               'sitePackage': selection['packageDigest'], 'routeSet': result.get('id')}
    if result['status'] != 'complete':
        return summary
    port = selection['port']
    for method in ('GET', 'HEAD'):
        code, media, content = probe(port, method, '/', maximum=static_site.MAX_ASSET_BYTES)
        require(code == 200 and media.startswith('text/html') and bool(content) == (method == 'GET'),
                'web-root-not-ready')
    if target:
        selected = {row['path'] for row in selection['routes']['routes']}
        missing = next('/api/absent' + str(i) for i in range(web.MAX_ROUTES + 1)
                       if '/api/absent' + str(i) not in selected)
        code, media, _ = probe(port, 'GET', missing, maximum=65536)
        require(code == 404 and not media.startswith('text/html'), 'missing-api-reached-site-fallback')
    return {**summary, 'ready': True, 'url': 'http://127.0.0.1:' + str(port) + '/'}


def serve(root, arguments):
    require(root.name.startswith('test-'), 'web-requires-owned-test-workspace')
    from . import site_tools
    raw = arguments['descriptor']
    descriptor = site_tools.validate(raw) if raw.get('schemaVersion') == site_tools.SCHEMA else project.validate(raw)
    tools = Path(tool_install.selected_root(root, descriptor))
    if arguments['action'] == 'reuse':
        from . import web_reuse
        return web_reuse.component(root, arguments, descriptor)
    if arguments['action'] in ('build', 'prepare'):
        return prepare(root, arguments, descriptor, tools)
    require(arguments['action'] in ('apply', 'status'), 'unknown-website-command')
    return inspect(root, arguments, descriptor, tools, apply=arguments['action'] == 'apply')
