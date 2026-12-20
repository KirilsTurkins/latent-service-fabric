"""Profile and companion integrity; these cases claim no guest execution."""
from __future__ import annotations

import base64
import copy
import json
from pathlib import Path
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from tools.dev_workflow import build_artifacts, build_cache, bundle, common, node_test_profile, node_transaction_query, project, scenarios, tool_inventory, transaction_binding
from tools.tests.test_dev_contracts import descriptor
from tools.transaction_guest_project import augment


def declaration():
    files = {}
    augment(files, {"service": "examples/aggregate", "name": "aggregate"})
    return files["transaction-binding.json"]


class TransactionGuestWorkflowTests(unittest.TestCase):
    def test_phase4_descriptor_requires_companion_and_changes_trust_and_cache_identity(self):
        old = descriptor()
        selected = copy.deepcopy(old)
        selected["hostAbi"] = common.TRANSACTION_HOST_ABI
        with self.assertRaises(common.DevError):
            project.validate(selected)
        selected["artifacts"]["transactionBinding"] = "output/transaction-binding.json"
        project.validate(selected)
        self.assertNotEqual(project.trust_identity(old), project.trust_identity(selected))
        record = {"identity": common.digest(b"source")}
        self.assertNotEqual(build_cache.identity(record, old, "same-recipe", "linux-x86_64", "same-packager"),
                            build_cache.identity(record, selected, "same-recipe", "linux-x86_64", "same-packager"))
        for value in ("future", None, {}, []):
            bad = copy.deepcopy(selected)
            bad["hostAbi"] = value
            with self.subTest(value=value), self.assertRaises(common.DevError):
                project.validate(bad)
        selected["hostAbi"] = common.HOST_ABI
        with self.assertRaises(common.DevError):
            project.validate(selected)

    def test_companion_preserves_exact_links_profile_and_bounded_unique_operations(self):
        original = json.loads(declaration())
        valid = lambda raw: transaction_binding.validate(raw, capsule="examples/aggregate", deployment="aggregate", binding="aggregate")
        self.assertEqual(valid(declaration()), original)
        changed = []
        for key in ("capsule", "deployment", "binding", "profile", "hostAbiDigest", "stateSchema"):
            changed.append({**original, key: "other"})
        changed.extend(({**original, "namespace": "é" * 129}, {**original, "namespace": "\ud800"},
                        {**original, "operations": []}, {**original, "operations": original["operations"] * 2},
                        {**original, "operations": [{**original["operations"][0], "mode": "guest-commit"}]},
                        {**original, "authority": "approved"}))
        for value in changed:
            with self.subTest(value=value), self.assertRaises(ValueError):
                valid(json.dumps(value).encode())
        for raw in (b" " * 131073, b'{"kind":"TransactionBinding","kind":"TransactionBinding"}'):
            with self.assertRaises(ValueError):
                valid(raw)

    def test_checked_companion_is_the_exact_packaged_asset_before_operator_invocation(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            output = source / "output"
            output.mkdir()
            component = b"\0asm\x0d\0\x01\0"
            capsule = {"metadata": {"name": "examples/aggregate"}, "component": {"digest": common.digest(component)}}
            deployment = {"metadata": {"name": "aggregate"}, "spec": {"service": "examples/aggregate", "release": common.digest(component)}}
            recipe = {"layers": [{"path": "transaction-binding.json", "source": "transaction-binding.json",
                                    "role": "asset", "mediaType": transaction_binding.MEDIA_TYPE}]}
            artifacts = {key: "output/" + name for key, name in (("component", "component.wasm"),
                ("capsule", "capsule.json"), ("deployment", "deployment.json"),
                ("transactionBinding", "transaction-binding.json"), ("packageSource", "package-source.json"))}
            artifacts["packageRoot"] = "output/package"
            (output / "component.wasm").write_bytes(component)
            (output / "capsule.json").write_bytes(common.encode(capsule))
            (output / "deployment.json").write_bytes(common.encode(deployment))
            (output / "transaction-binding.json").write_bytes(declaration())
            (output / "package-source.json").write_bytes(common.encode(recipe))
            transaction_binding.check_package(source, artifacts, capsule)
            recorded = build_artifacts.identities(source, artifacts)
            (output / "wrong.json").write_bytes(b"changed")
            recipe["layers"][0]["source"] = "wrong.json"
            (output / "package-source.json").write_bytes(common.encode(recipe))
            with patch.object(build_artifacts, "invoke") as invoke, self.assertRaises(common.DevError):
                build_artifacts.package(Path("uninvoked-operator"), source, artifacts, 0, lambda: None, cached=False)
            invoke.assert_not_called()
            with self.assertRaises(common.DevError):
                build_artifacts.verify_receipt(source, {"artifacts": artifacts}, {"artifacts": recorded})

    def _review_doctor(self, descriptor, source, dispatch):
        from tools.dev_workflow import transaction_doctor as doctor
        artifacts = descriptor["artifacts"]
        raw = (source / artifacts["transactionBinding"]).read_bytes()
        binding = json.loads(raw)
        deployment = {"metadata": {"name": binding["deployment"]}, "spec": {"grants": []}}
        path = source / artifacts["deployment"]
        path.write_bytes(common.encode(deployment))
        component = common.digest(b"example component")
        receipt = {"hostAbi": descriptor["hostAbi"], "template": descriptor["template"],
                   "tools": descriptor["build"]["tools"], "buildKey": "captured",
                   "artifacts": {"component": component, "transactionBinding": common.digest(raw)}}
        observation = doctor.requirements(descriptor, source, receipt)
        self.assertEqual(observation["requiredDispatch"], dispatch)
        self.assertEqual(observation["language"], descriptor["language"])
        self.assertEqual(observation["stateSchema"], binding["stateSchema"])
        self.assertEqual(len(observation["requiredImports"]), len(descriptor["transactionProfile"]["policies"]))
        self.assertNotIn("policy", json.dumps(observation))
        self.assertNotIn("credential", json.dumps(observation))
        with self.assertRaisesRegex(common.DevError, "transaction-build-selection-changed"):
            doctor.requirements(descriptor, source, dict(receipt, tools=[]))
        deployment["spec"]["grants"] = [{"policy": "unreviewed"}]
        path.write_bytes(common.encode(deployment))
        with self.assertRaisesRegex(common.DevError, "cannot-replace-other-grants"):
            doctor.requirements(descriptor, source, receipt)
        path.unlink()
        deployed = {"deployment": binding["deployment"], "publication": "published",
                    "componentDigest": component, "buildKey": "captured"}
        contract = json.loads((source / descriptor["scenarios"][0]).read_bytes())["scenarios"][0]["contract"]
        rows = [dict(tenant=descriptor["tenant"], componentDigest=component, publication="published",
                     contract=contract, function=item["operation"], deployment=binding["deployment"],
                     route=binding["deployment"], binding=binding["binding"], companionDigest=common.digest(raw),
                     incarnation=1) for item in binding["operations"]]
        doctor.scoped_operations({"operations": rows}, descriptor, source, receipt, deployed)
        with self.assertRaisesRegex(common.DevError, "deployment-build-drift"):
            doctor.scoped_operations({"operations": rows}, descriptor, source, receipt, dict(deployed, buildKey="other"))
        for mismatch in (rows[:-1], rows + rows[:1], [dict(row, incarnation=2) for row in rows]):
            with self.assertRaisesRegex(common.DevError, "scenario-installation-mismatch"):
                doctor.scoped_operations({"operations": mismatch}, descriptor, source, receipt, deployed)

    def test_explicit_transaction_doctor_uses_existing_disposable_workspace_only(self):
        from unittest.mock import Mock
        from tools.dev_workflow import cli, transaction_doctor as doctor
        from types import SimpleNamespace
        parser = cli.parser()
        with patch.object(cli, "_root") as root, patch.object(cli, "_backend") as backend:
            for args in ([], ["--workspace", "normal"]):
                with self.assertRaisesRegex(common.DevError, "disposable-transaction-node-required"):
                    cli.dispatch(parser.parse_args(["dev", "doctor", "--transaction", *args]))
            root.assert_not_called()
            connection = Mock()
            with tempfile.TemporaryDirectory() as directory:
                workspace = Path(directory) / "test-node"
                backend.return_value = (workspace, connection)
                cli.dispatch(parser.parse_args(["dev", "doctor", "--workspace", "test-node", "--transaction"]))
                root.assert_called_once_with(None, create=False)
                connection.call.assert_called_once_with("doctor", {"transaction": True}, timeout=90)
                layout = SimpleNamespace(client=workspace / "client", data=workspace / "data")
                saved = {"descriptor": {"hostAbi": common.TRANSACTION_HOST_ABI, "tenant": "examples"}}
                def inspect(node):
                    return doctor.stage(workspace, layout, workspace, node, saved, workspace, {})
                self.assertEqual(inspect({}), "configure-node")
                node = {"dataDirectory": str(layout.data), "state": {"formatVersion": 2, "operations": []},
                        "budgetProfile": {"mode": "phase4"}}
                with self.assertRaisesRegex(common.DevError, "configured-phase4-node"):
                    inspect(dict(node, state={"formatVersion": 1}))
                with patch.object(doctor.transaction_profile, "application_client") as profile:
                    self.assertEqual(inspect(node), "prepare-signer")
                    profile.assert_called_once()
                    with self.assertRaisesRegex(common.DevError, "existing-workspace-review-required"):
                        inspect(dict(node, state={"formatVersion": 2, "operations": [{}]}))
                self.assertFalse(workspace.exists())

    def _reviewed_order_draft(self, language, payload, result):
        from tools.dev_workflow import snapshot, transaction_profile as profile
        from tools.run_dev_guest_tools_tests import draft_profile
        from tools.transaction_guest_project import EVENT_REQUIREMENTS, HTTP_REQUIREMENTS
        entry = result["order-draft"]
        template = payload / entry["path"]
        manifest = common.decode((template / "template.json").read_bytes())
        selector = draft_profile(language)
        dest = payload / "authored-draft"
        project.scaffold(template, dest, manifest, entry["identity"], transaction_profile=selector)
        descriptor = project.load(dest)[0]
        record = common.decode((dest / "snapshot.json").read_bytes())
        snapshot.verify_contents(record, {item["path"]: (dest / item["path"]).read_bytes() for item in record["files"]})
        self.assertNotEqual(record["identity"], manifest["snapshot"]["identity"])
        self.assertEqual(descriptor["template"]["sha256"], manifest["snapshot"]["identity"])
        self.assertNotEqual(project.trust_identity(descriptor), project.trust_identity(manifest["project"]))
        cases = common.decode((dest / "tests/scenarios.json").read_bytes())["scenarios"]
        query, command, reject = cases
        self.assertEqual(query["transactionQuery"]["namespace"], "order-drafts-alice")
        self.assertEqual(descriptor["service"], "examples/order-draft-" + language + "-alice")
        self.assertEqual(query["transactionQuery"]["route"], descriptor["name"])
        from tools.stateful_reference_project import create
        authored = create(payload / "standalone", language, draft_id="alice",
                          http_profile=selector["httpProfile"], event_profile=selector["eventProfile"])
        expected_files = {p.relative_to(authored): common.digest(p.read_bytes()) for p in authored.rglob("*") if p.is_file()}
        installed = dest / "app"
        self.assertEqual({p.relative_to(installed): common.digest(p.read_bytes()) for p in installed.rglob("*") if p.is_file()},
                         expected_files)
        self.assertEqual(common.decode((dest / query["input"]).read_bytes()), ["alice"])
        self.assertTrue(query["required"])
        for case, effects in ((command, 2), (reject, 0)):
            self.assertFalse(case["required"])
            self.assertEqual(case["function"], "edit")
            scope = case["transactionCommand"]
            self.assertEqual(scope["expectedEffectCount"], effects)
            self.assertEqual(scope["expectedVersions"], [
                {"key": base64.b64encode(b"drafts/alice/" + name).decode(), "absent": True}
                for name in (b"draft", b"summary")])
            self.assertEqual(common.decode((dest / case["input"]).read_bytes()), [
                {"draft-id": "alice", "expected-revision": "0", "units": 9, "reject": case is reject}])
        app = dest / "app"
        output = dest / "output"
        output.mkdir()
        (output / "transaction-binding.json").write_bytes((app / "transaction-binding.json").read_bytes())
        imports = [{"contract": profile.CAPABILITIES[name], "optional": False} for name in selector["policies"]]
        (output / "capsule.json").write_bytes(common.encode({"imports": imports}))
        layers = []
        for name, binding, field in ((EVENT_REQUIREMENTS, "draft-change", "eventProfile"),
                                     (HTTP_REQUIREMENTS, "draft-http", "httpProfile")):
            raw = (app / name).read_bytes()
            value = common.decode(raw)
            self.assertEqual(value["binding"], binding)
            self.assertEqual(value["idempotencyProfile"], selector[field])
            self.assertEqual(value["namespace"], "order-drafts-alice")
            self.assertEqual(value["companionDigest"], common.digest((app / "transaction-binding.json").read_bytes()))
            (output / name).write_bytes(raw)
            layers.append({"role": "asset", "path": name, "source": name, "mediaType": "application/json"})
        recipe = output / "package-source.json"
        recipe.write_bytes(common.encode({"layers": layers}))
        self._review_doctor(descriptor, dest, ["jetstream", "http"])
        grants = profile.deployment_grants(descriptor, dest)
        self.assertEqual({row["policy"] for row in grants}, set(selector["policies"].values()))
        self.assertFalse({"publish", "send", "dispatch"} & {op for row in grants for op in row["operations"]})
        for broken in (layers[:1], layers[1:], layers + layers[:1],
                       [layers[0], dict(layers[1], source=EVENT_REQUIREMENTS)]):
            recipe.write_bytes(common.encode({"layers": broken}))
            with self.assertRaises(common.DevError):
                profile.deployment_grants(descriptor, dest)
        recipe.write_bytes(common.encode({"layers": layers}))
        (output / HTTP_REQUIREMENTS).write_bytes((app / EVENT_REQUIREMENTS).read_bytes())
        with self.assertRaisesRegex(common.DevError, "transaction-profile-package-mismatch"):
            profile.deployment_grants(descriptor, dest)
        for bad in (dict(selector, draftId="../alice"), dict(selector, draftId="b" * 33),
                    dict(selector, httpProfile=selector["eventProfile"]), dict(selector, eventProfile="*"),
                    dict(selector, secret="forbidden"), dict(selector, policies=dict(selector["policies"], send="unsafe"))):
            with self.assertRaises(common.DevError):
                project.scaffold(template, payload / "refused", manifest, entry["identity"], transaction_profile=bad)
            self.assertFalse((payload / "refused").exists())
        # Replacing a profile never masks an altered source marker.
        marker = template / "app" / profile.DRAFT_SOURCE
        marker.write_bytes(marker.read_bytes() + b" ")
        with self.assertRaisesRegex(common.DevError, "snapshot-bytes-mismatch"):
            project.scaffold(template, payload / "refused", manifest, entry["identity"], transaction_profile=selector)
        self.assertFalse((payload / "refused").exists())

    def _reviewed_application(self, language, captured, payload, identity):
        from tools.dev_workflow import transaction_profile as profile
        policies = {"state": "aggregate-state", "staging": "aggregate-stage"}
        if language in {"java", "dotnet", "go"}:
            policies["clockMonotonic"] = "clock-nanos"
        if language in {"java", "go"}:
            policies["clockWall"] = "clock-wall"
        if language == "go":
            policies["random"] = "random"
        selected = {"schemaVersion": "latent.dev.transaction-profile.v1", "policies": policies,
                    "idempotencyProfile": "js-window-v1:" + "4" * 64}
        template = json.loads((captured / "template.json").read_bytes())
        author = payload / "author"
        project.scaffold(captured, author, template, identity, transaction_profile=selected)
        descriptor = project.load(author)[0]
        self.assertEqual(profile.policies(descriptor), policies)
        original = template["project"]
        self.assertNotIn("transactionProfile", original)
        self.assertNotEqual(project.trust_identity(descriptor), project.trust_identity(original))
        marker = json.loads((author / "app" / f"{language}-current-event-profile.json").read_bytes())
        self.assertEqual(marker["idempotencyProfile"], selected["idempotencyProfile"])
        event = "deferred-event-requirements.json"
        raw = (author / "app" / event).read_bytes()
        self.assertEqual(json.loads(raw)["idempotencyProfile"], marker["idempotencyProfile"])
        # Exercise the package handoff separately from compilation.
        artifacts = descriptor["artifacts"]
        (author / "output").mkdir()
        (author / artifacts["transactionBinding"]).write_bytes((author / "app/transaction-binding.json").read_bytes())
        imports = [{"contract": profile.CAPABILITIES[name], "optional": False} for name in policies]
        (author / artifacts["capsule"]).write_bytes(common.encode({"imports": imports}))
        recipe = author / artifacts["packageSource"]
        recipe.write_bytes(common.encode({"layers": [{"path": event, "source": event, "role": "asset",
                                                     "mediaType": "application/json"}]}))
        (recipe.parent / event).write_bytes(raw)
        self._review_doctor(descriptor, author, ["jetstream"])
        grants = profile.deployment_grants(descriptor, author)
        self.assertEqual({row["policy"] for row in grants}, set(policies.values()))
        self.assertNotIn("publish", [op for row in grants for op in row["operations"]])
        (recipe.parent / event).write_bytes(raw + b" ")
        with self.assertRaisesRegex(common.DevError, "transaction-profile-package-mismatch"):
            profile.deployment_grants(descriptor, author)
        (recipe.parent / event).write_bytes(raw)
        imports[0]["optional"] = True
        (author / artifacts["capsule"]).write_bytes(common.encode({"imports": imports}))
        with self.assertRaisesRegex(common.DevError, "transaction-profile-imports-changed"):
            profile.deployment_grants(descriptor, author)
        for bad in (dict(selected, token="forbidden"), dict(selected, idempotencyProfile="*"),
                    dict(selected, policies=dict(policies, staging=policies["state"])),
                    dict(selected, policies=dict(policies, dispatch="not-authorized"))):
            with self.assertRaises(common.DevError):
                project.scaffold(captured, payload / "failed", template, identity, transaction_profile=bad)
            self.assertFalse((payload / "failed").exists())

    def test_command_budget_intersects_selected_capsule_and_node_before_recording_intent(self):
        from tools.dev_workflow.node_scenarios import command_budget
        original = dict(effectCount=32, stateReadBytes=7, stateWriteBytes=30, outboundRequests=0)
        node = {"budgetProfile": dict(mode="phase4", maximumEffectCount=2, maximumStateReadBytes=10,
                                      maximumStateWriteBytes=20)}
        self.assertEqual(command_budget(original, node, {"expectedEffectCount": 1}),
                         dict(effectCount=2, stateReadBytes=7, stateWriteBytes=20, outboundRequests=0))
        self.assertEqual(original["effectCount"], 32)
        with self.assertRaisesRegex(common.DevError, "insufficient-effect-budget"):
            command_budget(original, node, {"expectedEffectCount": 3})
        with self.assertRaisesRegex(common.DevError, "requires-phase4-budgets"):
            command_budget(original, {}, {})

    def test_recovery_commands_supply_distinct_cli_credentials(self):
        import shlex

        guide = Path(__file__).resolve().parents[2] / "docs/operations/transaction-recovery.md"
        profiles = {}
        # Read only the CLI invocations. Do not execute Markdown or load a real credential.
        for line in guide.read_text(encoding="utf-8").replace("\\\n", " ").splitlines():
            if not line.lstrip().startswith("latent "):
                continue
            args = shlex.split(line)
            family = next((key for key in ("state", "transaction", "dispatcher") if key in args), None)
            if family is None:
                continue
            with self.subTest(command=line):
                self.assertEqual(args.count("--config"), 1)
                profile = args[args.index("--config") + 1]
                self.assertTrue(profile.startswith("$"))
                profiles.setdefault(family, set()).add(profile)
        self.assertEqual(set(profiles), {"state", "transaction", "dispatcher"})
        caller, operator, dispatcher = (profiles[k] for k in ("transaction", "state", "dispatcher"))
        self.assertTrue(caller.isdisjoint(operator | dispatcher))

    def test_operator_and_client_examples_select_the_installed_draft_service(self):
        from tools.dev_workflow.order_draft import names

        docs = Path(__file__).resolve().parents[2] / "docs"
        operator = (docs / "operations/run-stateful-order-draft.md").read_text(encoding="utf-8")
        for guest in project.LANGUAGES:
            route, service, namespace = names(guest, "alice")
            with self.subTest(guest=guest):
                self.assertIn(f"| `{service}` | `{route}` |", operator)
                self.assertNotEqual(route, namespace)
        # Client examples share an installed Rust guest regardless of the reader's client tab.
        route, _, namespace = names("rust", "alice")
        for guide in ("install-a-transaction-client", "call-a-stateful-capsule", "recover-a-draft"):
            with self.subTest(guide=guide):
                text = (docs / "learn" / (guide + ".mdx")).read_text(encoding="utf-8")
                self.assertIn(f"`{route}`", text)
                self.assertIn(namespace, text)

    def test_six_distribution_templates_capture_selected_profile_without_runtime_grants(self):
        from tools.dev_tool_distribution import compiler_inventory, templates
        with tempfile.TemporaryDirectory() as temporary:
            for language in project.LANGUAGES:
                payload = Path(temporary) / language
                for name in ("sdk/bin/python", "recipe/tools/dev_guest_recipe.py", "sdk/bin/capsule-contracts",
                             "sdk/bin/capsule-test-signer", "sdk/bin/wasm-tools", "sdk/bin/wit-bindgen",
                             "sdk/rust/bin/cargo", "sdk/rust/bin/rustc"):
                    path = payload / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"synthetic inventory bytes; never executed")
                inventory = compiler_inventory(payload, "a" * 40, language, host_abi=common.TRANSACTION_HOST_ABI)
                with self.assertRaises(common.DevError):
                    tool_inventory.validate(inventory, language, project.LANGUAGES[language], "linux-x86_64")
                with self.assertRaises(common.DevError):
                    templates(payload, "a" * 40, language)
                self.assertFalse((payload / "templates").exists())
                result = templates(payload, "a" * 40, language, host_abi=common.TRANSACTION_HOST_ABI)
                self.assertEqual(set(result), {"transactional-aggregate", "order-draft"})
                self._reviewed_order_draft(language, payload, result)
                captured = payload / result["transactional-aggregate"]["path"]
                selected = json.loads((captured / "template.json").read_bytes())["project"]
                self.assertEqual(selected["hostAbi"], common.TRANSACTION_HOST_ABI)
                self.assertEqual(selected["artifacts"]["transactionBinding"], "output/transaction-binding.json")
                cases = json.loads((captured / "tests/scenarios.json").read_bytes())["scenarios"]
                self.assertEqual(len(cases), 3)
                self.assertIn("transactional-state", cases[0]["requires"])
                self.assertEqual(cases[0]["transactionQuery"]["namespace"], "transactional-aggregate")
                self.assertEqual(cases[0]["transactionQuery"]["incarnation"], "1")
                command = cases[1]
                self.assertEqual(command["id"], "transactional-aggregate-update")
                self.assertFalse(command["required"])
                self.assertIn("transactional-command", command["requires"])
                self.assertEqual(command["transactionCommand"]["expectedEffectCount"], 1)
                self.assertEqual(json.loads((captured / command["input"]).read_bytes()), [{"delta": 1, "reject": False}])
                rejected = cases[2]
                self.assertEqual(rejected["id"], "transactional-aggregate-reject")
                self.assertFalse(rejected["required"])
                self.assertEqual(rejected["expect"], {"category": "declared-error"})
                self.assertEqual(rejected["transactionCommand"]["expectedEffectCount"], 0)
                self.assertEqual(json.loads((captured / rejected["input"]).read_bytes()), [{"delta": 1, "reject": True}])
                self.assertNotIn("execution", cases[0])
                self._reviewed_application(language, captured, payload, result["transactional-aggregate"]["identity"])
                if language == "rust":
                    other = payload / "default"
                    # The default still distributes the three existing tutorials.
                    (other / "sdk").mkdir(parents=True)
                    import shutil
                    shutil.copytree(payload / "sdk", other / "sdk", dirs_exist_ok=True)
                    shutil.copytree(payload / "recipe", other / "recipe")
                    compiler_inventory(other, "a" * 40, language)
                    self.assertEqual(set(templates(other, "a" * 40, language)), {"greeting", "word-count", "shipping"})

    def test_plain_rust_toolkit_captures_transaction_wit_without_socket_or_thread_options(self):
        from tools import dev_tool_distribution as distribution
        with tempfile.TemporaryDirectory() as temporary:
            payload = Path(temporary)
            distribution.recipe(payload, "rust")
            for name in ("state", "intents"):
                relative = Path("wit/platform") / name / "package.wit"
                self.assertEqual((payload / "recipe" / relative).read_bytes(),
                                 (distribution.ROOT / relative).read_bytes())

    def test_one_capture_produces_separate_authenticated_inputs_for_each_profile(self):
        from tools.build_dev_guest_tools import ROOT, assemble_profiles
        from tools.dev_distribution import project_notices
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payload = root / "payload"
            observations = root / "projects"
            observations.mkdir()
            project_notices(ROOT, payload / "licenses")
            for item in ("sdk/bin/python", "recipe/tools/dev_guest_recipe.py", "sdk/bin/capsule-contracts",
                         "sdk/bin/capsule-test-signer", "sdk/bin/wasm-tools", "sdk/bin/wit-bindgen",
                         "licenses/license.txt", "sbom.spdx.json"):
                path = payload / item
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"fixture bytes")
            with patch("tools.run_dev_guest_tools_tests.exercise", return_value={"passed": True, "cleanup": "reaped"}) as run:
                standard = assemble_profiles(root, payload, language="c", host_abi=common.HOST_ABI,
                    provenance={"sourceCommit": "a" * 40}, transaction_projects=observations,
                    epoch=1797375931, executables={"sdk/bin/python"})
                self.assertEqual(run.call_args.kwargs["host_abi"], common.TRANSACTION_HOST_ABI)
            transaction = json.loads((root / "transaction/candidate/developer-bundle.json").read_bytes())
            self.assertNotEqual(transaction["archive"]["sha256"], standard["archive"]["sha256"])
            self.assertEqual(json.loads((observations / "candidate-archive.json").read_bytes()), transaction["archive"])
            inventories = set()
            version = tomllib.loads((ROOT / "Cargo.toml").read_text(encoding="utf-8"))["workspace"]["package"]["version"]
            for candidate, source, abi, expected in (
                (standard, root / "candidate", common.HOST_ABI, {"greeting", "shipping", "word-count"}),
                (transaction, root / "transaction/candidate", common.TRANSACTION_HOST_ABI, {"transactional-aggregate", "order-draft"}),
            ):
                bundle.manifest(candidate, version=version, commit="a" * 40, target="linux-x86_64")
                target = source / "expanded"
                bundle.extract(source, candidate, target)
                for name, copy in (("LICENSE", "LSF.txt"), ("NOTICE", "LSF-NOTICE.txt")):
                    self.assertEqual((target / "licenses" / copy).read_bytes(), (ROOT / name).read_bytes())
                inventory = json.loads((target / "guest-tools.json").read_bytes())
                provenance = json.loads((target / "build-provenance.json").read_bytes())
                self.assertEqual(candidate["hostAbi"], abi)
                self.assertEqual(inventory["hostAbi"], abi)
                self.assertEqual(provenance["hostAbi"], abi)
                self.assertEqual(provenance["toolInventory"], inventory["identity"])
                inventories.add(inventory["identity"])
                self.assertEqual(set(json.loads((target / "templates.json").read_bytes())["templates"]), expected)
            self.assertEqual(len(inventories), 2)

    def test_transaction_scenario_uses_only_the_installed_subject_on_the_same_node(self):
        from tools.dev_workflow import cleanup, paths, state, transaction_profile
        from tools.dev_workflow.client import Client
        from tools.native_runtime.configuration import client_document
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "test-caller"
            paths.new_directory(root)
            if sys.platform == "win32":
                # Exercise the same credential, identity and purge checks using the
                # frontend's private files. Only Linux owns the uid and supervisor.
                def read_caller(path, maximum, *, private, owners):
                    self.assertTrue(private)
                    self.assertEqual(owners, {0, 10001})
                    self.assertEqual(path, root / "transaction-caller.json")
                    return paths.read(root, path.name, maximum)

                self.enterContext(patch("os.geteuid", create=True, return_value=10001))
                self.enterContext(patch("tools.native_runtime.files.read", side_effect=read_caller))
                self.enterContext(patch("tools.dev_workflow.service.request", side_effect=FileNotFoundError))
            directory = root / "runtime/config"
            directory.mkdir(parents=True, mode=0o700)
            node = {"bind": "127.0.0.1:55335", "credentials": [
                {"subject": "op", "role": "operator", "tenant": "examples", "token": "test-control"},
                {"subject": "alice", "role": "invoke", "tenant": "examples", "token": "test-data"}]}
            state.atomic(directory, "node.json", node)
            client = Client(root / "latent", directory / "client.json", root, phase4=True)
            selected = client_document(node)
            state.atomic(root, "transaction-caller.json", selected)
            with self.assertRaisesRegex(common.DevError, "installed-transaction-invoke-credential-required"):
                transaction_profile.application_client(root, client)
            selected["profiles"][0]["token"] = "test-data"
            state.atomic(root, "transaction-caller.json", selected)
            app, subject = transaction_profile.application_client(root, client)
            self.assertEqual(subject, "alice")
            self.assertEqual(app.expected_config_digest, common.digest((root / "transaction-caller.json").read_bytes()))
            with self.assertRaisesRegex(common.DevError, "transaction-recovery-requires-original-caller"):
                transaction_profile.application_client(root, client, original="bob")
            selected["profiles"][0]["endpoint"] = "http://127.0.0.1:55336"
            state.atomic(root, "transaction-caller.json", selected)
            with self.assertRaisesRegex(common.DevError, "transaction-application-client-must-match-local-node"):
                transaction_profile.application_client(root, client)
            state.atomic(root, "operations.json", {"pending": {"kind": "transaction-command"}})
            with self.assertRaisesRegex(common.DevError, "recover-original-transaction-before-purge"):
                cleanup.purge(root, root.name, root.name)
            self.assertTrue((root / "transaction-caller.json").exists())
            self.assertEqual(state.load(root, "operations.json")["pending"]["kind"], "transaction-command")

    def test_phase4_fixture_preparation_preserves_installed_state_and_providers(self):
        selected = {**descriptor(), "hostAbi": common.TRANSACTION_HOST_ABI}
        retained = {"state": {"formatVersion": 2, "operations": []},
                    "budgetProfile": {"mode": "phase4", "maximumStateReadBytes": 262144},
                    "providers": {"formatVersion": 1, "bindings": []},
                    "capabilityPolicies": {"formatVersion": 1}}
        configuration, fixtures = node_test_profile.configuration(retained, selected)
        self.assertEqual(configuration, retained)
        self.assertIsNot(configuration["state"], retained["state"])
        self.assertEqual(fixtures, {})
        self.assertEqual(node_test_profile.scope(selected)["hostAbi"], common.TRANSACTION_HOST_ABI)
        with self.assertRaisesRegex(common.DevError, "transaction-test-requires-configured-phase4-node"):
            node_test_profile.configuration({}, selected)
        with self.assertRaisesRegex(common.DevError, "stateless-test-will-not-replace-phase4-node-profile"):
            node_test_profile.configuration(retained, descriptor())

    def test_node_query_uses_original_scope_and_never_runs_in_portable(self):
        token = base64.b64encode(b"original-view").decode("ascii")
        case = {"id": "fresh-query", "service": "examples/aggregate", "contract": "examples:aggregate/api@1.0.0",
                "function": "query", "mediaType": node_transaction_query.MEDIA_TYPE, "input": "query.json",
                "requires": ["transactional-state"], "fixtures": [], "timeoutMillis": 5000, "required": True,
                "expect": {"category": "success", "payload": "result.json"},
                "transactionQuery": {"namespace": "original", "incarnation": str(2**64 - 1), "entity": "a",
                                     "route": "aggregate", "minimumViewVersion": token}}
        revision = {"publicationId": "publication", "revisionId": "revision",
                    "releaseDigest": "component", "routeGeneration": str(2**64 - 1)}
        view = {"namespace": {"namespace": "original", "incarnation": str(2**64 - 1)},
                "version": {"data": token, "encoding": "base64"}}
        response = {"category": "success", "outcomeKnown": True, "data": {
            "source": {**revision, "componentDigest": "component"}, "view": view,
            "invocation": {"activationId": "read-only", "consumption": None, "result": {"kind": "success",
                "value": {"payload": {"data": "W10=", "encoding": "base64"}, "mediaType": case["mediaType"]}}}
        }}
        class Client:
            def call(self, *arguments, **options):
                raise AssertionError("unintercepted client operation")

        original = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case]}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / case["input"]).write_bytes(b"[]")
            (root / case["expect"]["payload"]).write_bytes(b"[]")
            with patch.object(node_transaction_query.state, "atomic") as budget, patch.object(
                node_transaction_query, "validate", wraps=node_transaction_query.validate
            ) as validate:
                def adapter(selected, raw):
                    with patch.object(Client, "call", return_value=response) as call:
                        result = node_transaction_query.execute(root, Client(), selected, raw, {"effectCount": 3})
                    args, kwargs = call.call_args
                    self.assertEqual(args[:3], ("--phase4", "transaction", "query"))
                    self.assertEqual(args[args.index("--incarnation") + 1], str(2**64 - 1))
                    self.assertEqual(args[args.index("--minimum-view-version") + 1], token)
                    self.assertEqual(kwargs["stdin"], b"[]")
                    return result

                report = scenarios.run(original, root, "node", [], adapter, {},
                                       supported={"transactional-state"}, expected_revision=revision)
                self.assertTrue(report["passed"])
                self.assertEqual(report["results"][0]["transactionView"], view)
                budget.assert_called_once_with(root, "test-budget.json", {"stateWriteBytes": 0, "effectCount": 0})
                validate.assert_called()
            report = scenarios.run(original, root, "portable", [], lambda *_: self.fail("portable invocation"),
                                   {}, supported=set())
            self.assertEqual(report["results"][0]["status"], "unsupported")

        for coercion in (0, "0", "01", str(2**64), "unrecognized"):
            invalid = copy.deepcopy(original)
            invalid["scenarios"][0]["transactionQuery"]["incarnation"] = coercion
            with self.subTest(coercion=coercion), self.assertRaises(common.DevError):
                scenarios.validate(invalid, "node")

    def test_transaction_command_opt_in_is_forwarded_only_for_explicit_node_cases(self):
        from tools.dev_workflow import cli
        from unittest.mock import Mock

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            connection = Mock()
            connection.call.return_value = {"passed": True}
            default = ["--state-root", str(root), "dev", "test", "--workspace", "test-command", "--environment"]
            with patch.object(cli, "_backend", return_value=(root, connection)) as backend:
                for invocation in (["portable", "--allow-transaction-commands", "--select", "commit-change"],
                                   ["node", "--allow-transaction-commands"]):
                    with self.assertRaises(common.DevError):
                        cli.dispatch(cli.parser().parse_args(default + invocation))
                backend.assert_not_called()
                connection.call.assert_not_called()
                args = cli.parser().parse_args(default + ["node", "--select", "commit-change", "--allow-transaction-commands"])
                self.assertEqual(cli.dispatch(args), {"passed": True})
            connection.call.assert_called_once_with("test", {"environment": "node", "selection": ["commit-change"],
                                                           "allowTransactionCommands": True}, timeout=315)

    def test_command_scenario_is_opt_in_and_counts_durable_effects(self):
        from tools.dev_workflow import effects, node_transaction_command as tx, paths
        from tools.dev_workflow.journal import Journal
        from unittest.mock import Mock

        case = transaction_command_case()
        plan = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case]}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "test-command"
            paths.new_directory(root)
            (root / "invoke.json").write_bytes(b"[]")
            journal = Journal(root, "node", "examples", settle=lambda operation, result: effects.settle(root, operation, result))
            cli = Mock()

            def invoke(*args, **kwargs):
                pending = journal.read()["pending"]
                self.assertEqual(pending["kind"], "transaction-command")
                self.assertEqual(args[args.index("--client-key") + 1], pending["id"])
                self.assertEqual(args[:3], ("--phase4", "transaction", "invoke"))
                self.assertEqual(args[args.index("--entity") + 1], "alice")
                self.assertEqual(pending["intent"]["inputSha256"], common.digest(b"[]"))
                self.assertEqual(kwargs["stdin"], b"[]")
                version_file = Path(args[args.index("--expected-versions") + 1])
                self.assertEqual(json.loads(version_file.read_bytes()), case["transactionCommand"]["expectedVersions"])
                return synthetic_transaction(pending)

            cli.call.side_effect = invoke
            def submit(selected, raw):
                return tx.execute(root, cli, journal, selected, raw, {}, {"publicationId": "original-publication"})

            for environment, supported in (("node", {"transactional-state"}), ("portable", set())):
                excluded = scenarios.run(plan, root, environment, [], submit, {}, supported=supported)
                self.assertEqual(excluded["results"][0]["status"], "unsupported")
            cli.call.assert_not_called()
            report = scenarios.run(plan, root, "node", [case["id"]], submit, {}, supported=set(case["requires"]))
            self.assertTrue(report["passed"])
            self.assertEqual(report["results"][0]["transactionCommand"]["effectIds"], ["effect-1"])
            self.assertIsNone(journal.read()["pending"])
            self.assertEqual(len(journal.read()["history"]), 1)

    def test_rejection_case_requires_a_durable_rejection_without_business_writes_or_effects(self):
        from tools.dev_workflow import node_transaction_command as tx

        case = transaction_command_case()
        case["expect"] = {"category": "declared-error"}
        case["transactionCommand"]["expectedEffectCount"] = 0
        record = synthetic_transaction({"id": "original-key"})["data"]["command"]
        rejected = {**record, "outcome": tx.REJECTED, "applicationStateCommitted": False, "commit": None}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            (root / "invoke.json").write_bytes(b"[]")
            plan = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case]}
            for command, passes in (
                (rejected, True),
                ({**rejected, "metadataDurable": False}, False),
                ({**rejected, "applicationStateCommitted": True}, False),
                ({**rejected, "outcome": tx.ABORTED}, False),
                ({**rejected, "commit": record["commit"]}, False),
            ):
                with self.subTest(disposition=command["outcome"], passes=passes):
                    response = {"category": "declared-error", "outcomeKnown": True,
                                "data": {"transactionCommand": tx.summarize(command)}}
                    report = scenarios.run(plan, root, "node", [case["id"]], lambda *_: response, {},
                                           supported=set(case["requires"]))
                    self.assertEqual(report["passed"], passes)

    def test_transaction_recovery_uses_the_original_key_without_resubmitting(self):
        from tools.dev_workflow import effects, node_transaction_command as tx, paths
        from tools.dev_workflow.journal import Journal
        from unittest.mock import Mock

        case = transaction_command_case()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve() / "test-command"
            paths.new_directory(root)
            journal = Journal(root, "node", "examples", settle=lambda operation, result: effects.settle(root, operation, result))
            cli = Mock()
            cli.call.return_value = {"outcomeKnown": False, "requestDispatched": True,
                                     "category": "transport-failure", "data": {}}
            revision = {"publicationId": "original-publication"}
            with self.assertRaisesRegex(common.DevError, "operation-outcome-uncertain-use-recover"):
                tx.execute(root, cli, journal, case, b"[]", {}, revision)
            pending = journal.read()["pending"]
            with self.assertRaisesRegex(common.DevError, "recover-original-operation-before-new-mutation"):
                tx.execute(root, cli, journal, case, b"[]", {}, revision)
            cli.call.assert_called_once()
            with self.assertRaisesRegex(common.DevError, "original-transaction-receipt-unavailable"):
                tx.recover(cli, journal, pending)
            self.assertEqual(journal.read()["pending"], pending)
            terminal = synthetic_transaction(pending)
            del terminal["data"]["invocation"]
            mismatched = copy.deepcopy(terminal)
            mismatched["data"]["command"]["key"]["entity"] = "bob"
            cli.call.return_value = mismatched
            with self.assertRaisesRegex(common.DevError, "original-transaction-selector-mismatch"):
                tx.recover(cli, journal, pending)
            self.assertEqual(journal.read()["pending"], pending)
            cli.call.return_value = terminal
            recovered = tx.recover(cli, journal, pending)
            self.assertEqual(recovered["data"]["command"]["commandId"], "command-1")
            self.assertEqual(cli.call.call_args.args, ("--phase4", "transaction", "lookup", "--namespace", "orders",
                "--incarnation", "2", "--operation", "update", "--authorization-publication", "original-publication",
                "--client-key", pending["id"], "--entity", "alice"))
            self.assertIsNone(journal.read()["pending"])

    def test_decoded_unresolved_command_preserves_the_original_intent(self):
        from tools.dev_workflow import node_transaction_command as tx, paths
        from tools.dev_workflow.journal import Journal
        from unittest.mock import Mock

        case = transaction_command_case()
        revision = {"publicationId": "original-publication"}
        for disposition, durable in ((None, False), ("COMMAND_OUTCOME_RECOVERY_REQUIRED", True),
                                     ("COMMAND_OUTCOME_COMMITTED", False)):
            with self.subTest(disposition=disposition, durable=durable), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve() / "test-command"
                paths.new_directory(root)
                journal = Journal(root, "node", "examples")
                cli = Mock()

                def unresolved(*_args, **_kwargs):
                    result = synthetic_transaction(journal.read()["pending"])
                    result["requestDispatched"] = True
                    result["category"] = "platform-failure"
                    if disposition is None:
                        result["data"].pop("command")
                    else:
                        result["data"]["command"].update(outcome=disposition, metadataDurable=durable)
                    return result

                cli.call.side_effect = unresolved
                with self.assertRaisesRegex(common.DevError, "operation-outcome-uncertain-use-recover"):
                    tx.execute(root, cli, journal, case, b"[]", {}, revision)
                pending = journal.read()["pending"]
                self.assertIsNotNone(pending)
                self.assertEqual(journal.read()["history"], [])
                with self.assertRaisesRegex(common.DevError, "recover-original-operation-before-new-mutation"):
                    tx.execute(root, cli, journal, case, b"[]", {}, revision)
                cli.call.assert_called_once()

                cli.call.side_effect = None
                cli.call.return_value = synthetic_transaction(pending)
                tx.recover(cli, journal, pending)
                self.assertEqual(cli.call.call_args.args[-3:], (pending["id"], "--entity", "alice"))
                self.assertIsNone(journal.read()["pending"])

    def test_phase4_scenarios_require_the_installed_original_signed_operation(self):
        raw = declaration()
        selected = json.loads(raw)
        deployment = {"deployment": "aggregate", "publication": "original-publication", "componentDigest": "original-component"}
        for label, selection, operation, other in (
            ("transaction-command", "transactionCommand", "update", "query"),
            ("transaction-query", "transactionQuery", "query", "update"),
        ):
            case = transaction_command_case()
            case.pop("transactionCommand")
            case["function"] = operation
            case[selection] = {"namespace": selected["namespace"], "incarnation": str(2**64 - 1),
                               "entity": "alice", "route": "aggregate"}
            installed = {**deployment, "tenant": "examples", "contract": case["contract"], "function": operation,
                         "companionDigest": common.digest(raw), "binding": selected["binding"],
                         "incarnation": 2**64 - 1, "entity": "alice", "route": "aggregate"}
            transaction_binding.require_installation(case, "examples", deployment, {"operations": [installed]}, raw)
            for field in ("entity", "route", "publication", "companionDigest", "incarnation"):
                with self.subTest(mode=label, field=field), self.assertRaisesRegex(common.DevError, f"{label}-scenario-installation-mismatch"):
                    transaction_binding.require_installation(case, "examples", deployment,
                                                             {"operations": [{**installed, field: "other"}]}, raw)
            with self.assertRaisesRegex(common.DevError, f"{label}-scenario-installation-mismatch"):
                transaction_binding.require_installation(case, "examples", deployment, {"operations": [installed, installed]}, raw)
            case["function"] = other
            with self.assertRaisesRegex(common.DevError, f"{label}-scenario-outside-signed-companion"):
                transaction_binding.require_installation(case, "examples", deployment, {"operations": [installed]}, raw)

    def test_stale_edit_requires_the_original_durable_abort_without_business_writes(self):
        from tools.dev_workflow import node_transaction_command as tx

        expected = {"category": "platform-failure", "platformCode": "state-conflict"}
        command = synthetic_transaction({"id": "original-key"})["data"]["command"]
        command.update(outcome=tx.ABORTED, applicationStateCommitted=False, commit=None)
        self.assertFalse(tx.matches_durable_outcome(expected, tx.summarize(command)))
        command["provenAbort"] = {"commandId": command["commandId"], "attemptId": command["attemptId"],
                                  "transactionId": "a1" * 32,
                                  "ownerFence": {"data": base64.b64encode(bytes(range(32))).decode("ascii"),
                                                 "encoding": "base64"}}
        self.assertTrue(tx.matches_durable_outcome(expected, tx.summarize(command)))
        for altered in (
            {**command, "metadataDurable": False},
            {**command, "outcome": tx.REJECTED},
            {**command, "provenAbort": {**command["provenAbort"], "attemptId": "foreign-attempt"}},
            {**command, "provenAbort": {**command["provenAbort"], "ownerFence": {"data": "YQ==", "encoding": "base64"}}},
            {**command, "applicationStateCommitted": True},
            {**command, "commit": {"receiptId": "unexpected", "effectIds": ["unexpected"]}},
        ):
            self.assertFalse(tx.matches_durable_outcome(expected, tx.summarize(altered)))

    def test_command_preconditions_must_be_exact_and_cannot_use_query_controls(self):
        case = transaction_command_case()
        invalid = ([{"key": "YQ", "absent": True}], [{"key": "YQ==", "absent": 1}],
                   [{"key": "YQ==", "absent": True, "version": "Mg=="}],
                   [{"key": "YQ==", "absent": True}, {"key": "YQ==", "version": "Mg=="}])
        plan = {"schemaVersion": "latent.dev.scenarios.v1", "scenarios": [case]}
        scenarios.validate(plan, "node")
        for rows in invalid:
            with self.subTest(rows=rows), self.assertRaises(common.DevError):
                changed = copy.deepcopy(plan)
                changed["scenarios"][0]["transactionCommand"]["expectedVersions"] = rows
                scenarios.validate(changed, "node")
        case["transactionQuery"] = {"namespace": "orders", "incarnation": "2"}
        with self.assertRaisesRegex(common.DevError, "transaction-scenario-mode"):
            scenarios.validate(plan, "node")

    def test_phase4_bundle_cannot_claim_a_portable_or_non_guest_profile(self):
        entries = [{"path": name, "size": 1, "sha256": common.digest(name.encode()), "executable": False}
                   for name in ("licenses/terms", "sbom.spdx.json", "guest-tools.json", "templates.json")]
        value = {"schemaVersion": "latent.dev.bundle.v1", "version": "candidate", "sourceCommit": "a" * 40,
            "target": "linux-x86_64", "hostAbi": common.TRANSACTION_HOST_ABI, "protocol": common.PROTOCOL,
            "archive": {"name": "candidate.zip", "size": 1, "sha256": common.digest(b"archive")},
            "files": entries, "licenses": ["licenses/terms"], "sbom": "sbom.spdx.json"}
        bundle.manifest(value, target="linux-x86_64", version="candidate", commit="a" * 40)
        for target, files in (("windows-x86_64", entries), ("linux-x86_64", entries[:2])):
            with self.subTest(target=target), self.assertRaises(common.DevError):
                bundle.manifest({**value, "target": target, "files": files}, target=target, version="candidate", commit="a" * 40)


