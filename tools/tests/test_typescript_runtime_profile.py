"""Selection/provenance and actual-parser public-contract controls.

These do not substitute for actual source-built engine or signed guests.
"""
from __future__ import annotations
import copy
import hashlib
import json
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tools.typescript_guest import runtime_profile as runtime

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent/'fixtures/typescript_runtime_profile'
WORLD = 'lsf:typescript-probe/capsule@1.0.0'


def actual_graph(name):
    value = json.loads((FIXTURES/(name+'.json')).read_bytes())
    assert value['parser'] == 'wasm-tools1.254.0'
    assert value['originalSourceSha256'] == hashlib.sha256(
        (ROOT/'sdk/typescript-guest/probes/world.wit').read_bytes()).hexdigest()
    assert value['activationSourceSha256'] == hashlib.sha256(
        (ROOT/'wit/platform/activation-runtime/package.wit').read_bytes()).hexdigest()
    return value['graph']


class TypeScriptRuntimeProfileTests(unittest.TestCase):
    def test_candidate_project_captures_native_source_without_changing_application_or_limits(self):
        from tools.typescript_guest.project import create, validate
        from tools.rust_capsule_project import snapshot
        from tools.typescript_guest.activation_engine import NATIVE_SOURCES
        with tempfile.TemporaryDirectory() as owned:
            ordinary = create(Path(owned)/'ordinary', 'greeting', 'same-name')
            candidate = create(Path(owned)/'candidate', 'greeting', 'same-name', runtime_profile=runtime.ASYNC_PROFILE)
            old, new = snapshot(ordinary), snapshot(candidate)
            before = json.loads(old['capsule-project.json'])
            after = json.loads(new['capsule-project.json'])
            self.assertNotIn('runtimeProfile', before)
            self.assertEqual(after['runtimeProfile'], runtime.ASYNC_PROFILE)
            self.assertEqual(before['limits'], after['limits'])
            self.assertEqual(old['src/main.ts'], new['src/main.ts'])
            self.assertEqual(old['wit/world.wit'], new['wit/world.wit'])
            for name in NATIVE_SOURCES:
                path = 'vendor/lsf/sdk/typescript-guest/activation/'+name
                self.assertNotIn(path, old)
                self.assertEqual(new[path], (ROOT/path.removeprefix('vendor/lsf/')).read_bytes())
            validate(new)

    def test_cli_forwards_exact_candidate_engine_inputs(self):
        from tools import typescript_capsule
        with mock.patch.object(typescript_capsule, 'build', return_value=Path('result')) as build, contextlib.redirect_stdout(io.StringIO()):
            result = typescript_capsule.main(['build', 'project', '--tools', 'compiler', '--output', 'result',
                '--repository', 'https://example.com/source', '--runtime-engine', 'selected.wasm',
                '--runtime-engine-receipt', 'engine.json'])
        self.assertEqual(result, 0)
        self.assertEqual(build.call_args.kwargs['runtime_engine'], Path('selected.wasm'))
        self.assertEqual(build.call_args.kwargs['runtime_engine_receipt'], Path('engine.json'))

    def test_npm_explicit_candidate_preserves_conditions_without_promoting_api(self):
        from tools.typescript_application_dependencies import selection
        selected = selection({'runtimeProfile': runtime.ASYNC_PROFILE, 'conditions': ['private']})
        self.assertEqual(selected['runtimeProfile'], runtime.ASYNC_PROFILE)
        self.assertEqual(selected['conditions'], ['private'])
        self.assertEqual(runtime.selection(selected['runtimeProfile'])['apiSupport'], 'not-evaluated')

    def test_default_ordinary_selection_is_sync(self):
        self.assertEqual(runtime.selected_profile({}), runtime.SYNC_PROFILE)

    def test_explicit_candidate_does_not_certify_api(self):
        profile = runtime.selected_profile({'runtimeProfile': runtime.ASYNC_PROFILE})
        self.assertEqual(runtime.selection(profile)['qualification'], 'unknown')
        self.assertEqual(runtime.selection(profile)['apiSupport'], 'not-evaluated')
        self.assertEqual(runtime.selection(profile)['authority'], 'none')

    def test_project_and_captured_profile_must_match(self):
        with self.assertRaisesRegex(ValueError, 'capture-mismatch'):
            runtime.selected_profile({'runtimeProfile': runtime.ASYNC_PROFILE},
                {'selection': {'runtimeProfile': runtime.SYNC_PROFILE}})

    def test_unknown_runtime_cannot_be_selected(self):
        with self.assertRaisesRegex(ValueError, 'unsupported-typescript-runtime'):
            runtime.selected_profile({'runtimeProfile': 'node-everything'})

    def test_unknown_captured_runtime_cannot_be_selected(self):
        with self.assertRaisesRegex(ValueError, 'unsupported-captured'):
            runtime.selected_profile({}, {'selection': {'runtimeProfile': 'unknown'}})

    def test_explicit_null_is_not_an_absent_selection(self):
        with self.assertRaisesRegex(ValueError, 'unsupported-typescript-runtime'):
            runtime.selected_profile({'runtimeProfile': None})
        with self.assertRaisesRegex(ValueError, 'unsupported-captured'):
            runtime.selected_profile({}, {'selection': {'runtimeProfile': None}})

    def engine(self):
        core = b'\x00asm\x01\x00\x00\x00' + b'candidate-input'
        sdk = {'sdk/typescript-guest/activation/native_engine.cpp': b'current source'}
        wit = b'current exact WIT'
        value = {'schemaVersion': runtime.ENGINE_SCHEMA, 'profile': runtime.ASYNC_PROFILE,
            'coreDigest': runtime.digest(core), 'coreBytes': len(core),
            'sdkInputs': [{'path': name, 'digest': runtime.digest(raw), 'size': len(raw)}
                          for name, raw in sdk.items()],
            'runtimeWitDigest': runtime.digest(wit), 'upstream': runtime.SOURCE_PINS,
            'sourceDerivationDigest': runtime.digest(b'source derivation'),
            'buildReceiptDigest': runtime.digest(b'build receipt'),
            'qualification': 'unknown', 'apiSupport': 'not-evaluated', 'inputTrust': 'operator-asserted'}
        return value, core, sdk, wit

    def test_engine_envelope_binds_actual_bytes_and_keeps_unknown(self):
        value, core, sdk, wit = self.engine()
        self.assertEqual(runtime.validate_engine(value, core, sdk, wit)['qualification'], 'unknown')

    def test_engine_replaced_bytes_rejected(self):
        value, core, sdk, wit = self.engine()
        with self.assertRaisesRegex(ValueError, 'core-identity'):
            runtime.validate_engine(value, core+b'changed', sdk, wit)

    def test_engine_stale_sdk_source_rejected(self):
        value, core, sdk, wit = self.engine()
        sdk[next(iter(sdk))] += b'changed'
        with self.assertRaisesRegex(ValueError, 'sdk-source-mismatch'):
            runtime.validate_engine(value, core, sdk, wit)

    def test_engine_stale_runtime_interface_rejected(self):
        value, core, sdk, wit = self.engine()
        with self.assertRaisesRegex(ValueError, 'runtime-wit-mismatch'):
            runtime.validate_engine(value, core, sdk, wit+b'changed')

    def test_engine_declaration_cannot_promote_qualification(self):
        value, core, sdk, wit = self.engine()
        value['qualification'] = 'qualified'
        with self.assertRaisesRegex(ValueError, 'cannot-certify-api'):
            runtime.validate_engine(value, core, sdk, wit)

    def test_wrong_original_sysroot_is_rejected(self):
        value, core, sdk, wit = self.engine()
        value = copy.deepcopy(value)
        value['upstream']['publicSDK30ArchiveDigest'] = runtime.digest(b'SDK29')
        with self.assertRaisesRegex(ValueError, 'upstream-mismatch'):
            runtime.validate_engine(value, core, sdk, wit)

    def test_actual_parser_relocation_preserves_full_public_contract(self):
        value = runtime.check_derived_world(actual_graph('original'), actual_graph('derived'),
                                             actual_graph('activation'), WORLD)
        self.assertTrue(value['publicExportsAndOriginalImportsPreserved'])
        self.assertEqual(value['qualification'], 'unknown')

    def test_actual_parser_nested_record_change_rejected(self):
        graph = actual_graph('derived')
        item = next(item for item in graph['types'] if item['name'] == 'item')
        item['kind']['record']['fields'][1]['type'] = 's64'
        with self.assertRaisesRegex(ValueError, 'public-exports-changed'):
            runtime.check_derived_world(actual_graph('original'), graph, actual_graph('activation'), WORLD)

    def test_original_async_import_kind_change_rejected(self):
        graph = actual_graph('derived')
        host = next(item for item in graph['interfaces'] if item['name'] == 'host')
        host['functions']['echo']['kind'] = 'freestanding'
        with self.assertRaisesRegex(ValueError, 'import-contract-changed'):
            runtime.check_derived_world(actual_graph('original'), graph, actual_graph('activation'), WORLD)

    def test_exact_activation_async_kind_required(self):
        graph = actual_graph('derived')
        activation = next(item for item in graph['interfaces'] if item['name'] == 'activation')
        activation['functions']['timer-next']['kind'] = 'freestanding'
        with self.assertRaisesRegex(ValueError, 'import-contract-changed'):
            runtime.check_derived_world(actual_graph('original'), graph, actual_graph('activation'), WORLD)

    def test_undeclared_import_cannot_survive_derivation(self):
        graph = actual_graph('derived')
        world = runtime.find_world(graph, runtime.SELECTED_WORLD)
        world['imports']['unexpected'] = {'function': {'name': 'unexpected', 'kind': 'freestanding',
                                                   'params': [], 'result': None}}
        with self.assertRaisesRegex(ValueError, 'import-contract-changed'):
            runtime.check_derived_world(actual_graph('original'), graph, actual_graph('activation'), WORLD)

    def test_unknown_type_kind_is_not_name_only_success(self):
        graph = actual_graph('derived')
        item = next(item for item in graph['types'] if item['name'] == 'item')
        item['kind'] = {'unsupported-kind': {}}
        with self.assertRaisesRegex(ValueError, 'unsupported-type-kind'):
            runtime.check_derived_world(actual_graph('original'), graph, actual_graph('activation'), WORLD)

    def test_selected_surface_preserves_exports_and_declares_activation_for_admission(self):
        from tools.rust_capsule_build import package_inputs
        from tools import guest_compatibility_build
        from tools.typescript_guest.project import create
        from tools.rust_capsule_project import snapshot
        with tempfile.TemporaryDirectory() as owned:
            root = Path(owned)
            project = create(root/'project', 'greeting', 'selected-admission', runtime_profile=runtime.ASYNC_PROFILE)
            files = snapshot(project)
            value = json.loads(files['capsule-project.json'])
            value['world'] = runtime.SELECTED_WORLD
            exports = [{'contract': 'examples:greeting/greeting@1.0.0'}]
            surface = {'imports': [runtime.ACTIVATION_INTERFACE], 'exports': exports}
            output = root/'output'
            output.mkdir()
            package_inputs(output, value, surface, files, b'actual-component-bytes')
            manifest = json.loads((output/'capsule.json').read_bytes())
            self.assertEqual(manifest['imports'], [{'contract': runtime.ACTIVATION_INTERFACE, 'optional': False}])
            self.assertEqual(manifest['exports'], exports)
            self.assertEqual(manifest['component']['world'], runtime.SELECTED_WORLD)
            self.assertEqual(manifest['execution']['limits'], value['limits'])
            self.assertEqual(guest_compatibility_build.declared_host_abi(surface), 'lsf-host-abi-phase3-v5')

    def test_native_activation_is_not_synthesized_as_a_second_js_application_import(self):
        runtime.check_application_bindings(actual_graph('original'), WORLD)
        with self.assertRaisesRegex(ValueError, 'engine-owned-activation-interface'):
            runtime.check_application_bindings(actual_graph('derived'), runtime.SELECTED_WORLD)

    def test_actual_borrow_void_graph_preserves_omitted_result_without_hiding_type_drift(self):
        # Lossless JSON representation of wasm-tools1.254.0 stdout from failed signed attempt.
        # Original raw SHA256: 0a6ebfc7828ccc62bded871f6fcc26b07eba3312d8ddab8861142a0a0b324bf0 (prior Git blob).
        # 40059928567/job120771018412, artifact12546483197; no runtime pass.
        raw = (FIXTURES/'borrow-void-function.json').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), 'cf8df91e1508a4ccb24563f9f2bdecf38df9332eb9eb12e9a34e8f1de48c40f9')
        graph = json.loads(raw)
        world = 'tests:typescript-import-borrow-probe/service@1.0.0'
        identity = 'tests:typescript-import-borrow-gate/diagnostic@1.0.0'
        actual = runtime.public_graph(graph, world)
        self.assertIsNone(actual['imports'][identity]['functions']['intentional-trap']['result'])
        diagnostic = next(row for row in graph['interfaces'] if row['name'] == 'diagnostic')
        function = diagnostic['functions']['intentional-trap']
        self.assertNotIn('result', function)
        function['result'] = None
        self.assertEqual(actual, runtime.public_graph(graph, world))
        function['result'] = 'u32'
        self.assertNotEqual(actual, runtime.public_graph(graph, world))
        function['result'] = len(graph['types'])
        with self.assertRaisesRegex(ValueError, 'unknown-type-reference'):
            runtime.public_graph(graph, world)

    def test_actual_component_synthetic_root_keeps_versioned_interfaces_and_types(self):
        value = json.loads((FIXTURES/'actual-component-root.json').read_bytes())
        self.assertEqual(value['parser'], 'wasm-tools1.254.0')
        result = runtime.public_component_graph(value['graph'])
        self.assertEqual(set(result['imports']), {runtime.ACTIVATION_INTERFACE})
        self.assertEqual(set(result['exports']), {'tests:typescript-async/ordinary@1.0.0'})
        self.assertEqual(result['exports']['tests:typescript-async/ordinary@1.0.0']['functions']['run']['kind'], 'async-freestanding')
        graph = copy.deepcopy(value['graph'])
        next(item for item in graph['interfaces'] if item['name'] == 'ordinary')['functions']['run']['result'] = 'u64'
        self.assertNotEqual(result, runtime.public_component_graph(graph))

    def test_unversioned_app_world_and_noncanonical_component_root_still_fail_closed(self):
        value = json.loads((FIXTURES/'actual-component-root.json').read_bytes())['graph']
        with self.assertRaisesRegex(ValueError, 'world-version-required'):
            runtime.world_id(value, value['worlds'][0])
        changed = copy.deepcopy(value)
        changed['worlds'][0]['name'] = 'application'
        with self.assertRaisesRegex(ValueError, 'exact-parser-component-root'):
            runtime.public_component_graph(changed)
        changed = copy.deepcopy(value)
        changed['packages'][changed['worlds'][0]['package']]['name'] = 'untrusted:wrapper'
        with self.assertRaisesRegex(ValueError, 'exact-parser-component-root'):
            runtime.public_component_graph(changed)


