"""Produce a site and, optionally, a separate buffered TypeScript API."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
from importlib import resources
from pathlib import Path
import tempfile

from . import (compact_access as access, compact_model as model, compact_project as project, compact_requirements as req,
               compact_store as store, compact_tests, paths, project as legacy, snapshot, web_capture as web)
from .common import decode, digest, encode, require

SITE = b'''<!doctype html>
<html lang="en"><meta charset="utf-8"><title>My site</title>
<h1>Welcome</h1><p>Edit site/index.html to change this page.</p></html>
'''
API = '''fixture = "status"

[[route]]
method = "GET"
path = "/api/status"
handler = "status"

[[route]]
method = "HEAD"
path = "/api/status"
handler = "status"
'''


def resource(name):
    item = 'examples/static-api/' + name
    packaged = resources.files('tools.dev_workflow').joinpath('data/' + item)
    return (packaged if packaged.is_file() else Path(__file__).resolve().parents[2] / item).read_bytes()


def starter(root, name, output='site', *, api=False, existing=False):
    manifest = (f'name = {model.quoted(name)}\nlanguage = "typescript"\n\n[site]\noutput = {model.quoted(output)}\n'
                + (API if api else '')).encode()
    site = web.Site.parse(manifest)
    kit = store.select(root, site.spec)
    files = {model.MANIFEST: manifest, model.LOCK: kit.pins.render()}
    if not existing:
        files['.gitattributes'] = b'lsf.* text eol=lf\napi/*.ts text eol=lf\n'
        if api:
            files.update({name: resource(name) for name in ('site/index.html', 'site/style.css', 'site/status.js')})
        else:
            files['site/index.html'] = SITE
    if api:
        files['api/status.ts'] = resource('capsule/status.ts')
    return site, files


def binding(site, port):
    """The fallback shares no user handlers. All API misses stay out of SPA routing."""
    value = """import type * as Contract from '../generated/interfaces/latent-web-application.js';
"""
    upstream = ''
    if site.fixture:
        value += "import { send } from '../vendor/lsf/sdk/typescript-guest/capabilities/http.js';\n"
        upstream = (", () => send({method:'get',url:'http://127.0.0.1:" + str(port)
                    + "/health',headers:[],body:undefined,bodyMediaType:undefined,idempotencyKey:undefined,timeoutMillis:1500n})")
    handlers = sorted({h for _, _, h in site.routes})
    for i, handler in enumerate(handlers):
        value += "import {handle as h" + str(i) + "} from './api/" + handler + ".js';\n"
    value += 'export const application: typeof Contract = {\n  handle(request) {\n'
    for m, p, handler in site.routes:
        value += (f"    if (request.method === '{m.lower()}' && request.path === '{p}') "
                  f"return h{handlers.index(handler)}(request{upstream});\n")
    for p in sorted({p for _, p, _ in site.routes}):
        methods = ', '.join(m for m, path, _ in site.routes if path == p)
        value += (f"    if (request.path === '{p}') return {{profile:'buffered-v1',status:405,"
                  f"headers:[{{name:'allow',value:Uint8Array.from({list(methods.encode())})}}],bodyBase64:''}};\n")
    return (value + "    return {profile:'buffered-v1', status:404, headers:[], bodyBase64:''};\n  },\n};\n").encode()


def scenario(spec, site):
    """Check the generated guard independently of a user's API response."""
    absent = next('/api/absent' + str(i) for i in range(web.MAX_ROUTES + 1)
                  if '/api/absent' + str(i) not in {p for _, p, _ in site.routes})
    before = [{'profile': 'buffered-v1', 'method': 'get', 'scheme': 'http', 'authority': 'localhost',
               'path': absent, 'query': {'none': None}, 'headers': [], 'media-type': {'none': None}, 'body-base64': ''}]
    after = [{'profile': 'buffered-v1', 'status': 404, 'headers': [], 'media-type': {'none': None},
              'representation-length': {'none': None}, 'body-base64': ''}]
    case = {'id': 'api-miss', 'service': spec.service, 'contract': web.CONTRACT, 'function': 'handle',
            'input': 'tests/missing.json', 'mediaType': 'application/vnd.latent.wit-values.v1+json',
            'expect': {'category': 'success', 'payload': 'tests/result.json'}, 'fixtures': [],
            'requires': ['buffered-http-fixture'] if site.fixture else [], 'timeoutMillis': 5000,
            'nodeTimeoutMillis': 120000, 'required': True}
    return case, {'tests/missing.json': compact_tests.payload(before), 'tests/result.json': compact_tests.payload(after),
                  compact_tests.SCENARIOS: encode({'schemaVersion': 'latent.dev.scenarios.v1', 'scenarios': [case]})}