def transaction_command_case():
    return {"id": "commit-change", "service": "examples/aggregate", "contract": "examples:aggregate/api@1.0.0",
            "function": "update", "mediaType": node_transaction_query.MEDIA_TYPE, "input": "invoke.json",
            "requires": ["transactional-state", "transactional-command"], "fixtures": [],
            "timeoutMillis": 5000, "required": True, "expect": {"category": "success"},
            "transactionCommand": {"namespace": "orders", "incarnation": "2", "entity": "alice",
                                   "expectedVersions": [{"key": "YQ==", "absent": True}], "expectedEffectCount": 1}}


def synthetic_transaction(operation):
    command = {"key": {"namespace": {"tenant": "examples", "namespace": "orders", "incarnation": "2"},
                       "operation": "update", "entity": "alice", "clientKey": operation["id"]},
               "commandId": "command-1", "attemptId": "attempt-1", "outcome": "COMMAND_OUTCOME_COMMITTED",
               "metadataDurable": True, "applicationStateCommitted": True,
               "commit": {"receiptId": "receipt-1", "effectIds": ["effect-1"]}}
    invocation = {"activationId": "activation-1", "consumption": None, "publicationId": "original-publication",
                  "revisionId": "revision-1", "componentDigest": "component", "routeGeneration": "1",
                  "result": {"kind": "success", "value": {"mediaType": node_transaction_query.MEDIA_TYPE,
                             "payload": {"data": "W10=", "encoding": "base64"}}}}
    return {"category": "success", "outcomeKnown": True, "data": {"command": command, "invocation": invocation}}


if __name__ == "__main__":
    unittest.main()