class TypeScriptCompiledGraphTests(unittest.TestCase):
    def observed(self):
        value = json.loads((FIXTURES/'fetch-component-9dc.json').read_bytes())
        self.assertEqual(value['parser'], 'wasm-tools1.254.0')
        for name, expected in value['sourceDigests'].items():
            self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(), expected)
        return value

    def matches(self, value, component=None, **overrides):
        options = {'profile': runtime.IMPORT_PROFILE, 'engine_input': value['engineInput'],
                   'source_splicer_digest': value['sourceSplicerInputDigest']}
        options.update(overrides)
        return runtime.compiled_world_matches(value['selected'], component or value['component'],
            runtime.scoped_selected_world('examples:typescript-fetch/service@1.0.0'), **options)

    def full_component(self, value):
        graph = copy.deepcopy(value['selected'])
        world = runtime.find_world(graph, runtime.scoped_selected_world('examples:typescript-fetch/service@1.0.0'))
        # Parser root metadata is the only world identity used by the decoded
        # component; every versioned interface/type body stays authoritative.
        self.assertFalse(any('world' in (item.get('owner') or {}) for item in graph['types']))
        graph['packages'].append({'name': 'root:component'})
        world['name'], world['package'] = 'root', len(graph['packages']) - 1
        graph['worlds'] = [world]
        return graph

    def test_actual_compiled_graph_accepts_only_source_bound_import_profile_pruning(self):
        value = self.observed()
        original = copy.deepcopy(value)
        expected = runtime.public_graph(value['selected'],
            runtime.scoped_selected_world('examples:typescript-fetch/service@1.0.0'))
        observed = runtime.public_component_graph(value['component'])
        self.assertNotEqual(expected, observed)  # Exact strict comparison that failed hosted 9dc.
        self.assertTrue(self.matches(value))
        self.assertEqual(value, original)
        for options in ({'profile': runtime.CLOCK_PROFILE}, {'profile': 'unknown'},
                {'engine_input': None}, {'source_splicer_digest': None},
                {'source_splicer_digest': runtime.digest(b'changed source splicer')}):
            with self.subTest(options=options):
                self.assertFalse(self.matches(value, **options))
        for field, replacement in (('schemaVersion', runtime.ENGINE_SCHEMA),
                ('profile', runtime.CLOCK_PROFILE), ('upstream', {}), ('qualification', 'passed'),
                ('apiSupport', 'qualified'), ('inputTrust', 'ambient'),
                ('compilerSplicerInputDigest', runtime.digest(b'different receipt'))):
            with self.subTest(field=field):
                self.assertFalse(self.matches(value, engine_input=dict(value['engineInput'], **{field: replacement})))
        changed = copy.deepcopy(value)
        activation = next(item for item in changed['selected']['interfaces'] if item['name'] == 'activation')
        activation['functions']['observe']['result'] = 'u32'
        self.assertFalse(self.matches(changed))

    def test_complete_activation_surface_keeps_original_strict_graph_comparison(self):
        value = self.observed()
        full = self.full_component(value)
        for profile in runtime.NATIVE_PROFILES:
            self.assertTrue(self.matches(value, full, profile=profile, engine_input=None,
                                         source_splicer_digest=None))
        partial = copy.deepcopy(full)
        activation = next(item for item in partial['interfaces'] if item['name'] == 'activation')
        del activation['functions']['observe']
        self.assertFalse(self.matches(value, partial))

    def test_pruned_activation_keeps_all_eight_signatures_and_three_types_mandatory(self):
        value = self.observed()
        activation = next(item for item in value['component']['interfaces'] if item['name'] == 'activation')
        self.assertEqual(set(activation['functions']), {'register', 'park', 'wake', 'settle', 'close',
            'timer-start', 'timer-next', 'timer-stop'})
        self.assertEqual(set(activation['types']), {'owner-kind', 'token', 'error'})
        for group in ('functions', 'types'):
            for name in activation[group]:
                changed = copy.deepcopy(value['component'])
                item = next(item for item in changed['interfaces'] if item['name'] == 'activation')
                del item[group][name]
                with self.subTest(group=group, name=name):
                    self.assertFalse(self.matches(value, changed))
        for change in ('async-kind', 'parameter', 'token', 'extra-function', 'extra-type'):
            changed = copy.deepcopy(value['component'])
            item = next(item for item in changed['interfaces'] if item['name'] == 'activation')
            if change == 'async-kind':
                item['functions']['timer-next']['kind'] = 'freestanding'
            elif change == 'parameter':
                item['functions']['register']['params'][0]['type'] = 'u32'
            elif change == 'token':
                changed['types'][item['types']['token']]['kind']['record']['fields'][0]['type'] = 'u32'
            elif change == 'extra-function':
                item['functions']['extra'] = dict(item['functions']['close'], name='extra')
            else:
                item['types']['extra'] = item['types']['token']
            with self.subTest(change=change):
                self.assertFalse(self.matches(value, changed))

    def test_private_pruning_never_ignores_http_ownership_clock_export_or_extra_import(self):
        value = self.observed()
        for change in ('http-kind', 'ownership', 'clock', 'export', 'extra-import'):
            changed = copy.deepcopy(value['component'])
            if change == 'http-kind':
                item = next(item for item in changed['interfaces'] if item['name'] == 'streaming')
                item['functions']['open']['kind'] = 'freestanding'
            elif change == 'ownership':
                item = next(item for item in changed['types'] if isinstance(item['kind'], dict)
                    and 'handle' in item['kind'] and 'borrow' in item['kind']['handle'])
                item['kind']['handle'] = {'own': item['kind']['handle']['borrow']}
            elif change == 'clock':
                item = next(item for item in changed['interfaces'] if item['name'] == 'monotonic')
                item['functions']['now-nanos']['result'] = 'u32'
            elif change == 'export':
                item = next(item for item in changed['interfaces'] if item['name'] == 'api')
                item['functions']['run']['result'] = 'u32'
            else:
                changed['worlds'][0]['imports']['unexpected'] = {'function': {
                    'name': 'unexpected', 'kind': 'freestanding', 'params': [], 'result': None}}
            with self.subTest(change=change):
                self.assertFalse(self.matches(value, changed))


