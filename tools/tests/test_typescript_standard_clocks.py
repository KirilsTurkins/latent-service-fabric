"""Application clock guards; actual signed engine qualification is separate."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ApplicationClockTests(unittest.TestCase):
    def test_callback_timers_refresh_discards_old_turns_and_preserves_receiver(self):
        source = (ROOT / 'tools/typescript_guest/node_timers.mjs').as_uri()
        script = """
import assert from 'node:assert/strict';
let id = 0, refuse = false;
const pending = new Map(), values = [];
globalThis.__lsfSnapshotActive = true;
globalThis.setInterval = globalThis.setTimeout = (fn, ms) => {
  if (refuse) throw new RangeError('timer-capacity');
  assert.equal(ms, 1);
  pending.set(++id, fn);
  return id;
};
globalThis.clearTimeout = globalThis.clearInterval = key => assert.ok(pending.delete(key));
const timers = await import(SOURCE);
assert.throws(() => timers.setTimeout(() => {}), /snapshot/);
globalThis.__lsfSnapshotActive = false;
const handle = timers.setTimeout(function (value) {
  assert.equal(this, handle);
  values.push(value);
  if (values.length === 1) this.refresh();
}, 0, 42);
const stale = pending.get(1);
assert.equal(handle.refresh(), handle);
stale();
assert.equal(values.length, 0);
for (const key of [2,3]) {
  const fire = pending.get(key);
  pending.delete(key);
  fire();
  fire();
}
assert.deepEqual(values, [42,42]);
assert.equal(pending.size, 0);
assert.throws(() => handle.unref(), {code:'ERR_LSF_UNSUPPORTED'});
timers.clearInterval(handle);
handle.refresh();
assert.equal(pending.size, 0);
const recurring = timers.setInterval(function () { timers.clearTimeout(this); });
pending.get(4)();
assert.equal(pending.size, 0);
const retry = timers.setInterval(() => {}, 1);
refuse = true;
assert.throws(() => retry.refresh(), /capacity/);
assert.equal(pending.size, 0);
refuse = false;
retry.refresh().close().close();
assert.equal(pending.size, 0);
""".replace('SOURCE', json.dumps(source))
        subprocess.run(['node', '--input-type=module'], input=script, text=True, check=True, timeout=15)

    def test_promise_timers_release_on_abort_loop_exit_and_bounded_backlog(self):
        source = (ROOT / 'tools/typescript_guest/node_timer_promises.mjs').as_uri()
        script = """
import assert from 'node:assert/strict';
let tick, active = 0;
globalThis.__lsfSnapshotActive = true;
globalThis.setInterval = fn => { tick = fn; ++active; return 0; };
globalThis.clearInterval = id => { assert.equal(id, 0); --active; };
const {setTimeout: delay, setInterval: repeat, setImmediate: later, scheduler} = await import(SOURCE);
await assert.rejects(delay(1), /snapshot/);
globalThis.__lsfSnapshotActive = false;
await assert.rejects(later(3, {ref:false}), /ref-required/);
await assert.rejects(delay(1, null, {signal:{}}), /AbortSignal/);
const controller = new AbortController();
const reason = {why:'cancel'};
const options = {signal: controller.signal};
const call = delay(50000, null, options);
const interval = repeat(10, 4, options);
assert.equal(active, 0);
const read = interval.next();
await assert.rejects(interval.next(), /read-pending/);
controller.abort(reason);
for (const promise of [call, read, later(3, options), scheduler.wait(1, options)])
  await assert.rejects(promise, error => error.name === 'AbortError' && error.code === 'ABORT_ERR' && error.cause === reason);
assert.equal(active, 0);
assert.equal((await interval.next()).done, true);
const sequence = repeat(1, 42);
const first = sequence.next();
tick();
assert.deepEqual(await first, {done:false, value:42});
for (let n=0; n<64; n++) tick();
assert.equal(active, 1);
tick();
assert.equal(active, 0);
await assert.rejects(sequence.next(), /backlog-limit/);
const last = repeat(1, 3);
const pending = last.next();
await last.return();
assert.equal((await pending).done, true);
assert.equal(active, 0);
await scheduler.yield();
assert.equal(await delay(1, 42), 42);
""".replace('SOURCE', json.dumps(source))
        subprocess.run(['node', '--input-type=module'], input=script, text=True, check=True, timeout=15)

    def test_immediates_keep_fifo_across_reordered_turns_and_timer_refusals(self):
        source = (ROOT / 'tools/typescript_guest/node_immediate.mjs').as_uri()
        script = 'import {installImmediates} from ' + json.dumps(source) + ';\n' + """
