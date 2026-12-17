import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tools.dev_workflow import activation_fixture as runtime, node_fixtures, node_test_grants, node_test_profile, state
from tools.dev_workflow.common import DevError, digest, encode


class ActivationFixtureTests(unittest.TestCase):
    def setUp(self):
        self.limits = dict(tasks=32, executors=2, queuedWork=32, waits=8, timers=8, results=8, nativeOwners=128)
        self.fixtures = {"activationRuntime": self.limits}
        self.app = dict(tenant="examples", language="typescript", service="examples/mail")
        self.base = dict(securityProfile="local-experimental-v1", audit={"mode": "durable"})
        self.installed = {"activationRuntime": dict(capability=runtime.CAPABILITY, profile=runtime.PROFILE,
            id="activationRuntime", tenant="examples", service=runtime.SERVICE, configurationEpoch="1",
            configurationDigest="sha256:" + "1" * 64)}

    def test_runtime_clocks_are_independent_of_frozen_readings_and_worker_authority(self):
        names = ["clockWall"]
        config, selected = node_test_profile.configuration(self.base, self.app, {"runtimeClocks": names})
        self.assertEqual(list(selected), names)
        self.assertNotIn("developmentTest", config)
        capability, profile, operation, kind = selected["clockWall"]
        self.assertEqual((operation, kind), ("now-unix-millis", "clock"))
        row = dict(id="clockWall", tenant="examples", service="runtime-host",
                   capability=capability, profile=profile, configurationEpoch="1")
        self.assertTrue(runtime.clocks_initialized(names, {"clockWall": row}))
        self.assertFalse(runtime.clocks_initialized(["clockWall", "clockMonotonic"], {"clockWall": row}))
        self.assertFalse(runtime.clocks_initialized(names, {"clockWall": dict(row, tenant="other")}))
        for invalid in ([], ["clockWall", "clockWall"], ["activationRuntime"], "clockWall", [[]]):
            with self.assertRaises(DevError):
                node_fixtures.validate({"runtimeClocks": invalid})
        with self.assertRaisesRegex(DevError, "conflicts"):
            node_fixtures.validate({"runtimeClocks": names, "clock": {"monotonicNanos": "0", "wallUnixMillis": "0"}})

    def test_native_starts_share_one_budget_and_require_a_separate_grant(self):
        for language, profile in runtime.THREAD_PROFILES.items():
            descriptor = dict(self.app, language=language)
            fixtures = dict(self.fixtures, nativeThreadProfile=profile)
            config, selected = node_test_profile.configuration(self.base, descriptor, fixtures)
            self.assertEqual(config["engine"]["threadingProfile"], profile)
            installation = config["providers"]["activationRuntime"]
            self.assertTrue(installation["nativeThreads"])
            self.assertEqual(installation["limits"], self.limits)
            self.assertNotIn("nativeThreads", config["providers"])
            self.assertEqual({row["contract"] for row in config["providers"]["bindings"]},
                             {runtime.CAPABILITY, runtime.NATIVE[0]})
            with tempfile.TemporaryDirectory() as name:
                root = Path(name)
                config["credentials"] = [{"tenant": "examples", "role": "operator", "subject": "op"}]
                (root / "runtime/config").mkdir(parents=True, mode=0o700)
                state.atomic(root / "runtime/config", "node.json", config)
                state.atomic(root, "test-profile.json", {"scope": node_test_profile.scope(descriptor),
                    "providers": selected, "configurationSha256": digest(encode(config)), "fixtures": fixtures})
                logical = self.installed["activationRuntime"]
                native = dict(logical, capability=runtime.NATIVE[0], profile=runtime.NATIVE[1],
                              configurationDigest="sha256:" + "2" * 64)
                status = {"state": "ready", "providers": [native, logical]}
                installed = node_test_profile.installed(root, descriptor, status)
                self.assertTrue(runtime.native_initialized(installed))
                with patch.object(node_test_grants.policy_operations, "apply") as apply:
                    node_test_grants.selection(root, descriptor, "published", {"grants": [runtime.NATIVE[0]]},
                                               installed, Mock(), Mock())
                    binding, policy = (item.args[5] for item in apply.call_args_list)
                    self.assertEqual(binding["configurationDigest"], native["configurationDigest"])
                    self.assertEqual(binding["restriction"]["operations"], ["start"])
                    self.assertEqual(policy["rules"][0]["resources"], {"kind": "context"})
                status["providers"] = [logical, logical]
                with self.assertRaises(DevError):
                    node_test_profile.installed(root, descriptor, status)
            with self.assertRaises(DevError):
                node_test_profile.configuration(self.base, self.app, fixtures)
            for bad in ({"nativeThreadProfile": profile}, dict(fixtures, nativeThreadProfile="unknown"),
                        dict(fixtures, activationRuntime=dict(self.limits, nativeOwners=0))):
                with self.assertRaises(DevError):
                    node_fixtures.validate(bad)

    def test_explicit_closed_limits(self):
        empty = dict.fromkeys(self.limits, 0)
        self.assertEqual(runtime.validate(dict(empty, timers=8192))["timers"], 8192)
        for limits in (empty, {}, dict(empty, waits=True), dict(empty, tasks=-1, timers=2),
                       dict(empty, tasks=8192, waits=1), dict(self.limits, nativeThreads=True)):
            with self.subTest(limits=limits), self.assertRaises(DevError):
                node_fixtures.validate({"activationRuntime": limits})

    def test_installation_selects_only_the_logical_runtime(self):
        config, selected = node_test_profile.configuration(self.base, self.app, self.fixtures)
        self.assertEqual(list(selected), ["activationRuntime"])
        self.assertNotIn("providers", self.base)
        self.assertEqual(set(config["providers"]), {"formatVersion", "activationRuntime", "bindings",
                                                   "maximumSessionsPerTenant"})
        self.assertEqual(config["providers"]["maximumSessionsPerTenant"], 128)
        provider = config["providers"]["activationRuntime"]
        self.assertEqual(provider["limits"], self.limits)
        self.assertNotIn("nativeThreads", provider)
        binding, = config["providers"]["bindings"]
        self.assertEqual(binding["providerService"], runtime.SERVICE)
        self.assertEqual(binding["contract"], runtime.CAPABILITY)
        self.assertEqual(binding["consumerService"], self.app["service"])

    def test_readiness_matches_signed_fixture_and_real_owner(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            content = encode(self.fixtures)
            (root / "runtime.json").write_bytes(content)
            cases = [{"fixtures": [{"kind": "real-provider", "configuration": "runtime.json",
                                   "identity": digest(content), "id": "runtime"}]}]
            def observed():
                return node_fixtures.initialized(root, cases, self.fixtures, providers=self.installed)
            self.assertEqual(observed(), {"runtime"})
            self.installed["activationRuntime"]["service"] = "clock-host"
            self.assertEqual(observed(), set())

    def test_grant_requires_the_exact_capability_and_preserves_a_denial(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "runtime/config").mkdir(parents=True, mode=0o700)
            state.atomic(root / "runtime/config", "node.json", {"credentials": [
                {"tenant": "examples", "role": "operator", "subject": "op"}]})
            state.atomic(root, "test-profile.json", {"fixtures": self.fixtures})
            with patch.object(node_test_grants.policy_operations, "apply") as apply:
                def grant(spec):
                    return node_test_grants.selection(root, self.app, "published", spec, self.installed, Mock(), Mock())
                self.assertEqual(grant({"grants": []}), [])
                apply.assert_not_called()
                grant({"grants": [runtime.CAPABILITY], "deniedCapabilities": [runtime.CAPABILITY]})
                binding, policy = (item.args[5] for item in apply.call_args_list)
                self.assertEqual(binding["restriction"]["operations"], list(runtime.OPERATIONS))
                rule, = policy["rules"]
                self.assertEqual(rule["effect"], "deny")
                self.assertEqual(rule["services"], ["examples/mail"])
                self.assertEqual(rule["publications"], ["published"])
                self.assertEqual(rule["operations"], list(runtime.OPERATIONS))
