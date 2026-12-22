from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools.dev_workflow import (build_client, compact_cli, compact_model as model, compact_project as project,
    compact_revisions as revisions, compact_session as session, compact_watch as watch, helper_revision, paths, state)
from tools.dev_workflow.common import DevError, digest, encode
from tools.tests.test_compact_projects import selected, toolkit


class CompactWatch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'account'
        paths.new_directory(self.root)

    def test_stop_after_refused_start_keeps_the_original_failure_but_requires_reaping_a_live_node(self):
        idle = {'state': 'stopped', 'dataRetained': True}
        owner = SimpleNamespace(connection=Mock(), node_started=False)
        owner.connection.call.return_value = idle
        owner.activate = Mock(side_effect=DevError('loopback-port-in-use'))
        live = watch.Live(owner)
        live.alive = Mock()
        with self.assertRaisesRegex(DevError, 'loopback-port-in-use'):
            try:
                live.start()
            finally:
                live.close()
        for status in (dict(idle, pid=1), dict(idle, reaped=False), dict(idle, state='uncertain'), {}):
            self.assertFalse(session.stopped(status, allow_idle=True))
        self.assertFalse(session.stopped(idle))
        self.assertTrue(session.stopped(dict(idle, reaped=True)))

    def test_native_empty_lock_is_compatible_but_payload_is_not(self):
        path = self.root / 'run.lock'
        paths.write_new(path, b'')
        with state.lock(self.root, 'run.lock'):
            self.assertEqual(path.stat().st_size, 0)
        path.write_bytes(b'wrong')
        with self.assertRaisesRegex(DevError, 'invalid-coordination-file'), state.lock(self.root, 'run.lock'):
            pass

    def test_signed_run_uses_the_bound_profile_without_executing_test_cases(self):
        from contextlib import nullcontext
        import base64

        owner = object.__new__(session.Session)
        owner.ws = self.root
        owner.view = SimpleNamespace(recipe='recipe', access=None)
        owner.check, owner.save, owner.step = Mock(), Mock(), lambda stage: nullcontext()
        owner.item = {'admission': 'signed-fixture', 'build': {
            'source': 'edited', 'buildKey': 'build', 'artifacts': {'component': 'compiled'}},
            'deployment': {'publication': 'reviewed', 'generation': '1'}}
        observed = {'publication': 'reviewed', 'generation': '2', 'revision': {'releaseDigest': 'compiled'}}
        answer = {'outcomeKnown': True, 'category': 'success', 'data': {'resolvedRevision': observed['revision'],
                  'payload': {'data': base64.b64encode(encode([{'ok': 'Morning, Mira!'}]))}, 'activationId': 'one'}}
        owner.connection = Mock()
        owner.connection.call.side_effect = [observed, answer, observed | {'publication': 'stale'}]
        owner.prepare_invocation()
        self.assertEqual(owner.item['deployment']['generation'], '2')
        result = owner.invoke({'function': 'hello'})
        self.assertEqual(result['values'], [{'ok': 'Morning, Mira!'}])
        self.assertEqual([x.args for x in owner.connection.call.call_args_list], [
            ('test', {'expectedProject': {'recipe': 'recipe', 'source': 'edited'}, 'prepareInvocation': True}),
            ('invoke', {'function': 'hello', 'applicationBuild': 'build'})])
        with self.assertRaisesRegex(DevError, 'another build'):
            owner.prepare_invocation()

    def test_handler_edits_cancel_only_their_own_build(self):
        spec = model.Spec('sample', 'c')
        slot, inventory, _ = toolkit(self.root)
        kit = selected(slot, inventory, spec)
        project_root = self.root / 'application'
        project.create(project_root, kit.scaffold(spec))
        original = watch.capture(project_root)
        (project_root / 'src/.main.c.swp').write_bytes(b'editor')
        self.assertEqual(watch.capture(project_root), original)
        connection = Mock()
        connection.call.return_value = {'accepted': True}
        observer = build_client.Observer(project_root, None, connection, '3' * 32,
                                         lambda: original == watch.capture(project_root))
        handler = project_root / 'src/main.c'
        handler.write_bytes(handler.read_bytes().replace(b'Hello', b'Hi'))
        observer.check()
        observer.previous = 0
        observer.check()
        self.assertTrue(observer.superseded)
        connection.call.assert_called_once_with('cancel-build', {'buildId': '3' * 32, 'reason': 'superseded'}, timeout=10)
        values = [{'path': 'app/src/main.c', 'line': 2, 'column': 4, 'code': 'bad', 'severity': 'error',
                   'message': 'Invalid token', 'hostPath': '/private/build/cache'}]
        view = project.expand(spec, kit, {**kit.scaffold(spec), 'src/main.c': handler.read_bytes()})
        self.assertEqual(project.author_diagnostics(view, project_root, values),
                         [{**{k: v for k, v in values[0].items() if k != 'hostPath'}, 'path': 'src/main.c'}])

    def test_revision_creation_checks_the_selected_helper_before_choosing_one_call(self):
        import zipfile
        from tools.build_dev_frontend import helper

        folder = self.root / 'frontend'
        paths.new_directory(folder)
        target = folder / 'helper.pyz'
        with zipfile.ZipFile(target, 'x') as archive:
            archive.writestr('old', b'no capability')
        selected = dict(backend='linux', directory=str(self.root), helper=digest(target.read_bytes()))
        self.assertFalse(revisions.supports_binding(selected))
        target.unlink()
        current = helper(target, resource_snapshot=())
        with self.assertRaisesRegex(DevError, 'selected helper changed'):
            revisions.supports_binding(selected)
        self.assertTrue(revisions.supports_binding(dict(selected, helper=current)))
        self.assertTrue(revisions.supports_binding(dict(selected, helper=current, backend='wsl2')))
        self.assertFalse(revisions.supports_binding(dict(selected, helper=current, backend='ssh')))

    def test_revision_install_verifies_the_live_host_once_before_reserving_a_child(self):
        from tools.dev_workflow import helper, installed_runtime, tool_install

        name = 'test-' + 'e' * 24
        handle = 'test-' + '2' * 24
        context = {'host': name, 'workspace': handle, 'hostClaim': digest(b'controller'), 'port': 20002,
                   **{field: digest(field.encode()) for field in ('claim', 'manifest', 'runtime', 'assets')}}
        host = state.reserve(self.root, name, context['hostClaim'], resume=False, confirmed=False)
        with state.lock(host):
            pass
        runtime = SimpleNamespace(manifest_sha256=context['runtime'], node={'bind': '127.0.0.1:20001'},
                                  require_disposable=Mock())
        tools = {'bundle': 'a' * 64}
        expected = dict(tools=tools, compilerManifestSha256=context['manifest'],
                        releaseManifestSha256=context['runtime'], bind=runtime.node['bind'])
        request = {'workspace': name, 'operation': 'install',
                   'arguments': {helper_revision.CONTEXT: context, 'createRevision': True}}

        def create(wanted):
            request['arguments']['expectedHost'] = digest(encode(wanted))
            helper_revision.route(request, self.root)

        with (patch.object(helper, 'installation', return_value=(object(), object())),
              patch.object(tool_install, 'inspect', return_value=(tools, context['manifest'])) as inventory,
              patch.object(installed_runtime, 'inspect', return_value=runtime) as inspected,
              patch.object(helper_revision.assets, 'directory', side_effect=DevError('reached-assets')) as assets):
            for key, changed in [('bind', '127.0.0.1:20002'), ('tools', {'bundle': 'b' * 64}),
                                 ('releaseManifestSha256', digest(b'new')),
                                 ('compilerManifestSha256', digest(b'new'))]:
                with self.subTest(key=key), self.assertRaisesRegex(DevError, 'workspace installation changed'):
                    create({**expected, key: changed})
            self.assertFalse((self.root / helper_revision.DIRECTORY).exists())
            assets.assert_not_called()
            for probe in (inventory, inspected, runtime.require_disposable):
                probe.reset_mock()
            with self.assertRaisesRegex(DevError, 'reached-assets'):
                create(expected)
            for probe in (inventory, inspected, runtime.require_disposable, assets):
                probe.assert_called_once()
            context['hostClaim'] = digest(b'wrong owner')
            with self.assertRaisesRegex(DevError, 'host-claim-changed'):
                create(expected)
            assets.assert_called_once()

    def test_revisions_require_same_registered_owner_and_block_host_cleanup(self):
        name = 'test-' + 'e' * 24
        handle = 'test-' + '2' * 24
        context = {'host': name, 'workspace': handle, 'hostClaim': digest(b'controller'), 'port': 20002,
                   **{field: digest(field.encode()) for field in ('claim', 'manifest', 'runtime', 'assets')}}
        host = state.reserve(self.root, name, context['hostClaim'], resume=False, confirmed=False)
        registry = self.root / helper_revision.DIRECTORY
        paths.new_directory(registry)
        revision = state.reserve(registry, handle, digest(encode(context)), resume=False, confirmed=False)
        state.atomic(revision, helper_revision.OWNER, context)
        self.assertEqual(helper_revision.compiler_root(revision), host)
        with self.assertRaisesRegex(DevError, 'retire'):
            helper_revision.protect(host)
        proxy = SimpleNamespace(config={}, cwd=host, workspace=name, call=Mock())
        connection = revisions.Revision(proxy, context)
        connection.call('status', {})
        proxy.call.assert_called_once_with('status', {helper_revision.CONTEXT: context})
        with self.assertRaises(DevError):
            revisions.Revision(proxy, {**context, 'host': 'test-' + '5' * 24})
        with self.assertRaises(DevError):
            helper_revision.validate({**context, 'workspace': '../another'})
        state.atomic(revision, helper_revision.OWNER, {**context, 'port': 30500})
        with self.assertRaisesRegex(DevError, 'identity'):
            helper_revision.compiler_root(revision)
        state.atomic(revision, 'lifecycle.json', {'state': 'purged', 'dataRetained': False, 'reaped': True})
        helper_revision.protect(host)

    def test_capacity_refusal_releases_only_the_pending_revision_and_keeps_the_old_node(self):
        host = state.new_workspace(self.root, 'test-' + 'e' * 24)
        state.atomic(host, state.CANDIDATE_SETUP, {'claim': digest(b'controller'), 'stage': 'complete'})
        state.atomic(host, 'revision-assets.json', {'identity': digest(b'assets')})
        link = SimpleNamespace(workspace=host.name, cwd=host, config={'kind': 'linux'}, call=Mock())
        install = {'receipt': digest(b'receipt'), 'origin': {'runtime': digest(b'node')}, 'directory': str(host),
                   'language': 'c', 'profile': 'standard', 'manifest': digest(b'compiler')}
        owner = object.__new__(session.Session)
        owner.root, owner.installation = self.root, install
        owner.home = self.root / 'application'
        paths.new_directory(owner.home)
        owner.provision, owner.progress, owner.check = False, Mock(), Mock()
        owner.timings = {}
        original = {'workspace': 'test-' + '1' * 24, 'installed': True}
        item = {'workspace': 'test-' + '2' * 24, 'revision': True, 'port': 15638, 'selection': install['receipt']}
        owner.data = {'active': original, 'pending': item}
        registry = self.root / 'revisions'
        expected = {'bind': '127.0.0.1:20001'}
        bound = host, link, digest(b'controller'), expected
        with (patch.object(revisions, 'obtain', return_value=(host, link)) as obtain,
              patch.object(revisions, 'reserve_host') as reserve,
              patch.object(revisions, 'supports_binding', return_value=True),
              patch.object(session, 'expected_workspace', return_value=bound)):
            with patch.object(state, 'MAX_WORKSPACES', 0), self.assertRaisesRegex(DevError, state.WORKSPACE_LIMIT):
                owner.prepare()
            obtain.assert_not_called()
            reserve.assert_not_called()
            self.assertIsNone(session.load(owner.home)['pending'])
            owner.save(pending=item)
            for uncertain in (True, False):
                link.call.side_effect = DevError(state.WORKSPACE_LIMIT, uncertain=uncertain)
                with self.assertRaisesRegex(DevError, state.WORKSPACE_LIMIT):
                    owner.prepare()
                saved = session.load(owner.home)
                self.assertEqual(saved['active'], original)
                self.assertEqual(saved['pending'], item if uncertain else None)
                self.assertEqual(state._occupies_slot(registry / item['workspace']), uncertain)
            self.assertEqual([call.args[0] for call in link.call.call_args_list], ['install', 'install'])
            reserve.assert_called_once()
            obtain.assert_called_once()
            fresh, resumed = (call.args[1] for call in link.call.call_args_list)
            self.assertEqual(fresh['expectedHost'], digest(encode(expected)))
            self.assertNotIn('expectedHost', resumed)
        # A refusal receipt can never be used to purge the host, or to
        # release a different revision that acquired data in the meantime.
        revisions.remove(self.root, item, reap_host=True)
        self.assertEqual(state.setup_stage(host), 'complete')
        child = registry / item['workspace']
        paths.write_new(child / 'tool-selection.json', b'{}')
        self.assertTrue(state._occupies_slot(child))
        self.assertFalse(revisions.unallocated(self.root, item))

    def test_expiring_or_changed_revision_never_replaces_previous_node_in_place(self):
        owner = object.__new__(session.Session)
        owner.installation = {'receipt': 'original'}
        owner.view = SimpleNamespace(spec=SimpleNamespace(profile='standard', language='java'), identity='one')
        item = {'selection': 'original', 'admission': 'signed-fixture', 'identity': 'one',
                'expires': 1300, 'configured': True}
        with patch.object(session.time, 'time', return_value=1000):
            self.assertFalse(owner.needs_fresh(item))
            self.assertTrue(owner.needs_fresh({**item, 'expires': 1050}))
            self.assertTrue(owner.needs_fresh({**item, 'admission': 'trusted-local'}))
            self.assertTrue(owner.needs_fresh({**item, 'identity': 'new'}))
        owner.view.spec.language = 'c'
        self.assertTrue(owner.needs_fresh({**item, 'identity': 'new', 'admission': 'trusted-local'}))
        owner.view.spec.profile = 'transaction'
        self.assertEqual(session.admission(owner.view), 'signed-fixture')

    def test_generation_scoped_stop_will_not_adopt_dead_process(self):
        self.assertFalse(watch.request_stop(self.root))
        state.atomic(self.root, watch.WATCH, {'running': True, 'generation': 'older'})
        with state.lock(self.root, 'watch.lock'):
            self.assertTrue(watch.request_stop(self.root))
        self.assertEqual(state.load(self.root, watch.STOP), {'generation': 'older'})
        self.assertFalse(watch.request_stop(self.root))
        args = compact_cli.parser().parse_args(compact_cli.normalize(['run', 'Ada', '--watch', '--offline', '--json']))
        self.assertEqual(args.values, ['Ada'])
        self.assertTrue(args.watch and args.json and args.offline)


if __name__ == '__main__':
    unittest.main()
