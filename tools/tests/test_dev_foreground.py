"""Foreground helper lifetime, cold recovery and unchanged deployment checks."""
from __future__ import annotations

import copy
from io import BytesIO
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from tools.dev_workflow import backend, common, helper, helper_channel as channel, paths, protocol


def framed(*documents):
    pipe = BytesIO()
    for request in documents:
        channel.send(pipe, common.encode(request))
    pipe.seek(0)
    return pipe


class ForegroundCalls(unittest.TestCase):
    def test_channel_receives_the_checked_bytes_once_and_reports_only_counts(self):
        config = {"kind": "linux", "helper": str(Path(__file__).absolute()),
                  "python": sys.executable, "helperSha256": common.digest(b"unit")}
        client = backend.Backend(config, "test-one", Path.cwd())
        client.channel = channel.Channel(None, None)
        received = []

        def exchange(raw, timeout):
            request = common.decode(raw)
            received.append(raw)
            return protocol.response(request, {"ok": True})

        with (patch.object(client.channel, 'exchange', side_effect=exchange),
              patch.object(backend, 'encode', wraps=common.encode) as encode,
              patch.object(backend, 'work_units') as metric,
              patch.object(backend.process, 'run') as launch):
            self.assertEqual(client.call('hello', {}), {"ok": True})
        launch.assert_not_called()
        encode.assert_called_once()
        self.assertEqual(client.channel.remaining, channel.MAX_CALLS - 1)
        self.assertEqual(len(received), 1)
        metric.assert_called_once_with('framed-requests', 1, len(received[0]))

    def test_one_reply_per_request_and_one_identity_check_per_action(self):
        requests = [protocol.request(operation, "test-one", {}) for operation in ("hello", "status", "down")]
        checks = []
        output = BytesIO()
        with patch.object(helper, "dispatch", side_effect=lambda r: {"called": r["operation"]}):
            channel.serve(framed(*requests), output, lambda: checks.append(1), helper.respond)
        output.seek(0)
        self.assertEqual(output.read(4), channel.READY)
        for sent in requests:
            reply = channel.receive(output, output.read(1))
            self.assertEqual(protocol.result(reply, sent), {"called": sent["operation"]})
        self.assertFalse(output.read(1))
        self.assertEqual(len(checks), len(requests))

    def test_no_cross_workspace_execution_or_implicit_compiler(self):
        hello = protocol.request("hello", "test-one", {})
        for denied in (protocol.request("invoke", "test-two", {}), protocol.request("build", "test-one", {})):
            with self.subTest(op=denied["operation"]), self.assertRaisesRegex(common.DevError, "session-scope"):
                channel.serve(framed(hello, denied), BytesIO(), lambda: None, helper.respond)
        with self.assertRaisesRegex(common.DevError, "negotiation"):
            channel.serve(framed(protocol.request("up", "test-one", {})), BytesIO(), lambda: None, helper.respond)

    def test_incomplete_or_oversized_input_cannot_dispatch(self):
        for raw in (b"\x00\x00\x00\x04{}", b"\x00", (channel.MAXIMUM + 1).to_bytes(4, "big")):
            with patch.object(helper, "dispatch") as dispatch:
                with self.assertRaises((common.DevError, EOFError)):
                    channel.serve(BytesIO(raw), BytesIO(), lambda: None, helper.respond)
                dispatch.assert_not_called()

    def test_lost_reply_is_uncertain_and_never_resent(self):
        ctrl = backend.Backend({"kind": "linux", "python": str(Path(sys.executable).absolute()),
                                "helper": str(Path(__file__).absolute()), "helperSha256": common.digest(b"test")},
                               "test-one", Path.cwd())
        ctrl.negotiated = True
        with patch.object(ctrl, "channel") as active, patch.object(backend.process, "run") as process:
            active.failed = False
            active.remaining = 1
            active.call.side_effect = common.DevError("backend-helper-exit")
            with self.assertRaises(common.DevError) as lost:
                ctrl.call("invoke", {})
            self.assertTrue(lost.exception.uncertain)
            active.call.assert_called_once()
            process.assert_not_called()

    def test_only_a_negotiated_session_uses_extended_prepare_and_deploy(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from tools.dev_workflow import compact_session as session

        for live in (False, True):
            with self.subTest(live=live), patch.object(session.state, 'lock', return_value=nullcontext()):
                owner = object.__new__(session.Session)
                owner.ws = None
                owner.view = SimpleNamespace(spec=SimpleNamespace(profile='standard', template='hello'),
                                             identity='same', access=None)
                owner.item = {'identity': 'same', 'admission': 'local',
                              'build': {'buildKey': 'key', 'artifacts': {'component': 'digest'}},
                              'deployment': {'operation': 'original'}}
                owner.step, owner.check, owner.save = nullcontext, lambda: None, lambda _: None
                calls = []

                def invoke(operation, arguments, **options):
                    calls.append((operation, arguments))
                    return {'prepare-test': {'admission': 'local'},
                            'up': {'readiness': {'authenticated': True, 'activationReady': True}},
                            'deploy': {'operation': 'original', 'generation': 1, 'publication': 'local',
                                       'buildKey': 'key', 'componentDigest': 'digest'}}[operation]

                service = SimpleNamespace(channel=object() if live else None)
                owner.connection = SimpleNamespace(backend=service, call=invoke)
                owner.activate()
                prepare = {'consent': True, 'admission': 'local'}
                if live:
                    prepare['foreground'] = True
                self.assertEqual(calls, [('prepare-test', prepare), ('up', {}),
                                         ('deploy', {'reuseOperation': 'original'} if live else {})])

    def test_build_retires_verification_but_an_unchanged_run_keeps_one_helper(self):
        from contextlib import ExitStack
        from types import SimpleNamespace
        from tools.dev_workflow import compact_session as session

        for unchanged in (False, True):
            with self.subTest(unchanged=unchanged), ExitStack() as steps:
                owner = object.__new__(session.Session)
                owner.command, owner.view = steps, SimpleNamespace(identity='current')
                owner.root, owner.installation = None, {}
                previous = dict(workspace='old', host='parent', selection='kit', deployment=True,
                                build=dict(buildKey='prior', attempt='last'))
                item = dict(workspace='current', host='parent', installed=True, selection='kit')
                if unchanged:
                    item.update(identity='current', build={'attempt': 'done'}, configured=True)
                owner.data = dict(active=previous, pending=item)
                service = SimpleNamespace(channel=None)
                connection = SimpleNamespace(backend=service)
                retired = []

                def verify(*_, command):
                    service.channel = object()
                    command.callback(setattr, service, 'channel', None)
                    command.callback(retired.append, 'closed')
                    return None, connection

                owner.needs_fresh = lambda _: False
                owner.step = lambda _: ExitStack()
                with patch.object(session.compact_revisions, 'unallocated', return_value=False), \
                        patch.object(session, 'verify_workspace', side_effect=verify):
                    owner.prepare()
                self.assertEqual(retired, [] if unchanged else ['closed'])
                self.assertIs(owner.resume_helper, None if unchanged else service)
                self.assertEqual(connection.prior_tools, dict(workspace='old', buildKey='prior', attempt='last'))
                self.assertEqual(service.channel is not None, unchanged)
            self.assertEqual(retired, ['closed'])

    def test_verified_helper_cannot_change_mid_command(self):
        import zipfile
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            script = folder / "helper.pyz"
            with zipfile.ZipFile(script, "x") as archive:
                archive.writestr("tools/__init__.py", "")
                archive.writestr("tools/dev_workflow/__init__.py", "")
                archive.writestr("tools/dev_workflow/helper.py",
                    "import sys\ndef conversation(check):\n"
                    "    sys.stdout.buffer.write(b'LSF1')\n    sys.stdout.buffer.flush()\n"
                    "    sys.stdin.buffer.read(1)\n    check()\n")
            config = {"kind": "linux", "helper": str(script), "helperSha256": common.digest(script.read_bytes()),
                      "python": sys.executable}
            client = backend.Backend(config, "test-one", folder)
            # The packaged Windows controller normally launches the guest via WSL.
            # Exercise its real pipe and process owner against a local test peer.
            # Linux uses the production descriptor-pinned bootstrap.
            command = backend.command
            if os.name == "nt":
                def command(config, mode):
                    return [sys.executable, "-I", "-B", "-c",
                            "import hashlib,sys; p,expected=sys.argv[1:3]; sys.path.insert(0,p); "
                            "from tools.dev_workflow import helper; "
                            "helper.conversation(lambda: sys.exit(126) if 'sha256:'+"
                            "hashlib.sha256(open(p,'rb').read()).hexdigest()!=expected else None)",
                            config["helper"], config["helperSha256"]]
            with patch.object(backend, "command", command), channel.connect(client):
                owner = client.channel.owner
                stat = script.stat()
                old = script.read_bytes()
                script.write_bytes(old[:4] + b"!" + old[5:])
                os.utime(script, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                with self.assertRaisesRegex(common.DevError, "transport-lost"):
                    client.call("hello", {}, timeout=3)
            self.assertTrue(owner.finished)
            self.assertIsNone(client.channel)


class LocalDeployment(unittest.TestCase):
    def test_reuse_checks_live_snapshot_and_build(self):
        manifest = {"metadata": {"name": "a", "tenant": "dev"}, "spec": {"publication": "p",
                    "grants": [], "placement": {"architectures": ["x86_64", "aarch64"]}, "route": "a"}}
        live = {"generation": "9", "manifest": copy.deepcopy(manifest), "publication": {"tenant": "dev", "id": "p"}}
        live["manifest"]["spec"].pop("grants")
        live["manifest"]["spec"]["placement"]["architectures"].reverse()
        intent = {"source": "s", "publicationInput": "i", "componentDigest": "c", "attempt": "a", "buildKey": "b"}
        saved = dict(intent, operation="op", generation="9", publication="p", deployment="a")
        self.assertTrue(helper.same_deployment(live, manifest, saved, "op", intent))
        for key in (*intent, "operation", "generation", "publication", "deployment"):
            changed = {**saved, key: "changed"}
            self.assertFalse(helper.same_deployment(live, manifest, changed, "op", intent))
        for key, value in (("grants", ["allow"]), ("route", "b"), ("placement", {})):
            different = copy.deepcopy(live)
            different["manifest"]["spec"][key] = value
            self.assertFalse(helper.same_deployment(different, manifest, saved, "op", intent))

    def test_credit_only_confirmed_elapsed_time_from_same_guest(self):
        from tools.dev_workflow import service
        stamp = dict(cleanShutdown=True, guestInstance={"bootId": "a"}, reapedAt={"wall": 100, "monotonic": 100})
        with patch.object(service, "guest_instance", return_value={"bootId": "a"}), \
                patch.object(service.time, "monotonic_ns", return_value=7_000_000_100), \
                patch.object(service.time, "time_ns", return_value=2_000_000_100):
            self.assertEqual(service.restart_delay(stamp), 3)
            for lease, expected in ((2, 0), (3, 1), (False, 5), ("1", 5), (0, 5), (6, 5)):
                current = {**stamp, "reapedAt": {**stamp["reapedAt"], "clockLeaseSeconds": lease}}
                self.assertEqual(service.restart_delay(current), expected)
                self.assertEqual(service.restart_delay(dict(current, cleanShutdown=False)), 5)
            for change in (dict(cleanShutdown=False), dict(guestInstance={}), dict(reapedAt=None),
                           dict(reapedAt={"wall": 2**63, "monotonic": 1})):
                self.assertEqual(service.restart_delay(dict(stamp, **change)), 5)

    def test_offline_inspection_can_extend_but_never_shorten_restart_wait(self):
        from tools.dev_workflow import service
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            floor = root / "runtime/data/supply-chain/floor.json"
            floor.parent.mkdir(parents=True)
            stamp = {"guestInstance": {"bootId": "a"}, "cleanShutdown": True,
                     "reapedAt": {"wall": 100_000_000_000, "monotonic": 10_000_000_000, "clockLeaseSeconds": 2}}
            with patch.object(service, "guest_instance", return_value={"bootId": "a"}), \
                    patch.object(service.time, "monotonic_ns", return_value=15_500_000_000), \
                    patch.object(service.time, "time_ns", return_value=105_500_000_000):
                self.assertEqual(service.restart_delay(stamp), 0)
                self.assertEqual(service.restart_wait(root, stamp), 5)
                for until, expected in ((102, 0), (108, 2.5), (111, 5), (False, 5), ("105", 5), (0, 5)):
                    raw = common.encode({"formatVersion": 1, "restartNotBefore": until})
                    floor.write_bytes(raw)
                    self.assertEqual(service.restart_wait(root, stamp), expected)
                    self.assertEqual(floor.read_bytes(), raw)
                floor.write_bytes(common.encode({"formatVersion": 1, "restartNotBefore": 102}))
                with patch.object(service.time, "monotonic_ns", return_value=11_000_000_000):
                    self.assertEqual(service.restart_wait(root, stamp), 1)
                self.assertEqual(service.restart_wait(root, dict(stamp, cleanShutdown=False)), 5)
                for bad in (b'{', b'[]', b'{"formatVersion":2,"restartNotBefore":105}', b" " * 4097):
                    floor.write_bytes(bad)
                    self.assertEqual(service.restart_wait(root, stamp), 5)

    def test_foreground_signing_requires_its_original_plan_and_exact_node(self):
        from tools.dev_workflow import node_test_profile as profile, state
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            policy = {"mode": "enforced", "policyFile": str(root / "test-signing/policy.json")}
            node = {"engine": {}, "supplyChain": dict(policy)}
            self.assertTrue(profile.signed_target(root, root, node))
            profile.foreground_engine(node)
            self.assertFalse(profile.signed_target(root, root, node))
            checksum = common.digest(common.encode(node))
            plan = {"admission": "signed-fixture", "foreground": True, "after": checksum}
            state.atomic(root, "test-profile-plan.json", plan)
            state.atomic(root, "test-profile.json", {"configurationSha256": checksum})
            self.assertTrue(profile.signed_target(root, root, node))
            self.assertFalse(profile.signed_target(root, root / "other", node))
            for extra in ({}, {"clockLeaseSeconds": 1}, {"clockLeaseSeconds": 2, "extra": True},
                          {"clockLeaseSeconds": 2, "policyFile": "other"}):
                changed = dict(node, supplyChain={**policy, **extra})
                self.assertFalse(profile.signed_target(root, root, changed))
            self.assertFalse(profile.signed_target(root, root, dict(node, engine={})))
            state.atomic(root, "test-profile-plan.json", dict(plan, foreground=False))
            self.assertFalse(profile.signed_target(root, root, node))

    def test_ephemeral_compiler_does_not_replace_an_existing_policy(self):
        from tools.dev_workflow import node_test_profile as profile
        from tools.dev_workflow.common import DevError
        for mode, lease in (("enforced", 2), ("trusted-local", None)):
            node = {"engine": {"javaGuest": True}, "supplyChain": {"mode": mode}}
            profile.foreground_engine(node)
            self.assertEqual(node["engine"], {"javaGuest": True, "optimization": "fast-compile"})
            self.assertEqual(node["supplyChain"].get("clockLeaseSeconds"), lease)
            with self.assertRaisesRegex(DevError, "default-compiler"):
                profile.foreground_engine(node)
        with self.assertRaisesRegex(DevError, "default-compiler"):
            profile.foreground_engine({"engine": {}, "isolatedAot": {}})
        policy = {"mode": "enforced", "clockLeaseSeconds": 4}
        profile.foreground_engine({"engine": {}, "supplyChain": policy})
        self.assertEqual(policy["clockLeaseSeconds"], 4)


class CompilerInputs(unittest.TestCase):
    def test_digest_check_keeps_observer_on_issuer_and_checks_contents(self):
        thread = threading.get_ident()
        examined = []
        raw = b"test"
        entry = {"path": "tool", "sha256": common.digest(raw), "size": 32 * 1024**2}
        def verify(*_, check):
            check()
            examined.append(threading.get_ident())
            return entry["sha256"], entry["size"]

        with patch.object(paths, "digest_file", verify):
            paths.verify_files(Path.cwd(), [entry], 64 * 1024**2, "wrong",
                               check=lambda: self.assertEqual(threading.get_ident(), thread))
            self.assertNotEqual(examined[0], thread)
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            file = folder / "tool"
            file.write_bytes(raw)
            stamp = file.stat()
            file.write_bytes(b"evil")
            os.utime(file, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            with self.assertRaisesRegex(common.DevError, "changed"):
                paths.verify_files(folder, [dict(entry, size=len(raw))], 128, "changed")

    def test_prior_inputs_are_copied_and_rechecked_against_current_kit(self):
        from tools.dev_workflow.paths import reuse_file
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            path, target = folder / "input", folder / "new"
            data = b"trusted"
            entry = {"path": path.name, "size": len(data), "sha256": common.digest(data)}
            self.assertFalse(reuse_file(folder, entry, target, lambda: None))
            path.write_bytes(b"altered")
            self.assertFalse(reuse_file(folder, entry, target, lambda: None))
            self.assertFalse(target.exists())
            path.write_bytes(data)
            self.assertTrue(reuse_file(folder, entry, target, lambda: None))
            self.assertEqual(target.read_bytes(), data)
            self.assertFalse(target.samefile(path))
            target.write_bytes(b"changed")
            self.assertEqual(path.read_bytes(), data)

    def test_different_host_or_revision_cannot_supply_a_compiler_cache(self):
        from tools.dev_workflow import helper_revision
        selection = {"workspace": "test-" + "0" * 24, "attempt": "a" * 32, "buildKey": common.digest(b"k")}
        with self.assertRaisesRegex(common.DevError, "invalid-prior-revision"):
            helper_revision.prior_tools(Path.cwd(), selection, selection)
        with self.assertRaisesRegex(common.DevError, "invalid-prior-revision"):
            helper_revision.prior_tools(Path.cwd(), selection, dict(selection, workspace="../" + selection["workspace"]))