class TypeScriptAbortSourceTests(unittest.TestCase):
    def test_pinned_timeout_conversion_precedes_signal_graph_allocation(self):
        from tools.typescript_guest.abort_engine import derive_abort_timeout
        raw = (FIXTURES/'original-abort-signal.cpp').read_bytes()
        after, receipt = derive_abort_timeout(raw)
        start = after.index(b'JSObject *AbortSignal::create_with_timeout(')
        end = after.index(b'// https://dom.spec.whatwg.org/#dom-abortsignal-any', start)
        body = after[start:end]
        self.assertLess(body.index(b'timeout_nanoseconds('), body.index(b'create(cx)'))
        self.assertLess(body.index(b'timeout_nanoseconds('), body.index(b'start_timeout_nanoseconds('))
        self.assertNotIn(b'JS::ToNumber(cx, timeout, &ms)', body)
        self.assertNotIn(b'timers::set_timeout(', body)
        self.assertFalse(receipt['supportedAsyncProfile'])
        self.assertFalse(receipt['signedLSFComponentQualified'])

    def test_pinned_abort_unchanged_methods_and_reviewed_failure_transactions(self):
        from tools.typescript_guest.abort_engine import derive_abort_timeout
        raw = (FIXTURES/'original-abort-signal.cpp').read_bytes()
        after, _ = derive_abort_timeout(raw)
        # Preserve untouched public setup/trace methods, not the historical
        # early-return and incremental-publication bugs being corrected.
        constructor = b'bool AbortSignal::constructor('
        self.assertEqual(raw[raw.index(constructor):], after[after.index(constructor):])
        begin = b'bool AbortSignal::set_reason('
        end = b'JSObject *AbortSignal::create_with_timeout('
        original = raw[raw.index(begin):raw.index(end)]
        changed = after[after.index(begin):after.index(end)]
        changed = changed.replace(b'create_abort_exception(cx, "AbortError")',
                                  b'dom_exception::DOMException::create(cx, "AbortError", "AbortError")')
        changed = changed.replace(
            b'  SetReservedSlot(self, std::to_underlying(Slots::OnAbortListener), JS::NullValue());\n', b'')
        self.assertEqual(changed, original)
        steps = after[after.index(b'bool AbortSignal::run_abort_steps('):after.index(begin)]
        self.assertIn(b'if (JS_IsExceptionPending(cx)) return false;', steps)
        self.assertLess(steps.index(b'RootedValue event_val(cx)'), steps.index(b'Maybe<JS::AutoSaveExceptionState>'))
        self.assertIn(b'if (first_failure) first_failure->drop();', steps)
        self.assertIn(b'first_failure->restore(); return false;', steps)
        self.assertNotIn(b'algorithms->clear()', steps)  # failed accepted work remains owned
        self.assertLess(steps.index(b'algorithms->erase('), steps.index(b'event = Event::create('))
        graph = after[after.index(b'JSObject *AbortSignal::create_with_signals('):after.index(constructor)]
        self.assertLess(graph.index(b'links.reserve('), graph.index(b'infallibleAppend(self.get())'))
        self.assertNotIn(b'their_signals->insert(self)', graph)
        self.assertIn(b'create_abort_exception(cx, "TimeoutError")', after)

    def test_pinned_abort_source_change_is_rejected_before_derivation(self):
        from tools.typescript_guest.abort_engine import derive_abort_timeout
        raw = (FIXTURES/'original-abort-signal.cpp').read_bytes()
        with self.assertRaisesRegex(ValueError, 'unreviewed-original-AbortSignal-source'):
            derive_abort_timeout(raw+b'changed')

    def test_undefined_root_reason_failure_precedes_its_direct_slot_write(self):
        from tools.typescript_guest.abort_engine import derive_abort_timeout
        raw = (FIXTURES/'original-abort-signal.cpp').read_bytes()
        after, receipt = derive_abort_timeout(raw)
        start = after.index(b'bool AbortSignal::set_reason(')
        end = after.index(b'JSObject *AbortSignal::create(', start)
        body = after[start:end]
        allocation = body.index(b'create_abort_exception(cx, "AbortError")')
        failure = body.index(b'if (!exception) {\n      return false;\n    }', allocation)
        slot = body.index(b'SetReservedSlot(self, std::to_underlying(Slots::Reason)', failure)
        self.assertLess(allocation, failure)
        self.assertLess(failure, slot)
        self.assertEqual(receipt['rootReasonAllocationFailure'], 'return-before-direct-reason-slot-write')
        self.assertEqual(receipt['dependentAbortAndReasonAllocationFailures'], 'not-qualified')

    def test_abort_recipe_and_native_sources_are_closed_compiler_inputs(self):
        from tools.typescript_guest.activation_engine import NATIVE_SOURCES, PREIMAGES, engine_input_paths
        from tools.typescript_guest.build import RECIPE
        self.assertIn('native_timeout.h', NATIVE_SOURCES)
        self.assertEqual(PREIMAGES['StarlingMonkey/builtins/web/abort/abort-signal.cpp'],
            hashlib.sha256((FIXTURES/'original-abort-signal.cpp').read_bytes()).hexdigest())
        self.assertIn('tools/typescript_guest/abort_engine.py', RECIPE)
        self.assertEqual(set(engine_input_paths()),
            {'sdk/typescript-guest/activation/'+name for name in NATIVE_SOURCES} |
            {'tools/typescript_guest/'+name for name in (
                'activation_engine.py', 'promise_engine.py', 'timer_engine.py', 'abort_engine.py', 'event_engine.py')})
        for name in NATIVE_SOURCES:
            self.assertIn('sdk/typescript-guest/activation/'+name, RECIPE)

    def test_unrepresentable_timeout_is_explicit_and_never_promotes_qualification(self):
        from tools.typescript_guest.abort_engine import derive_abort_timeout
        _, receipt = derive_abort_timeout((FIXTURES/'original-abort-signal.cpp').read_bytes())
        self.assertEqual(receipt['maximumRepresentableMilliseconds'], (2**64-1)//1000000)
        self.assertEqual(receipt['unrepresentableNanoseconds'], 'explicit-profile-TypeError')
        self.assertEqual(receipt['fractionalMilliseconds'], 'truncate-toward-zero-after-ToNumber')
        self.assertFalse(receipt['supportedAsyncProfile'])
        self.assertFalse(receipt['signedLSFComponentQualified'])


class TypeScriptClockCompiledGraphTests(unittest.TestCase):
    def observed(self):
        path = ROOT/'tools/tests/fixtures/typescript_clock_profile/clock-component.json'
        value = json.loads(path.read_bytes())
        self.assertEqual(value['parser'], 'wasm-tools1.256.0')
        from tools.typescript_guest.activation_engine import engine_input_paths
        rows = value['engineInput']['sdkInputs']
        self.assertEqual([row['path'] for row in rows], sorted(engine_input_paths(runtime.CLOCK_PROFILE)))
        for row in rows:
            source_path = ROOT/row['path']
            raw = source_path.read_bytes()
            self.assertEqual(len(raw), row['size'])
            self.assertEqual(runtime.digest(raw), row['digest'])
        return value

    def matches(self, value, **options):
        arguments = {'profile': runtime.CLOCK_PROFILE, 'engine_input': value['engineInput'],
                     'source_splicer_digest': value['sourceSplicerInputDigest']}
        arguments.update(options)
        return runtime.compiled_world_matches(value['selected'], value['component'],
                                              value['selectedWorld'], **arguments)

    def test_actual_clock_component_accepts_only_exact_reviewed_envelope_and_readiness_pruning(self):
        value = self.observed(); original = copy.deepcopy(value)
        self.assertNotEqual(runtime.public_graph(value['selected'], value['selectedWorld']),
                            runtime.public_component_graph(value['component']))
        self.assertTrue(self.matches(value))
        self.assertEqual(value, original)
        for options in ({'profile': runtime.ASYNC_PROFILE}, {'profile': runtime.IMPORT_PROFILE},
                        {'engine_input': None}, {'source_splicer_digest': None},
                        {'source_splicer_digest': runtime.digest(b'other source')}):
            with self.subTest(options=options): self.assertFalse(self.matches(value, **options))

    def test_clock_pruning_refuses_any_engine_receipt_change_including_core_source_and_version(self):
        value = self.observed()
        for field, replacement in (('coreDigest', runtime.digest(b'different core')), ('coreBytes', value['engineInput']['coreBytes'] + 1),
                ('schemaVersion', runtime.IMPORT_ENGINE_SCHEMA), ('profile', runtime.IMPORT_PROFILE),
                ('upstream', {}), ('sdkInputs', []), ('qualification', 'passed'),
                ('sourceDerivationDigest', runtime.digest(b'different source')),
                ('buildReceiptDigest', runtime.digest(b'different build')),
                ('runtimeWitDigest', runtime.digest(b'different WIT'))):
            with self.subTest(field=field):
                self.assertFalse(self.matches(value, engine_input=dict(value['engineInput'], **{field: replacement})))

    def test_clock_pruning_preserves_all_eight_functions_three_types_clocks_exports_and_omitted_ABI(self):
        value = self.observed()
        item = next(item for item in value['component']['interfaces'] if item['name'] == 'activation')
        self.assertEqual(set(item['functions']), {'register', 'park', 'wake', 'settle', 'close',
                                                'timer-start', 'timer-next', 'timer-stop'})
        self.assertEqual(set(item['types']), {'owner-kind', 'token', 'error'})
        for group in ('functions', 'types'):
            for name in item[group]:
                changed = copy.deepcopy(value)
                activation = next(row for row in changed['component']['interfaces'] if row['name'] == 'activation')
                del activation[group][name]
                with self.subTest(group=group, name=name): self.assertFalse(self.matches(changed))
        for change in ('async-kind', 'clock', 'export', 'omitted-legacy-method', 'extra-import'):
            changed = copy.deepcopy(value)
            graph = changed['component']
            if change == 'async-kind':
                next(row for row in graph['interfaces'] if row['name'] == 'activation')['functions']['timer-next']['kind'] = 'freestanding'
            elif change == 'clock':
                next(row for row in graph['interfaces'] if row['name'] == 'wall')['functions']['now-unix-millis']['result'] = 'u32'
            elif change == 'export':
                next(row for row in graph['interfaces'] if row['name'] == 'api')['functions']['greet']['result'] = 'u32'
            elif change == 'omitted-legacy-method':
                next(row for row in changed['selected']['interfaces'] if row['name'] == 'activation')['functions']['observe']['result'] = 'u32'
            else:
                package = next(row['package'] for row in graph['interfaces'] if row['name'] == 'wall')
                graph['interfaces'].append({'name': 'extra', 'package': package, 'types': {}, 'functions': {}})
                graph['worlds'][0]['imports']['extra'] = {'interface': {'id': len(graph['interfaces'])-1}}
            with self.subTest(change=change): self.assertFalse(self.matches(changed))


if __name__ == '__main__':
    unittest.main()