import assert from 'node:assert/strict';
let snapshot = true, refuse = false, serial = 0;
const timers = new Map(), order = [];
const target = {
  setTimeout(callback, ms, arg) {
    if (refuse) throw new RangeError('timer-capacity');
    assert.equal(ms, 0);
    timers.set(++serial, () => callback(arg));
    return serial;
  },
  clearTimeout(id) { assert(timers.delete(id)); }
};
installImmediates(() => snapshot, target);
const {setImmediate: enqueue, clearImmediate: cancel} = target;
assert.throws(() => enqueue(() => {}), /snapshot/);
snapshot = false;
assert.throws(() => enqueue(0), {code: 'ERR_INVALID_ARG_TYPE'});
const first = enqueue(function(n) {
  assert.equal(this, first);
  assert.equal(first.hasRef(), false);
  order.push(n);
  Promise.resolve().then(() => order.push('microtask'));
  enqueue(() => order.push('nested'));
}, 42);
const second = enqueue(() => order.push('second'));
const third = enqueue(() => assert.fail('cancelled callback'));
assert.equal(first.ref(), first);
assert.throws(() => first.unref(), {code: 'ERR_LSF_UNSUPPORTED'});
cancel(1);
cancel({});
const dispatch = id => { const turn = timers.get(id); timers.delete(id); turn(); };
dispatch(3);
await Promise.resolve();
cancel(third);
cancel(third);
assert.deepEqual([...timers.keys()], [2, 4]);
dispatch(4);
dispatch(2);
assert.deepEqual(order, [42, 'microtask', 'second', 'nested']);
assert.equal(second.hasRef(), false);
refuse = true;
assert.throws(() => enqueue(() => {}), /timer-capacity/);
refuse = false;
assert.throws(() => enqueue(() => {}, ...Array(17)), /immediate-limit/);
const held = Array.from({length:64}, () => enqueue(() => assert.fail()));
assert.throws(() => enqueue(() => {}), /immediate-limit/);
held.forEach(cancel);
assert.equal(timers.size, 0);
enqueue(() => { throw new Error('ordinary-callback-error'); });
assert.throws(() => dispatch(serial), /ordinary-callback-error/);
"""
        subprocess.run(['node', '--input-type=module'], input=script, text=True, check=True, timeout=15)

    def test_isolated_compiler_stages_exact_clock_source_and_real_bundle_can_read_it(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from tools.typescript_guest.compiler import Compiler
        old = os.environ.get('LSF_CLOCK_TEST_COMPILER')
        if old:
            import importlib.util
            spec = importlib.util.spec_from_file_location('clock_compiler_preimage_control', old)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            Compiler = module.Compiler
        def command(stage, *_arguments):
            if stage == 'node-version': return b'v24.19.0' if old else b'v24.22.3'
            if stage == 'wasm-tools-version': return b'wasm-tools 1.254.0' if old else b'wasm-tools 1.256.0'
            self.assertEqual(stage, 'prepare-compiler-adapter')
            return b''
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); tools = root/'tools'; tools.mkdir()
            package = b'{"dependencies":{}}'; (tools/'package.json').write_bytes(package)
            isolated = root/'isolated'; isolated.mkdir()
            commands = SimpleNamespace(environment={'PATH': os.environ['PATH']}, run=command)
            # Only external adapter preparation and namespace installation are
            # mocked. The constructor must copy its actual recipe and Node reads it.
            with patch('tools.captured_compiler_isolation.Isolation'):
                compiler = Compiler(tools, commands, {'package.json': package}, isolated_workspace=isolated)
            self.assertEqual((compiler.recipe/'clock_app.mjs').read_bytes(),
                             (ROOT/'tools/typescript_guest/clock_app.mjs').read_bytes())
            stub = root/'esbuild.mjs'
            stub.write_bytes(b"export async function build(o){const text=o.banner.js+o.footer.js;return {metafile:{inputs:{},outputs:{[o.outfile]:{bytes:text.length}}},outputFiles:[{path:o.outfile,text,contents:new TextEncoder().encode(text)}]};}")
            imports = root/'imports.json'; imports.write_bytes(b'[]')
            configuration = root/'configuration.json'; configuration.write_bytes(b'{}')
            source = root/'main.js'; source.write_bytes(b'export const answer=42;\n')
            result = subprocess.run([shutil.which('node'), str(compiler.recipe/'bundle.mjs'), str(stub),
                str(root), str(source), str(root/'application.mjs'), str(imports), str(configuration)],
                capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8'))

    def test_selected_bundle_uses_verified_native_clocks_without_application_JS_imports(self):
        from tools.typescript_guest.compiler import native_clock_configuration
        from tools.typescript_guest.runtime_profile import CLOCK_PROFILES, SELECTED_WORLD
        fixture = ROOT/'tools/tests/fixtures/typescript_clock_profile/selected-graph.json'
        graph = json.loads(fixture.read_bytes())['graph']
        node = shutil.which('node'); self.assertIsNotNone(node)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stub = root/'esbuild.mjs'
            stub.write_bytes(b"export async function build(o){const text=o.banner.js+o.footer.js;return {metafile:{inputs:{},outputs:{[o.outfile]:{bytes:text.length}}},outputFiles:[{path:o.outfile,text,contents:new TextEncoder().encode(text)}]};}")
            imports = root/'imports.json'; imports.write_bytes(b'[]')
            source = root/'main.js'; source.write_bytes(b'export const answer=42;\n')
            for profile in CLOCK_PROFILES:
                configuration = native_clock_configuration({'runtimeProfile': profile}, profile, graph, SELECTED_WORLD)
                self.assertEqual(configuration['nativeClockInterfaces'],
                    ['latent:clock/monotonic@0.1.0', 'latent:clock/wall@0.1.0'])
                for index, changed in enumerate((None, [], configuration['nativeClockInterfaces'][:1],
                                                 configuration['nativeClockInterfaces']*2)):
                    with self.subTest(profile=profile, interfaces=changed):
                        value = configuration if changed is None else {**configuration, 'nativeClockInterfaces': changed}
                        path = root/'configuration.json'; path.write_bytes(json.dumps(value).encode())
                        output = root/f'application-{profile}-{index}.mjs'
                        script = os.environ.get('LSF_CLOCK_TEST_BUNDLE', str(ROOT/'tools/typescript_guest/bundle.mjs'))
                        built = subprocess.run([node, script, str(stub), str(root), str(source), str(output),
                            str(imports), str(path)], capture_output=True, text=True, timeout=10)
                        self.assertEqual(built.returncode == 0, changed is None, built.stderr)
                        if changed is None:
                            metadata = json.loads(output.with_suffix('.mjs.inputs.json').read_bytes())
                            self.assertEqual(metadata['standardClockProfile'], 'lsf-standard-clock-native-v1')

    def test_native_clock_selection_cannot_be_supplied_by_capture_or_omit_a_verified_interface(self):
        from tools.typescript_guest.compiler import native_clock_configuration
        from tools.typescript_guest.runtime_profile import CLOCK_PROFILE, SELECTED_WORLD, SYNC_PROFILE
        fixture = ROOT/'tools/tests/fixtures/typescript_clock_profile'
        selected = json.loads((fixture/'selected-graph.json').read_bytes())['graph']
        original = json.loads((fixture/'original-graph.json').read_bytes())['graph']
        for field in ('standardClockProfile', 'standardClockBackendDigest', 'nativeClockInterfaces'):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'cannot-override'):
                native_clock_configuration({field: []}, CLOCK_PROFILE, selected, SELECTED_WORLD)
        with self.assertRaisesRegex(ValueError, 'requires-verified-native'):
            native_clock_configuration({}, CLOCK_PROFILE, original, 'tests:typescript-async/capsule@1.0.0')
        self.assertEqual(native_clock_configuration({}, SYNC_PROFILE, original,
            'tests:typescript-async/capsule@1.0.0'), {'nativeClockInterfaces': []})

    def javascript(self, body):
        node = shutil.which('node')
        self.assertIsNotNone(node, 'Node is required for actual clock guard controls')
        prefix = "import assert from 'node:assert/strict';import vm from 'node:vm';\n"
        prefix += 'import {installApplicationClocks} from '+json.dumps(
            (ROOT/'tools/typescript_guest/clock_app.mjs').as_uri())+';\n'
        prefix += "const context=vm.createContext({performance:{}});const target=vm.runInContext('globalThis',context);\n"
        result = subprocess.run([node, '--input-type=module', '-e', prefix+body],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_default_reads_refuse_but_explicit_date_arguments_and_statics_remain_deterministic(self):
        self.javascript(r"""
