"""The packaged website workflow never invokes a framework build or stores generated outputs in Git."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import lsf_launcher, static_site
from tools.dev_workflow import (compact_cli as cli, compact_store as store, compact_web as web,
                                paths, web_capture, web_project, web_session)
from tools.dev_workflow.common import DevError, digest
from tools.tests.test_compact_projects import toolkit, selected


class Sites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        owner = tempfile.TemporaryDirectory()
        cls.addClassCleanup(owner.cleanup)
        cls.kit = toolkit(Path(owner.name), 'typescript')[:2]

    def setUp(self):
        scope = tempfile.TemporaryDirectory()
        self.addCleanup(scope.cleanup)
        self.root = Path(scope.name).resolve() / 'author'
        paths.new_directory(self.root)
        self.home = self.root.parent / 'private'
        paths.new_directory(self.home)

        def select(root, spec, pins=None):
            item = selected(*self.kit, spec)
            if pins:
                self.assertEqual(pins, item.pins)
            return item

        self.enterContext(patch.object(store, 'select', side_effect=select))
        self.enterContext(patch.object(store, 'lookup', return_value={
            'backend': 'linux', 'helper': digest(b'helper'), 'receipt': digest(b'selection')}))

    def call(self, *argv, where=None):
        args = cli.parser().parse_args(cli.normalize([*argv, '--json', '--project', str(where or self.root),
                                                      '--state-root', str(self.home)]))
        return cli.dispatch(args, cli.Terminal(args))

    def test_site_without_guest_and_named_api(self):
        for name, args in [('plain', []), ('portal', ['--api'])]:
            result = self.call('web', 'new', name, *args)
            self.assertLess(result['configurationBytes'], 2048)
            self.assertEqual(len(result['files']), 7 if args else 4)
            app = self.root / name
            plan = self.call('web', 'plan', where=app / 'site')
            self.assertEqual('loopback only', plan['exposure'])
            self.assertEqual(plan, self.call('review', where=app))
            self.assertEqual(bool(plan['apiIdentity']), bool(args))
            self.assertEqual({'website', 'workspace', 'build'} | ({'access'} if args else set()),
                             {d['scope'] for d in plan['decisions']})
            self.assertFalse(any(d['approved'] for d in plan['decisions']))
            self.assertEqual('typescript', lsf_launcher.choose(['web', 'plan', '--project', str(app)])[1])
            with self.assertRaisesRegex(DevError, 'approval-required'):
                self.call('web', 'serve', where=app)
            self.assertEqual(result['files'], sorted(p.relative_to(app).as_posix()
                             for p in app.rglob('*') if p.is_file()))
            if args:
                self.assertEqual((app / 'api/status.ts').read_bytes(), web_project.resource('capsule/status.ts'))
                self.assertTrue(any(r['path'] == '/api/status' and r['method'] == 'GET' for r in plan['routes']))

    def test_existing_framework_discovery_and_preview_do_not_run_scripts(self):
        assets = self.root / 'dist/client/browser'
        assets.mkdir(parents=True)
        (assets / 'index.html').write_bytes(b'<h1>Welcome</h1>')
        (self.root / 'package.json').write_text('{"scripts":{"build":"exit 1"}}', encoding='utf-8')
        with patch('subprocess.Popen', side_effect=AssertionError):
            preview = self.call('web', 'init', '--name', 'shop')
            self.assertFalse((self.root / 'lsf.toml').exists())
            self.assertEqual(['lsf.lock', 'lsf.toml'], preview['files'])
            (self.root / 'public').mkdir()
            (self.root / 'public/index.html').write_bytes(b'<!doctype html>')
            with self.assertRaisesRegex(DevError, 'select one'):
                self.call('web', 'init', '--name', 'shop')
            self.call('web', 'init', '--name', 'shop', '--site', 'dist/client/browser', '--apply')
            plan = self.call('web', 'plan')
            self.assertEqual(len(b'<h1>Welcome</h1>'), plan['assetBytes'])
            with self.assertRaises(DevError):
                self.call('web', 'init', '--name', 'shop', '--site', 'dist/client/browser', '--apply')
            self.assertEqual(b'<h1>Welcome</h1>', (assets / 'index.html').read_bytes())

    def test_public_path_limits_and_reserved_routes(self):
        for value in ('_lsf/status.json', 'api/data.json', '../api/status', 'a\\b.html', 'secrets/info.json',
                      'node_modules/lib.js', '.env', 'credentials.json', 'auth.json', 'lsf.lock', 'server.key'):
            with self.subTest(value=value), self.assertRaises(DevError):
                web_capture.validate_name(value)
        self.call('web', 'new', 'shop')
        app = self.root / 'shop/site'
        with patch.object(static_site, 'MAX_ASSET_BYTES', 4), self.assertRaises(DevError):
            web_capture.assets(app)
        with patch.object(static_site, 'MAX_ASSETS', 0), self.assertRaises(DevError):
            web_capture.assets(app)
        if os.name == 'posix':
            (app / 'link.txt').symlink_to(self.root / 'shop/lsf.lock')
            with self.assertRaises(DevError):
                web_capture.assets(app)

    def test_spa_and_custom_not_found_and_policy(self):
        self.call('web', 'new', 'site')
        folder = self.root / 'site'
        path = folder / 'lsf.toml'
        original = path.read_bytes()
        (folder / 'site/404.html').write_bytes(b'<!doctype html><h1>Missing</h1>')
        for mode in ('spa', 'none'):
            path.write_bytes(original + f'fallback = "{mode}"\nnotFound = "/404.html"\n'.encode())
            app = web.load(self.home, folder)
            self.assertEqual(mode, app.site.fallback)
            self.assertEqual('/404.html', app.site.error)
        for option in (b'crossOrigin = "*"', b'fixture = "production"', b'entry = "/_lsf/admin"'):
            with self.assertRaises(DevError):
                web_capture.Site.parse(original + option)

    def test_route_must_match_local_handlers_and_never_grants_outbound_implicitly(self):
        self.call('web', 'new', 'shop', '--api')
        folder = self.root / 'shop'
        source = (folder / 'lsf.toml').read_bytes()
        for bad in (source.replace(b'HEAD', b'GET'), source.replace(b'HEAD', b'TRACE'),
                    source.replace(b'/api/status', b'/_lsf/status'), source.replace(b'/api/status', b'/api/../status'),
                    source.replace(b'handler = "status"', b'handler = "../hidden"')):
            with self.assertRaises(DevError):
                web_capture.Site.parse(bad)
        (folder / 'lsf.toml').write_bytes(source.replace(b'fixture = "status"', b''))
        self.assertIsNone(web.load(self.home, folder).view.access)
        (folder / 'api/status.ts').rename(folder / 'api/moved.ts')
        with self.assertRaisesRegex(DevError, 'missing handler'):
            web.load(self.home, folder)

    def test_independent_rebuilds_and_stale_review(self):
        self.call('web', 'new', 'portal', '--api')
        folder = self.root / 'portal'
        app = web.load(self.home, folder)
        initial = self.call('web', 'plan', where=folder)
        self.assertNotEqual(initial['decisions'][-1]['identity'],
                            self.call('web', 'plan', '--port', '43001', where=folder)['decisions'][-1]['identity'])
        (folder / 'site/style.css').write_bytes(b'p { color: black; }')
        with self.assertRaises(DevError):
            app.check(folder)
        updated = web.load(self.home, folder)
        self.assertEqual(app.view.files, updated.view.files)
        self.assertTrue(updated.describe(initial)['siteChanged'])
        self.assertFalse(updated.describe(initial)['apiChanged'])
        (folder / 'api/status.ts').write_bytes(b'export function handle(r) { throw new Error("failed"); }')
        change = web.load(self.home, folder)
        self.assertEqual(updated.site_id, change.site_id)
        self.assertNotEqual(updated.api_id, change.api_id)
        self.assertNotEqual(updated.view.identity, change.view.identity)

    def test_failed_candidate_reopens_only_original_routes(self):
        from unittest.mock import Mock
        owner = object.__new__(web_session.Owner)
        owner.home = self.home
        owner.installation = dict.fromkeys(('language', 'profile', 'bundle', 'version', 'backend'), 'test')
        owner.item = {'workspace': 'candidate'}
        owner.execute = True
        owner.approve = owner.prepare = owner.check = owner.stage = owner.save = Mock()
        previous = Mock()
        with patch.object(web_session.watch, 'Live') as live:
            live.return_value.start.side_effect = DevError('deployment-failed')
            with self.assertRaisesRegex(DevError, 'deployment-failed'):
                owner.start(previous)
            previous.close.assert_called_once()
            previous.attach.assert_called_once()
            previous.owner.original.assert_called_once()
            live.return_value.close.assert_called_once()
