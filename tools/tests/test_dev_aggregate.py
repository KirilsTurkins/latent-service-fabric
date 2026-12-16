"""Disposable aggregate operator boundaries and original-operation recovery."""
from __future__ import annotations

import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import dev_candidate, dev_packaged_transaction as campaign
from tools.dev_packaged_process import ProbeFailure
from tools.dev_workflow import aggregate_namespace as namespace, aggregate_operator as operator
from tools.dev_workflow import aggregate_peer as peer, aggregate_prepare as prepare
from tools.dev_workflow import assets, cli, effects, helper, paths, state
from tools.dev_workflow.common import DevError, digest, encode
from tools.dev_workflow.journal import Journal

WORKSPACE = "test-stateful"
PUBLICATION = "publication:sha256:" + "1" * 64
SCHEMA = "sha256:" + "c" * 64
CHECKSUM = "sha256:" + "8" * 64


class AggregateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).absolute() / WORKSPACE
        paths.new_directory(self.root)
        self.profile = self.root / "aggregate profile.json"
        self.client = Mock()
        self.journal = Journal(self.root, "node", "examples",
                               settle=lambda op, result: effects.settle(self.root, op, result))

    def args(self, step, *options):
        return cli.parser().parse_args(["dev", "prepare-aggregate", "--workspace", WORKSPACE,
                                        "--consent-test-fixtures", "--step", step, *map(str, options)])

    def test_explicit_closed_operator_protocol(self):
        request = prepare.preflight(self.args("grant", "--publication", PUBLICATION, "--review-sha256", CHECKSUM))
        self.assertEqual(prepare.validate(WORKSPACE, request), "grant")
        for workspace, patch_args in (("app", {}), (WORKSPACE, {"consent": 1}),
                                      (WORKSPACE, {"step": "create"}), (WORKSPACE, {"binding": "other"}),
                                      (WORKSPACE, {"publication": PUBLICATION[:-1]}),
                                      (WORKSPACE, {"reviewSha256": "anything"})):
            with self.subTest(patch_args=patch_args), self.assertRaises(DevError):
                prepare.validate(workspace, {**request, **patch_args})
        with self.assertRaises(DevError):
            prepare.preflight(self.args("grant", "--publication", PUBLICATION))
        with self.assertRaises(DevError):
            prepare.preflight(self.args("observe", "--publication", PUBLICATION, "--client-key", "dev-" + "a" * 32))

    def test_configuration_rejects_bad_peer_before_transfer(self):
        self.assertEqual(prepare.ARCHIVE, campaign.ARCHIVE)
        self.assertEqual(prepare.ARCHIVE, peer.peer.ARCHIVE)
        manifest = prepare.archive_manifest()
        self.assertEqual(assets.manifest(manifest), manifest)
        archive = self.root / "input.tar.gz"
        archive.write_bytes(b"wrong")
        args = self.args("configure", "--peer-archive", archive, "--output", self.profile)
        with patch.object(cli, "_backend") as backend, self.assertRaisesRegex(DevError, "reviewed-aggregate"):
            cli.dispatch(args)
        backend.assert_not_called()
        self.assertFalse(self.profile.exists())
        with self.assertRaises(DevError):
            prepare.validate(WORKSPACE, {"step": "configure", "consent": True, "peer": CHECKSUM})

    def test_profile_is_public_checksum_bound_and_write_once(self):
        args = self.args("profile", "--output", self.profile)
        request = prepare.preflight(args)
        result = {"step": "profile", **operator.profile_result({"policies": {"state": "aggregate-state"}})}
        self.client.call.return_value = {**result, "profileSha256": CHECKSUM}
        with self.assertRaisesRegex(DevError, "profile-checksum"):
            prepare.execute(self.client, args, request)
        self.assertFalse(self.profile.exists())
        self.client.call.return_value = result
        prepare.execute(self.client, args, request)
        self.assertEqual(digest(self.profile.read_bytes()), result["profileSha256"])
        with self.assertRaisesRegex(DevError, "new-aggregate-profile"):
            prepare.preflight(args)
        with self.assertRaises(FileExistsError):
            prepare.execute(self.client, args, request)

    def test_broker_cannot_attach_to_other_scenarios_or_portable(self):
        allowed = {"aggregatePeer": True, "selection": ["transactional-aggregate-update"],
                   "allowTransactionCommands": True, "environment": "node"}
        for change in ({"environment": "portable"}, {"selection": []}, {"aggregatePeer": 1},
                       {"allowTransactionCommands": False}, {"measureRuntime": True},
                       {"selection": ["transactional-aggregate-reject"]}):
            with self.subTest(change=change), patch.object(operator, "installed") as install:
                with self.assertRaises(DevError):
                    helper.test(self.root, {**allowed, **change})
                install.assert_not_called()

    def test_plan_is_read_only_and_grant_needs_current_documents(self):
        state.atomic(self.root, "scope.json", {"operations": [{"publication": PUBLICATION}] * 3,
                                               "stateSchema": SCHEMA})
        req = {"step": "plan", "publication": PUBLICATION}
        docs = [("policy", "state", {"formatVersion": 1, "tenant": "examples"})]
        with patch.object(operator.operator, "grant_documents", return_value=docs), \
                patch.object(operator.policy_operations, "apply") as apply:
            plan = operator.approve(self.root, self.root, req, self.client, self.journal)
            self.assertEqual(digest(encode(plan["plan"])), plan["reviewSha256"])
            req.update(step="grant", reviewSha256=plan["reviewSha256"])
            docs[0][2]["tenant"] = "changed"
            with self.assertRaisesRegex(DevError, "plan-changed"):
                operator.approve(self.root, self.root, req, self.client, self.journal)
            apply.assert_not_called()
            self.assertFalse((self.root / "grant.json").exists())
            docs[0][2]["tenant"] = "examples"
            result = operator.approve(self.root, self.root, req, self.client, self.journal)
            apply.assert_called_once_with(self.root, self.client, self.journal, "state", "policy", docs[0][2])
            self.assertEqual(result["reviewSha256"], req["reviewSha256"])

    def test_pinned_peer_download_rejects_downgrade_and_changed_archive(self):
        for url, raw in (("http://fixture.invalid", b"sample"), ("https://fixture.invalid", b"change")):
            with self.subTest(url=url), patch.object(dev_candidate.urllib.request, "urlopen") as opener:
                download = opener.return_value.__enter__.return_value
                download.geturl.return_value = url
                download.read.return_value = raw
                with self.assertRaises(DevError):
                    dev_candidate.stage_peer(self.root)
                self.assertFalse((self.root / dev_candidate.PEER_NAME).exists())
        with patch.object(dev_candidate.urllib.request, "urlopen") as opener, \
                patch.object(dev_candidate, "PEER_BYTES", 6), patch.object(dev_candidate, "PEER_SHA256", digest(b"sample")):
            download = opener.return_value.__enter__.return_value
            download.geturl.return_value = "https://fixture.invalid"
            download.read.return_value = b"sample"
            self.assertEqual(dev_candidate.stage_peer(self.root), digest(b"sample"))
            download.read.assert_called_once_with(7)
            self.assertEqual((self.root / dev_candidate.PEER_NAME).read_bytes(), b"sample")

    def test_packaged_conductor_no_fallback_after_installed_operator_rejection(self):
        api = Mock()
        item = {"installedOperator": True, "language": "c", "workspace": WORKSPACE, "signedPublication": PUBLICATION}
        api.call.side_effect = DevError("plan-changed")
        with patch.object(campaign, "guest") as guest, self.assertRaisesRegex(DevError, "plan-changed"):
            campaign.operator_step(api, {}, item, "review")
        guest.assert_not_called()
        api.call.assert_called_once_with("prepare-aggregate", "--workspace", WORKSPACE, "--consent-test-fixtures",
                                         "--step", "review", "--publication", PUBLICATION, timeout=360)

    def test_signed_review_is_scoped_to_the_published_component(self):
        api = Mock()
        item = {"installedOperator": True, "language": "go", "workspace": WORKSPACE, "signedPublication": PUBLICATION}
        plan = {"publication": PUBLICATION, "grants": [{"document": {"tenant": "examples"}}] * 12,
                "operations": [{"publication": PUBLICATION}] * 2 + [{"publication": "different"}]}
        api.call.return_value = {"step": "plan", "language": "go", "plan": plan, "changesApplied": False}
        with self.assertRaisesRegex(ProbeFailure, "exact-aggregate-grant-set-required"):
            campaign.reviewed_grant(api, {}, item)
        api.call.assert_called_once()

    def test_peer_store_is_limited_to_the_fixture_stream(self):
        base = ["store", "jetstream", "$G", "streams", "DURABLE"]
        self.assertTrue(peer._stream_entry(base + ["msgs", "1.blk"], False))
        for parts in (base + ["metadata"], base + ["msgs", "report.txt"],
                      base[:-1] + ["OTHER", "msgs", "1.blk"]):
            self.assertFalse(peer._stream_entry(parts, False))

    def test_focused_guide_steps_match_the_installed_parser(self):
        import shlex
        guide = Path(__file__).parents[2] / "docs/learn/create-a-stateful-capsule.mdx"
        parser = cli.parser()
        steps = []
        updates = []
        for line in guide.read_text(encoding="utf-8").splitlines():
            if line.startswith("dev "):
                command = parser.parse_args(shlex.split(line))
                if command.command == "prepare-aggregate":
                    self.assertTrue(command.consent_test_fixtures)
                    steps.append(command.step)
                if command.command == "test" and command.with_aggregate_peer:
                    self.assertTrue(command.allow_transaction_commands)
                    self.assertEqual(command.environment, "node")
                    updates.append(command.select)
        self.assertEqual(steps, ["configure", "review", "plan", "grant", "activate", "create", "observe"])
        self.assertEqual(updates, [["transactional-aggregate-update"]])

    def lost_create(self):
        state.atomic(self.root, "last-deployment.json", {"publication": PUBLICATION})
        self.client.call.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            namespace.create(self.root, self.client, self.journal, self.root, PUBLICATION, {"stateSchema": SCHEMA})
        pending = self.journal.read()["pending"]
        self.assertEqual(pending["kind"], "aggregate-create")
        self.assertEqual(self.client.call.call_count, 1)
        self.client.call.side_effect = None
        return pending

    def receipt(self, pending):
        return {"operationId": pending["id"], "namespace": {"tenant": "examples", "namespace": namespace.NAMESPACE,
                "incarnation": "1"}, "mutation": "NAMESPACE_MUTATION_KIND_CREATE", "status": "NAMESPACE_STATUS_ACTIVE",
                "beforeGeneration": None, "afterGeneration": "1", "disposition": "STATE_OPERATION_DISPOSITION_COMMITTED",
                "stateSchema": SCHEMA}

    def test_namespace_recovery_never_reissues_create(self):
        pending = self.lost_create()
        self.client.call.return_value = {"category": "success", "outcomeKnown": True,
                                         "data": {"namespaceReceipt": self.receipt(pending),
                                                  "auditAcknowledgement": {"sequence": "7"}}}
        namespace.recover(self.client, self.journal, pending)
        self.client.call.assert_called_with("state", "operation", "--namespace", namespace.NAMESPACE,
                                           "--incarnation", "1", "--authorization-publication", PUBLICATION,
                                           "--operation-id", pending["id"])
        self.assertIsNone(self.journal.read()["pending"])
        self.assertEqual(state.load(self.root, namespace.RECEIPT)["operationId"], pending["id"])
        with self.assertRaisesRegex(DevError, "already-confirmed"):
            namespace.create(self.root, self.client, self.journal, self.root, PUBLICATION, {"stateSchema": SCHEMA})
        self.assertEqual(self.client.call.call_count, 2)

    def test_foreign_or_missing_namespace_receipt_never_clears_the_intent(self):
        pending = self.lost_create()
        for change in ({"operationId": "other"}, {"mutation": "NAMESPACE_MUTATION_KIND_RETIRE"},
                       {"namespace": {"tenant": "other"}}, {"stateSchema": CHECKSUM}, {"afterGeneration": "2"},
                       {"disposition": "STATE_OPERATION_DISPOSITION_CONFLICT"}, {}):
            self.client.call.return_value = {
                "category": "success", "outcomeKnown": True,
                "data": {"namespaceReceipt": {**self.receipt(pending), **change},
                         "auditAcknowledgement": {"sequence": "1"} if change else None}}
            with self.subTest(change=change), self.assertRaises(DevError) as error:
                namespace.recover(self.client, self.journal, pending)
            self.assertTrue(error.exception.uncertain)
            self.assertEqual(self.journal.read()["pending"], pending)
            self.assertFalse((self.root / namespace.RECEIPT).exists())
        self.client.call.return_value = {"category": "not-found", "outcomeKnown": True, "data": {}}
        with self.assertRaisesRegex(DevError, "unavailable-no-replay"):
            namespace.recover(self.client, self.journal, pending)
        self.assertEqual(self.journal.read()["pending"], pending)

    def test_observe_requires_current_effect_authority_before_broker(self):
        selector = {"clientKey": "dev-" + "0" * 32, "effectId": "0" * 64}
        with patch.object(operator.node_transaction_status, "inspect", side_effect=DevError("denied")), \
                patch.object(peer.peer, "running") as broker, self.assertRaisesRegex(DevError, "denied"):
            operator.observe(self.root, self.client, self.journal, self.root, {}, selector)
        broker.assert_not_called()

    def test_peer_activation_rejects_non_test_root_before_installation(self):
        with patch.object(helper, "installation") as installation, self.assertRaises(DevError):
            operator.installed(self.root.parent / "real")
        installation.assert_not_called()

    def test_frontend_cannot_install_a_linux_peer_locally(self):
        with patch.object(peer.sys, "platform", "win32"), self.assertRaisesRegex(DevError, "linux-helper-required"):
            peer.install(self.root, "unknown", CHECKSUM)
        self.assertFalse((self.root / peer.DIRECTORY).exists())

    def test_original_directory_members_only_at_purge(self):
        directory = self.root / peer.DIRECTORY
        paths.new_directory(directory)
        state.atomic(self.root, peer.OWNER, {"purpose": "disposable-aggregate", "phase": "configuring",
                                            "workspace": WORKSPACE, **peer._identity(directory)})
        paths.write_new(directory / "credential", b"fixture")
        if sys.platform != "linux":
            with self.assertRaisesRegex(DevError, "linux-helper-required"):
                peer.purge(self.root, None)
            self.assertEqual((directory / "credential").read_bytes(), b"fixture")
            return
        plan = peer.purge_plan(self.root)
        foreign = directory / "foreign-file"
        foreign.write_bytes(b"do not delete")
        with self.assertRaisesRegex(DevError, "foreign"):
            peer.purge(self.root, plan)
        self.assertTrue(foreign.exists())
        foreign.unlink()
        (directory / "store").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(DevError):
            peer.purge_plan(self.root)
        (directory / "store").unlink()
        paths.write_new(directory / "ca.pem", b"fixture")
        with self.assertRaisesRegex(DevError, "changed-before"):
            peer.purge(self.root, plan)
        self.assertTrue((directory / "credential").exists())
        self.assertEqual(peer.purge(self.root, peer.purge_plan(self.root)), [peer.DIRECTORY])
        self.assertFalse(directory.exists())