const compilerDate=Date;installApplicationClocks(false,()=>false,target);
for(const call of [()=>target.Date.now(),()=>target.Date(),()=>target.Date('literal'),
 ()=>new target.Date(),()=>target.performance.now(),()=>target.performance.timeOrigin])
 assert.throws(call,/unsupported:standard-clock-without-approved-profile/);
assert.equal(new target.Date(0).toISOString(),'1970-01-01T00:00:00.000Z');
assert.equal(new target.Date(null).valueOf(),0);
assert.ok(Number.isNaN(new target.Date(undefined).valueOf()));
assert.equal(target.Date.parse('1970-01-01T00:00:00.000Z'),0);
assert.equal(target.Date.UTC(1970,0,1),0);
class Derived extends target.Date{};const derived=new Derived(0);
assert.ok(derived instanceof Derived);assert.ok(derived instanceof target.Date);
assert.equal(new target.Date(0).constructor,target.Date);assert.equal(Date,compilerDate);
assert.equal(target.Date.now,target.Date.now);
""")

    def test_selected_backend_is_lazy_and_snapshot_reads_never_reach_it(self):
        self.javascript(r"""
let wallCalls=0,monoCalls=0,originCalls=0,snapshot=true;
target.__lsfSelectedClockBridge={wall(){wallCalls++;return 1234567890123;},
 now(){monoCalls++;return 1.25;},origin(){originCalls++;return 1234567890123;}};