def project_view(site, kit, files, identity, port):
    spec = site.spec
    descriptor = deepcopy(kit.recipe)
    descriptor.update(name=spec.name, service=spec.service)
    owner = decode(kit.files['app/capsule-project.json'])
    owner.update(name=spec.name, version=site.version, service=spec.service)
    owner['limits'].update(outboundRequests=int(site.fixture))
    if not site.routes:
        # Only the authenticated signer and assembler are used. No guest or dummy component.
        return project.View(spec, kit.pins, descriptor, {'app/capsule-project.json': encode(owner)}, [], identity)
    selected = {k: v for k, v in kit.files.items() if not k.startswith(('tests/', 'app/src/'))}
    dependencies = ['web', 'context']
    imports = ''
    choices = {}
    if site.fixture:
        dependencies.append('http-v2')
        imports = '    import latent:http/client@0.2.0;\n'
        spec = replace(spec, access=(req.Need('http', False, tuple(sorted({
            'method': 'GET', 'path': '/health', 'destination': 'status'}.items()))),))
        choices['http'] = {'effect': 'allow', 'port': port, 'status': 200}
    for name in dependencies:
        selected[f'app/wit/deps/{name}/package.wit'] = kit.files[f'app/vendor/lsf/wit/platform/{name}/package.wit']
    owner['world'] = 'examples:static-api/service@1.0.0'
    selected.update({'app/capsule-project.json': encode(owner), 'app/src/main.ts': binding(site, port),
        'app/wit/world.wit': ('package examples:static-api@1.0.0;\n\nworld service {\n' + imports
                              + '    export latent:web/application@0.1.0;\n}\n').encode()})
    selected.update({'app/src/' + name: raw for name, raw in files.items()})
    case, docs = scenario(spec, site)
    selected.update(docs)
    view = project.View(spec, kit.pins, legacy.validate(descriptor), selected, [case], identity,
                        entries=tuple(sorted(files)), originals=files)
    return access.apply(view, choices) if site.fixture else view


def observe(directory, site):
    public = web.assets(directory / site.output)
    handlers = {}
    if site.routes:
        _, handlers = snapshot.observe(directory, ['api'], editor_noise=True)
        require(all(p.endswith('.ts') and p != 'api/main.ts' for p in handlers),
                'place only TypeScript source in api/')
        for _, _, name in site.routes:
            require('api/' + name + '.ts' in handlers, f'missing handler api/{name}.ts')
    return public, handlers


@dataclass
class Application:
    site: web.Site
    manifest: bytes
    lock: bytes
    public: dict
    handlers: dict
    view: project.View
    site_id: str
    api_id: str | None
    budget: dict

    @classmethod
    def load(cls, root, directory, *, fixture_port):
        manifest = paths.read(directory, model.MANIFEST, model.MAX_MANIFEST)
        site = web.Site.parse(manifest)
        lock = paths.read(directory, model.LOCK, model.MAX_MANIFEST)
        pins = model.Pins.load(lock, site.spec)
        require(not pins.dependencies, 'web starters use the pinned platform toolkit')
        kit = store.select(root, site.spec, pins)
        public, handlers = observe(directory, site)
        static = web.identity(site, public)
        api = digest(encode([site.version, site.routes, site.fixture, web.source(handlers)])) if site.routes else None
        authored = digest(encode([digest(manifest), digest(lock), static, api]))
        selected = project_view(site, kit, handlers, authored, fixture_port)
        with tempfile.TemporaryDirectory() as temp:
            report = web.capture(site, public, {'sdk': pins.bundle}, Path(temp) / 'capture')
        return cls(site, manifest, lock, public, handlers, selected, static, api, report['budget'])

    def check(self, directory):
        require(paths.read(directory, model.MANIFEST, model.MAX_MANIFEST) == self.manifest and
                paths.read(directory, model.LOCK, model.MAX_MANIFEST) == self.lock and
                observe(directory, self.site) == (self.public, self.handlers),
                'web project changed, review a new plan')

    def describe(self, prior):
        return {**self.site.plan(), 'site': self.site.package, 'siteIdentity': self.site_id, 'apiIdentity': self.api_id,
                'siteChanged': prior.get('siteIdentity') != self.site_id, 'apiChanged': prior.get('apiIdentity') != self.api_id,
                'assets': len(self.public), 'assetBytes': sum(map(len, self.public.values())),
                'handlerBytes': sum(map(len, self.handlers.values())), 'configurationFiles': [model.MANIFEST, model.LOCK],
                'configurationBytes': len(self.manifest) + len(self.lock), 'budget': self.budget}
