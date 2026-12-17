"""Binary-identity guard tests; mocked builds are not execution evidence."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools import build_java_guest_capsules as sdk
from tools import qualify_java_capsules as qualification
from tools import qualify_java_fibers as fibers


class ThrowableModelIntegrity(unittest.TestCase):
    @staticmethod
    def fixture(root, *, include_platform=False):
        compiler = SimpleNamespace(sdk=root / "sdk", directory=root / "compiler", run=Mock())
        names = ("teavm-classlib", "teavm-core", "teavm-extension-spi", "teavm-interop",
                 "teavm-relocated-libs-asm", "teavm-relocated-libs-asm-analysis",
                 "teavm-relocated-libs-asm-commons", "teavm-relocated-libs-asm-tree", "teavm-relocated-libs-hppc")
        if include_platform: names += ("teavm-platform",)
        artifacts, jars = [], []
        for name in names:
            raw = name.encode()
            jar = compiler.directory / "gradle-home/caches/modules-2/files-2.1/org.teavm" / name / "0.15.0/hash" / (name + "-0.15.0.jar")
            jar.parent.mkdir(parents=True)
            jar.write_bytes(raw)
            jars.append(jar)
            artifacts.append({"path": "org/teavm/" + name + "/0.15.0/" + jar.name,
                              "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw)})
        lock = compiler.sdk / "feasibility/dependencies.lock.json"
        lock.parent.mkdir(parents=True)
        lock.write_text(json.dumps({"artifacts": artifacts}))
        return compiler, jars, lock

    def test_changed_locked_jar_cannot_enter_host_model_compilation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, jars, _ = self.fixture(root)
            jars[0].write_bytes(b"X" + jars[0].read_bytes()[1:])
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                fibers.throwable_model_control(compiler, root / "model")
            compiler.run.assert_not_called()

    def test_model_tooling_is_verified_in_place_without_copying_the_read_only_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = self.fixture(root, include_platform=True)
            original = compiler.directory / "gradle-home/caches/modules-2"
            selected = root / "read-only/modules-2"
            selected.parent.mkdir()
            shutil.move(original, selected)
            compiler.dependency_cache = selected / "files-2.1"
            classpath, identities = fibers.locked_model_classpath(compiler, include_platform=True)
            self.assertEqual(len(identities), 10)
            self.assertTrue(all(Path(path).is_relative_to(selected) for path in classpath.split(fibers.os.pathsep)))
            self.assertFalse(original.exists())
            first = Path(classpath.split(fibers.os.pathsep)[0])
            first.write_bytes(b"changed read-only tooling")
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                fibers.completable_model_control(compiler, root / "model")
            compiler.run.assert_not_called()
            self.assertFalse(original.exists())
            self.assertFalse((root / "model").exists())
            self.assertFalse((root / "model").exists())

    def test_capsule_digest_prefix_cannot_replace_maven_inventory_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, lock = self.fixture(root)
            document = json.loads(lock.read_bytes())
            for item in document["artifacts"]: item["sha256"] = "sha256:" + item["sha256"]
            lock.write_text(json.dumps(document))
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                fibers.throwable_model_control(compiler, root / "model")
            compiler.run.assert_not_called()

    def test_missing_ambiguous_and_duplicate_tooling_fail_before_compilation(self):
        for defect in ("missing", "ambiguous", "duplicate-lock"):
            with self.subTest(defect=defect), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler, jars, lock = self.fixture(root)
                if defect == "missing": jars[0].unlink()
                elif defect == "ambiguous":
                    duplicate = jars[0].parent.parent / "other-hash" / jars[0].name
                    duplicate.parent.mkdir()
                    duplicate.write_bytes(jars[0].read_bytes())
                else:
                    document = json.loads(lock.read_bytes())
                    document["artifacts"][-1] = document["artifacts"][0]
                    lock.write_text(json.dumps(document))
                with self.assertRaises(ValueError): fibers.throwable_model_control(compiler, root / "model")
                compiler.run.assert_not_called()

    def test_model_uses_only_sdk_control_and_verified_tooling(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, jars, _ = self.fixture(root)
            compiler.run.return_value = ("THROWABLE_INITIALIZATION_CONTROL PASS constructors=5;original-negative;"
                "real-array-initializer;method-owners;layout-and-repeated-port-negatives;application-identity\n")
            report = fibers.throwable_model_control(compiler, root / "model")
            self.assertEqual(len(report["jarDigests"]), 9)
            self.assertEqual(compiler.run.call_count, 2)
            first, second = compiler.run.call_args_list
            self.assertEqual(first.args[:3], ("throwable-model-compile", "javac", "-proc:none"))
            self.assertEqual(first.args[-2:], (
                compiler.sdk / "fibers/compiler/dev/latent/guest/runtime/compiler/ThrowableInitialization.java",
                compiler.sdk / "fibers/conformance/compiler/ThrowableInitializationControl.java"))
            self.assertEqual(second.args[-1], "dev.latent.guest.runtime.compiler.ThrowableInitializationControl")


class TimeUnitModelIntegrity(unittest.TestCase):
    def test_changed_tooling_is_rejected_before_any_host_model_or_reference_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, jars, _ = ThrowableModelIntegrity.fixture(root)
            jars[-1].write_bytes(b"modified compiler tooling")
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                fibers.timeunit_model_control(compiler, root / "model")
            compiler.run.assert_not_called()
            self.assertFalse((root / "model").exists())

    def test_incomplete_model_proof_cannot_proceed_to_reference_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = ThrowableModelIntegrity.fixture(root)
            compiler.run.side_effect = ["", "TIMEUNIT_MODEL_CONTROL PASS bodies=0"]
            with self.assertRaisesRegex(ValueError, "TimeUnit model control did not complete"):
                fibers.timeunit_model_control(compiler, root / "model")
            self.assertEqual(compiler.run.call_count, 2)

    def test_source_control_requires_both_model_and_real_reference_conversion_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = ThrowableModelIntegrity.fixture(root)
            compiler.run.side_effect = ["", ("TIMEUNIT_MODEL_CONTROL PASS missing-declarations-negative;"
                "standard-body-and-reference-closure;enum-owners-preserved;layout-negative;"
                "application-identity-preserved bodies=20"), "TIMEUNIT_NATIVE_SOURCE_CONTROL PASS checks=1661"]
            report = fibers.timeunit_model_control(compiler, root / "model")
            self.assertEqual(len(report["jarDigests"]), 9)
            self.assertEqual(report["referenceConversionChecks"], 1661)
            self.assertEqual(compiler.run.call_count, 3)
            first, model, native = compiler.run.call_args_list
            self.assertEqual(first.args[:3], ("timeunit-model-compile", "javac", "-proc:none"))
            self.assertEqual(model.args[-1], "dev.latent.guest.runtime.compiler.TimeUnitModelControl")
            self.assertEqual(native.args[-1], "TimeUnitNativeControl")


class WaitFrameModelIntegrity(unittest.TestCase):
    def test_changed_tooling_cannot_enter_host_frame_model_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, jars, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            jars[0].write_bytes(b"modified classlib")
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                fibers.wait_frame_model_control(compiler, root / "model")
            compiler.run.assert_not_called()
            self.assertFalse((root / "model").exists())

    def test_missing_callback_model_closure_fails_before_host_loading(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, lock = ThrowableModelIntegrity.fixture(root, include_platform=True)
            document = json.loads(lock.read_bytes())
            document["artifacts"] = document["artifacts"][:-1]
            lock.write_text(json.dumps(document))
            with self.assertRaisesRegex(ValueError, "exact locked tooling closure"):
                fibers.wait_frame_model_control(compiler, root / "model")
            compiler.run.assert_not_called()
            self.assertFalse((root / "model").exists())

    def test_partial_native_pair_receipt_is_not_owner_frame_proof(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            compiler.run.side_effect = ["", "WAIT_FRAME_MODEL_CONTROL PASS real-native-callback-pairs"]
            with self.assertRaisesRegex(ValueError, "wait frame model control did not complete"):
                fibers.wait_frame_model_control(compiler, root / "model")
            self.assertEqual(compiler.run.call_count, 2)

    @staticmethod
    def frame_receipts():
        """Successful independent model/source receipts, before settlement runs."""
        return [
            "",
            (
                "WAIT_FRAME_MODEL_CONTROL PASS original-native-negative;real-native-callback-pairs;"
                "resumed-java-frame-owners;throws-and-standard-owners;actual-platform-order;"
                "async-lowered-owned-pairs;platform-first-negative;shape-and-repeat-negatives;"
                "application-identity;coroutine-wrappers=6;coroutine-monitors=2;coroutine-native-pairs=2;"
                "entry-layout-negative\n"
            ),
            (
                "QUEUE_DEADLINE_MODEL_CONTROL PASS actual-locked-queue;first-sample-delays;"
                "second-sample-comparison;owned-clock-hooks=2;negative-shapes=4\n"
            ),
            (
                "QUEUE_HEAP_CONTROL PASS actual-original-regression;actual-corrected-order;up;down;ties;"
                "root;single-child;signed-min;last;singleton;empty;missing;repeat;model;preimage-negative;"
                "repeat-negative;donor-body-negative;donor-layout-negative;donor-node-negative\n"
            ),
            "",
            (
                "TIMER_READINESS_SOURCE_CONTROL PASS two-timer-bound;captured-frame-deadline;"
                "first-clock-latch;stable-ties;fired-and-closing-exclusion;confirmed-stop;"
                "cancelled-ownership;zero-huge-and-fallback;managed-start-rollback;uncertain-result-fence;"
                "uncertain-queued-owner-fence;timer-stop-uncertain-completion-fence;nested-stop-count-guard;"
                "timer-finally-return-fence;timer-teardown-admission-fence;opaque-owner-order\n"
            ),
            "TIMER_CLAIM_IR PASS selected-loop-positive;ownership-helpers-no-checkpoint-or-split-kind;not-guest\n",
        ]

    def test_model_receipt_requires_both_actual_standard_api_pairs_and_closed_shape_negatives(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            compiler.run.side_effect = self.frame_receipts() + [
                f"EXECUTOR_ACTIVATION_SETTLEMENT PASS {kind} {mode}" for kind in ("managed", "scheduled")
                for mode in fibers.EXECUTOR_ACTIVATION_SETTLEMENT_CASES]
            with (patch.object(fibers, "timer_teardown_source_control") as teardown_control,
                  patch.object(fibers, "timer_post_ack_source_control") as post_ack_control,
                  patch.object(fibers, "timer_start_admission_source_control") as start_control):
                report = fibers.wait_frame_model_control(compiler, root / "model")
            teardown_control.assert_called_once()
            post_ack_control.assert_called_once()
            start_control.assert_called_once()
            self.assertEqual(report["nativeCallbackPairs"], 2)
            self.assertEqual(report["pluginOrder"], ["runtime", "platform"])
            self.assertEqual(report["asyncLoweredOwnedPairs"], 2)
            self.assertEqual(report["coroutineWrappers"], 6)
            self.assertEqual(report["coroutineMonitors"], 2)
            self.assertEqual(report["coroutineNativePairs"], 2)
            self.assertEqual(report["queueClockSamples"], 2)
            self.assertEqual(report["queueShapeNegatives"], 4)
            self.assertEqual(report["queueHeapControl"], "actual-pinned-jvm-queue-and-model-not-guest-qualification")
            self.assertEqual(report["timerReadinessSourceControl"],
                             "passed-private-source-ledger-not-guest-qualification")
            self.assertEqual(len(report["jarDigests"]), 10)
            compile_call, model_call, queue_call, heap_call, timer_compile, timer_call = compiler.run.call_args_list[:6]
            self.assertIn(compiler.sdk / "fibers/conformance/compiler/timer-source-control/ExecutorActivationSettlementControl.java",
                          timer_compile.args)
            self.assertEqual(len(compiler.run.call_args_list[7:]), 2 * len(fibers.EXECUTOR_ACTIVATION_SETTLEMENT_CASES))
            self.assertEqual(compiler.run.call_args_list[6].args[-1],
                             "dev.latent.guest.runtime.compiler.TimerClaimIrControl")
            self.assertFalse(report["executorActivationSettlement"]["componentExecutionPerformed"])
            self.assertFalse(report["executorActivationSettlement"]["actualGuestBindingsUsed"])
            self.assertEqual(compile_call.args[:3], ("wait-frame-model-compile", "javac", "-proc:none"))
            self.assertEqual(compile_call.args[-5:], tuple(compiler.sdk / source for source in (
                "fibers/compiler/dev/latent/guest/runtime/compiler/SleepContinuations.java",
                "fibers/compiler/dev/latent/guest/runtime/compiler/WaitContinuations.java",
                "fibers/conformance/compiler/WaitFramePluginOrder.java",
                "fibers/conformance/compiler/WaitFrameModelControl.java",
                "fibers/conformance/compiler/QueueDeadlineModelControl.java")))
            self.assertIn(compiler.sdk / "fibers/compiler/dev/latent/guest/runtime/compiler/RuntimePlugin.java",
                          compile_call.args)
            # The standalone model compile has no Gradle source discovery.
            # Detect omissions here before the full signed-node job runs.
            package = Path("fibers/compiler/dev/latent/guest/runtime/compiler")
            directory = Path(__file__).resolve().parents[1] / package
            self.assertEqual({source.name for source in directory.glob("*.java")},
                             {arg.name for arg in compile_call.args if isinstance(arg, Path)
                              and arg.parent == compiler.sdk / package})
            self.assertIn(compiler.sdk / "fibers/compiler/dev/latent/guest/runtime/compiler/ContinuationProgram.java",
                          compile_call.args)
            self.assertEqual(model_call.args[-1], "dev.latent.guest.runtime.compiler.WaitFrameModelControl")
            self.assertEqual(queue_call.args[-1], "dev.latent.guest.runtime.compiler.QueueDeadlineModelControl")
            self.assertEqual(heap_call.args[-1], "dev.latent.guest.runtime.compiler.QueueHeapControl")
            self.assertEqual(timer_compile.args[:3], ("timer-readiness-source-compile", "javac", "-proc:none"))
            self.assertEqual(timer_call.args[-1], "TimerReadinessSourceControl")

    def test_timer_claim_ir_rejects_obsolete_or_incomplete_ownership_receipts(self):
        current = self.frame_receipts()[-1]
        for invalid in (
                current.replace("ownership-helpers", "four-helpers"),
                "TIMER_CLAIM_IR PASS selected-loop-positive;not-guest\n",
                current + current,
                ""):
            with self.subTest(receipt=invalid), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
                compiler.run.side_effect = self.frame_receipts()[:-1] + [invalid]
                with (patch.object(fibers, "timer_teardown_source_control") as teardown_control,
                      patch.object(fibers, "timer_post_ack_source_control") as post_ack_control,
                      patch.object(fibers, "timer_start_admission_source_control") as start_control):
                    with self.assertRaisesRegex(ValueError, "Java timer claim IR control did not complete"):
                        fibers.wait_frame_model_control(compiler, root / "model")
                self.assertEqual(compiler.run.call_count, 7)
                teardown_control.assert_not_called()
                post_ack_control.assert_not_called()
                start_control.assert_not_called()

    def test_teardown_projection_rejects_source_drift(self):
        activation = Path(__file__).resolve().parents[1] / "fibers/dev/latent/guest/runtime/Activation.java"
        source = activation.read_text(encoding="utf-8")
        projected = fibers.timer_teardown_projection(source)
        for call in ("afterSample", "beforeStopPublication", "beforeAdmission"):
            self.assertEqual(projected.count("TeardownHooks." + call + "();"), 1)
        with self.assertRaisesRegex(ValueError, "projection source drift"):
            fibers.timer_teardown_projection(source.replace("            if (stopPending) {\n", "", 1))

    def test_post_ack_projection_rejects_source_drift(self):
        activation = Path(__file__).resolve().parents[1] / "fibers/dev/latent/guest/runtime/Activation.java"
        source = activation.read_text(encoding="utf-8")
        projected = fibers.timer_post_ack_projection(source)
        for call in ("afterAccept", "beforeList", "afterList", "beforeAllocation"):
            self.assertEqual(projected.count("PostAckHooks." + call + "();"), 1)
        with self.assertRaisesRegex(ValueError, "post-ack projection source drift"):
            fibers.timer_post_ack_projection(source.replace("            timers.add(timer);\n", "", 1))

    def test_start_admission_projection_rejects_source_drift(self):
        activation = Path(__file__).resolve().parents[1] / "fibers/dev/latent/guest/runtime/Activation.java"
        source = activation.read_text(encoding="utf-8")
        projected = fibers.timer_start_admission_projection(source)
        for call in ("allocation", "clock", "list", "lookup", "refusal"):
            self.assertEqual(projected.count("TimerStartHooks." + call + "();"), 1)
        with self.assertRaisesRegex(ValueError, "start-admission projection source drift"):
            fibers.timer_start_admission_projection(source.replace("            timers.add(timer);\n", "", 1))

    def test_old_timer_readiness_receipt_does_not_cover_stop_uncertainty(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            compiler.run.side_effect = ["", ("WAIT_FRAME_MODEL_CONTROL PASS original-native-negative;"
                "real-native-callback-pairs;resumed-java-frame-owners;throws-and-standard-owners;"
                "actual-platform-order;async-lowered-owned-pairs;platform-first-negative;"
                "shape-and-repeat-negatives;application-identity;"
                "coroutine-wrappers=6;coroutine-monitors=2;coroutine-native-pairs=2;entry-layout-negative"),
                ("QUEUE_DEADLINE_MODEL_CONTROL PASS actual-locked-queue;first-sample-delays;"
                 "second-sample-comparison;owned-clock-hooks=2;negative-shapes=4"),
                ("QUEUE_HEAP_CONTROL PASS actual-original-regression;actual-corrected-order;"
                 "up;down;ties;root;single-child;signed-min;last;singleton;empty;missing;repeat;model;preimage-negative;repeat-negative;donor-body-negative;donor-layout-negative;donor-node-negative"), "",
                ("TIMER_READINESS_SOURCE_CONTROL PASS two-timer-bound;captured-frame-deadline;first-clock-latch;"
                 "stable-ties;fired-and-closing-exclusion;confirmed-stop;cancelled-ownership;zero-huge-and-fallback;managed-start-rollback;uncertain-result-fence;uncertain-queued-owner-fence")]
            with self.assertRaisesRegex(ValueError, "Java timer readiness source control did not complete"):
                fibers.wait_frame_model_control(compiler, root / "model")
            self.assertEqual(compiler.run.call_count, 6)

    def test_incomplete_queue_heap_receipt_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            compiler.run.side_effect = ["", ("WAIT_FRAME_MODEL_CONTROL PASS original-native-negative;"
                "real-native-callback-pairs;resumed-java-frame-owners;throws-and-standard-owners;"
                "actual-platform-order;async-lowered-owned-pairs;platform-first-negative;"
                "shape-and-repeat-negatives;application-identity;"
                "coroutine-wrappers=6;coroutine-monitors=2;coroutine-native-pairs=2;entry-layout-negative"),
                ("QUEUE_DEADLINE_MODEL_CONTROL PASS actual-locked-queue;first-sample-delays;"
                 "second-sample-comparison;owned-clock-hooks=2;negative-shapes=4"),
                "QUEUE_HEAP_CONTROL PASS actual-original-regression"]
            with self.assertRaisesRegex(ValueError, "Java queue heap control did not complete"):
                fibers.wait_frame_model_control(compiler, root / "model")
            self.assertEqual(compiler.run.call_count, 4)

    def test_changed_platform_processor_is_rejected_before_model_loading(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, jars, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            jars[-1].write_bytes(b"changed maintained async processor")
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                fibers.wait_frame_model_control(compiler, root / "model")
            compiler.run.assert_not_called()
            self.assertFalse((root / "model").exists())

    def test_native_pair_proof_without_actual_platform_order_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            compiler.run.side_effect = ["", ("WAIT_FRAME_MODEL_CONTROL PASS original-native-negative;"
                "real-native-callback-pairs;resumed-java-frame-owners;throws-and-standard-owners;"
                "shape-and-repeat-negatives;application-identity\n")]
            with self.assertRaisesRegex(ValueError, "wait frame model control did not complete"):
                fibers.wait_frame_model_control(compiler, root / "model")
            self.assertEqual(compiler.run.call_count, 2)

    def test_async_pair_receipt_without_actual_coroutine_lowering_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            compiler.run.side_effect = ["", ("WAIT_FRAME_MODEL_CONTROL PASS original-native-negative;"
                "real-native-callback-pairs;resumed-java-frame-owners;throws-and-standard-owners;"
                "actual-platform-order;async-lowered-owned-pairs;platform-first-negative;"
                "shape-and-repeat-negatives;application-identity\n")]
            with self.assertRaisesRegex(ValueError, "wait frame model control did not complete"):
                fibers.wait_frame_model_control(compiler, root / "model")
            self.assertEqual(compiler.run.call_count, 2)


class StandardTimerSourceIntegrity(unittest.TestCase):
    @staticmethod
    def fixture(root):
        compiler = SimpleNamespace(sdk=root / "sdk", run=Mock())
        for name in ("fibers/conformance/timers", "fibers/conformance/compiler/standard-timer-control",
                     "fibers/dev/latent/guest/runtime/util"):
            shutil.copytree(fibers.ROOT / "sdk/java-guest" / name, compiler.sdk / name)
        return compiler

    @staticmethod
    def receipt():
        return ("42 42 42 42\nTIMER_SOURCE_CONTROL PASS reference-observables;queue-rollback;"
                "cancel-drain;idle-finally;no-live-owners\n")

    @staticmethod
    def active_receipts():
        return ["TIMER_ACTIVE_OWNER_CONTROL PASS " + case + "\n"
                for case in fibers.STANDARD_TIMER_ACTIVE_OWNER_CASES]

    @staticmethod
    def class_monitor_receipt():
        return "\n".join(mode + ":whileHeld=true:blocked=false:once=1:recurring=2:publicMonitor=preserved"
                         for mode in ("default", "daemon", "named"))

    @staticmethod
    def cancelled_jdk():
        return "\n".join((
            "capacity:automatic:before=-1:witness=-1:removed=-1:afterPurge=-1:accepted=2:afterCancel=-1:reschedule=refused:unexpected=0",
            "capacity:purge:before=-1:witness=-1:removed=valid:afterPurge=-1:accepted=2:afterCancel=-1:reschedule=refused:unexpected=0",
            "active:automatic:before=-1:removed=-1:afterPurge=-1:witness=-1:afterCancel=-1:reschedule=refused:callbacks=1",
            "active:purge:before=-1:removed=valid:afterPurge=-1:witness=-1:afterCancel=-1:reschedule=refused:callbacks=1",
            "self:before=-1:witness=-1:afterCancel=-1:reschedule=refused:callbacks=1:witnessCalls=1"))

    @staticmethod
    def cancelled_source():
        return "\n".join((
            "capacity:automatic:before=8:witness=2:removed=-1:afterPurge=2:accepted=2:afterCancel=1:reschedule=refused:unexpected=0",
            "capacity:purge:before=8:witness=2:removed=0:afterPurge=2:accepted=2:afterCancel=1:reschedule=refused:unexpected=0",
            "active:automatic:before=2:removed=-1:afterPurge=2:witness=1:afterCancel=1:reschedule=refused:callbacks=1",
            "active:purge:before=2:removed=1:afterPurge=2:witness=1:afterCancel=1:reschedule=refused:callbacks=1",
            "self:before=2:witness=1:afterCancel=1:reschedule=refused:callbacks=1:witnessCalls=1"))

    @staticmethod
    def interrupted_jdk():
        return "\n".join((
            "once-direct:survived=true:accepted=true:calls=1:error=none:flag=false:queued=-1,-1,-1:owners=-1",
            "periodic-direct:survived=true:accepted=true:calls=2:error=none:flag=false:queued=-1,-1,-1:owners=-1",
            "once-sleep:survived=true:accepted=true:calls=1:error=none:flag=false:queued=-1,-1,-1:owners=-1",
            "periodic-sleep:survived=true:accepted=true:calls=2:error=none:flag=false:queued=-1,-1,-1:owners=-1",
            "once-flag:survived=true:accepted=true:calls=1:error=none:flag=true:queued=-1,-1,-1:owners=-1",
            "once-subclass:survived=true:accepted=true:calls=1:error=none:flag=false:queued=-1,-1,-1:owners=-1",
            "runtime:survived=false:accepted=false:calls=1:error=IllegalStateException:flag=none:queued=-1,-1,-1:owners=-1",
            "error:survived=false:accepted=false:calls=1:error=AssertionError:flag=none:queued=-1,-1,-1:owners=-1"))

    @staticmethod
    def interrupted_source():
        return "\n".join((
            "once-direct:survived=true:accepted=true:calls=1:error=none:flag=false:queued=2,1,1:owners=0",
            "periodic-direct:survived=true:accepted=true:calls=2:error=none:flag=false:queued=1,1,1:owners=0",
            "once-sleep:survived=true:accepted=true:calls=1:error=none:flag=false:queued=2,1,1:owners=0",
            "periodic-sleep:survived=true:accepted=true:calls=2:error=none:flag=false:queued=1,1,1:owners=0",
            "once-flag:survived=true:accepted=true:calls=1:error=none:flag=true:queued=2,1,1:owners=0",
            "once-subclass:survived=true:accepted=true:calls=1:error=none:flag=false:queued=2,1,1:owners=0",
            "runtime:survived=false:accepted=false:calls=1:error=IllegalStateException:flag=none:queued=2,0,0:owners=0",
            "error:survived=false:accepted=false:calls=1:error=AssertionError:flag=none:queued=2,0,0:owners=0"))

    @staticmethod
    def interrupted_settlement(thrown, outcome, queued):
        primary = "source-queued-settlement-" + outcome if thrown == "interrupt" else "guest-primary"
        return (thrown + ":" + outcome + ":primary=" + primary + ":poisoned=true:retained=true:queued="
                + str(queued) + ":executors=1:attempts=2")

    def prelude(self):
        return ["", self.class_monitor_receipt(), self.cancelled_jdk(), "", "",
                "TIMER_CLEANUP_FAILURE_SOURCE PASS exact-replacement;fenced-before-cleanup;owners-retained",
                self.class_monitor_receipt(), self.cancelled_source()]

    def successful_receipts(self):
        settlement = lambda mode, queued: (mode + ":witness=false:poisoned=true:retained=true:queued=" + str(queued)
            + ":executors=1:attempts=3:admission=refused")
        return [*self.prelude(), *([self.receipt()] * 3), *self.active_receipts(), "", "TIMER_CLOCK_ORDER PASS\n",
                settlement("refused", 1), settlement("lost", 0), self.interrupted_jdk(), self.interrupted_source(),
                self.interrupted_settlement("interrupt", "refused", 1), self.interrupted_settlement("interrupt", "lost", 0),
                self.interrupted_settlement("runtime", "refused", 1), self.interrupted_settlement("runtime", "lost", 0)]

    def test_incomplete_retirement_or_observables_cannot_qualify_source(self):
        for incomplete in ("42 42 42 42", self.receipt().replace(";no-live-owners", ""),
                           self.receipt().replace("42 42 42 42", "42 42 42 41")):
            with self.subTest(receipt=incomplete), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler = self.fixture(root)
                compiler.run.side_effect = [*self.prelude(), incomplete]
                with self.assertRaisesRegex(ValueError, "timer source control did not complete"):
                    fibers.standard_timer_source_control(compiler, root / "control")
                self.assertEqual(compiler.run.call_count, 9)

    def test_private_mapping_preserves_component_source_and_excludes_guest_claims(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            application = compiler.sdk / "fibers/conformance/timers/Capsule.java"
            original = application.read_bytes()
            compiler.run.side_effect = self.successful_receipts()
            report = fibers.standard_timer_source_control(compiler, root / "control")
            self.assertEqual(application.read_bytes(), original)
            mapped = (root / "control/Capsule.java").read_text()
            self.assertIn("import dev.latent.guest.runtime.util.Timer;", mapped)
            self.assertNotIn("import java.util.Timer;", mapped)
            self.assertEqual(set(report["sourceInputs"]), {
                "fibers/conformance/timers/Capsule.java", "fibers/conformance/timers/Main.java",
                "fibers/conformance/timers/TimerValidationOrder.java",
                "fibers/conformance/compiler/standard-timer-control/TimerModelMain.java",
                "fibers/conformance/compiler/standard-timer-control/TimerActiveOwnerControl.java",
                "fibers/conformance/compiler/standard-timer-control/TimerValidationAdmissionControl.java",
                "fibers/conformance/compiler/standard-timer-control/TimerClassMonitorReferenceControl.java",
                "fibers/conformance/compiler/standard-timer-control/TimerCancelledQueueReferenceControl.java",
                "fibers/conformance/compiler/standard-timer-control/TimerCancelledSettlementOwnerControl.java",
                "fibers/conformance/compiler/standard-timer-control/TimerInterruptedCallbackControl.java",
                "fibers/conformance/compiler/standard-timer-control/TimerInterruptedSettlementOwnerControl.java",
                "fibers/conformance/compiler/standard-timer-control/TimerCleanupFailureControl.java",
                "fibers/conformance/compiler/standard-timer-control/dev/latent/guest/runtime/util/TimerCleanupFailureHooks.java",
                "fibers/conformance/compiler/standard-timer-control/FakeClock.java",
                "fibers/conformance/compiler/standard-timer-control/ClockOrderControl.java",
                "fibers/conformance/compiler/standard-timer-control/dev/latent/generated/Bindings.java",
                "fibers/conformance/compiler/standard-timer-control/dev/latent/guest/runtime/Activation.java",
                "fibers/dev/latent/guest/runtime/util/Timer.java",
                "fibers/dev/latent/guest/runtime/util/TimerTask.java",
            })
            self.assertEqual(report["iterations"], 3)
            self.assertEqual(report["classMonitor"], "JDK-and-SDK-source-controls-passed")
            self.assertEqual(report["cancelledTail"], "JDK-reference-and-bounded-private-ledger-passed")
            self.assertEqual(report["interruptedCallback"], "JDK-reference-and-bounded-private-ledger-passed")
            self.assertEqual(fibers.STANDARD_TIMER_ACTIVE_OWNER_CASES[-12:], (
                "manage-before", "manage-close-refused", "manage-close-lost",
                "start-before", "start-uncertain", "start-accepted", "start-close-refused", "start-close-lost",
                "start-finished-ok", "start-finished-refused", "start-finished-lost", "public-task-monitor"))
            self.assertFalse(report["componentExecutionPerformed"])
            self.assertFalse(report["actualGuestBindingsUsed"])

    def test_active_owner_case_must_return_its_exact_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            compiler.run.side_effect = [*self.prelude(), *([self.receipt()] * 3), "wrong-case\n"]
            with self.assertRaisesRegex(ValueError, "timer active-owner control did not complete: one-shot-normal"):
                fibers.standard_timer_source_control(compiler, root / "control")
            self.assertEqual(compiler.run.call_count, 12)

    def test_clock_order_must_return_its_exact_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            compiler.run.side_effect = [*self.prelude(), *([self.receipt()] * 3), *self.active_receipts(),
                                        "", "TIMER_CLOCK_ORDER INCOMPLETE\n"]
            with self.assertRaisesRegex(ValueError, "timer clock ordering control did not complete"):
                fibers.standard_timer_source_control(compiler, root / "control")

    def test_changed_sdk_bytes_after_completed_runs_invalidate_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            def observe(stage, *args):
                if stage in ("standard-timer-class-monitor-reference", "standard-timer-class-monitor-source"):
                    return self.class_monitor_receipt()
                if stage == "standard-timer-cancelled-reference": return self.cancelled_jdk()
                if stage == "standard-timer-cancelled-source": return self.cancelled_source()
                if stage == "timer-cleanup-failure-source-control":
                    return "TIMER_CLEANUP_FAILURE_SOURCE PASS exact-replacement;fenced-before-cleanup;owners-retained"
                if stage == "standard-timer-source-2":
                    port = compiler.sdk / "fibers/dev/latent/guest/runtime/util/Timer.java"
                    port.write_bytes(port.read_bytes() + b"\n// changed during control\n")
                return "" if stage.endswith("compile") else self.receipt()
            compiler.run.side_effect = observe
            with self.assertRaisesRegex(ValueError, "control inputs changed"):
                fibers.standard_timer_source_control(compiler, root / "control")
            self.assertEqual(compiler.run.call_count, 11)

    def test_cleanup_failure_receipt_must_be_exact_before_source_runs(self):
        for invalid in ("", "SKIPPED", self.prelude()[5] + "\n" + self.prelude()[5]):
            with self.subTest(receipt=invalid), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler = self.fixture(root)
                receipts = self.prelude()
                receipts[5] = invalid
                compiler.run.side_effect = receipts
                with self.assertRaisesRegex(ValueError, "Timer cleanup failure control did not complete"):
                    fibers.standard_timer_source_control(compiler, root / "control")
                self.assertEqual(compiler.run.call_count, 6)

    def test_class_monitor_receipt_must_match_reference_and_source(self):
        for index, error in ((1, "class monitor reference"), (6, "class monitor source")):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler = self.fixture(root)
                receipts = self.prelude()
                receipts[index] += ";incomplete"
                compiler.run.side_effect = receipts
                with self.assertRaisesRegex(ValueError, error):
                    fibers.standard_timer_source_control(compiler, root / "control")
                self.assertEqual(compiler.run.call_count, index + 1)

    def test_cancelled_tail_receipts_fail_closed(self):
        original = self.successful_receipts()
        for index, error in ((2, "cancelled timer reference"), (7, "cancelled timer source"),
                             (len(original)-8, "cancelled timer settlement"),
                             (len(original)-7, "cancelled timer settlement")):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler = self.fixture(root)
                receipts = self.successful_receipts()
                receipts[index] += ";incomplete"
                compiler.run.side_effect = receipts
                with self.assertRaisesRegex(ValueError, error):
                    fibers.standard_timer_source_control(compiler, root / "control")
                self.assertEqual(compiler.run.call_count, index + 1)

    def test_interrupted_callback_receipts_fail_closed(self):
        original = self.successful_receipts()
        for index, error in ((len(original)-6, "interrupted timer reference"),
                             (len(original)-5, "interrupted timer source"),
                             (len(original)-4, "interrupted timer settlement"),
                             (len(original)-3, "interrupted timer settlement"),
                             (len(original)-2, "interrupted timer settlement"),
                             (len(original)-1, "interrupted timer settlement")):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler = self.fixture(root)
                receipts = self.successful_receipts()
                receipts[index] += ";incomplete"
                compiler.run.side_effect = receipts
                with self.assertRaisesRegex(ValueError, error):
                    fibers.standard_timer_source_control(compiler, root / "control")
                self.assertEqual(compiler.run.call_count, index + 1)

    def test_ambiguous_source_mapping_fails_before_host_compilation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            application = compiler.sdk / "fibers/conformance/timers/Capsule.java"
            application.write_bytes(application.read_bytes() + b"\nimport java.util.Timer;\n")
            with self.assertRaisesRegex(ValueError, "source control import is ambiguous"):
                fibers.standard_timer_source_control(compiler, root / "control")
            compiler.run.assert_not_called()


class StandardTimerModelIntegrity(unittest.TestCase):
    @staticmethod
    def fixture(root):
        import xml.etree.ElementTree as ET

        compiler, jars, lock = ThrowableModelIntegrity.fixture(root, include_platform=True)
        artifacts = [{**item, "platform": "any"} for item in json.loads(lock.read_bytes())["artifacts"]]
        lock.write_text(json.dumps({"schemaVersion": 1, "maven": "https://repo.maven.apache.org/maven2/",
                                    "artifacts": artifacts}), encoding="utf-8")
        loader = compiler.sdk / "tools/dependencies.py"
        loader.parent.mkdir()
        shutil.copyfile(fibers.ROOT / "sdk/java-guest/tools/dependencies.py", loader)
        namespace = "{https://schema.gradle.org/dependency-verification}"
        document = ET.Element(namespace + "verification-metadata")
        configuration = ET.SubElement(document, namespace + "configuration")
        ET.SubElement(configuration, namespace + "verify-metadata").text = "true"
        ET.SubElement(configuration, namespace + "verify-signatures").text = "false"
        components = ET.SubElement(document, namespace + "components")
        for item in artifacts:
            parts = Path(item["path"]).parts
            component = ET.SubElement(components, namespace + "component",
                group=".".join(parts[:-3]), name=parts[-3], version=parts[-2])
            artifact = ET.SubElement(component, namespace + "artifact", name=parts[-1])
            ET.SubElement(artifact, namespace + "sha256", value=item["sha256"])
        metadata = compiler.sdk / "feasibility/gradle/verification-metadata.xml"
        metadata.parent.mkdir()
        metadata.write_bytes(ET.tostring(document, encoding="utf-8"))
        return compiler, jars, lock

    def test_changed_locked_tooling_cannot_enter_timer_model_loading(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, jars, _ = self.fixture(root)
            jars[0].write_bytes(b"changed compiler class model")
            with self.assertRaisesRegex(ValueError, "dependency-cache-lock-drift"):
                fibers.standard_timer_model_control(compiler, root / "model")
            compiler.run.assert_not_called()
            self.assertFalse((root / "model").exists())

    def test_partial_identity_proof_cannot_qualify_timer_model(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = self.fixture(root)
            for name in ("fibers/compiler", "fibers/dev/latent/guest/runtime/util",
                         "fibers/conformance/compiler"):
                shutil.copytree(fibers.ROOT / "sdk/java-guest" / name, compiler.sdk / name)
            for name in ("fibers/dev/latent/guest/runtime/Activation.java",
                         "fibers/dev/latent/guest/runtime/HostCalls.java",
                         "runtime/dev/latent/guest/Option.java", "runtime/dev/latent/guest/Unsigned64.java"):
                destination = compiler.sdk / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(fibers.ROOT / "sdk/java-guest" / name, destination)
            compiler.run.side_effect = ["", "STANDARD_TIMER_MODEL_CONTROL PASS models=3"]
            with self.assertRaisesRegex(ValueError, "timer model control did not complete"):
                fibers.standard_timer_model_control(compiler, root / "model")
            self.assertEqual(compiler.run.call_count, 2)
            sources = compiler.run.call_args_list[0].args
            self.assertIn(compiler.sdk / "fibers/dev/latent/guest/runtime/Activation.java", sources)
            self.assertIn(compiler.sdk / "fibers/conformance/compiler/timer-source-control/dev/latent/generated/Bindings.java", sources)
            self.assertNotIn(compiler.sdk / "fibers/conformance/compiler/standard-timer-control/dev/latent/guest/runtime/Activation.java", sources)

    def test_model_receipt_requires_private_name_monitor_and_c_graph(self):
        reviewed = ("STANDARD_TIMER_MODEL_CONTROL PASS original-classlib-negative;layout-and-repeat-negatives;"
            "canonical-api-and-private-helper;private-name-monitor;private-cancelled-cleanup;resolved-method-and-field-types;"
            "unsupported-no-fallback;models=3;actual-c-dependency-worker-and-callback")
        for observed in (reviewed.replace("private-name-monitor;", ""),
                         reviewed.replace("private-cancelled-cleanup;", ""),
                         reviewed.replace("actual-c-dependency-worker-and-callback", "models-only")):
            with self.subTest(observed=observed), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler, _, _ = self.fixture(root)
                for name in ("fibers/compiler", "fibers/dev/latent/guest/runtime/util", "fibers/conformance/compiler"):
                    shutil.copytree(fibers.ROOT / "sdk/java-guest" / name, compiler.sdk / name)
                for name in ("fibers/dev/latent/guest/runtime/Activation.java", "fibers/dev/latent/guest/runtime/HostCalls.java",
                             "runtime/dev/latent/guest/Option.java", "runtime/dev/latent/guest/Unsigned64.java"):
                    destination = compiler.sdk / name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(fibers.ROOT / "sdk/java-guest" / name, destination)
                compiler.run.side_effect = ["", observed]
                with self.assertRaisesRegex(ValueError, "timer model control did not complete"):
                    fibers.standard_timer_model_control(compiler, root / "model")
                self.assertEqual(compiler.run.call_count, 2)


class CompletableSourceIntegrity(unittest.TestCase):
    @staticmethod
    def fixture(root):
        compiler = SimpleNamespace(sdk=root / "sdk", run=Mock())
        for name in ("fibers/conformance/compiler", "fibers/dev/latent/guest/runtime/concurrent"):
            shutil.copytree(fibers.ROOT / "sdk/java-guest" / name, compiler.sdk / name)
        return compiler

    @staticmethod
    def complete_receipts():
        native = "COMPLETABLE_FUTURE_SOURCE_CONTROL PASS observables=96"
        owners = "COMPLETABLE_FUTURE_OWNER_CONTROL PASS observables=429;raceRounds=32"
        scenarios = [
            ("supply-queued-rejection", True, 1, False, 1, "future-not-returned"),
            ("supply-queued-generic-throw", True, 1, False, 1, "future-not-returned"),
            ("complete-queued-rejection", True, 1, False, 1, "value-42"),
            ("complete-queued-generic-throw", True, 1, False, 1, "value-42"),
            ("dependent-queued-rejection", False, 1, True, 0, "original-executor-failure"),
            ("synchronous-run-then-rejection", True, 0, True, 1, "value-42"),
        ]
        executor = "\n".join(json.dumps(dict(zip(
            ("scenario", "exceptionPropagated", "queuedBeforeRun", "futureDoneBeforeRun",
             "supplierCallsAfterRun", "outcomeAfterRun"), values))) for values in scenarios)
        monitor = "COMPLETABLE_FUTURE_MONITOR_REFERENCE PASS completion;exception-callbacks=7;cause-once=6"
        monitor_owner = ("COMPLETABLE_FUTURE_MONITOR_OWNER PASS callback-retirement;"
                         "cancelled-queued-retirement;subscribe-race")
        readiness = "COMPLETABLE_OVERRIDE_READINESS_REFERENCE PASS cases=19;public-dispatch;private-helper"
        readmit = "COMPLETABLE_OVERRIDE_READMIT_OWNER PASS simulated-queue-copies=2;original-ledger"
        destination = "\n".join((
            "thenApply:42:completeCalls=0:failureCalls=0",
            "callbackFailure:error:IllegalArgumentException:completeCalls=0:failureCalls=0",
            "sourceFailure:error:IllegalArgumentException:completeCalls=0:failureCalls=0",
            "thenCompose:42:completeCalls=0:failureCalls=0", "exceptionally:42:completeCalls=0:failureCalls=0",
            "thenCombine:42:completeCalls=0:failureCalls=0", "applyToEither:42:completeCalls=0:failureCalls=0",
            "runAfterEither:done=true:callbacks=1:completeCalls=0:failureCalls=0",
            "handle:42:completeCalls=0:failureCalls=0", "whenComplete:41:completeCalls=0:failureCalls=0",
            "whenCompleteFailure:error:IllegalArgumentException:completeCalls=0:failureCalls=0",
            "exceptionallyCompose:42:completeCalls=0:failureCalls=0",
            "thenComposeFailure:error:IllegalArgumentException:completeCalls=0:failureCalls=0",
            "completeAsync:42:completeCalls=0:failureCalls=0",
            "completeAsyncFailure:error:IllegalArgumentException:completeCalls=0:failureCalls=0",
            "publicComplete:false:null:completeCalls=1",
            "publicFailure:false:null:failureCalls=1", "barrier:normal:before=null:after=42:completeCalls=0:failureCalls=0",
            "barrier:failure:before=null:after=error:IllegalArgumentException:completeCalls=0:failureCalls=0",
            "barrier:cancel:before=null:after=error:CancellationException:completeCalls=0:failureCalls=0",
            "queuedRejection:before=error:RejectedExecutionException:after=error:RejectedExecutionException:"
            "callbacks=0:completeCalls=0:failureCalls=0"))
        return ["", native, executor, monitor, readiness, destination, "", native + "\n" + owners, executor,
                "COMPLETABLE_FUTURE_EXECUTOR_ACCEPTANCE_OWNER PASS observables=49",
                "COMPLETABLE_FUTURE_EXECUTOR_UNCERTAIN_OWNER PASS observables=30;"
                "queued=8;results=8;cleanup-denied;activation-retirement-unqualified",
                monitor, monitor_owner, readiness, readmit, destination]

    def test_incomplete_standard_observables_stop_before_sdk_control_compilation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            compiler.run.side_effect = ["", "COMPLETABLE_FUTURE_SOURCE_CONTROL PASS observables=1"]
            with self.assertRaisesRegex(ValueError, "reference control did not complete"):
                fibers.completable_source_control(compiler, root / "control")
            self.assertEqual(compiler.run.call_count, 2)

    def test_partial_ownership_receipt_cannot_qualify_source_behavior(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            receipts = self.complete_receipts()
            receipts[7] = receipts[1] + "\nCOMPLETABLE_FUTURE_OWNER_CONTROL PASS observables=1;raceRounds=1"
            compiler.run.side_effect = receipts
            with self.assertRaisesRegex(ValueError, "source ownership controls did not complete"):
                fibers.completable_source_control(compiler, root / "control")

    def test_source_controls_retain_all_inputs_and_explicitly_exclude_guest_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            compiler.run.side_effect = self.complete_receipts()
            report = fibers.completable_source_control(compiler, root / "control")
            self.assertEqual(set(report["sourceInputs"]), {
                "fibers/conformance/compiler/" + name for name in (
                    "CompletableFutureNativeControl.java", "CompletableFutureOwnerControl.java",
                    "CompletableFutureExecutorThrowReferenceControl.java",
                    "CompletableFutureExecutorAcceptanceOwnerControl.java",
                    "CompletableFutureExecutorUncertainOwnerControl.java",
                    "CompletableMonitorReferenceControl.java", "CompletableMonitorOwnerControl.java",
                    "CompletableOverrideReadinessReferenceControl.java",
                    "CompletableOverrideDestinationReferenceControl.java",
                    "source-control/dev/latent/guest/runtime/concurrent/CompletableOverrideReadmitOwnerControl.java",
                    "source-control/PrivateSourceRunner.java", "source-control/dev/latent/generated/Bindings.java",
                    "source-control/dev/latent/guest/runtime/Activation.java",
                    "source-control/dev/latent/guest/runtime/concurrent/Executors.java")
            } | {"fibers/dev/latent/guest/runtime/concurrent/" + name + ".java"
                 for name in ("CompletableFuture", "CompletionStage", "CompletionException")})
            self.assertEqual((report["referenceObservables"], report["sourceOwnershipObservables"], report["raceRounds"]),
                             (96, 429, 32))
            self.assertFalse(report["componentExecutionPerformed"])
            self.assertFalse(report["actualGuestBindingsUsed"])
            self.assertEqual(report["futureMonitor"], "JDK-and-SDK-source-controls-passed")
            self.assertEqual(report["futureReadiness"], "JDK-and-SDK-source-controls-passed")
            self.assertEqual(report["futureReadmit"], "simulated-queue-copies-original-source-ledger-passed")
            self.assertEqual(report["futureDestination"], "JDK-and-SDK-source-controls-passed")
            original = (compiler.sdk / "fibers/conformance/compiler/CompletableFutureNativeControl.java").read_text()
            private = (root / "control/private/CompletableFutureNativeControl.java").read_text()
            for name in ("CompletableFuture", "CompletionStage", "CompletionException"):
                private = private.replace("import dev.latent.guest.runtime.concurrent." + name + ";",
                                          "import java.util.concurrent." + name + ";")
            private = private.replace("Executor reject = dev.latent.guest.runtime.concurrent.Executors.rejected();",
                'Executor reject = command -> { throw new RejectedExecutionException("source-control-denied"); };')
            self.assertEqual(original, private)

    def test_changed_control_inputs_fail_after_retaining_completed_runner_observations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            receipts = iter(self.complete_receipts())
            def observe(stage, *_arguments):
                if stage == "completable-source-run":
                    path = compiler.sdk / "fibers/dev/latent/guest/runtime/concurrent/CompletableFuture.java"
                    path.write_bytes(path.read_bytes() + b"\n// changed during observation\n")
                return next(receipts)
            compiler.run.side_effect = observe
            with self.assertRaisesRegex(ValueError, "inputs changed during execution"):
                fibers.completable_source_control(compiler, root / "control")
            self.assertEqual(compiler.run.call_count, 16)

    def test_ambiguous_private_import_rewrite_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            path = compiler.sdk / "fibers/conformance/compiler/CompletableFutureNativeControl.java"
            path.write_bytes(path.read_bytes() + b"\nimport java.util.concurrent.CompletableFuture;\n")
            compiler.run.side_effect = self.complete_receipts()
            with self.assertRaisesRegex(ValueError, "import is ambiguous"):
                fibers.completable_source_control(compiler, root / "control")
            self.assertEqual(compiler.run.call_count, 6)

    def test_incomplete_executor_reference_receipt_stops_before_port_compilation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            receipts = self.complete_receipts()
            receipts[2] = "\n".join(receipts[2].splitlines()[:-1])
            compiler.run.side_effect = receipts
            with self.assertRaisesRegex(ValueError, "executor reference cases did not complete"):
                fibers.completable_source_control(compiler, root / "control")
            self.assertEqual(compiler.run.call_count, 3)

    def test_changed_executor_observation_cannot_qualify_port_behavior(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler = self.fixture(root)
            receipts = self.complete_receipts()
            receipts[8] = receipts[8].replace("value-42", "value-43", 1)
            compiler.run.side_effect = receipts
            with self.assertRaisesRegex(ValueError, "executor behavior differs from the actual reference JDK"):
                fibers.completable_source_control(compiler, root / "control")
            self.assertEqual(compiler.run.call_count, 9)

    def test_uncertain_executor_capacity_requires_complete_physical_boundary_receipt(self):
        original = self.complete_receipts()[10]
        for incomplete in (original.replace("queued=8", "queued=7"),
                           original.replace("results=8", "results=7"),
                           original.replace("cleanup-denied;", "")):
            with self.subTest(observed=incomplete), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler = self.fixture(root)
                receipts = self.complete_receipts()
                receipts[10] = incomplete
                compiler.run.side_effect = receipts
                with self.assertRaisesRegex(ValueError, "uncertain executor capacity control did not complete"):
                    fibers.completable_source_control(compiler, root / "control")
                self.assertEqual(compiler.run.call_count, 11)

    def test_incomplete_monitor_receipt_fails_closed_at_each_stage(self):
        for index, expected_error in ((3, "monitor reference"), (11, "monitor source"),
                                      (12, "monitor ownership")):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler = self.fixture(root)
                receipts = self.complete_receipts()
                receipts[index] += ";incomplete"
                compiler.run.side_effect = receipts
                with self.assertRaisesRegex(ValueError, expected_error):
                    fibers.completable_source_control(compiler, root / "control")
                self.assertEqual(compiler.run.call_count, index + 1)

    def test_incomplete_readiness_receipt_fails_closed_at_each_stage(self):
        for index, expected_error in ((4, "readiness reference"), (13, "readiness source"),
                                      (14, "readiness readmission")):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler = self.fixture(root)
                receipts = self.complete_receipts()
                receipts[index] += ";incomplete"
                compiler.run.side_effect = receipts
                with self.assertRaisesRegex(ValueError, expected_error):
                    fibers.completable_source_control(compiler, root / "control")
                self.assertEqual(compiler.run.call_count, index + 1)

    def test_incomplete_destination_receipt_fails_closed_at_each_stage(self):
        for index, expected_error in ((5, "destination reference"), (15, "destination source")):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler = self.fixture(root)
                receipts = self.complete_receipts()
                receipts[index] += ";incomplete"
                compiler.run.side_effect = receipts
                with self.assertRaisesRegex(ValueError, expected_error):
                    fibers.completable_source_control(compiler, root / "control")
                self.assertEqual(compiler.run.call_count, index + 1)

    def test_unknown_component_fixture_fails_before_output_or_compiler_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with patch.object(fibers, "Compiler") as compiler, self.assertRaisesRegex(ValueError, "unknown Java fiber fixture"):
                fibers.prepare(output, Path(directory), fixture="../outside")
            compiler.assert_not_called()
            self.assertFalse(output.exists())


class CompletableModelIntegrity(unittest.TestCase):
    def test_reviewed_executor_model_requires_exact_body_and_original_closure_fingerprints(self):
        reviewed = ("COMPLETABLE_FUTURE_MODEL_CONTROL PASS actual-missing-class-negative;"
            "canonical-api-and-helper-identities;resolved-reference-closure;unsupported-no-fallback;"
            "result-settlement-fence;queued-settlement-fence;actual-coroutine-monitors=33;owned-callback-bodies=37;bodies=220;"
            "actual-generated-callbacks=28;application-identity")
        fields = ("COMPLETABLE_FUTURE_FIELD_MODEL_CONTROL PASS declared-and-inherited-types;"
            "closed-read-write-references;absent-no-fallback;deadline-target-and-handle;delayed-command-and-delegate;models=9")
        variants = [reviewed, reviewed.replace("bodies=220;", "bodies=219;"),
            reviewed.replace("bodies=220;", "bodies=221;"),
            reviewed.replace("bodies=220;", "bodies=191;"),
            reviewed.replace("actual-coroutine-monitors=33;", "actual-coroutine-monitors=28;"),
            reviewed.replace("owned-callback-bodies=37;", "owned-callback-bodies=32;"),
            reviewed.replace("result-settlement-fence;", ""),
            reviewed.replace("queued-settlement-fence;", ""),
            reviewed.replace("actual-generated-callbacks=28;", "actual-generated-callbacks=27;"),
            reviewed.replace("actual-generated-callbacks=28;", "actual-generated-callbacks=29;"),
            reviewed.replace("actual-generated-callbacks=28;", "actual-generated-callbacks=23;"),
            reviewed.replace("actual-generated-callbacks=28;", ""),
            reviewed.replace("resolved-reference-closure;", ""),
            reviewed.replace("unsupported-no-fallback;", "")]
        for observed in variants:
            with self.subTest(observed=observed), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
                compiler.run.side_effect = ["", observed, fields]
                if observed == reviewed:
                    report = fibers.completable_model_control(compiler, root / "model")
                    self.assertEqual(report["modelFingerprintVersion"], 8)
                    self.assertEqual(report["modelMethodBodies"], 220)
                    self.assertEqual(report["coroutineMonitorBodies"], 33)
                    self.assertEqual(report["ownedCallbackBodies"], 37)
                    self.assertEqual(report["actualGeneratedCallbacks"], 28)
                    self.assertEqual(report["fieldReferences"], "actual-declared-and-inherited-types-passed")
                    self.assertEqual(compiler.run.call_args.args[-1],
                        "dev.latent.guest.runtime.compiler.CompletableFutureFieldModelControl")
                else:
                    with self.assertRaisesRegex(ValueError, "model control did not complete"):
                        fibers.completable_model_control(compiler, root / "model")
                self.assertEqual(compiler.run.call_count, 3 if observed == reviewed else 2)

    def test_valid_original_model_cannot_qualify_partial_or_changed_field_closure(self):
        reviewed = ("COMPLETABLE_FUTURE_MODEL_CONTROL PASS actual-missing-class-negative;"
            "canonical-api-and-helper-identities;resolved-reference-closure;unsupported-no-fallback;"
            "result-settlement-fence;queued-settlement-fence;actual-coroutine-monitors=33;owned-callback-bodies=37;bodies=220;"
            "actual-generated-callbacks=28;application-identity")
        fields = ("COMPLETABLE_FUTURE_FIELD_MODEL_CONTROL PASS declared-and-inherited-types;"
            "closed-read-write-references;absent-no-fallback;deadline-target-and-handle;delayed-command-and-delegate;models=9")
        for observed in ("", reviewed, fields.replace("models=9", "models=8"),
                         fields.replace("models=9", "models=10"),
                         fields.replace("delayed-command-and-delegate;", ""),
                         fields.replace("deadline-target-and-handle;", ""),
                         fields.replace("declared-and-inherited-types;", "declared-types;"),
                         fields.replace("closed-read-write-references;", ""),
                         fields.replace("absent-no-fallback;", "")):
            with self.subTest(observed=observed), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
                compiler.run.side_effect = ["", reviewed, observed]
                with self.assertRaisesRegex(ValueError, "field model control did not complete"):
                    fibers.completable_model_control(compiler, root / "model")
                self.assertEqual(compiler.run.call_count, 3)

    def test_changed_locked_tooling_cannot_enter_class_identity_or_coroutine_inspection(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, jars, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            jars[-1].write_bytes(b"changed locked model tooling")
            with self.assertRaisesRegex(ValueError, "integrity mismatch"):
                fibers.completable_model_control(compiler, root / "model")
            compiler.run.assert_not_called()
            self.assertFalse((root / "model").exists())

    def test_partial_class_identity_receipt_cannot_substitute_for_owned_continuation_proof(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            compiler.run.side_effect = ["", "COMPLETABLE_FUTURE_MODEL_CONTROL PASS canonical-api-and-helper-identities"]
            with self.assertRaisesRegex(ValueError, "model control did not complete"):
                fibers.completable_model_control(compiler, root / "model")
            self.assertEqual(compiler.run.call_count, 2)

    def test_static_model_receipt_cannot_substitute_for_actual_generated_callbacks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compiler, _, _ = ThrowableModelIntegrity.fixture(root, include_platform=True)
            static_receipt = ("COMPLETABLE_FUTURE_MODEL_CONTROL PASS actual-missing-class-negative;"
                "canonical-api-and-helper-identities;resolved-reference-closure;unsupported-no-fallback;"
                "actual-coroutine-monitors=24;owned-callback-bodies=25;bodies=180;application-identity")
            compiler.run.side_effect = ["", static_receipt]
            with self.assertRaisesRegex(ValueError, "model control did not complete"):
                fibers.completable_model_control(compiler, root / "model")
            self.assertEqual(compiler.run.call_count, 2)


class PackagingTools(unittest.TestCase):
    def test_prebuilt_tools_are_reused_without_a_narrower_cargo_rebuild(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            contracts, packager = root / "contracts", root / "package"
            contracts.write_bytes(b"original contracts tool")
            packager.write_bytes(b"original packager")
            with patch.object(sdk.Commands, "run") as command, \
                    patch.object(sdk, "project", side_effect=lambda path, _name: path), \
                    patch.object(sdk, "build") as build:
                sdk.compile_all(root / "output", root / "wasi", contracts_tool=contracts, packager=packager)
            command.assert_not_called()
            expected = ("http", "streaming", "blob", "secrets", "events", "random",
                        "metrics", "service", "callee", "logging")
            self.assertEqual(tuple(call.args[0].name for call in build.call_args_list), expected)
            self.assertEqual(tuple(call.args[1].name for call in build.call_args_list),
                             tuple("java-" + name for name in expected))
            for call in build.call_args_list:
                self.assertEqual(call.args[2:4], (contracts.resolve(), packager.resolve()))
            report = json.loads((root / "output/SDK-BUILD.json").read_bytes())
            self.assertEqual(report["builds"], list(expected))
            self.assertEqual(report["tools"], report["toolsAfter"])
            self.assertEqual(report["status"], "built-execution-required")
            self.assertFalse(report["runtimeQualified"])

    def test_prebuilt_tools_must_be_supplied_as_a_pair(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for options in ({"contracts_tool": root / "contracts"}, {"packager": root / "package"}):
                with self.subTest(options=options), self.assertRaisesRegex(ValueError, "both packaging tools"):
                    sdk.compile_all(root / "output", root / "wasi", **options)
            self.assertFalse((root / "output").exists())

    def test_replacing_a_tool_during_the_matrix_fails_and_retains_both_identities(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            contracts, packager = root / "contracts", root / "package"
            contracts.write_bytes(b"original contracts tool")
            packager.write_bytes(b"original packager")
            def replace(*_args, **_kwargs):
                packager.write_bytes(b"replacement packager")
            with patch.object(sdk.Commands, "run"), \
                    patch.object(sdk, "project", side_effect=lambda path, _name: path), \
                    patch.object(sdk, "build", side_effect=replace), \
                    self.assertRaisesRegex(ValueError, "packaging tools changed"):
                sdk.compile_all(root / "output", root / "wasi", contracts_tool=contracts, packager=packager)
            report = json.loads((root / "output/SDK-BUILD.json").read_bytes())
            self.assertNotEqual(report["tools"]["packager"], report["toolsAfter"]["packager"])
            self.assertEqual(report["status"], "failed")


class FinalIntegrity(unittest.TestCase):
    def test_unchanged_sources_and_binary_identities_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / "node"
            binary.write_bytes(b"fixed node")
            identity = {"node": qualification.file_identity(binary)}
            with patch.object(qualification, "inputs", return_value={"source": "before"}):
                qualification.verify_inputs(root, {"source": "before"}, {"node": binary}, identity)
            self.assertEqual(json.loads((root / "binaries-after.json").read_bytes()), identity)

    def test_source_and_binary_changes_fail_closed_with_distinct_retained_diagnostics(self):
        for source_change in (True, False):
            with self.subTest(source_change=source_change), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                binary = root / "node"
                binary.write_bytes(b"before")
                identity = {"node": qualification.file_identity(binary)}
                if not source_change:
                    binary.write_bytes(b"after")
                after = {"source": "after" if source_change else "before"}
                expected = "source inputs changed" if source_change else "binaries changed: node"
                with patch.object(qualification, "inputs", return_value=after), \
                        self.assertRaisesRegex(ValueError, expected):
                    qualification.verify_inputs(root, {"source": "before"}, {"node": binary}, identity)
                self.assertEqual(json.loads((root / "source-inputs-after.json").read_bytes()), after)
                self.assertTrue((root / "binaries-after.json").is_file())