vm.runInContext(SOURCE,context);installApplicationClocks(true,()=>snapshot,target);
assert.deepEqual([wallCalls,monoCalls,originCalls],[0,0,0]);
for(const call of [()=>target.Date.now(),()=>target.Date(),()=>target.Date('literal'),
 ()=>new target.Date(),()=>target.performance.now(),()=>target.performance.timeOrigin])
 assert.throws(call,/snapshot-time-clock-observation-unsupported/);
assert.equal(new target.Date(0).valueOf(),0);assert.deepEqual([wallCalls,monoCalls,originCalls],[0,0,0]);
snapshot=false;assert.equal(target.Date.now(),1234567890123);
assert.equal(new target.Date().valueOf(),1234567890123);assert.equal(typeof target.Date('ignored'),'string');
assert.equal(target.performance.now(),1.25);assert.equal(target.performance.timeOrigin,1234567890123);
assert.deepEqual([wallCalls,monoCalls,originCalls],[3,1,1]);
""".replace('SOURCE', json.dumps((ROOT/'sdk/typescript-guest/activation/clock_globals.js').read_bytes().decode())))

    def test_date_now_descriptor_obeys_the_selected_and_unselected_clock_guards(self):
        self.javascript(r"""
let wallCalls=0,snapshot=true;
target.__lsfSelectedClockBridge={wall(){wallCalls++;return 123;},now(){return 1;},origin(){return 0;}};
vm.runInContext(SOURCE,context);installApplicationClocks(true,()=>snapshot,target);
const descriptor=Object.getOwnPropertyDescriptor(target.Date,'now');
assert.strictEqual(descriptor.value,target.Date.now);
assert.throws(()=>descriptor.value(),/snapshot-time-clock-observation-unsupported/);
assert.equal(wallCalls,0);
snapshot=false;assert.equal(descriptor.value(),123);assert.equal(wallCalls,1);

const otherContext=vm.createContext({performance:{}});
const other=vm.runInContext('globalThis',otherContext);
let unsupportedCalls=0;other.Date.now=()=>{unsupportedCalls++;return 456;};
installApplicationClocks(false,()=>false,other);
const unsupported=Object.getOwnPropertyDescriptor(other.Date,'now').value;
assert.strictEqual(unsupported,other.Date.now);
assert.throws(()=>unsupported(),/unsupported:standard-clock-without-approved-profile/);
assert.equal(unsupportedCalls,0);
""".replace('SOURCE', json.dumps((ROOT/'sdk/typescript-guest/activation/clock_globals.js').read_bytes().decode())))

    def test_date_now_reassignment_and_freezing_match_a_standard_date(self):
        self.javascript(r"""
const referenceContext=vm.createContext({});
const reference=vm.runInContext('globalThis',referenceContext);
const replacement=()=>42;
reference.Date.now=replacement;
assert.strictEqual(reference.Date.now,replacement);
Object.freeze(reference.Date);
assert.equal(reference.Date.now(),42);

installApplicationClocks(false,()=>false,target);
target.Date.now=replacement;
assert.strictEqual(target.Date.now,replacement);
Object.freeze(target.Date);
assert.equal(target.Date.now(),42);

const frozenContext=vm.createContext({performance:{}});
const frozen=vm.runInContext('globalThis',frozenContext);
installApplicationClocks(false,()=>false,frozen);
Object.freeze(frozen.Date);
assert.throws(()=>frozen.Date.now(),/unsupported:standard-clock-without-approved-profile/);
""")

    def test_date_clock_installation_and_mutation_stay_in_each_fresh_realm(self):
        self.javascript(r"""
const secondContext=vm.createContext({performance:{}});
const second=vm.runInContext('globalThis',secondContext);
const secondDate=second.Date, secondNow=second.Date.now;
assert.notStrictEqual(target.Date,secondDate);
installApplicationClocks(false,()=>false,target);
assert.strictEqual(second.Date,secondDate);
assert.strictEqual(second.Date.now,secondNow);

let calls=0;
second.__lsfSelectedClockBridge={wall(){calls++;return 77;},now(){return 1;},origin(){return 0;}};
vm.runInContext(SOURCE,secondContext);installApplicationClocks(true,()=>false,second);
target.Date.now=()=>42;Object.freeze(target.Date);
assert.equal(target.Date.now(),42);
assert.equal(second.Date.now(),77);assert.equal(calls,1);
""".replace('SOURCE', json.dumps((ROOT/'sdk/typescript-guest/activation/clock_globals.js').read_bytes().decode())))

    def test_backend_error_identity_and_full_millisecond_value_are_preserved_without_retry(self):
        self.javascript(r"""
let calls=0,fail=false;const failure={kind:'closed-known-provider-failure'};
target.__lsfSelectedClockBridge={wall(){calls++;if(fail)throw failure;return 8640000000000000;},
 now(){if(fail)throw failure;return 0;},origin(){if(fail)throw failure;return 8640000000000000;}};
vm.runInContext(SOURCE,context);installApplicationClocks(true,()=>false,target);
assert.equal(target.Date.now(),8640000000000000);assert.equal(calls,1);fail=true;
assert.throws(target.Date.now,error=>error===failure);assert.equal(calls,2);
assert.throws(()=>target.performance.now(),error=>error===failure);
assert.throws(()=>target.performance.timeOrigin,error=>error===failure);
""".replace('SOURCE', json.dumps((ROOT/'sdk/typescript-guest/activation/clock_globals.js').read_bytes().decode())))

    def test_unknown_installation_or_backend_shape_fails_before_a_clock_read(self):
        self.javascript(r"""
for(const selected of [null,undefined,'yes',1,{}])
 assert.throws(()=>installApplicationClocks(selected,()=>false,target),TypeError);
assert.throws(()=>installApplicationClocks(false,null,target),TypeError);
assert.throws(()=>installApplicationClocks(true,()=>false,target),/backend-shape/);
""")

    def test_actual_bundle_replaces_frozen_default_clock_success_and_blocks_snapshot_reads(self):
        # A tiny transport stand-in emits the actual maintained banner/footer.
        # This exercises production source generation, not an esbuild/engine claim.
        node = shutil.which('node'); self.assertIsNotNone(node)
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            stub=root/'esbuild.mjs'
            stub.write_bytes(b"import {readFile} from 'node:fs/promises';export async function build(o){const source=await readFile(o.entryPoints[0],'utf8');const text=o.banner.js+source+o.footer.js+'\\n';return {metafile:{inputs:{'main.js':{}},outputs:{[o.outfile]:{bytes:text.length}}},outputFiles:[{path:o.outfile,text,contents:new TextEncoder().encode(text)}]};}")
            imports=root/'imports.json';imports.write_bytes(b'[]')
            configuration=root/'configuration.json';configuration.write_bytes(b'{}')
            for early in (False,True):
                with self.subTest(snapshot=early):
                    source=root/'main.js'
                    source.write_bytes(b'export const value=Date.now();\n' if early else
                        b'export function value(){return Date.now();}\nexport const literal=new Date(0).valueOf();\n')
                    output=root/('early.mjs' if early else 'ordinary.mjs')
                    script=os.environ.get('LSF_CLOCK_TEST_BUNDLE',str(ROOT/'tools/typescript_guest/bundle.mjs'))
                    built=subprocess.run([node,script,str(stub),str(root),str(source),str(output),
                        str(imports),str(configuration)],capture_output=True,text=True,timeout=10)
                    self.assertEqual(built.returncode,0,built.stderr)
                    check=("await assert.rejects(import(url),/snapshot-time-clock-observation-unsupported/);" if early else
                        "const m=await import(url);assert.equal(m.literal,0);assert.throws(m.value,/unsupported:standard-clock-without-approved-profile/);")
                    evaluated=subprocess.run([node,'--input-type=module','-e',
                        "import assert from 'node:assert/strict';Date.now=()=>0;const url="+json.dumps(output.as_uri())+';'+check],
                        capture_output=True,text=True,timeout=10)
                    self.assertEqual(evaluated.returncode,0,evaluated.stderr)


if __name__ == '__main__': unittest.main()
