"""Host source/protocol controls, never native owner or signed Socket evidence."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from tools.typescript_guest import net_profile

ROOT = Path(__file__).resolve().parents[2]


class TypeScriptNodeNet(unittest.TestCase):
    def javascript(self, body, *, parser=False):
        node = shutil.which('node')
        if not node:
            self.skipTest('Node required for host-only Socket controls')
        code = "import assert from 'node:assert/strict';import vm from 'node:vm';import {readFile} from 'node:fs/promises';import {createHash} from 'node:crypto';\n"
        for names, path in (
            ('createNodeNetModule', net_profile.BACKEND),
            ('createNodeNetTransport', net_profile.TRANSPORT),
            ('nodeNetBindings,NET_PROFILE,NET_PRIVATE', net_profile.BINDINGS),
            ('Buffer', 'tools/typescript_guest/node_buffer.mjs')):
            code += f'import {{{names}}} from {json.dumps((ROOT/path).as_uri())};\n'
        if parser:
            frontend = os.environ.get('LSF_TYPESCRIPT_FRONTEND')
            selected = os.environ.get('LSF_TYPESCRIPT_ACORN') or (
                str(Path(frontend)/'node_modules/acorn/dist/acorn.mjs') if frontend else None)
            if selected:
                code += f'import {{parse}} from {json.dumps(Path(selected).as_uri())};\n'
            else:
                # Mechanism fallback only. Production and owning qualification
                # require the normal pinned compiler parser, without fallback.
                code += "const {parse}=(()=>{const scope={};vm.runInNewContext(process.binding('natives')['internal/deps/acorn/acorn/dist/acorn'],scope);return scope.acorn;})();\n"
            code += self.captured_source()
        code += """
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject}};
const turn=()=>new Promise(resolve=>setTimeout(resolve,0));
const target=()=>({Promise,Error,Uint8Array,queueMicrotask,setTimeout,clearTimeout});
const settled=value=>({promise:Promise.resolve(value),borrowReleased:Promise.resolve(),cancel(){return Promise.resolve()}});
// Host-control convenience only; production Socket uses fixed callbacks, not
// these Promise adapters around the private stop/close protocol.
const stopped=(transport,token)=>new Promise((yes,no)=>transport.stop(token,result=>result.failed?no(result.fault):yes()));
const consumed=(transport,token)=>new Promise((yes,no)=>transport.close(token,result=>result.borrowFailed?no(result.borrowFault):result.logicalFailed?no(result.logicalFault):yes()));
function fixture(overrides={}) {
 const calls=[],connection={},t=target();let drops=0;
 const native={connect:()=>{calls.push('connect');return settled(connection)},
 read:()=>settled(undefined),write:(_,bytes)=>settled(bytes.length),ready:()=>settled({writable:true}),
 chunkBytes:()=>settled(new Uint8Array([65,66])),shutdown:()=>{calls.push('shutdown');return settled({})},
 close:()=>{calls.push('close');return settled({})},...overrides};
 const transport=createNodeNetTransport(native,t,()=>({}));
 const net=createNodeNetModule(transport,Buffer,()=>false,t);
 const chunk={[Symbol.dispose](){++drops}};
 return {calls,connection,t,transport,net,chunk,get drops(){return drops}};
}
"""
        result = subprocess.run([node, '--input-type=module', '-e', code + body],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_graceful_destruction_flushes_corked_writes_and_listeners_in_stock_order(self):
        self.javascript("""
const real = await import('node:net');
const server = real.createServer({allowHalfOpen:true});
const peerBytes = deferred(); let accepts = 0;
server.on('connection', peer => {
  ++accepts; const chunks = [];
  peer.on('data', chunk => chunks.push(chunk));
  peer.on('error', peerBytes.reject);
  peer.on('end', () => { peerBytes.resolve(chunks.map(x => x.toString()).join('')); peer.end(); });
});
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
async function exercise(Socket, port) {
  const socket = new Socket({allowHalfOpen:true}), trace = [], closed = deferred();
  socket.on('error', closed.reject);
  socket.on('finish', () => trace.push('finish'));
  socket.on('close', hadError => { assert.equal(hadError, false); trace.push('close'); closed.resolve(); });
  socket.connect(port, '127.0.0.1'); socket.cork();
  for (const piece of ['first-', 'second'])
    socket.write(piece, err => { assert.ifError(err); trace.push(piece); });
  assert.equal(socket.destroySoon(), undefined);
  assert.equal(socket.destroySoon(), undefined);
  assert.equal(socket.writableEnded, true); assert.equal(socket.writableFinished, false);
  assert.equal(socket.writableCorked, 0); assert.equal(socket.destroyed, false);
  assert.equal(socket.listenerCount('finish'), 3);
  await closed.promise;
  assert.equal(socket.bytesWritten, 12); assert.equal(socket.writableFinished, true);
  assert.equal(socket.writableLength, 0); assert.equal(socket.listenerCount('finish'), 1);
  return trace;
}
try {
  const stock = await exercise(real.Socket, server.address().port);
  assert.equal(await peerBytes.promise, 'first-second'); assert.equal(accepts, 1);
  const bytes = []; const f = fixture({write(_, chunk) { bytes.push(...chunk); return settled(chunk.length); }});
  assert.deepEqual(await exercise(f.net.Socket, 2525), stock);
  assert.deepEqual(stock, ['first-', 'second', 'finish', 'close']);
  assert.equal(String.fromCharCode(...bytes), 'first-second');
  assert.deepEqual(f.calls, ['connect','shutdown','close']); f.transport.assertEmpty();
} finally { await new Promise(resolve => server.close(resolve)); }
""")

    def test_unconnected_graceful_finish_is_deferred_bounded_and_owns_no_transport(self):
        self.javascript("""
const real = await import('node:net');
async function exercise(Socket) {
  const socket = new Socket({allowHalfOpen:true}), trace = [], done = deferred();
  socket.on('error', done.reject);
  socket.on('finish', () => trace.push('finish')); socket.on('close', () => {trace.push('close'); done.resolve()});
  socket.end(value => {assert.ifError(value);trace.push('one')});
  socket.end(value => {assert.ifError(value);trace.push('two')});
  assert.equal(socket.writableFinished, false); assert.equal(socket.destroySoon(), undefined);
  await done.promise;
  assert.equal(socket.writableFinished, true); assert.equal(socket.bytesWritten, 0);
  return trace;
}
const f = fixture();
assert.deepEqual(await exercise(f.net.Socket), await exercise(real.Socket));
assert.deepEqual(f.calls, []); f.transport.assertEmpty();
async function premature(Socket) {
  const socket = new Socket(), trace = [], done = deferred();
  socket.once('error', value => trace.push('error:' + value.code)); socket.once('close', done.resolve);
  const observe = label => error => { trace.push(label + ':' + error.code); assert.equal(socket.destroyed, true); };
  assert.equal(socket.end('data', observe('first')), socket);
  assert.equal(socket.writable, false); assert.equal(socket.writableEnded, false);
  socket.end(observe('again')); await done.promise;
  assert.equal(socket.writableFinished, false); return trace;
}
assert.deepEqual(await premature(f.net.Socket), await premature(real.Socket));
assert.deepEqual(f.calls, []);
let called = 0; const sockets = Array.from({length:9}, () => new f.net.Socket());
for (const socket of sockets.slice(0, 8)) socket.end(() => ++called);
assert.throws(() => sockets[8].end(() => ++called), /RESOURCE_EXHAUSTED/);
assert.equal(sockets[8].writableEnded, false);
await turn(); assert.equal(called, 8);
sockets[8].end(() => ++called); await turn(); assert.equal(called, 9);
assert.deepEqual(f.calls, []); f.transport.assertEmpty();
""")

    def test_pipe_waits_for_each_pressured_writable_and_forwards_original_bytes(self):
        self.javascript("""
const {Writable} = await import('node:stream');
const {once} = await import('node:events');
let readCalls = 0;
const f = fixture({read() { return settled(++readCalls < 3 ? f.chunk : undefined); },
                   chunkBytes() { return settled(Uint8Array.of(64 + readCalls)); }});
const socket = new f.net.Socket();
const gates = [], holds = [], chunks = [[], []];
const sinks = chunks.map((received, index) => {
  const started = deferred(); gates.push(started.promise);
  return new Writable({highWaterMark:1, write(chunk, _encoding, done) {
    received.push(...chunk);
    if (received.length === 1) { holds[index] = done; started.resolve(); }
    else done();
  }});
});
const events = [], finished = sinks.map((sink, i) => {
  sink.on('pipe', source => { assert.equal(source, socket); events.push('pipe' + i); });
  sink.on('unpipe', source => { assert.equal(source, socket); events.push('unpipe' + i); });
  return once(sink, 'finish');
});
const closed = new Promise((ok, fail) => { socket.on('error', fail); socket.once('close', ok); });
for (const sink of sinks) assert.equal(socket.pipe(sink), sink);
socket.connect(2525, 'localhost');
await Promise.all(gates);
assert.equal(socket.isPaused(), true); assert.equal(readCalls, 1);
holds[0](); await turn(); assert.equal(socket.isPaused(), true); assert.equal(readCalls, 1);
holds[1]();
await Promise.all([...finished, closed]);
assert.deepEqual(chunks, [[65,66],[65,66]]); assert.equal(readCalls,3);
assert.equal(socket.bytesRead,2); assert.equal(f.drops,2);
assert.deepEqual(events,['pipe0','pipe1','unpipe0','unpipe1']);
assert.equal(socket.listenerCount('data'),0);
""")

    def test_unpipe_preserves_destination_identity_error_and_registration_limits(self):
        self.javascript("""
const {PassThrough} = await import('node:stream');
const f = fixture(), source = new f.net.Socket(), sink = new PassThrough();
const events = [];
sink.on('pipe', s => { assert.equal(s,source); events.push('pipe'); });
sink.on('unpipe', s => { assert.equal(s,source); events.push('unpipe'); });
source.pipe(sink); source.pipe(sink);
assert.equal(source.unpipe(sink),source); assert.equal(source.listenerCount('data'),1);
assert.equal(source.unpipe(),source); assert.equal(source.listenerCount('data'),0);
assert.deepEqual(events,['pipe','pipe','unpipe','unpipe']);
const first = new PassThrough(), failure = Error('write refused');
source.pipe(first); assert.throws(() => first.emit('error',failure), value => value === failure);
assert.equal(source.listenerCount('data'),0);
const second = new PassThrough(); let delivered = 0;
second.once('error', value => {
  assert.equal(value,failure); assert.equal(source.listenerCount('data'),0); ++delivered;
});
source.pipe(second); second.emit('error',failure); assert.equal(delivered,1);
for (let i=4; i<16; ++i) {source.pipe(sink);source.unpipe(sink);}
const another = new f.net.Socket(); let recorded = false;
assert.throws(() => another.pipe(new PassThrough().on('pipe',()=>{recorded=true;})),
              value => value.code === 'ERR_LSF_RESOURCE_EXHAUSTED');
assert.equal(recorded,false); assert.deepEqual(f.calls,[]);
const reentrant = fixture(), detached = new reentrant.net.Socket(), writable = new PassThrough();
Object.defineProperty(writable, 'writableNeedDrain', {get() { detached.unpipe(writable); return false; }});
assert.equal(detached.pipe(writable), writable);
assert.equal(detached.listenerCount('data'), 0); assert.equal(detached.isPaused(), true);
const g = fixture(), empty = new g.net.Socket(), opened = new PassThrough();
let detach = 0; opened.once('unpipe',() => { ++detach; });
empty.pipe(opened,{end:false});
const closed = new Promise((ok,fail) => { empty.on('error',fail);empty.once('close',ok); });
empty.connect(2525,'localhost');await closed;
assert.equal(detach,1);assert.equal(opened.writableEnded,false);opened.end();
""")

    def test_encoded_data_and_iterators_match_node_across_incomplete_characters(self):
        self.javascript("""
const {StringDecoder} = await import('node:string_decoder');
const chunks = [[0xef], [0xbb,0xbf,0x41,0xe2], [0x82], [0xac,0xf0,0x9f], [0x98,0x80],
                [0xed,0xa0], [0x41,0xc0], [0xff], [0x3d,0xd8], [0,0xde,0xff], [0xe2,0x82]];
async function exchange(encoding, parts, iterator) {
 const reference = new StringDecoder(encoding), expected = [];
 for (const part of parts) {
   const value = reference.write(Uint8Array.from(part));
   if (value) expected.push(value);
 }
 const last = reference.end();
 if (last) expected.push(last);
 let at = 0, drops = 0;
 const f = fixture({read() {
   if (at === parts.length) return settled(undefined);
   return settled({part:parts[at++], [Symbol.dispose](){++drops}});
 }, chunkBytes:chunk => settled(Uint8Array.from(chunk.part))});
 const socket = new f.net.Socket(), got = [];
 assert.equal(socket.readableEncoding, null);
 assert.equal(socket.setEncoding(encoding), socket);
 assert.equal(socket.readableEncoding, reference.encoding);
 const closed = new Promise((ok,fail) => {socket.once('error',fail);socket.once('close',ok)});
 if (!iterator) socket.on('data', value => got.push(value));
 socket.connect(2525,'localhost');
 if (iterator) for await (const value of socket) got.push(value);
 await closed;
 assert.deepEqual(got, expected, JSON.stringify([encoding,parts,iterator]));
 assert.equal(socket.bytesRead, parts.reduce((n,x) => n+x.length,0));
 assert.equal(drops, parts.length);
 assert.equal(socket.readableLength, 0);
 assert.equal(socket.readableEnded, true);
}
for (const name of ['UTF-8','ascii','binary','hex','base64','base64url','ucs-2'])
 for (const iterator of [false,true]) await exchange(name,chunks,iterator);
for (const bytes of [[0xc0,0xbf,0x61],[0xe2,0x28,0xa1],[0xed,0xa0,0x80],[0xf7,0x81,0xa3,0x8c],
                     [0x3d,0xd8,0,0xde,0x41,0],[0xd8,0xd8,0x3d,0xd8,0xff]]) {
 for (let split=1; split<bytes.length; ++split) {
   const parts = [bytes.slice(0,split),bytes.slice(split)];
   await exchange('utf8',parts,false);
   await exchange('utf16le',parts,false);
 }
}
const f=fixture(), sock=new f.net.Socket();
for (const value of [false,3,'no-such-codec'])
 assert.throws(()=>sock.setEncoding(value), cause=>cause.code==='ERR_UNKNOWN_ENCODING');
assert.equal(sock.readableEncoding,null);
for (const value of [null,undefined,'']) assert.equal(sock.setEncoding(value).readableEncoding,'utf8');
""")

    def test_paused_decoder_exposes_code_units_and_defers_terminal_text_until_resume(self):
        self.javascript("""
const available=deferred(), finish=deferred(), eofRead=deferred(); let reads=0;
const f=fixture({read() {
 ++reads;
 if (reads===1) return settled(f.chunk);
 eofRead.resolve(); return {promise:finish.promise,borrowReleased:Promise.resolve(),cancel(){return Promise.resolve()}};
}, chunkBytes() {available.resolve();return settled(Uint8Array.from([0xf0,0x9f,0x98,0x80,0xe2]))}});
const sock=new f.net.Socket();sock.pause();
const trace=[],closed=new Promise((yes,no)=>{sock.on('error',no);sock.once('close',yes)});
sock.once('connect',()=>sock.end());
sock.on('data',value=>trace.push(value));sock.on('end',()=>trace.push('end'));
sock.connect(2525,'localhost');await available.promise;
for(let i=0;i<16&&!sock.readableLength;++i) await turn();
assert.equal(sock.readableLength,5);sock.setEncoding('utf8');
assert.equal(sock.readableLength,2);
assert.throws(()=>sock.setEncoding('no-such-codec'),cause=>cause.code==='ERR_UNKNOWN_ENCODING');
assert.equal(sock.readableEncoding,'utf8');assert.equal(sock.readableLength,2);
sock.once('data',()=>sock.pause());sock.resume();await eofRead.promise;
finish.resolve(undefined);
for(let i=0;i<16&&!sock.readableLength;++i) await turn();
assert.deepEqual(trace,['😀']);assert.equal(sock.readableLength,1);assert.equal(sock.readableEnded,false);
sock.resume();await closed;
assert.deepEqual(trace,['😀','�','end']);assert.equal(sock.bytesRead,5);assert.equal(reads,2);
""")

    def test_address_classification_agrees_with_node_without_opening_a_socket(self):
        self.javascript("""
const reference = await import('node:net');
const {net, calls} = fixture();
const values = [undefined, null, 0, true, {}, ['::1'], new String('127.0.0.1'), Symbol(),
  '', 'localhost', '1.2.3', '255.255.255.255', '256.0.0.1', '00.1.2.3',
  '::', '::1', '1::', '1:::2', '1:2:3:4:5:6:7:8', '1:2:3:4:5:6:7:8::',
  '::ffff:192.0.2.128', 'fe80::1%eth0', '::%en-0.1:2', '::1%x/y', '::1%',
  '::1%line\\n', '::%a_1', '[::1]', '127.0.0.1:80', '127.0.0.1/8', '1.2.3.4::1.2.3.4'];
for (let parts=0; parts<=9; parts++) {
  for (let first=0; first<=parts; first++) {
    for (const tail of ['', '::', ':192.0.2.3', ':025.0.0.1']) {
      const words = Array(parts).fill('a0');
      values.push(words.slice(0, first).join(':') + '::' + words.slice(first).join(':') + tail);
    }
  }
}
function outcome(fn, v) { try {return [fn(v)];} catch (error) {return [error.name, error.code];} }
for (const name of ['isIP', 'isIPv4', 'isIPv6']) {
  for (const v of values) assert.deepEqual(outcome(net[name], v), outcome(reference[name], v));
  const trace = fn => {
    let count = 0;
    const value = {[Symbol.toPrimitive](hint) {assert.equal(hint, 'string'); return ++count === 1 ? 'unknown' : '::1';}};
    return [fn(value), count];
  };
  assert.deepEqual(trace(net[name]), trace(reference[name]));
}
assert.deepEqual(calls, []);
""")

    def captured_source(self):
        return f"""
import {{coreIntegerLowering}} from {json.dumps((ROOT/'tools/typescript_guest/signed64.mjs').as_uri())};
import {{explicitResourceOwners}} from {json.dumps((ROOT/'tools/typescript_guest/resources.mjs').as_uri())};
import * as a from {json.dumps((ROOT/'tools/typescript_guest/async_waiters.mjs').as_uri())};
async function capturedInitializer() {{
 const proof=JSON.parse(await readFile({json.dumps(str(ROOT/'tools/tests/fixtures/typescript_node_net_generated.json'))},'utf8'));
 const raw=proof.source;
 assert.equal(Buffer.byteLength(raw),proof.bytes);
 assert.equal(createHash('sha256').update(raw).digest('hex'),proof.sha256);
 let original=explicitResourceOwners(coreIntegerLowering(raw));
 original=a.retireGeneratedTaskSlots(a.lazySyncImportWaiters(original));
 original=a.nativeCarrierImports(a.fuseNativeImportAwaits(a.directIdleTaskSlots(original),parse),parse);
 const changed=nodeNetBindings(original,parse,NET_PROFILE,proof.exports);
 return {{proof,original,changed,script:a.applicationRealmImportPromises(changed)}};
}}
"""

    def captured_ack_fixture(self):
        # Actual authenticated initializer and typed wrappers, with explicitly
        # doubled core operations/bridge ACKs; never native Task qualification.
        return r"""
async function ackFixture(failureKind, faultMode) {
const {script}=await capturedInitializer(),modules=new Map(),memory={buffer:new ArrayBuffer(65536)},view=new DataView(memory.buffer);
let sequence=0,allocated=16000,reads=0,drops=0;const records=new Map(),events=[],ackGets={read:[],chunkBytes:[]};
const originalFault=Object.freeze({originalFault:true});
const content={Promise,Error,TextEncoder,TextDecoder,Uint8Array,queueMicrotask,setTimeout,clearTimeout};
content.__lsfAsyncImportBridge={beginOwnPlans(...v){assert.deepEqual(v,[2,0,0]);},reserve(){const id=++sequence;records.set(id,{id,ack:deferred(),handle:Object.freeze({id})});return id},
 watchBorrow(id){return records.get(id).handle},lift(value){return value},delivered(id,value){return value},
 finish(id){const r=records.get(id);r.finished=true;events.push('finish:'+r.kind);if(!['read','chunkBytes'].includes(r.kind)&&(!faultMode||faultMode==='hold-close'&&r.kind!=='close'))r.ack.resolve()},
 borrowReleased(handle){if(faultMode==='setup')throw originalFault;return records.get(handle.id).ack.promise},cancelBorrow(handle){const r=records.get(handle.id);events.push('cancel:'+r.kind);if(faultMode==='distinct-cancel'){r.cancelAck??=deferred();return r.cancelAck.promise}return r.ack.promise}};
function result(kind,id){const r=records.get(id);r.kind=kind;events.push('start:'+kind);r.ptr=128+id*64;new Uint8Array(memory.buffer,r.ptr,64).fill(0);return r.ptr}
const bindings=[memory,(_p,_old,_align,n)=>{const p=allocated;allocated+=n;return p},
 id=>{const p=result('connect',id);view.setInt32(p+4,7,true);return Promise.resolve(p)},
 id=>{const p=result('read',id);assert.equal(reads++,0);if(failureKind!=='eof'){view.setUint8(p+4,1);view.setInt32(p+8,11,true)}return failureKind==='read'?Promise.reject(Error('original-read-failure')):Promise.resolve(p)},
 (id,_handle,_bytes,n)=>{const p=result('write',id);view.setUint32(p+4,n,true);return Promise.resolve(p)},
 ()=>{throw Error('no readiness call in this profile')},
 id=>{const p=result('chunkBytes',id);view.setUint32(p+4,14000,true);view.setUint32(p+8,2,true);new Uint8Array(memory.buffer,14000,2).set([65,66]);return failureKind==='chunkBytes'?Promise.reject(Error('original-copy-failure')):Promise.resolve(p)},
 ()=>{throw Error('no inspect call')},
 id=>{const p=result('shutdown',id);view.setUint8(p+8,2);return Promise.resolve(p)},
 id=>{const p=result('close',id);view.setUint8(p+8,5);return Promise.resolve(p)},
 ...Array(10).fill(()=>0),()=>{throw Error('no connection destructor')},()=>{++drops;events.push('drop:chunk')}];
assert.equal(bindings.length,22);
const context=vm.createContext({contentGlobal:content,$bindings:bindings,defineBuiltinModule(name,value){modules.set(name,value)},TextEncoder,TextDecoder,console,__faultArm:false,__faultMode:faultMode,__originalFault:originalFault});
// Test-only intrinsic fault injection BEFORE the authentic factory captures it;
// arm only after logical connect. No application mutation/physical-cost claim.
vm.runInContext(`const originalIndexOf=Array.prototype.indexOf;Array.prototype.indexOf=function(...args){
 if(globalThis.__faultArm){if(globalThis.__faultMode==='identity')return -1;if(globalThis.__faultMode==='intrinsic')throw globalThis.__originalFault;}
 return Reflect.apply(originalIndexOf,this,args);
};`,context);
vm.runInContext(script,context,{timeout:3000});
const original=modules.get(NET_PRIVATE),facade={};
for(const name of Object.keys(original))facade[name]=(...args)=>{
 if(Object.hasOwn(ackGets,name)) {
  const index=name==='read'?3:2,callback=args[index];
  if(typeof callback==='function')args[index]=function(record){
   ackGets[name].push(record);events.push('joined:'+name);
   assert(record.logicalDone&&(record.borrowDone||record.borrowFailed));
   return Reflect.apply(callback,this,[record]);
  };
 }
 return Reflect.apply(original[name],original,args);
};
const net=createNodeNetModule(Object.freeze(facade),Buffer,()=>false,content);
return {net,original,records,events,ackGets,originalFault,armFault(){context.__faultArm=true},get drops(){return drops},
 runApplication(fn){context.__application=fn;vm.runInContext('api100Run=__application;',context);
  const name=parse(script,{ecmaVersion:'latest',sourceType:'module'}).body.find(node=>node.id?.name.startsWith('export_')).id.name;
  return context[name](0,123,0)}};
}
"""

    def test_captured_read_and_copy_ack_are_awaited_once_after_success(self):
        self.javascript(self.captured_ack_fixture() + r"""
const f=await ackFixture(),closed=deferred();let data;
const socket=f.net.connect(12345,'127.0.0.1');
socket.on('error',closed.reject).once('close',closed.resolve).on('data',bytes=>{data=bytes.toString();socket.pause();socket.destroy()});
for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='read');++i)await turn();
const read=[...f.records.values()].find(r=>r.kind==='read');assert(read?.finished);
assert.equal(data,undefined);assert.equal(f.drops,0);assert.equal(f.ackGets.chunkBytes.length,0);
read.ack.resolve();
for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='chunkBytes');++i)await turn();
const copy=[...f.records.values()].find(r=>r.kind==='chunkBytes');assert(copy?.finished);
assert.equal(data,undefined);assert.equal(f.drops,0);
copy.ack.resolve();await closed.promise;
assert.equal(data,'AB');assert.equal(f.drops,1);f.original.assertEmpty();
assert.equal(f.ackGets.read.length,1);assert.equal(f.ackGets.chunkBytes.length,1);
assert([...f.records.values()].every(r=>r.finished));
""", parser=True)

    def test_captured_failed_read_or_copy_still_waits_original_ack_before_cleanup(self):
        self.javascript(self.captured_ack_fixture() + r"""
for(const failureKind of ['read','chunkBytes']) {
 const f=await ackFixture(failureKind),closed=deferred();let reported;
 const socket=f.net.connect(12345,'127.0.0.1');
 socket.on('error',cause=>{reported=cause}).once('close',closed.resolve).on('data',()=>assert.fail('failed operation cannot deliver'));
 for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='read');++i)await turn();
 const read=[...f.records.values()].find(r=>r.kind==='read');assert(read?.finished);
 if(failureKind==='chunkBytes') {
  read.ack.resolve();
  for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='chunkBytes');++i)await turn();
 }
 const pending=[...f.records.values()].find(r=>r.kind===failureKind);assert(pending?.finished);
 assert.equal(reported,undefined);assert.equal(f.drops,0);
 assert.equal([...f.records.values()].filter(r=>r.kind==='close').length,0);
 assert.equal(f.ackGets[failureKind].length,0);
 pending.ack.resolve();await closed.promise;
 assert.equal(f.ackGets[failureKind].length,1);
 assert.equal(reported.code,'EIO');assert.equal(reported.syscall,'read');
 assert.equal(f.drops,failureKind==='chunkBytes'?1:0);f.original.assertEmpty();
 assert([...f.records.values()].every(r=>r.finished));
}
""", parser=True)

    def test_actual_ack_observation_faults_never_certify_release_or_empty_registry(self):
        self.javascript(self.captured_ack_fixture() + r"""
for(const mode of ['ack-error','ack-undefined','setup','identity','intrinsic','unconfirmed']) {
 const f=await ackFixture(undefined,mode),token=f.original.reserve();
 const op=f.original.connect(token,{host:'127.0.0.1',port:12345,transport:'tcp',timeoutMillis:undefined});
 await op.promise;const record=[...f.records.values()].find(r=>r.kind==='connect');assert(record?.finished);
 let fault;
 if(mode==='unconfirmed') {
  try{op.assertBorrowReleased();assert.fail('early assertion must refuse')}catch(error){fault=error}
  assert.match(fault.message,/borrow-release-unconfirmed/);
 }
 if(mode==='identity'||mode==='intrinsic')f.armFault();
 if(mode==='ack-error')record.ack.reject(f.originalFault);
 else if(mode==='ack-undefined')record.ack.reject(undefined);
 else record.ack.resolve();
 await op.borrowSettlement; // Observation completion is deliberately NOT proof.
 let threw=false;
 try{op.assertBorrowReleased()}catch(error){threw=true;if(mode==='identity')assert.match(error.message,/operation-registry-identity/);
  else if(mode==='unconfirmed')assert.equal(error,fault);
  else assert.equal(error,mode==='ack-undefined'?undefined:f.originalFault);fault=error;}
 assert.equal(threw,true);let repeated=false;
 try{op.assertBorrowReleased()}catch(error){repeated=true;assert.equal(error,fault)}assert.equal(repeated,true);
 assert.throws(f.original.assertEmpty,/unclosed/);
 await assert.rejects(stopped(f.original,token),error=>error===fault);
 assert.equal([...f.records.values()].filter(r=>r.kind==='close').length,0);assert.equal(f.drops,0);
}
for(const failedKind of ['read','chunkBytes']) {
 const f=await ackFixture(undefined,'ack-held'),closed=deferred();let error,delivered=false;
 const socket=f.net.connect(12345,'127.0.0.1');
 socket.on('error',value=>{error=value}).once('close',closed.resolve).on('data',()=>{delivered=true});
 for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='connect');++i)await turn();
 [...f.records.values()].find(r=>r.kind==='connect').ack.resolve();
 for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='read');++i)await turn();
 const read=[...f.records.values()].find(r=>r.kind==='read');assert(read?.finished);
 if(failedKind==='chunkBytes') {
  read.ack.resolve();
  for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='chunkBytes');++i)await turn();
 }
 const failed=[...f.records.values()].find(r=>r.kind===failedKind);assert(failed?.finished);
 assert.equal(delivered,false);assert.equal(f.drops,0);
 failed.ack.reject(f.originalFault);await closed.promise;
 assert.equal(error.code,'EIO');assert.equal(error.cause,f.originalFault);
 assert.equal(delivered,false);assert.equal(f.drops,0);
 assert.equal([...f.records.values()].filter(r=>r.kind==='close').length,0);
 assert.throws(f.original.assertEmpty,/unclosed/);
}
""", parser=True)

    def test_one_ack_observer_removes_unused_reaction_and_captures_setup_resolver(self):
        self.javascript(r"""
const P=vm.runInNewContext('Promise'),oldThen=P.prototype.then,oldResolve=P.resolve;
let reactions=0,mutators=0;P.prototype.then=function(...args){++reactions;return Reflect.apply(oldThen,this,args)};
const t={Promise:P},ack=deferred(),originalFault=Object.freeze({originalFault:true});
let setup=false;
const native={connect(){return {promise:Promise.resolve({}),get borrowReleased(){if(setup)throw originalFault;return ack.promise},cancel(){return ack.promise}}},
 close:()=>settled({})};
const transport=createNodeNetTransport(native,t,()=>({})),token=transport.reserve(),op=transport.connect(token,{});
assert.equal(reactions,2); // Logical observer + original ACK observer; no sink.
await op.promise;let observed=false;op.borrowSettlement.then(()=>observed=true);await turn();assert.equal(observed,false);
ack.resolve();await op.borrowSettlement;op.assertBorrowReleased();await stopped(transport,token);await consumed(transport,token);transport.assertEmpty();
setup=true;P.resolve=function(){++mutators;throw Error('application resolver mutation')};
const failed=transport.connect(transport.reserve(),{});await failed.promise;await failed.borrowSettlement;
assert.throws(failed.assertBorrowReleased,error=>error===originalFault);assert.equal(mutators,0);
assert.throws(transport.assertEmpty,/unclosed/);
P.resolve=oldResolve;
""")

    def test_falsey_write_ack_fault_is_failure_and_nonfalsey_identity_is_original(self):
        self.javascript(r"""
for(const stage of ['write','ready'])for(const reason of [undefined,false,0,'',null,Error('original-ACK-fault')]) {
 const failed=()=>({promise:Promise.resolve(stage==='write'?1:{writable:true}),borrowReleased:Promise.reject(reason),cancel(){return Promise.resolve()}});
 const f=fixture(stage==='write'?{write:failed}:{write:()=>settled(0),ready:failed});
 const done=deferred(),socket=f.net.connect(12345,'127.0.0.1');let callbackError,eventError;
 socket.on('error',value=>{eventError=value}).once('close',done.resolve);
 socket.once('connect',()=>socket.write('x',value=>{callbackError=value}));await done.promise;
 if(reason){assert.equal(callbackError,reason);assert.equal(eventError,reason)}
 else {assert.equal(callbackError.code,'EIO');assert(Object.hasOwn(callbackError,'cause'));assert.equal(callbackError.cause,reason);assert.equal(eventError,callbackError)}
 assert.equal(f.calls.includes('close'),false);assert.throws(f.transport.assertEmpty,/unclosed/);
}
""")

    def test_callback_join_user_throws_escape_original_and_caught_emit_is_not_poison(self):
        self.javascript(r"""
for(const event of ['connect','data','write','finish','drain','end','timeout']) {
 const fault=event==='end'?undefined:Object.freeze({originalUserFault:event});let observed=false,original;
 const capture=value=>{observed=true;original=value};process.once('unhandledRejection',capture);process.once('uncaughtException',capture);
 const held=deferred(),ack=deferred();let read=0,f;
 f=fixture({read:()=>event==='data'?settled(read++?undefined:f.chunk):event==='end'?settled(undefined):
   {promise:held.promise,borrowReleased:ack.promise,cancel(){return ack.promise}}});
 const socket=new f.net.Socket({highWaterMark:1});let translated=false;
 socket.on('error',()=>{translated=true});
 if(event==='timeout'){socket.once('connect',()=>socket.setTimeout(1));socket.on('timeout',()=>{socket.destroy();throw fault})}
 else if(event==='write')socket.once('connect',()=>socket.write('x',()=>{throw fault}));
 else if(event==='finish'||event==='drain') {
  socket.on(event,()=>{throw fault});socket.once('connect',()=>event==='finish'?socket.end('x'):socket.write('xx'));
 } else socket.on(event,()=>{throw fault});
 if(event==='data'||event==='end')socket.resume();
 socket.connect(12345,'127.0.0.1');
 for(let i=0;i<32&&!observed;++i)await turn();
 assert.equal(observed,true,event);assert.equal(original,fault);assert.equal(translated,false);
 assert.equal(f.calls.includes('close'),false);assert.throws(f.transport.assertEmpty,/unclosed/);
 process.removeListener('unhandledRejection',capture);process.removeListener('uncaughtException',capture);
}
// A buffered resume job has its OWN tail, beyond the nested data listener.
{
 const held=deferred(),started=deferred(),fault={bufferedResumeFault:true};let f,read=0,seen=false,original;
 const capture=value=>{seen=true;original=value};process.once('uncaughtException',capture);
 f=fixture({read(){if(read++)return settled(undefined);started.resolve();return {promise:held.promise,borrowReleased:Promise.resolve(),cancel(){return Promise.resolve()}}}});
 const socket=f.net.connect(12345,'127.0.0.1');socket.on('error',()=>assert.fail('user throw cannot become EIO'));
 socket.on('data',()=>{socket.destroy();throw fault});await started.promise;socket.pause();held.resolve(f.chunk);
 for(let i=0;i<16&&f.drops===0;++i)await turn();assert.equal(f.drops,1);assert.equal(seen,false);
 socket.resume();for(let i=0;i<32&&!seen;++i)await turn();assert.equal(seen,true);assert.equal(original,fault);
 assert.equal(f.calls.includes('close'),false);assert.throws(f.transport.assertEmpty,/unclosed/);process.removeListener('uncaughtException',capture);
}
const f=fixture(),done=deferred(),socket=f.net.connect(12345,'127.0.0.1'),fault={caught:true};
socket.on('error',done.reject).once('close',done.resolve);
socket.on('ready',()=>{throw fault});socket.once('timeout',()=>{
 let caught=false;try{socket.emit('ready')}catch(value){caught=true;assert.equal(value,fault)}assert(caught);
 socket.removeAllListeners('ready');socket.end();
});
socket.once('connect',()=>socket.emit('timeout'));socket.resume();await done.promise;f.transport.assertEmpty();
// A top-level synchronous emit caught by its caller is not permanent poison.
const g=fixture(),other=new g.net.Socket();other.on('timeout',()=>{throw fault});
assert.throws(()=>other.emit('timeout'),value=>value===fault);g.transport.assertEmpty();
""")

    def test_actual_initializer_join_retains_reentrant_and_distinct_cancel_notification_tails(self):
        self.javascript(self.captured_ack_fixture() + r"""
const syntax=parse(createNodeNetModule.toString(),{ecmaVersion:'latest',sourceType:'module'});
let workers=0,awaits=0;
function walk(node){if(!node||typeof node!=='object')return;if(node.async)++workers;if(node.type==='AwaitExpression')++awaits;
 for(const value of Object.values(node)){if(Array.isArray(value))value.forEach(walk);else if(value&&typeof value==='object')walk(value)}}
walk(syntax);assert.equal(workers,0);assert.equal(awaits,0); // No private worker fanout; no physical Task claim.
for(const event of ['connect','data','finish']) {
 const f=await ackFixture(undefined,event==='finish'?'distinct-cancel':undefined),done=deferred();
 const socket=f.net.connect(12345,'127.0.0.1');let tail=false;
 socket.on('error',done.reject).once('close',()=>{
  assert.equal(tail,true);assert.throws(f.original.assertEmpty,/unclosed/);done.resolve();
 });
 socket.once(event,()=>{
  assert.equal(socket.destroy(),socket);
  assert.equal([...f.records.values()].filter(r=>r.kind==='close').length,0);
  assert.throws(f.original.assertEmpty,/unclosed/);f.events.push('listener-tail:'+event);tail=true;
 });
 if(event==='finish')socket.once('connect',()=>socket.end('q'));
 socket.on('data',()=>{});
 if(event==='finish') {
  for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='connect');++i)await turn();
  [...f.records.values()].find(r=>r.kind==='connect').ack.resolve();
  for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='write');++i)await turn();
  [...f.records.values()].find(r=>r.kind==='write').ack.resolve();
  for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='shutdown');++i)await turn();
  [...f.records.values()].find(r=>r.kind==='shutdown').ack.resolve();
 }
 if(event==='data'||event==='finish') {
  for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='read');++i)await turn();
  const read=[...f.records.values()].find(r=>r.kind==='read');assert(read?.finished);
  read.ack.resolve();
  if(event==='data') {
   for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='chunkBytes');++i)await turn();
   [...f.records.values()].find(r=>r.kind==='chunkBytes').ack.resolve();
  } else {
   for(let i=0;i<16&&!read.cancelAck;++i)await turn();assert(read.cancelAck);
   await turn();assert.equal([...f.records.values()].filter(r=>r.kind==='close').length,0);
   read.cancelAck.resolve();
   for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='close');++i)await turn();
   const close=[...f.records.values()].find(r=>r.kind==='close');assert(close?.finished);close.ack.resolve();
  }
 }
 await done.promise;await turn();f.original.assertEmpty();
 assert(f.events.indexOf('start:close')>f.events.indexOf('listener-tail:'+event));
 assert.equal(f.drops,event==='connect'?0:1);
}
""", parser=True)

    def test_real_node_reference_empty_write_and_reentrant_close_observables(self):
        self.javascript(r"""
const real=await import('node:net');
async function reference(mode) {
 const events=[],server=real.createServer(peer=>{
  peer.on('error',()=>{});peer.on('data',()=>{});peer.on('end',()=>peer.end());
  if(mode==='data')peer.write('A');
 });
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const socket=new real.Socket(),done=deferred();
 socket.on('error',done.reject).once('close',()=>{events.push('close');done.resolve()});
 const destroy=()=>{assert.equal(socket.destroy(),socket);events.push('destroy-return');events.push('listener-tail')};
 try {
  if(mode==='data')socket.once('data',destroy);
  if(mode==='finish')socket.once('finish',destroy);
  socket.once('connect',()=>{
   events.push('connect');
   if(mode==='connect')destroy();
   else if(mode==='finish')socket.end('x');
   else if(mode==='empty') {
    socket.once('finish',()=>events.push('finish'));
    socket.write('',()=>{events.push('empty-callback');socket.end('x',()=>events.push('end-callback'))});
    events.push('write-return');
   }
  });
  socket.resume();socket.connect(server.address().port,'127.0.0.1');events.push('connect-return');
  await done.promise;
  assert(events.indexOf('connect-return')<events.indexOf('connect'));
  if(mode==='empty') {
   assert(events.indexOf('write-return')<events.indexOf('empty-callback'));
   assert(events.indexOf('finish')<events.indexOf('close'));assert(events.indexOf('end-callback')<events.indexOf('close'));
  } else assert(events.indexOf('listener-tail')<events.indexOf('close'));
 } finally {socket.destroy();await new Promise(resolve=>server.close(resolve))}
}
for(const mode of ['empty','connect','data','finish'])await reference(mode);
// The finite guest module promises these SAME observable partial orders.
const f=fixture(),events=[],done=deferred(),socket=f.net.connect(12345,'127.0.0.1');events.push('connect-return');
socket.on('error',done.reject).once('close',()=>{events.push('close');done.resolve()});
socket.once('connect',()=>{events.push('connect');socket.write('',()=>{events.push('empty-callback');socket.end('x',()=>events.push('end-callback'))});events.push('write-return')});
socket.once('finish',()=>events.push('finish'));socket.resume();await done.promise;
for(const [before,after] of [['connect-return','connect'],['write-return','empty-callback'],['finish','close'],['end-callback','close']])
 assert(events.indexOf(before)>=0&&events.indexOf(before)<events.indexOf(after));
f.transport.assertEmpty();
// The selected port's finite16 bound also retains queued empty callback records.
const g=fixture(),connected=deferred(),closed=deferred(),limited=g.net.connect(12345,'127.0.0.1');
limited.on('error',closed.reject).once('connect',connected.resolve).once('close',closed.resolve);await connected.promise;
let callbacks=0;for(let i=0;i<16;++i)limited.write('',()=>{++callbacks});
assert.throws(()=>limited.write('',()=>{}),/RESOURCE_EXHAUSTED/);assert.equal(callbacks,0);
await turn();assert.equal(callbacks,16);limited.resume();limited.end();await closed.promise;g.transport.assertEmpty();
""")

        self.javascript(r"""
const real=await import('node:net');
async function reference(mode) {
 let peer,peerBytes=0;const marker=Error('caller-destroy'),events=[],done=deferred();
 const server=real.createServer(socket=>{
  peer=socket;peer.on('error',()=>{});peer.on('data',value=>{peerBytes+=value.length});peer.on('end',()=>peer.end());
 });
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const socket=real.connect(server.address().port,'127.0.0.1');
 const cb=label=>function(value){assert.equal(arguments.length,1);events.push(label+':'+
  (value===null?'ok':value===marker?'marker':value?.code||'missing'))};
 socket.on('error',value=>events.push('error:'+(value===marker?'marker':value.code)));
 socket.on('finish',()=>events.push('finish'));
 socket.on('close',had=>{events.push('close:'+had);done.resolve()});
 socket.once('connect',()=>{
  if(mode==='null') {
   socket.end(null,cb('first'));
  } else if(mode==='null-encoding') {
   socket.end(null,'utf8',cb('first'));
  } else if(mode==='nested') {
   socket.end('x',function(value){cb('first').call(undefined,value);socket.end(cb('nested'))});
   socket.end(cb('second'));
  } else if(mode==='nested-data') {
   socket.end('x',function(value){cb('first').call(undefined,value);socket.end('y',cb('second'))});
  } else if(mode==='nested-data-destroy'||mode==='nested-data-destroy-error') {
   socket.end('x',function(value){cb('first').call(undefined,value);socket.end('y',cb('second'));
    socket.destroy(mode==='nested-data-destroy-error'?marker:undefined)});
  } else if(mode==='before-data') {
   socket.end('x',cb('first'));socket.end('y',cb('second'));
  } else {
   socket.end('x',cb('first'));
   if(mode==='repeat')socket.end(cb('second'));
   if(mode==='remove-finish')socket.removeAllListeners('finish');
   if(mode==='destroy'||mode==='destroy-error')socket.destroy(mode==='destroy-error'?marker:undefined);
  }
 });
 socket.resume();await done.promise;peer?.destroy();await new Promise(resolve=>server.close(resolve));
 if(mode==='null'||mode==='null-encoding')assert.equal(peerBytes,0);
 return events;
}
async function guest(mode) {
 const marker=Error('caller-destroy'),events=[],done=deferred(),writes=[];
 const f=fixture({write(_,bytes){writes.push(...bytes);return settled(bytes.length)}});
 const socket=f.net.connect(12345,'127.0.0.1');
 const cb=label=>function(value){assert.equal(arguments.length,1);events.push(label+':'+
  (value===null?'ok':value===marker?'marker':value?.code||'missing'))};
 socket.on('error',value=>events.push('error:'+(value===marker?'marker':value.code)));
 socket.on('finish',()=>events.push('finish'));
 socket.on('close',had=>{events.push('close:'+had);done.resolve()});
 socket.once('connect',()=>{
  if(mode==='null') {
   socket.end(null,cb('first'));
  } else if(mode==='null-encoding') {
   socket.end(null,'utf8',cb('first'));
  } else if(mode==='nested') {
   socket.end('x',function(value){cb('first').call(undefined,value);socket.end(cb('nested'))});
   socket.end(cb('second'));
  } else if(mode==='nested-data') {
   socket.end('x',function(value){cb('first').call(undefined,value);socket.end('y',cb('second'))});
  } else if(mode==='nested-data-destroy'||mode==='nested-data-destroy-error') {
   socket.end('x',function(value){cb('first').call(undefined,value);socket.end('y',cb('second'));
    socket.destroy(mode==='nested-data-destroy-error'?marker:undefined)});
  } else if(mode==='before-data') {
   socket.end('x',cb('first'));socket.end('y',cb('second'));
  } else {
   socket.end('x',cb('first'));
   if(mode==='repeat')socket.end(cb('second'));
   if(mode==='remove-finish')socket.removeAllListeners('finish');
   if(mode==='destroy'||mode==='destroy-error')socket.destroy(mode==='destroy-error'?marker:undefined);
  }
 });
 socket.resume();await done.promise;f.transport.assertEmpty();
 assert(!writes.includes('y'.charCodeAt(0)),'no write after end');
 if(mode==='null'||mode==='null-encoding')assert.equal(writes.length,0);return events;
}
for(const mode of ['plain','null','null-encoding','repeat','remove-finish','nested','nested-data','nested-data-destroy',
 'nested-data-destroy-error','before-data','destroy','destroy-error'])
 assert.deepEqual(await guest(mode),await reference(mode),mode);

// Logical shutdown is not sufficient: the original borrow must also be
// acknowledged, and reentrant destroy cannot overtake any completion tail.
const logical=deferred(),ack=deferred(),started=deferred(),closed=deferred(),events=[];
const f=fixture({shutdown(){started.resolve();return {promise:logical.promise,
 borrowReleased:ack.promise,cancel(){return ack.promise}}}});
const socket=f.net.connect(12345,'127.0.0.1');socket.on('error',closed.reject);
socket.on('finish',()=>events.push('finish')).on('close',()=>{events.push('close');closed.resolve()});
socket.once('connect',()=>{
 socket.end('x',value=>{assert.equal(value,null);events.push('first');socket.destroy()});
 socket.end(value=>{assert.equal(value,null);events.push('second')});
});
await started.promise;logical.resolve({});await turn();assert.deepEqual(events,[]);
assert(!f.calls.includes('close'));assert.throws(f.transport.assertEmpty,/unclosed/);
ack.resolve();await closed.promise;
assert.deepEqual(events,['first','second','finish','close']);
assert.equal(f.calls.filter(value=>value==='close').length,1);f.transport.assertEmpty();
// Destroy during an accepted write cannot deliver the end callback or close
// until that original write's cancellation and borrow acknowledgement settle.
{
 const logical=deferred(),ack=deferred(),started=deferred(),done=deferred(),trace=[];let cancels=0;
 const g=fixture({write(){started.resolve();return {promise:logical.promise,borrowReleased:ack.promise,
  cancel(){++cancels;logical.reject(Error('cancelled-write'));return ack.promise}}}});
 const s=g.net.connect(12345,'127.0.0.1');s.on('error',done.reject);
 s.once('close',had=>{assert.equal(had,false);trace.push('close');done.resolve()});
 s.once('connect',()=>s.end('x',value=>{assert.equal(value.code,'ERR_STREAM_DESTROYED');trace.push('callback')}));
 await started.promise;s.destroy();await turn();assert.deepEqual(trace,[]);
 assert.equal(cancels,1);assert(!g.calls.includes('close'));assert.throws(g.transport.assertEmpty,/unclosed/);
 ack.resolve();await done.promise;assert.deepEqual(trace,['callback','close']);
 assert.equal(g.calls.filter(value=>value==='close').length,1);g.transport.assertEmpty();
}
// A failed logical shutdown with a successful original borrow acknowledgement
// delivers the same translated error to the callback and error listener.
{
 const nativeFault=Error('shutdown-failed'),g=fixture({shutdown(){return {
  promise:Promise.reject(nativeFault),borrowReleased:Promise.resolve(),cancel(){return Promise.resolve()}}}});
 const trace=[],done=deferred(),s=g.net.connect(12345,'127.0.0.1');let callbackError,eventError;
 s.on('error',value=>{eventError=value;trace.push('error')}).once('close',()=>{trace.push('close');done.resolve()});
 s.once('connect',()=>s.end('x',value=>{callbackError=value;trace.push('callback')}));
 await done.promise;assert.deepEqual(trace,['callback','error','close']);
 assert.equal(callbackError,eventError);assert.equal(callbackError.code,'EIO');
 assert.equal(callbackError.cause,nativeFault);g.transport.assertEmpty();
}
// A thrown end callback remains the original user failure. Later callbacks
// and the socket owner are not certified complete through an exceptional tail.
{
 const fault=Object.freeze({endCallbackFault:true}),g=fixture();let observed=false,original,second=0;
 const capture=value=>{observed=true;original=value};process.on('unhandledRejection',capture);
 const s=g.net.connect(12345,'127.0.0.1');s.on('error',()=>assert.fail('user throw cannot become EIO'));
 s.once('connect',()=>{s.end(()=>{throw fault});for(let i=0;i<15;++i)s.end(()=>++second)});
 for(let i=0;i<32&&!observed;++i)await turn();
 assert.equal(observed,true);assert.equal(original,fault);assert.equal(second,0);
 assert(!g.calls.includes('close'));assert.throws(g.transport.assertEmpty,/unclosed/);
 const other=g.net.connect(12345,'127.0.0.1');
 assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/,'thrown callback retains its shared slot');
 process.removeListener('unhandledRejection',capture);
}
// A synchronous stop throw cannot prove whether the original stop/cancel was
// accepted. Keep the write and end records, fence later settlements, expose
// the exact fault to root, and emit neither a callback nor a false close.
for(const mode of ['before','after'])for(const fault of [undefined,Object.freeze({stopFault:mode})]) {
 const t=target(),logical=deferred(),ack=deferred(),started=deferred(),events=[];let cancels=0,closes=0;
 const native={connect:()=>settled({}),write(){started.resolve();return {
  promise:logical.promise,borrowReleased:ack.promise,cancel(){++cancels;return ack.promise}}},
  shutdown:()=>settled({}),read:()=>settled(undefined),close(){++closes;return settled({})}};
 const original=createNodeNetTransport(native,t,()=>({}));
 const shim={...original,stop(...args){if(mode==='after')original.stop(...args);throw fault}};
 const net=createNodeNetModule(shim,Buffer,()=>false,t),s=net.connect(12345,'127.0.0.1');
 s.on('error',()=>events.push('error')).once('close',()=>events.push('close'));
 s.once('connect',()=>s.end('x',()=>events.push('end-callback')));
 await started.promise;assert.equal(s.destroy(),s);assert.equal(s.destroyed,true);await turn();
 assert.deepEqual(events,[]);assert.equal(cancels,mode==='after'?1:0);assert.equal(closes,0);
 let refused=false;try{original.beginAcceptedClose()}catch(value){refused=true;assert.equal(value,fault)}
 assert.equal(refused,true);assert.throws(original.assertEmpty,/unclosed/);
 logical.resolve(1);ack.resolve();await turn();await turn();
 assert.deepEqual(events,[]);assert.equal(closes,0);assert.throws(original.assertEmpty,/unclosed/);
 const other=net.connect(12345,'127.0.0.1');for(let i=0;i<14;++i)other.write('');
 assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/,'original write and callback remain charged');
}
// Stop can throw after a close has started, or after an earlier close failure
// has queued notification. Neither queued nor late close can retire the slot.
for(const closeThrows of [false,true]) {
 const t=target(),stopFault=Object.freeze({stopFault:true}),closeFault=Object.freeze({closeFault:true}),events=[];
 let closes=0;const native={connect:()=>settled({}),close(){++closes;if(closeThrows)throw closeFault;return settled({})}};
 const original=createNodeNetTransport(native,t,()=>({}));
 const shim={...original,stop(...args){original.stop(...args);throw stopFault}};
 const net=createNodeNetModule(shim,Buffer,()=>false,t),s=net.connect(12345,'127.0.0.1'),connected=deferred();
 s.on('error',()=>events.push('error')).once('close',()=>events.push('close')).once('connect',connected.resolve);
 await connected.promise;await turn();assert.equal(s.destroy(),s);await turn();await turn();
 assert.equal(closes,1);assert.deepEqual(events,[]);assert.throws(original.assertEmpty,/unclosed/);
 let refused=false;try{original.beginAcceptedClose()}catch(value){refused=true;assert.equal(value,closeThrows?closeFault:stopFault)}
 assert.equal(refused,true);
}
// Even if the quarantine operation itself faults, the original stop exception
// is surfaced and no cleanup/retirement is inferred.
{
 const t=target(),fault=Object.freeze({originalStop:true}),secondary=Error('quarantine-failure');
 const logical=deferred(),ack=deferred(),started=deferred();let closes=0,called=0,observed;
 const native={connect:()=>settled({}),write(){started.resolve();return {
  promise:logical.promise,borrowReleased:ack.promise,cancel(){return ack.promise}}},
  shutdown:()=>settled({}),read:()=>settled(undefined),close(){++closes;return settled({})}};
 const original=createNodeNetTransport(native,t,()=>({}));
 const shim={...original,stop(){throw fault},poison(){throw secondary}};
 const net=createNodeNetModule(shim,Buffer,()=>false,t),s=net.connect(12345,'127.0.0.1');
 s.on('error',()=>{}).once('connect',()=>s.end('x',()=>++called));await started.promise;
 try{s.destroy()}catch(value){observed=value}assert.equal(observed,fault);
 assert.equal(called,0);assert.equal(closes,0);assert.throws(original.assertEmpty,/unclosed/);
}
""")

        self.javascript(r"""
// Definite built-in validation failures never admit the supplied callback.
// Node runs against a real peer; the selected facade uses the actual source
// and host doubles, then verifies an unrelated successful end and retirement.
const real=await import('node:net');
async function invalidReference() {
 let peer,refused=0,accepted=0;const errors=[],done=deferred();
 const server=real.createServer(socket=>{peer=socket;peer.on('error',()=>{});peer.on('data',()=>{});peer.on('end',()=>peer.end())});
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const s=real.connect(server.address().port,'127.0.0.1');s.on('error',done.reject).once('close',done.resolve);
 await new Promise(resolve=>s.once('connect',resolve));
 for(let i=0;i<20;++i)for(const args of [[{},()=>++refused],['x','not-an-encoding',()=>++refused]]) {
  try{s.end(...args);assert.fail('reference must refuse')}catch(value){errors.push(value.code)}
 }
 s.resume();s.end('ok',value=>{assert.equal(value,null);++accepted});await done.promise;
 peer?.destroy();await new Promise(resolve=>server.close(resolve));assert.equal(refused,0);assert.equal(accepted,1);
 return errors;
}
async function invalidGuest() {
 const f=fixture(),done=deferred(),errors=[];let refused=0,accepted=0;
 const s=f.net.connect(12345,'127.0.0.1');s.on('error',done.reject).once('close',done.resolve);
 s.once('connect',()=>{
  for(let i=0;i<20;++i)for(const args of [[{},()=>++refused],['x','not-an-encoding',()=>++refused]]) {
   try{s.end(...args);assert.fail('facade must refuse')}catch(value){errors.push(value.code)}
  }
  for(let i=0;i<20;++i) {
   assert.throws(()=>s.end('x'.repeat(16385),()=>++refused),/OUT_OF_RANGE/);
   assert.throws(()=>s.end(new Uint8Array(65537),()=>++refused),/INVALID_ARG_TYPE/);
  }
  s.resume();s.end('ok',value=>{assert.equal(value,null);++accepted});
 });
 await done.promise;assert.equal(refused,0);assert.equal(accepted,1);f.transport.assertEmpty();return errors;
}
assert.deepEqual(await invalidGuest(),await invalidReference());
// A full byte allowance is another definite pre-insertion refusal. Earlier
// accepted bytes and their original write owner survive, then drain normally.
{
 const logical=deferred(),ack=deferred(),started=deferred(),done=deferred();let writes=0,refused=0,accepted=0,total=0;
 const f=fixture({write(_,bytes){total+=bytes.length;if(++writes===1){started.resolve();return {
  promise:logical.promise,borrowReleased:ack.promise,cancel(){return ack.promise}}}return settled(bytes.length)}});
 const s=f.net.connect(12345,'127.0.0.1');s.on('error',done.reject).once('close',done.resolve);
 s.once('connect',()=>{s.write(new Uint8Array(65536));
  assert.throws(()=>s.end('x',()=>++refused),/RESOURCE_EXHAUSTED/);
  assert.equal(s.writableEnded,false);s.end(value=>{assert.equal(value,null);++accepted});
 });
 await started.promise;logical.resolve(16384);ack.resolve();await done.promise;
 assert.equal(refused,0);assert.equal(accepted,1);assert.equal(writes,4);assert.equal(total,65536);
 f.transport.assertEmpty();
}
// A write-list insertion that may have mutated, or an overridden writer, has
// no proof of non-admission. Preserve the exact callback slot, any write slot,
// the original error and the quarantined socket instead of rolling them back.
for(const mode of ['insert-before','insert-after','override','override-after-write']) {
 const fault=Object.freeze({writeFault:mode}),f=fixture();let observed,called=0;
 const s=f.net.connect(12345,'127.0.0.1');s.on('error',()=>{}).once('connect',()=>{
  const push=Array.prototype.push;
  try {
   if(mode==='override')s.write=()=>{throw fault};
   else if(mode==='override-after-write') {
    const original=s.write;s.write=function(...args){Reflect.apply(original,this,args);throw fault};
   }
   else Array.prototype.push=function(value) {
    if(value?.bytes instanceof Uint8Array){if(mode==='insert-after')Reflect.apply(push,this,[value]);throw fault}
    return Reflect.apply(push,this,[value]);
   };
   s.end('x',()=>++called);
  } catch(value) { observed=value; }
  finally {Array.prototype.push=push;}
 });
 await turn();await turn();assert.equal(observed,fault);assert.equal(called,0);
 assert.throws(f.transport.assertEmpty,/unclosed/);
 const other=f.net.connect(12345,'127.0.0.1');
 for(let i=0;i<(mode==='override'?15:14);++i)other.write('');
 assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/);
}
// If the exact rollback cannot be proved, preserve the original validation
// error, callback reservation and original socket in quarantine.
{
 const f=fixture();let observed,called=0;const callback=()=>++called;
 const s=f.net.connect(12345,'127.0.0.1');s.on('error',()=>{}).once('connect',()=>{
  const push=Array.prototype.push;
  try {
   Array.prototype.push=function(value) {
    const result=Reflect.apply(push,this,[value]);
    if(value?.callback===callback && !value?.bytes)Object.freeze(this);
    return result;
   };
   s.end({},callback);
  } catch(value) { observed=value; }
  finally {Array.prototype.push=push;}
 });
 await turn();await turn();assert.equal(observed.code,'ERR_INVALID_ARG_TYPE');assert.equal(called,0);
 assert.throws(f.transport.assertEmpty,/unclosed/);
 const other=f.net.connect(12345,'127.0.0.1');for(let i=0;i<15;++i)other.write('');
 assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/);
}
""")

        self.javascript(r"""
// Pending end callbacks consume the same finite records as writes. The first
// callback still owns its slot while it runs; only its successful return lets
// a later callback admit a late end callback.
{
 const logical=deferred(),ack=deferred(),started=deferred(),done=deferred(),trace=[];
 const f=fixture({shutdown(){started.resolve();return {promise:logical.promise,
  borrowReleased:ack.promise,cancel(){return ack.promise}}}});
 const s=f.net.connect(12345,'127.0.0.1');s.on('error',done.reject).on('finish',()=>trace.push('finish'));
 s.once('close',()=>{trace.push('close');done.resolve()});
 s.once('connect',()=>{
  s.end(null,value=>{assert.equal(value,null);trace.push('first');
   assert.throws(()=>s.end(()=>{}),/RESOURCE_EXHAUSTED/)});
  s.end(null,value=>{assert.equal(value,null);trace.push('second');
   s.end(late=>{assert.equal(late.code,'ERR_STREAM_ALREADY_FINISHED');trace.push('late')})});
  for(let i=0;i<14;++i)s.end(value=>{assert.equal(value,null);trace.push('normal')});
  assert.throws(()=>s.end(()=>{}),/RESOURCE_EXHAUSTED/);
 });
 await started.promise;logical.resolve({});await turn();assert.deepEqual(trace,[]);ack.resolve();
 await done.promise;assert.equal(trace.filter(value=>value==='normal').length,14);
 assert.deepEqual(trace.slice(0,2),['first','second']);
 assert(trace.indexOf('late')>trace.indexOf('finish'));assert.equal(trace.at(-1),'close');
 f.transport.assertEmpty();
}
// A data-bearing end requires both a callback record and a write record; it
// cannot consume the final slot and then leave an unpublished callback behind.
{
 const f=fixture(),done=deferred(),s=f.net.connect(12345,'127.0.0.1');let callbacks=0;
 s.on('error',done.reject).once('close',done.resolve);
 s.once('connect',()=>{
  for(let i=0;i<15;++i)s.write('',()=>++callbacks);
  assert.throws(()=>s.end('x',()=>assert.fail('refused callback')),/RESOURCE_EXHAUSTED/);
  assert.equal(s.writableEnded,false);s.end();
 });
 await done.promise;assert.equal(callbacks,15);f.transport.assertEmpty();
}
// Destroy and write-after-end each retain all 16 accepted callbacks. A separate
// socket cannot use a slot until an actual earlier callback returns.
for(const mode of ['destroy','invalid']) {
 const f=fixture(),otherConnected=deferred(),otherClosed=deferred(),done=deferred(),trace=[];
 const other=f.net.connect(12345,'127.0.0.1');other.on('error',otherClosed.reject);
 other.once('connect',otherConnected.resolve).once('close',otherClosed.resolve);await otherConnected.promise;
 const s=f.net.connect(12345,'127.0.0.1');s.on('error',value=>{
  assert.equal(mode,'invalid');assert.equal(value.code,'ERR_STREAM_WRITE_AFTER_END');trace.push('error');
 }).once('close',()=>{trace.push('close');done.resolve()});
 s.once('connect',()=>{
  s.end();
  for(let i=0;i<16;++i) {
   const callback=value=>{
    assert.equal(value.code,mode==='invalid'?'ERR_STREAM_WRITE_AFTER_END':'ERR_STREAM_DESTROYED');
    trace.push('callback');
    if(i===0)assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/);
    if(i===1)other.write('',()=>other.destroy());
   };
   if(mode==='invalid')s.end('y',callback);else s.end(callback);
  }
  assert.throws(()=>mode==='invalid'?s.end('y',()=>{}):s.end(()=>{}),/RESOURCE_EXHAUSTED/);
  if(mode==='destroy')s.destroy();
 });
 await done.promise;await otherClosed.promise;
 assert.equal(trace.filter(value=>value==='callback').length,16);
 if(mode==='invalid')assert(trace.indexOf('error')<trace.indexOf('callback'));
 assert.equal(trace.at(-1),'close');f.transport.assertEmpty();
}
// Normal and invalid-end callbacks share one allowance, rather than each
// receiving a separate 16-record table.
{
 const f=fixture(),done=deferred(),s=f.net.connect(12345,'127.0.0.1'),trace=[];
 s.on('error',value=>{assert.equal(value.code,'ERR_STREAM_WRITE_AFTER_END');trace.push('error')})
  .once('close',()=>{trace.push('close');done.resolve()});
 s.once('connect',()=>{
  s.end();for(let i=0;i<8;++i)s.end(value=>{assert.equal(value.code,'ERR_STREAM_WRITE_AFTER_END');trace.push('normal')});
  for(let i=0;i<8;++i)s.end('y',value=>{assert.equal(value.code,'ERR_STREAM_WRITE_AFTER_END');trace.push('invalid')});
  assert.throws(()=>s.end(()=>{}),/RESOURCE_EXHAUSTED/);
  assert.throws(()=>s.end('y',()=>{}),/RESOURCE_EXHAUSTED/);
 });
 await done.promise;assert.deepEqual(trace,[...Array(8).fill('normal'),'error',...Array(8).fill('invalid'),'close']);
 f.transport.assertEmpty();
}
// A callback throw retains its own reservation and all uncalled siblings on
// both destroy and write-after-end notification paths.
for(const mode of ['destroy','invalid']) {
 const fault=Object.freeze({callbackFault:mode}),f=fixture();let observed,called=0,closes=0;
 const capture=value=>{observed=value};process.on('uncaughtException',capture);
 const s=f.net.connect(12345,'127.0.0.1');s.on('error',()=>{}).once('close',()=>++closes);
 s.once('connect',()=>{
  s.end();for(let i=0;i<16;++i) {
   const callback=()=>{++called;if(i===0)throw fault};
   if(mode==='invalid')s.end('y',callback);else s.end(callback);
  }
  if(mode==='destroy')s.destroy();
 });
 for(let i=0;i<16&&!observed;++i)await turn();await turn();
 assert.equal(observed,fault);assert.equal(called,1);assert.equal(closes,0);
 assert.throws(f.transport.assertEmpty,/unclosed/);
 const other=f.net.connect(12345,'127.0.0.1');assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/);
 process.removeListener('uncaughtException',capture);
}
// A refused single job for accepted destroy callbacks leaves all 16 records
// reserved, whether the scheduler retained the job or refused it first.
for(const retained of [false,true]) {
 const marker=Error('queue-refused'),t=target();let armed=false,called=0,observed,closes=0;
 t.queueMicrotask=callback=>{if(armed){armed=false;if(retained)queueMicrotask(callback);throw marker}queueMicrotask(callback)};
 const capture=value=>{observed=value};process.on('unhandledRejection',capture);
 const native={connect:()=>settled({}),shutdown:()=>settled({}),read:()=>settled(undefined),
  close:()=>{++closes;return settled({})}};
 const transport=createNodeNetTransport(native,t,()=>({}));
 const net=createNodeNetModule(transport,Buffer,()=>false,t),socket=net.connect(12345,'127.0.0.1');
 socket.on('error',()=>{}).once('connect',()=>{
  socket.end();for(let i=0;i<16;++i)socket.end(()=>++called);
  armed=true;socket.destroy();
 });
 for(let i=0;i<16&&!observed;++i)await turn();await turn();
 assert.equal(observed,marker);assert.equal(called,0);assert.equal(closes,0);
 assert.throws(transport.assertEmpty,/unclosed/);
 const other=net.connect(12345,'127.0.0.1');assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/);
 process.removeListener('unhandledRejection',capture);
}
// If inserting a callback throws before or after mutating the list, its slot
// remains charged and the socket is fenced rather than publishing a callback
// on the strength of an uncertain insertion.
for(const invalid of [false,true])for(const inserted of [false,true]) {
 const fault=Object.freeze({callbackInsertFault:true}),f=fixture();let observed,called=0;
 const s=f.net.connect(12345,'127.0.0.1');s.on('error',()=>{}).once('connect',()=>{
  if(invalid)s.end();
  const push=Array.prototype.push;
  try {
   Array.prototype.push=function(...args){if(inserted)Reflect.apply(push,this,args);throw fault};
   if(invalid)s.end('x',()=>++called);else s.end(()=>++called);
  } catch(value) { observed=value; }
  finally { Array.prototype.push=push; }
 });
 await turn();await turn();assert.equal(observed,fault);assert.equal(called,0);
 assert.throws(f.transport.assertEmpty,/unclosed/);
 const other=f.net.connect(12345,'127.0.0.1');for(let i=0;i<15;++i)other.write('');
 assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/,'uncertain insertion retains its shared slot');
}
// Late callbacks use the existing finite queued-record allowance and retain
// their original socket tail until each admitted job actually returns.
{
 const f=fixture(),done=deferred(),socket=f.net.connect(12345,'127.0.0.1');let callbacks=0;
 socket.on('error',done.reject).once('close',done.resolve);
 socket.once('finish',()=>{
  for(let i=0;i<16;++i)socket.end(i%2?null:undefined,value=>{
   assert.equal(value.code,'ERR_STREAM_ALREADY_FINISHED');
   assert.throws(f.transport.assertEmpty,/unclosed/);
   if(++callbacks===16)socket.destroy();
  });
  assert.throws(()=>socket.end(()=>{}),/RESOURCE_EXHAUSTED/);
  assert.equal(callbacks,0);
 });
 socket.once('connect',()=>socket.end('x'));await done.promise;
 assert.equal(callbacks,16);f.transport.assertEmpty();
}
{
 const fault=Object.freeze({lateCallbackFault:true}),f=fixture();let observed,called=0;
 const capture=value=>{observed=value};process.on('uncaughtException',capture);
 const s=f.net.connect(12345,'127.0.0.1');s.on('error',()=>{}).once('finish',()=>
  s.end(()=>{++called;throw fault}));s.once('connect',()=>s.end());
 for(let i=0;i<16&&!observed;++i)await turn();await turn();
 assert.equal(observed,fault);assert.equal(called,1);assert.throws(f.transport.assertEmpty,/unclosed/);
 const other=f.net.connect(12345,'127.0.0.1');for(let i=0;i<15;++i)other.write('');
 assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/,'throwing late callback keeps its slot');
 process.removeListener('uncaughtException',capture);
}
// The built-in queue can refuse before or after retaining a callback. Neither
// case may invoke an unadmitted user callback or certify the socket retired.
for(const retained of [false,true]) {
 const marker=Error('queue-refused'),t=target();let armed=false,called=0,observed;
 t.queueMicrotask=callback=>{if(armed){armed=false;if(retained)queueMicrotask(callback);throw marker}queueMicrotask(callback)};
 const native={connect:()=>settled({}),write:(_,bytes)=>settled(bytes.length),
  shutdown:()=>settled({}),read:()=>settled(undefined),close:()=>settled({})};
 const transport=createNodeNetTransport(native,t,()=>({}));
 const net=createNodeNetModule(transport,Buffer,()=>false,t),socket=net.connect(12345,'127.0.0.1');
 socket.on('error',()=>{}).on('finish',()=>{
  armed=true;try{socket.end(()=>++called)}catch(value){observed=value}
 });
 socket.once('connect',()=>socket.end('x'));await turn();await turn();
 assert.equal(observed,marker);assert.equal(called,0);assert.throws(transport.assertEmpty,/unclosed/);
 const other=net.connect(12345,'127.0.0.1');
 for(let i=0;i<15;++i)other.write('');
 assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/,'uncertain queue retains its shared slot');
}
// A refused write-after-end job cannot send data, fire either callback or
// convert the original socket owner into a successful close.
for(const retained of [false,true]) {
 const marker=Error('queue-refused'),t=target();let armed=false,called=0,observed,writes=0,closes=0;
 t.queueMicrotask=callback=>{if(armed){armed=false;if(retained)queueMicrotask(callback);throw marker}queueMicrotask(callback)};
 const native={connect:()=>settled({}),write:(_,bytes)=>{++writes;return settled(bytes.length)},
  shutdown:()=>settled({}),read:()=>settled(undefined),close:()=>{++closes;return settled({})}};
 const transport=createNodeNetTransport(native,t,()=>({}));
 const net=createNodeNetModule(transport,Buffer,()=>false,t),socket=net.connect(12345,'127.0.0.1');
 socket.on('error',()=>{}).once('connect',()=>{
  socket.end('x',()=>++called);armed=true;
  try{socket.end('y',()=>++called)}catch(value){observed=value}
 });
 await turn();await turn();assert.equal(observed,marker);assert.equal(called,0);
 assert.equal(writes,0);assert.equal(closes,0);assert.throws(transport.assertEmpty,/unclosed/);
 const other=net.connect(12345,'127.0.0.1');
 for(let i=0;i<13;++i)other.write('');
 assert.throws(()=>other.write(''),/RESOURCE_EXHAUSTED/,'uncertain error job retains both callbacks');
}
""")

    def test_closed_and_ending_write_errors_share_the_original_record_allowance(self):
        self.javascript(r"""
const f=fixture(), sockets=[new f.net.Socket(),new f.net.Socket()], callbacks=[];
for (const socket of sockets) socket.on('error', cause=>assert.equal(cause.code,'ERR_SOCKET_CLOSED'));
for (let index=0;index<16;++index) {
  assert.equal(sockets[index%2].write('x', cause=>{
    assert.equal(cause.code,'ERR_SOCKET_CLOSED'); callbacks.push(index);
    if (!index) assert.throws(()=>sockets[1].write('x'), /RESOURCE_EXHAUSTED/);
  }),false);
}
assert.throws(()=>sockets[0].write('x'), /RESOURCE_EXHAUSTED/);
assert.deepEqual(callbacks,[]); await turn();
assert.deepEqual(callbacks,Array.from({length:16},(_,i)=>i));
assert.equal(sockets[0].write('x', cause=>callbacks.push(cause.code)),false);
await turn(); assert.equal(callbacks.at(-1),'ERR_SOCKET_CLOSED'); assert.deepEqual(f.calls,[]);

const trace=[], finished=deferred();
const active=fixture({write(){assert.fail('write after end must not reach the peer')}});
const live=active.net.connect(12345,'127.0.0.1');
live.on('error',cause=>{assert.equal(cause.code,'ERR_STREAM_WRITE_AFTER_END');trace.push('error')});
live.once('close',hadError=>{assert.equal(hadError,true);trace.push('close');finished.resolve()});
live.once('connect',()=>{
  live.end(); assert.equal(live.write('x',cause=>{
    assert.equal(cause.code,'ERR_STREAM_WRITE_AFTER_END');trace.push('callback');
  }),false);
});
await finished.promise; assert.deepEqual(trace,['callback','error','close']); active.transport.assertEmpty();
""")

    def test_uncertain_closed_write_scheduling_retains_its_single_shared_slot(self):
        self.javascript(r"""
const t=target(), queued=[], fault=new Error('original scheduling refusal');
let refuse=true, calls=0;
t.queueMicrotask=action=>{queued.push(action);if(refuse){refuse=false;throw fault}};
const transport=createNodeNetTransport({},t,()=>({}));
const net=createNodeNetModule(transport,Buffer,()=>false,t), first=new net.Socket(), other=new net.Socket();
assert.throws(()=>first.write('x',()=>++calls), cause=>cause===fault);
queued.shift()();
assert.equal(calls,0); assert.equal(first.destroyed,false);
other.on('error',()=>{});
for(let i=0;i<15;++i)assert.equal(other.write('x',()=>++calls),false);
assert.throws(()=>other.write('x'), /RESOURCE_EXHAUSTED/);
while(queued.length)queued.shift()();
assert.equal(calls,15); transport.assertEmpty();
""")

    def test_active_empty_write_keeps_its_record_when_queue_admission_throws(self):
        self.javascript(r"""
const t = target(), refused = new Error('queue admission failed');
const original = t.queueMicrotask.bind(t);
let refuse = false, retained, deliveries = 0, writes = 0;
t.queueMicrotask = job => {
  if (!refuse) return original(job);
  refuse = false;
  retained = job;
  throw refused;
};
const transport = createNodeNetTransport({
  connect: () => settled({}),
  write: (_, bytes) => { ++writes; return settled(bytes.length); },
}, t, () => ({}));
const net = createNodeNetModule(transport, Buffer, () => false, t);
const open = net.createConnection(12345, '127.0.0.1');
await new Promise(resolve => open.once('connect', resolve));
refuse = true;
assert.throws(() => open.write('', () => ++deliveries), error => error === refused);
assert.equal(typeof retained, 'function');
retained();
assert.equal(deliveries, 0);
assert.equal(writes, 0);
const other = new net.Socket();
other.on('error', () => {});
for (let i = 0; i < 15; ++i) other.write('x', () => ++deliveries);
assert.throws(() => other.write('x'), error => error.code === 'ERR_LSF_RESOURCE_EXHAUSTED');
await turn();
assert.equal(deliveries, 15);
""")

    def test_shared_queue_reserves_actual_bytes_before_either_socket_copies(self):
        self.javascript(r"""
const gate=deferred(),doneA=deferred(),doneB=deferred(),chunks=[];
const f=fixture({connect(){return {promise:gate.promise,borrowReleased:Promise.resolve()}},
 write(_,bytes){chunks.push([...bytes.subarray(0,2)]);return settled(bytes.length)}});
const a=f.net.connect(12345,'127.0.0.1'),b=f.net.connect(12345,'127.0.0.1');
a.on('error',doneA.reject).once('close',doneA.resolve);
b.on('error',doneB.reject).once('close',doneB.resolve);
const large=new Uint8Array(65535);large[0]=42;
assert.equal(a.write(large),false);large[0]=10;
let encodes=0;const encode=TextEncoder.prototype.encode;
try {
 TextEncoder.prototype.encode=function(...args){++encodes;return Reflect.apply(encode,this,args)};
 assert.throws(()=>b.write('üü'),e=>e.code==='ERR_LSF_RESOURCE_EXHAUSTED');
 assert.equal(encodes,0);
 // Node's byteLength estimate is three. The permissive decoder produces one.
 assert.equal(Buffer.byteLength('61zzzz','hex'),3);
 assert.equal(b.write('61zzzz','hex'),true);assert.equal(b.writableLength,1);
 assert.equal(b.write('!!!!','base64'),true);assert.equal(b.writableLength,1);
 assert.throws(()=>b.write('x'),e=>e.code==='ERR_LSF_RESOURCE_EXHAUSTED');
 assert.equal(encodes,0);
} finally {TextEncoder.prototype.encode=encode;}
gate.resolve(f.connection);a.resume();b.resume();a.end();b.end();
await Promise.all([doneA.promise,doneB.promise]);assert(chunks.some(x=>x[0]===42));
assert(chunks.some(x=>x[0]===97));f.transport.assertEmpty();

const held=deferred(),g=fixture({connect(){return {promise:held.promise,borrowReleased:Promise.resolve()}}});
const left=g.net.connect(12345,'127.0.0.1'),right=g.net.connect(12345,'127.0.0.1');
const doneL=deferred(),doneR=deferred();left.on('error',doneL.reject).once('close',doneL.resolve);
right.on('error',doneR.reject).once('close',doneR.resolve);
const originalSet=Uint8Array.prototype.set,full=new Uint8Array(65536),fault=Error('copy-refused');let attempted=0;
try {
 Uint8Array.prototype.set=function(value,...args){
  if(value===full){++attempted;assert.throws(()=>right.write('x'),e=>e.code==='ERR_LSF_RESOURCE_EXHAUSTED');throw fault;}
  return Reflect.apply(originalSet,this,[value,...args]);
 };
 assert.throws(()=>left.write(full),e=>e===fault);
} finally {Uint8Array.prototype.set=originalSet;}
assert.equal(attempted,1);assert.equal(left.writableLength,0);
assert.equal(right.write(full),false);assert.equal(right.writableLength,65536);
held.resolve(g.connection);left.resume();right.resume();left.end();right.end();
await Promise.all([doneL.promise,doneR.promise]);g.transport.assertEmpty();
""")

    def test_held_read_allows_sibling_partial_write_copy_then_normal_close(self):
        self.javascript(r"""
const held=deferred(),ack=deferred(),started=deferred(),bytes=new Uint8Array([65,66]);
const written=[];let read=0,drops=0;
const chunk={[Symbol.dispose](){++drops;bytes.fill(0)}};
const f=fixture({read(){if(read++===0){started.resolve();return {promise:held.promise,borrowReleased:ack.promise,cancel(){held.reject(Error('cancel'));return ack.promise}}}return settled(undefined)},
 write(_,part){written.push([...part]);return settled(Math.min(part.length,2))},chunkBytes:()=>settled(bytes)});
const socket=f.net.connect(32123,'127.0.0.1'),closed=deferred(),events=[];let copied;
socket.on('error',closed.reject).once('close',had=>{assert.equal(had,false);events.push('close');closed.resolve()});
socket.on('data',value=>{copied=value;events.push('data');socket.end()});
socket.on('finish',()=>events.push('finish')).on('end',()=>events.push('end'));
await started.promise;
await new Promise((resolve,reject)=>socket.write('abc',error=>error?reject(error):resolve()));
assert.deepEqual(written,[[97,98,99],[99]]);assert.throws(f.t.__lsfNodeNetRootCheck,/unclosed/);
held.resolve(chunk);ack.resolve();await closed.promise;
assert.equal(copied.toString(),'AB');assert.equal(drops,1);assert.equal(socket.bytesWritten,3);
assert.equal(events[0],'data');assert.equal(events.at(-1),'close');f.t.__lsfNodeNetRootCheck();
""")

    def test_destroy_keeps_registry_until_original_borrow_ack_and_consuming_close(self):
        self.javascript(r"""
const held=deferred(),ack=deferred(),started=deferred(),closeAck=deferred();let cancelled=0,closeStarted=0;
const f=fixture({read(){started.resolve();return {promise:held.promise,borrowReleased:ack.promise,cancel(){++cancelled;held.reject(Error('logical cancel'));return ack.promise}}},
 close(){++closeStarted;return {promise:Promise.resolve({}),borrowReleased:closeAck.promise,cancel(){return closeAck.promise}}}});
const socket=f.net.connect(32123,'localhost'),closed=deferred();socket.on('error',closed.reject).on('close',closed.resolve).on('data',()=>{});
await started.promise;assert.equal(socket.destroy(),socket);await turn();
assert.equal(cancelled,1);assert.equal(closeStarted,0);assert.equal(socket.closed,true);
assert.throws(f.t.__lsfNodeNetRootCheck,/unclosed/);ack.resolve();await turn();
assert.equal(closeStarted,1);assert.throws(f.t.__lsfNodeNetRootCheck,/unclosed/);
closeAck.resolve();await closed.promise;assert.equal(socket.closed,true);f.t.__lsfNodeNetRootCheck();
""")

    def test_ack_or_consuming_close_refusal_never_certifies_empty_registry(self):
        self.javascript(r"""
for(const failed of ['ack','close']) {
 const f=fixture(failed==='ack'?{connect:()=>({promise:Promise.resolve({}),borrowReleased:Promise.reject(Error('ack refusal')),cancel(){}})}:
   {close:()=>({promise:Promise.reject(Error('close refusal')),borrowReleased:Promise.resolve(),cancel(){}})});
 const socket=f.net.connect(32123,'localhost'),closed=deferred();let errors=0;
 socket.on('error',()=>++errors).on('close',closed.resolve);
 if(failed==='close'){await turn();socket.destroy()}
 await closed.promise;assert.equal(socket.closed,true);assert.equal(errors,1);
 assert.throws(f.t.__lsfNodeNetRootCheck,/unclosed/);
}
""")

    def test_port_limit_foreign_tokens_and_immutable_same_registry_check(self):
        self.javascript(r"""
const f=fixture(),one=f.transport.reserve(),two=f.transport.reserve();
assert.throws(()=>f.transport.reserve(),/port-limit/);assert.throws(()=>f.transport.connect({},{}),/foreign/);
assert.throws(()=>{f.t.__lsfNodeNetRootCheck=()=>{}},TypeError);
assert.throws(()=>Object.defineProperty(f.t,'__lsfNodeNetRootCheck',{value:()=>{}}),TypeError);
assert.throws(()=>{f.transport.assertEmpty=()=>{}},TypeError);
const old=Array.prototype.splice;Array.prototype.splice=()=>[];
try {assert.throws(f.transport.assertEmpty,/unclosed/)} finally {Array.prototype.splice=old}
for(const token of [one,two]){const op=f.transport.connect(token,{});await op.promise;await op.borrowSettlement;op.assertBorrowReleased();await stopped(f.transport,token);await consumed(f.transport,token)}
f.transport.assertEmpty();assert.throws(()=>f.transport.connect(one,{}),/retired/);
""")

    def test_uncertain_write_never_replays_and_preserves_known_prefix(self):
        self.javascript(r"""
for(const nativeFlag of [true,false]) {
let writes=0;const failure=Object.assign(Error('unknown result'),{payload:{code:'uncertain',acceptedPrefixBytes:1,mayHaveApplied:nativeFlag}});
const f=fixture({write(){if(++writes===1)return settled(2);return {promise:Promise.reject(failure),borrowReleased:Promise.resolve(),cancel(){}}}});
const socket=f.net.connect(32123,'localhost'),closed=deferred();let callback,error;
socket.on('error',value=>error=value).on('close',closed.resolve);
socket.write('abcd',value=>callback=value);await closed.promise;
assert.equal(writes,2);assert.equal(error,callback);assert.equal(error.code,'ERR_LSF_UNCERTAIN');
assert.equal(error.acceptedPrefixBytes,3);assert.equal(error.nativeAcceptedPrefixBytes,1);
assert.equal(error.mayHaveApplied,true);assert.equal(error.nativeMayHaveApplied,nativeFlag);
assert.equal(socket.bytesWritten,3);f.transport.assertEmpty();
}
""")

    def test_backpressure_drain_order_and_end_match_real_node(self):
        self.javascript(r"""
const real=await import('node:net');
// The reference uses actual loopback backpressure; the finite guest below uses
// the real Socket facade and explicit logical-result/borrow-ACK doubles.
async function reference(mode) {
 let peer;const acceptedPeer=deferred(),events=[];
 const server=real.createServer(value=>{peer=value;peer.on('error',()=>{});peer.on('data',()=>{});peer.pause();acceptedPeer.resolve()});
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const socket=new real.Socket({highWaterMark:2}),connected=deferred();
 socket.on('error',connected.reject).once('connect',connected.resolve).connect(server.address().port,'127.0.0.1');
 await connected.promise;await acceptedPeer.promise;
 socket.on('finish',()=>events.push('finish'));
 socket.once('drain',()=>{
  events.push('drain');
  if(mode==='reentrant'||mode==='empty-reentrant')socket.write('z',error=>{assert(error==null);events.push('extra')});
  if(mode==='destroy'||mode==='empty-destroy')socket.destroy();
 });
 let accepted=true,count=0;const bytes=globalThis.Buffer.alloc(65536);
 while(accepted && count<1024) {
  const index=++count;
  accepted=socket.write(bytes,error=>{assert(error==null);events.push('callback:'+index)});
 }
 assert.equal(accepted,false,'reference must reach real backpressure');
 if(mode.startsWith('empty'))socket.write('',error=>{assert(error==null);events.push('empty')});
 if(mode==='queued')socket.write('cd',error=>{assert(error==null);events.push('queued')});
 if(mode==='end')socket.end();
 peer.resume();const deadline=Date.now()+5000;
 while(Date.now()<deadline && (!events.includes('callback:'+count) ||
       ((mode==='reentrant'||mode==='empty-reentrant') && !events.includes('extra')) ||
       (mode.startsWith('empty') && !events.includes('empty')) ||
       (mode==='queued' && !events.includes('queued')) ||
       (mode==='end' && !events.includes('finish')))) await turn();
 assert(events.includes('callback:'+count),'reference final callback missing');
 if(mode==='reentrant'||mode==='empty-reentrant')assert(events.includes('extra'));
 if(mode.startsWith('empty'))assert(events.includes('empty'));
 if(mode==='queued')assert(events.includes('queued'));
 if(mode==='end')assert(events.includes('finish'));
 const trace=events.filter(value=>['drain','extra','empty','queued','finish','callback:'+count].includes(value))
  .map(value=>value==='callback:'+count?'write-callback':value);
 socket.destroy();peer.destroy();await new Promise(resolve=>server.close(resolve));
 return trace;
}
async function guest(mode) {
 const logical=deferred(),ack=deferred(),started=deferred(),connected=deferred(),closed=deferred(),events=[];
 let writes=0,cancels=0;
 const f=fixture({write(_connection,bytes){
  if(++writes===1){assert.equal(bytes.length,2);started.resolve();return {
   promise:logical.promise,borrowReleased:ack.promise,cancel(){++cancels;return Promise.resolve()}}}
  assert.equal(bytes.length,mode==='queued'?2:1);return settled(bytes.length);
 }});
 const socket=new f.net.Socket({highWaterMark:2});
 socket.on('error',closed.reject).once('connect',connected.resolve).once('close',()=>{
  assert(events.includes('write-callback'),'consuming close cannot precede the original callback');
  if(mode.startsWith('empty'))assert(events.includes('empty'),'empty callback retains its close tail');
  if(mode==='reentrant'||mode==='empty-reentrant')assert(events.includes('extra'),'reentrant callback retains its close tail');
  closed.resolve();
 });
 socket.on('finish',()=>events.push('finish'));
 socket.once('drain',()=>{
  events.push('drain');
  if(mode==='reentrant'||mode==='empty-reentrant')socket.write('z',error=>{assert.equal(error,undefined);events.push('extra');socket.destroy()});
  if(mode==='destroy'||mode==='empty-destroy')socket.destroy();
 });
 socket.connect(32123,'127.0.0.1');await connected.promise;
 assert.equal(socket.write('ab',error=>{assert.equal(error,undefined);events.push('write-callback');if(mode==='plain')socket.destroy()}),false);
 await started.promise;
 if(mode.startsWith('empty'))assert.equal(socket.write('',error=>{
  assert.equal(error,undefined);events.push('empty');if(mode!=='empty-reentrant')socket.destroy()
 }),false);
 if(mode==='queued')assert.equal(socket.write('cd',error=>{assert.equal(error,undefined);events.push('queued');socket.destroy()}),false);
 if(mode==='end')socket.end();
 logical.resolve(2);await turn();assert.deepEqual(events,[],'result without borrow ACK cannot complete a write');
 assert(!f.calls.includes('close'));assert.throws(f.transport.assertEmpty,/unclosed/);
 ack.resolve();await closed.promise;
 assert.equal(cancels,0);assert.equal(f.calls.filter(value=>value==='close').length,1);
 f.transport.assertEmpty();return events;
}
for(const mode of ['plain','reentrant','destroy','empty','empty-destroy','empty-reentrant','queued','end']) {
 const expected=await reference(mode);
 const actual=await guest(mode);
 if(mode==='queued') {
  // Node may batch an earlier native write with the final queued write;
  // its earlier callback can then land on either side of drain. The final
  // callback must follow both the earlier callback and drain on either path.
  for(const trace of [expected,actual]) {
   assert.equal(trace.length,3);assert(trace.includes('write-callback'));
   assert(trace.indexOf('drain')>=0 && trace.indexOf('drain')<trace.indexOf('queued'));
   assert(trace.indexOf('write-callback')<trace.indexOf('queued'));
  }
 } else assert.deepEqual(actual,expected,mode);
}
""")

    def test_zero_progress_waits_real_writable_hint_and_backpressure_drains(self):
        self.javascript(r"""
const sequence=[];let writes=0;
const f=fixture({write(_,bytes){sequence.push('write');return settled(++writes===1?0:bytes.length)},ready(){sequence.push('ready');return settled({writable:true})}});
const socket=new f.net.Socket({highWaterMark:2}),events=[];socket.connect(32123,'localhost');
const done=deferred();socket.on('error',done.reject).on('drain',()=>{events.push('drain');socket.destroy()}).on('close',done.resolve);
assert.equal(socket.write('ab',error=>{assert.equal(error,undefined);events.push('written')}),false);
await done.promise;assert.deepEqual(sequence,['write','ready','write']);assert.deepEqual(events,['drain','written']);f.transport.assertEmpty();
""")

    def test_actual_captured_initializer_and_export_guard_fail_closed(self):
        self.javascript(f"""
import {{inlineExportTaskMeta,lazyTaskCompletion}} from {json.dumps((ROOT/'tools/typescript_guest/source_splicer.mjs').as_uri())};
const {{proof,original,changed}}=await capturedInitializer();
const inlined=lazyTaskCompletion(inlineExportTaskMeta(original,parse),parse);
const integrated=nodeNetBindings(inlined,parse,NET_PROFILE,proof.exports);
const inlinedExport=parse(integrated,{{ecmaVersion:'latest',sourceType:'module'}}).body.find(node=>node.id?.name===proof.exports[0][0]);
const rootGuard=inlinedExport.body.body.find(node=>node.type==='TryStatement').block.body;
assert.equal(rootGuard[0].type,'BlockStatement');
assert.equal(rootGuard[1].expression.right.callee.property.name,'beginAcceptedClose');
assert.equal(rootGuard[2].consequent.expression.type,'AwaitExpression');
assert.equal(rootGuard[3].expression.callee.name,'__lsfNodeNetRootCheck');
const changedReturn=inlined.replace('ret = await fn();','ret = 0;');
assert.notEqual(changedReturn,inlined);
assert.throws(()=>nodeNetBindings(changedReturn,parse,NET_PROFILE,proof.exports),/shape/);
assert.equal(nodeNetBindings(original,()=>{{throw Error('must not parse')}},undefined),original);
const tree=parse(changed,{{ecmaVersion:'latest',sourceType:'module'}});
const run=tree.body.find(node=>node.id?.name===proof.exports[0][0]);
const guarded=run.body.body.find(node=>node.type==='TryStatement');
assert.equal(guarded.block.body.length,4);
assert.equal(guarded.block.body[1].expression.right.callee.property.name,'beginAcceptedClose');
assert.equal(guarded.block.body[2].consequent.expression.type,'AwaitExpression');
assert.equal(guarded.block.body[3].expression.callee.name,'__lsfNodeNetRootCheck');
assert.equal(guarded.handler.body.body[3].expression.callee.property.name,'exit');
for(const altered of [original.replace(/ret = await +_withGlobalCurrentTaskMetaAsync/,'ret = await changedWrapper'),
 original.slice(0,original.indexOf('async function '+proof.exports[0][0]))+
 original.slice(original.indexOf('async function '+proof.exports[0][0])).replace('task.setErrored(err);','task.otherError(err);'),
 'import x from "x";\\n'+original,
 original.replace('errMsg: taskErr.message','errMsg: other.message')])
 {{assert.notEqual(altered,original);assert.throws(()=>nodeNetBindings(altered,parse,NET_PROFILE,proof.exports),/shape/);}}
const modules=new Map(),content={{Promise,TextEncoder,TextDecoder,__lsfAsyncImportBridge:{{beginOwnPlans(...v){{assert.deepEqual(v,[2,0,0]);}}}}}};
const scope={{contentGlobal:content,$bindings:[{{buffer:new ArrayBuffer(65536)}},()=>0,...Array(22).fill(()=>0)],
 defineBuiltinModule(name,exports){{modules.set(name,exports)}},TextEncoder,TextDecoder,console}};
vm.runInNewContext(a.applicationRealmImportPromises(changed),scope,{{timeout:3000}});
assert(modules.has(NET_PRIVATE));modules.get(NET_PRIVATE).assertEmpty();
const token=modules.get(NET_PRIVATE).reserve();assert.throws(content.__lsfNodeNetRootCheck,/unclosed/);
assert.throws(()=>{{content.__lsfNodeNetRootCheck=()=>{{}}}},TypeError);
assert.equal(typeof token,'object');
""", parser=True)

    def test_direct_boolean_return_validates_both_canonical_lowerings(self):
        self.javascript(r"""
const {proof,original}=await capturedInitializer();
const [name,indirect]=proof.exports[0];
const syntax=parse(original,{ecmaVersion:'latest',sourceType:'module'});
const fn=syntax.body.find(node=>node.id?.name===name);
const originalTry=fn.body.body.find(node=>node.type==='TryStatement');
// Reuse the captured initializer up through its original application call and
// rejection handling. Use the pinned generator's direct bool success epilogue.
const prefix=original.slice(fn.start,originalTry.end).replace(name+'(arg0, arg1, arg2)',name+'(arg0, arg1)');
assert.notEqual(prefix,original.slice(fn.start,originalTry.end));
const result='ret ? 1 : 0';
const source=(resolve,returned)=>original.slice(0,fn.start)+prefix+
  '\n  task.resolve(['+resolve+']);\n  task.exit();\n  return '+returned+';\n}'+original.slice(fn.end);
const direct={...indirect,ret:'i32',retptr:false,retsize:0};
const checked=(code,abi=direct)=>nodeNetBindings(code,parse,NET_PROFILE,[[name,abi]]);
const integrated=checked(source(result,result));
const body=parse(integrated,{ecmaVersion:'latest',sourceType:'module'}).body.find(node=>node.id?.name===name).body;
const publishing=body.body.at(-1);
assert.equal(publishing.type,'TryStatement');
assert.equal(publishing.block.body.at(-1).argument.type,'ConditionalExpression');
assert.equal(publishing.finalizer.body[0].expression.callee.property.name,'endRootReturn');
for(const [resolve,returned] of [[result,'ret ? 0 : 1'],['ret ? 0 : 1',result],[result,'ret'],['ret',result]])
  assert.throws(()=>checked(source(resolve,returned)),/binding-shape/);
assert.throws(()=>checked(source(result,result),{...direct,ret:'i64'}),/binding-shape/);
assert.throws(()=>checked(source(result,result),{...direct,retptr:true}),/binding-shape/);
""", parser=True)

    def test_actual_lowering_and_original_resolve_callbacks_cannot_admit_sockets(self):
        self.javascript(r"""
const {script}=await capturedInitializer(),modules=new Map();
class Encoder extends TextEncoder {}
const content={Promise,TextEncoder:Encoder,TextDecoder,__lsfAsyncImportBridge:{beginOwnPlans(...v){assert.deepEqual(v,[2,0,0]);}}};
const memory={buffer:new ArrayBuffer(65536)};
const scope=vm.createContext({contentGlobal:content,$bindings:[memory,()=>32,...Array(22).fill(()=>0)],
 defineBuiltinModule(name,value){modules.set(name,value)},TextEncoder:Encoder,TextDecoder,console});
vm.runInContext(script,scope,{timeout:3000});
const transport=modules.get(NET_PRIVATE),attempts=[];
scope.onResult=()=>{attempts.push('onResolve');assert.throws(()=>transport.reserve(),/canonical-return-admission/)};
vm.runInContext(`const originalCreateTask=createNewCurrentTask;
createNewCurrentTask=(args)=>{const original=originalCreateTask(args);original[0].registerOnResolveHandler(onResult);return original;};
api100Run=()=> 'real string';`,scope);
Object.defineProperty(Encoder.prototype,'encode',{configurable:true,get(){
 attempts.push('lowering-getter');assert.throws(()=>transport.reserve(),/canonical-return-admission/);
 return TextEncoder.prototype.encode;
}});
await scope[proofName(script)](0,123,0);
assert.deepEqual(attempts,['lowering-getter','onResolve']);transport.assertEmpty();
// The same ORIGINAL lowering helper can throw. Its exception is preserved,
// and finally releases only this successfully acquired synchronous fence.
const marker=Error('original-lowering-error');
Object.defineProperty(Encoder.prototype,'encode',{configurable:true,get(){throw marker}});
await assert.rejects(scope[proofName(script)](0,123,0),error=>error===marker);
const owner=transport.beginRootReturn();assert.throws(()=>transport.beginRootReturn(),/nested-root-return/);
assert.throws(()=>transport.reserve(),/canonical-return-admission/);
assert.throws(()=>transport.connect({},{}),/canonical-return-admission/);
assert.throws(()=>transport.endRootReturn({}),/root-return-not-held/);
transport.endRootReturn(owner);transport.assertEmpty();
const token=transport.reserve();assert.equal(typeof token,'object');assert.throws(transport.assertEmpty,/unclosed/);
function proofName(value){return parse(value,{ecmaVersion:'latest',sourceType:'module'}).body.find(node=>node.id?.name.startsWith('export_')).id.name;}
""", parser=True)

    def test_actual_generated_root_awaits_accepted_end_eof_ack_close_and_notification_tail(self):
        self.javascript(self.captured_ack_fixture() + r"""
const f=await ackFixture('eof','hold-close');let completed=false,closeTail=false;
const root=f.runApplication(()=>new Promise((yes,no)=>{
 const socket=f.net.connect(12345,'127.0.0.1');socket.on('error',no);
 socket.once('connect',()=>{socket.end();yes('ready')});
 socket.on('close',()=>{assert.equal(completed,false);assert.throws(f.original.assertEmpty,/unclosed/);
  assert.throws(()=>f.net.connect(12345,'127.0.0.1'),/canonical-return-admission/);closeTail=true});
}));
root.then(()=>{completed=true});
for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='read');++i)await turn();
const read=[...f.records.values()].find(r=>r.kind==='read');assert(read?.finished);
assert.equal(completed,false);assert.equal(closeTail,false);
assert.throws(()=>f.original.reserve(),/canonical-return-admission/);
assert.throws(()=>f.original.beginAcceptedClose(),/nested-root-return/);
assert.throws(()=>f.original.endRootReturn({}),/root-return-not-held/);
read.ack.resolve();
for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='close');++i)await turn();
const close=[...f.records.values()].find(r=>r.kind==='close');assert(close?.finished);
assert.equal(completed,false);assert.equal(closeTail,false);assert.equal(f.drops,0);
close.ack.resolve();await root;
assert.equal(completed,true);assert.equal(closeTail,true);f.original.assertEmpty();
assert([...f.records.values()].every(r=>r.finished));
""", parser=True)

    def test_accepted_close_fence_is_lazy_exact_owned_and_refuses_open_siblings(self):
        self.javascript(r"""
let allocations=0;class P extends Promise{constructor(executor){++allocations;super(executor)}}
const t={...target(),Promise:P},transport=createNodeNetTransport({},t,()=>({}));
Object.defineProperty(Object.prototype,'promise',{configurable:true,get(){throw Error('inherited promise getter')}});
let empty;try{empty=transport.beginAcceptedClose();assert.equal(empty.promise,undefined);assert.equal(Object.hasOwn(empty,'promise'),true)}
finally{delete Object.prototype.promise}assert.equal(allocations,0);
assert.throws(()=>transport.endRootReturn({}),/root-return-not-held/);
assert.throws(()=>transport.beginAcceptedClose(),/nested-root-return/);
assert.throws(()=>transport.reserve(),/canonical-return-admission/);transport.endRootReturn(empty);
const one=transport.reserve(),two=transport.reserve();transport.acceptTerminal(one);
assert.throws(()=>transport.beginAcceptedClose(),/unclosed/);
// Refused acquisition did not fence an unrelated live owner or mint success.
assert.throws(()=>transport.connect({},{}),/foreign/);assert.throws(transport.assertEmpty,/unclosed/);
transport.acceptTerminal(two);const owner=transport.beginAcceptedClose();assert(owner.promise instanceof P);
assert.equal(allocations,1);assert.throws(()=>transport.endRootReturn(empty),/root-return-not-held/);
const caught=owner.promise.then(()=>assert.fail('poison cannot complete'),error=>assert.equal(error,undefined));
transport.poison(one,undefined);await caught;assert.throws(transport.assertEmpty,/unclosed/);
transport.endRootReturn(owner);assert.throws(()=>transport.beginAcceptedClose(),error=>error===undefined);
""")

    def test_actual_generated_close_join_keeps_undefined_rejection_through_original_task_exit(self):
        self.javascript(self.captured_ack_fixture() + r"""
for(const original of [undefined,Object.freeze({get message(){throw Error('rejection getter must not run')}})]) {
const f=await ackFixture('eof','hold-close');
const root=f.runApplication(()=>new Promise((yes,no)=>{
 const socket=f.net.connect(12345,'127.0.0.1');socket.on('error',()=>{});
 socket.once('connect',()=>{socket.end();yes('ready')});
}));
const failed=assert.rejects(root,error=>error===original);
for(let i=0;i<16&&![...f.records.values()].some(r=>r.kind==='read');++i)await turn();
const read=[...f.records.values()].find(r=>r.kind==='read');assert(read?.finished);
read.ack.reject(original);await failed;assert.throws(f.original.assertEmpty,/unclosed/);
}
""", parser=True)

    def test_accepted_destroy_join_waits_distinct_cancel_and_borrow_ack_then_close_tail(self):
        self.javascript(r"""
const logical=deferred(),borrow=deferred(),cancel=deferred(),started=deferred(),closeAck=deferred();let cancels=0,closeStarts=0,tail=false;
const f=fixture({read(){started.resolve();return {promise:logical.promise,borrowReleased:borrow.promise,
 cancel(){++cancels;logical.reject(Error('original cancellation'));return cancel.promise}}},
 close(){++closeStarts;return {promise:Promise.resolve({}),borrowReleased:closeAck.promise,cancel(){return closeAck.promise}}}});
const socket=f.net.connect(12345,'127.0.0.1');socket.on('error',()=>assert.fail('cancelled read must not become error'));
socket.on('data',()=>assert.fail('cancelled read must not deliver'));socket.on('close',()=>{tail=true;assert.throws(f.transport.assertEmpty,/unclosed/)});
await started.promise;socket.destroy();const owner=f.transport.beginAcceptedClose();let complete=false;
owner.promise.then(()=>{complete=true});assert.equal(cancels,1);
borrow.resolve();await turn();assert.equal(complete,false);assert.equal(closeStarts,0);
cancel.resolve();await turn();assert.equal(complete,false);assert.equal(tail,false);assert.equal(closeStarts,1);
closeAck.resolve();await owner.promise;assert.equal(complete,true);assert.equal(tail,true);f.transport.assertEmpty();
f.transport.endRootReturn(owner);
""")

    def test_paused_end_buffers_one_window_until_consumer_and_actual_eof(self):
        self.javascript(r"""
// The ordinary Node client keeps the reply until a later data listener.
const {createServer,createConnection}=await import('node:net');
const peerSent=deferred(),nativeClosed=deferred(),nativeEvents=[];
const server=createServer(peer=>peer.once('data',()=>{peer.end('AB');peerSent.resolve()}));
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const native=createConnection(server.address().port,'127.0.0.1');
native.on('error',nativeClosed.reject).on('end',()=>nativeEvents.push('end')).on('close',()=>{nativeEvents.push('close');nativeClosed.resolve()});
native.once('connect',()=>native.end('x'));await peerSent.promise;await turn();
assert.deepEqual(nativeEvents,[]);native.on('data',bytes=>nativeEvents.push('data:'+bytes.toString()));
await nativeClosed.promise;await new Promise((resolve,reject)=>server.close(error=>error?reject(error):resolve()));
assert.deepEqual(nativeEvents,['data:AB','end','close']);

const logical=deferred(),readAck=deferred(),started=deferred(),copyAck=deferred(),copyStarted=deferred();
let reads=0,copied=0,joined=false;const events=[];
const f=fixture({read(){++reads;if(reads===1){started.resolve();return {promise:logical.promise,borrowReleased:readAck.promise,cancel(){return readAck.promise}}}
 return settled(undefined)},
 chunkBytes(){++copied;copyStarted.resolve();return {promise:Promise.resolve(new Uint8Array([65,66])),
 borrowReleased:copyAck.promise,cancel(){return copyAck.promise}}}});
const socket=f.net.connect(12345,'127.0.0.1');
socket.on('error',error=>{throw error}).on('end',()=>events.push('end')).on('close',()=>events.push('close'));
socket.once('connect',()=>socket.end('x'));await started.promise;
const owner=f.transport.beginAcceptedClose();owner.promise.then(()=>{joined=true});
logical.resolve(f.chunk);await turn();assert.equal(copied,0);assert.equal(f.drops,0);
readAck.resolve();await copyStarted.promise;await turn();assert.equal(f.drops,0);assert.equal(joined,false);
copyAck.resolve();await turn();
assert.equal(copied,1);assert.equal(f.drops,1);assert.equal(socket.bytesWritten,1);assert.equal(socket.bytesRead,2);
assert.equal(socket.readableEnded,false);assert.deepEqual(events,[]);assert.equal(reads,1);
assert.equal(joined,false);assert.equal(f.calls.includes('close'),false);assert.throws(f.transport.assertEmpty,/unclosed/);
 socket.on('ready',()=>{}).on('data',bytes=>events.push('data:'+bytes.toString()));
// A separate synchronous tail can progress before resume's queued delivery.
// It must not start the EOF read ahead of the buffered data.
socket.emit('ready');assert.equal(reads,1);
await owner.promise;assert.deepEqual(events,['data:AB','end','close']);assert.equal(reads,2);
f.transport.assertEmpty();f.transport.endRootReturn(owner);

// Resuming after the paused read started but before its acknowledgement must
// deliver that same result and cannot turn it into an unsupported-operation fault.
const pending=deferred(),pendingAck=deferred(),pendingStarted=deferred();let pendingReads=0;const resumed=[];
const g=fixture({read(){if(++pendingReads===1){pendingStarted.resolve();return {promise:pending.promise,
 borrowReleased:pendingAck.promise,cancel(){return pendingAck.promise}}}return settled(undefined)}});
const s=g.net.connect(12345,'127.0.0.1');s.on('error',error=>{throw error}).on('end',()=>resumed.push('end'));
s.once('connect',()=>s.end());await pendingStarted.promise;const joinedOwner=g.transport.beginAcceptedClose();
pending.resolve(g.chunk);await turn();s.on('data',bytes=>resumed.push('data:'+bytes.toString()));
assert.deepEqual(resumed,[]);pendingAck.resolve();await joinedOwner.promise;
assert.deepEqual(resumed,['data:AB','end']);assert.equal(g.drops,1);assert.equal(pendingReads,2);
g.transport.assertEmpty();g.transport.endRootReturn(joinedOwner);

// Explicit destroy may discard unread guest data, but must still retire the
// already acknowledged native chunk and connection before completing close.
const received=deferred();let discardReads=0;
const h=fixture({read(){++discardReads;received.resolve();return settled(h.chunk)}});
const discarded=h.net.connect(12345,'127.0.0.1');discarded.on('error',error=>{throw error});
discarded.once('connect',()=>discarded.end());await received.promise;await turn();
assert.equal(h.drops,1);assert.equal(discardReads,1);assert.equal(discarded.readableEnded,false);
const destroyedOwner=h.transport.beginAcceptedClose();discarded.destroy();await destroyedOwner.promise;
assert.equal(discarded.readableEnded,false);h.transport.assertEmpty();h.transport.endRootReturn(destroyedOwner);
""")

    def test_actual_generated_handoff_captures_resolver_before_application_mutation(self):
        self.javascript(r"""
const {script}=await capturedInitializer(),native=deferred(),ack=deferred(),reason={logicalCancellation:true};
const application=vm.createContext({TextEncoder,TextDecoder});
const content=vm.runInContext('globalThis',application),originalResolve=content.Promise.resolve;
const handle=Object.freeze({});let watched=0,finished=0,cancelled=0,borrowed=0,mutatorCalls=0;
content.__lsfAsyncImportBridge={beginOwnPlans(...v){assert.deepEqual(v,[2,0,0]);},reserve(){return 7},watchBorrow(id){assert.equal(id,7);++watched;return handle},
 lift(value){return value},delivered(_id,value){return value},finish(id){assert.equal(id,7);++finished},
 borrowReleased(value){assert.equal(value,handle);++borrowed;return ack.promise},
 cancelBorrow(value){assert.equal(value,handle);++cancelled;native.reject(reason);return ack.promise}};
let allocated=1024;const bindings=[{buffer:new ArrayBuffer(65536)},(_ptr,_old,_align,size)=>{const at=allocated;allocated+=size;return at},
 (id)=>{assert.equal(id,7);return native.promise},...Array(21).fill(()=>0)];
const initializer=vm.createContext({contentGlobal:content,$bindings:bindings,defineBuiltinModule(){},TextEncoder,TextDecoder,console});
vm.runInContext(script,initializer,{timeout:3000});
content.Promise.resolve=function(value){++mutatorCalls;return Reflect.apply(originalResolve,this,[mutatorCalls===1?value:undefined])};
const start=vm.runInContext('__lsfBorrowCalls.connect',initializer);
const operation=start({host:'127.0.0.1',port:12345,transport:'tcp',timeoutMillis:undefined});
const rejected=assert.rejects(operation.promise,error=>error===reason);
let released=false,cancelAck=false;const release=operation.borrowReleased;release.then(()=>released=true);
const cancel=operation.cancel();cancel.then(()=>cancelAck=true);await rejected;await turn();
assert.equal(watched,1);assert.equal(finished,1);assert.equal(borrowed,1);assert.equal(cancelled,1);
assert.equal(released,false);assert.equal(cancelAck,false);assert.equal(mutatorCalls,0);
ack.resolve();await release;await cancel;assert.equal(released,true);assert.equal(cancelAck,true);
""", parser=True)

    def test_iterator_can_return_to_a_live_socket_and_resume_from_the_next_chunk(self):
        self.javascript(r"""
const payloads = [Uint8Array.of(97), Uint8Array.of(98)];
let optionsRead = 0, drops = 0;
const f = fixture({read() {
  const bytes = payloads.shift();
  return settled(bytes && {bytes, [Symbol.dispose]() { ++drops; }});
}, chunkBytes: chunk => settled(chunk.bytes)});
const socket = new f.net.Socket(), closed = deferred();
socket.once('close', closed.resolve);
for (const options of [null, 1, [], false]) {
  assert.throws(() => socket.iterator(options), e => e instanceof TypeError && e.code === 'ERR_INVALID_ARG_TYPE');
}
const first = socket.iterator({get destroyOnReturn() { ++optionsRead; return false; }});
socket.connect(12345, 'localhost');
assert.equal((await first.next()).value.toString(), 'a');
assert.equal(optionsRead, 0);
assert.deepEqual(await first.return('first'), {value:'first', done:true});
assert.equal(optionsRead, 1); assert.equal(socket.destroyed, false);
assert.deepEqual(await first.next(), {value:undefined, done:true});
const second = socket.iterator();
assert.equal((await second.next()).value.toString(), 'b');
assert.deepEqual(await second.next(), {value:undefined, done:true});
await closed.promise;
assert.equal(await socket[Symbol.asyncDispose](), undefined);
assert.equal(socket.bytesRead, 2); assert.equal(drops, 2); f.transport.assertEmpty();
""")

    def test_async_disposal_stays_pending_until_the_consuming_close_releases_its_borrow(self):
        self.javascript(r"""
const entered = deferred(), logical = deferred(), released = deferred();
const f = fixture({close() {
  entered.resolve();
  return {promise:logical.promise, borrowReleased:released.promise, cancel(){return Promise.resolve();}};
}});
const socket = new f.net.Socket(), ready = deferred();
const events = []; socket.on('error', e => events.push(e.code));
socket.once('connect', ready.resolve); socket.connect(12345, 'localhost'); await ready.promise;
let finished = false;
const first = socket[Symbol.asyncDispose]().then(value => { finished = true; return value; });
const second = assert.rejects(socket[Symbol.asyncDispose](), e => e.name === 'AbortError' && e.code === 'ABORT_ERR');
await entered.promise; assert.equal(socket.destroyed, true); assert.equal(finished, false);
logical.resolve({}); await turn(); assert.equal(finished, false);
released.resolve(); assert.equal(await first, undefined); await second;
assert.deepEqual(events, ['ABORT_ERR']);
await assert.rejects(socket[Symbol.asyncDispose](), e => e.code === 'ABORT_ERR');
f.transport.assertEmpty();
const original = new Error('ordinary connection closed');
const rejected = new f.net.Socket(); rejected.on('error', () => {}); rejected.destroy(original);
await assert.rejects(rejected[Symbol.asyncDispose](), e => e === original);
const early = new f.net.Socket(); early.destroy();
await assert.rejects(early[Symbol.asyncDispose](), e => e.code === 'ERR_STREAM_PREMATURE_CLOSE');
""")

    def test_async_iterator_pulls_acknowledged_buffers_in_order_and_reaches_eof(self):
        self.javascript(r"""
const payloads = [new Uint8Array([97,98,99]), new Uint8Array([100,101,102])];
let reads = 0, drops = 0;
const f = fixture({read() {
  ++reads; const bytes = payloads.shift();
  return settled(bytes && {bytes,[Symbol.dispose]() { ++drops; }});
}, chunkBytes: chunk => settled(chunk.bytes)});
const socket = new f.net.Socket(), closed = deferred();
socket.once('close', closed.resolve);
const it = socket[Symbol.asyncIterator]();
assert.equal(socket.readableFlowing, null);
assert.equal(it[Symbol.asyncIterator](), it);
const first = it.next(), second = it.next();
assert.equal(socket.readableFlowing, false);
socket.connect(12345, 'localhost');
assert.equal((await first).value.toString(), 'abc');
assert.equal((await second).value.toString(), 'def');
assert.deepEqual(await it.next(), {value:undefined, done:true});
assert.deepEqual(await it.next(), {value:undefined, done:true});
await closed.promise;
assert.equal(reads, 3); assert.equal(drops, 2); assert.equal(socket.bytesRead, 6);
assert.equal(socket.readableLength, 0); f.transport.assertEmpty();
""")

    def test_async_iterator_early_return_aborts_the_original_socket_after_one_read(self):
        self.javascript(r"""
let reads = 0, drops = 0;
const f = fixture({read() { ++reads; return settled({[Symbol.dispose]() { ++drops; }}); }});
const socket = new f.net.Socket(), errors = [], closed = deferred();
socket.on('error', e => errors.push(e.code)).once('close', closed.resolve);
socket.connect(12345, 'localhost');
const it = socket[Symbol.asyncIterator]();
assert.equal((await it.next()).value.toString(), 'AB');
assert.deepEqual(await it.return('sentinel'), {value:'sentinel',done:true});
assert.equal(socket.destroyed, true); await closed.promise;
assert.deepEqual(errors,['ABORT_ERR']); assert.equal(reads,1); assert.equal(drops,1);
assert.deepEqual(await it.next(), {value:undefined,done:true});
assert.equal(f.calls.filter(v=>v==='close').length,1); f.transport.assertEmpty();
""")

    def test_async_iterator_caps_pending_requests_and_preserves_original_read_failure(self):
        self.javascript(r"""
const f=fixture(), socket=new f.net.Socket(), it=socket[Symbol.asyncIterator]();
const original=Object.assign(new Error('outside-read'),{code:'EUSER'});
const results=Promise.allSettled(Array.from({length:16},()=>it.next()));
const other=new f.net.Socket()[Symbol.asyncIterator]();
await assert.rejects(other.next(), e=>e.code==='ERR_LSF_RESOURCE_EXHAUSTED');
socket.destroy(original);
const observations=await results;
assert.equal(observations[0].reason,original);
assert.ok(observations.slice(1).every(row=>row.status==='fulfilled' && row.value.done));
assert.deepEqual(await other.return('unused'),{value:'unused',done:true});
assert.deepEqual(f.calls,[]); f.transport.assertEmpty();
""")

    def test_nested_cork_preserves_the_original_partial_write_and_end_releases_queued_bytes(self):
        self.javascript(r"""
const first = deferred(), connected = deferred(), closed = deferred(), sent = [], callbacks = [];
const f = fixture({write(_, bytes) {
  sent.push(Buffer.from(bytes).toString());
  return sent.length === 1 ? {...settled(0), promise: first.promise} : settled(bytes.length);
}});
const socket = new f.net.Socket({allowHalfOpen: true, highWaterMark: 2});
socket.on('error', closed.reject).on('close', closed.resolve).on('finish', () => socket.destroy());
socket.connect(12345, 'localhost', connected.resolve); await connected.promise;
assert.equal(socket.cork(), undefined); socket.cork();
assert.equal(socket.write('abc', () => callbacks.push('abc')), false);
socket.write('d', () => callbacks.push('d')); assert.equal(socket.writableLength, 4);
socket.uncork(); await turn(); assert.deepEqual(sent, []); assert.equal(socket.writableCorked, 1);
socket.uncork(); await turn(); assert.deepEqual(sent, ['abc']);
socket.cork(); first.resolve(1); await turn(); await turn();
assert.deepEqual(sent, ['abc', 'bc']); assert.deepEqual(callbacks, ['abc']);
assert.equal(socket.writableLength, 1); assert.equal(socket.writableNeedDrain, true);
socket.cork(); socket.end('e', () => callbacks.push('end'));
assert.equal(socket.writableCorked, 0); await closed.promise;
assert.deepEqual(sent, ['abc', 'bc', 'd', 'e']); assert.deepEqual(callbacks, ['abc', 'd', 'end']);
assert.equal(socket.bytesWritten, 5); f.transport.assertEmpty();
""")

    def test_destroy_of_corked_writes_retires_callbacks_without_contact(self):
        self.javascript(r"""
const connected = deferred(), closed = deferred(), sent = [], errors = [];
const f = fixture({write(_, bytes) { sent.push(bytes); return settled(bytes.length); }});
const socket = f.net.connect(12345, 'localhost', connected.resolve);
socket.on('error', closed.reject).on('close', closed.resolve); await connected.promise;
socket.cork(); socket.write('x', err => errors.push(err.code)); socket.write('', err => errors.push(err.code));
socket.destroy(); await closed.promise; await turn();
assert.deepEqual(sent, []); assert.deepEqual(errors, ['ERR_STREAM_DESTROYED', 'ERR_STREAM_DESTROYED']);
assert.equal(socket.writableLength, 0); f.transport.assertEmpty();
const reference = new (await import('node:net')).Socket();
const mirror = new f.net.Socket();
for (const name of ['uncork', 'cork', 'cork', 'uncork', 'destroy', 'cork', 'uncork']) {
  const ordinary = reference[name](), actual = mirror[name]();
  assert.equal(actual === undefined, ordinary === undefined);
  assert.equal(mirror.writableCorked, reference.writableCorked);
}
""")

    def test_empty_write_callbacks_are_deferred_pump_restarts_and_record_limit_is_finite(self):
        self.javascript(r"""
const connect=deferred(),events=[];let writes=0;
const f=fixture({connect:()=>({promise:connect.promise,borrowReleased:Promise.resolve(),cancel(){}}),
 write(_,bytes){++writes;assert.equal(bytes.length,1);return settled(1)}});
const socket=f.net.connect(12345,'localhost'),closed=deferred();
socket.on('error',closed.reject).on('close',closed.resolve).on('finish',()=>socket.destroy());
for(let i=0;i<16;++i)socket.write('',()=>events.push('queued-empty'));
assert.throws(()=>socket.write(''),error=>error.code==='ERR_LSF_RESOURCE_EXHAUSTED');
assert.equal(events.length,0);connect.resolve(f.connection);await turn();assert.equal(events.length,16);assert.equal(writes,0);
socket.write('',()=>events.push('empty'));events.push('returned');
socket.write('x',error=>{assert.equal(error,undefined);events.push('nonempty');socket.end()});
await closed.promise;
assert.deepEqual(events.slice(16),['returned','empty','nonempty']);assert.equal(writes,1);f.transport.assertEmpty();
""")

    def test_factory_options_use_one_idle_timer_and_no_implicit_lookup(self):
        self.javascript('''
const t = target(), timers = new Map(), attempts = [];
let next = 0, reject = false;
t.setTimeout = (fn, delay) => {
  if (reject) throw Error('timer-admission');
  timers.set(++next, {fn, delay}); return next;
};
t.clearTimeout = id => timers.delete(id);
const transport = createNodeNetTransport({
  connect: request => { attempts.push(request); return settled({}); },
  read: () => settled(undefined), close: () => settled({}), shutdown: () => settled({}),
}, t, () => ({}));
const net = createNodeNetModule(transport, Buffer, () => false, t);
const base = {host:'127.0.0.1', port:12345, timeout:40, highWaterMark:3, allowHalfOpen:true};
for (const options of [{port:0}, {timeout:-1}, {timeout:1.5}, {highWaterMark:65536},
                       {lookup(){}}, {allowInternalNetworkInterfaces:true}, {localAddress:'127.0.0.1'}]) {
  assert.throws(() => net.connect({...base, ...options}), e => e.code === 'ERR_INVALID_ARG_VALUE');
}
reject = true;
assert.throws(() => net.connect(base), /timer-admission/);
reject = false;
assert.equal(timers.size, 0); assert.equal(attempts.length, 0); transport.assertEmpty();
let events = 0;
const socket = net.createConnection({...base, allowInternalNetworkInterfaces:false});
socket.on('timeout', () => ++events);
assert.equal(socket.timeout, 40);
assert.equal(socket.writableHighWaterMark, 3);
const old = [...timers.values()][0];
await turn();
assert.equal(attempts.length, 1);
assert.equal(timers.size, 1); old.fn(); assert.equal(events, 0);
const [id, current] = [...timers][0];
assert.equal(current.delay, 40);
timers.delete(id); current.fn(); assert.equal(events, 1);
assert.equal(socket.destroyed, false);
socket.destroy(); await turn(); await turn();
assert.equal(timers.size, 0); transport.assertEmpty();
''')

    def test_connect_refusal_preserves_the_idle_timer_and_discards_the_refused_listener(self):
        self.javascript('''
const t = target(), timers = new Map();
let next = 0, contacts = 0, stale = 0, fresh = 0, failTimer = false;
t.setTimeout = fn => {
  if (failTimer) throw Error('timer-admission');
  timers.set(++next, fn); return next;
};
t.clearTimeout = id => timers.delete(id);
const native = {
  connect: () => { ++contacts; return settled({}); },
  read: () => settled(undefined),
  shutdown: () => settled({}),
  close: () => settled({}),
};
const transport = createNodeNetTransport(native, t, () => ({}));
const {Socket} = createNodeNetModule(transport, Buffer, () => false, t);
const socket = new Socket().setTimeout(20);
const firstTimer = [...timers.keys()];
const returning = transport.beginRootReturn();
assert.throws(() => socket.connect(12345, '127.0.0.1', () => ++stale), /canonical-return-admission/);
assert.equal(socket.listenerCount('connect'), 0);
assert.deepEqual([...timers.keys()], firstTimer);
assert.equal(contacts, 0);
assert.equal(socket.connecting, false);
transport.endRootReturn(returning);

failTimer = true;
assert.throws(() => socket.connect(12345, '127.0.0.1', () => ++stale), /timer-admission/);
assert.equal(socket.listenerCount('connect'), 0);
assert.equal(contacts, 0);
assert.equal(socket.connecting, false);
transport.assertEmpty();
failTimer = false;
socket.connect(12345, '127.0.0.1', () => { ++fresh; socket.destroy(); });
await turn(); await turn();
assert.deepEqual([stale, fresh, contacts], [0, 1, 1]);
assert.equal(timers.size, 0);
transport.assertEmpty();

const full = fixture();
full.transport.reserve(); full.transport.reserve();
const waiting = new full.net.Socket();
assert.throws(() => waiting.connect(12345, '127.0.0.1', () => ++stale), /socket-port-limit/);
assert.equal(waiting.listenerCount('connect'), 0);
assert.equal(waiting.connecting, false);
assert.deepEqual(full.calls, []);

const reentrant = fixture(), outer = new reentrant.net.Socket(), nested = new reentrant.net.Socket();
const originalOnce = outer.once, refused = Error('listener-setup');
outer.once = function () {
  assert.throws(() => this.connect(12345), cause => cause.code === 'ERR_SOCKET_CLOSED');
  nested.connect(12345, () => nested.destroy());
  throw refused;
};
assert.throws(() => outer.connect(12345, () => ++stale), cause => cause === refused);
assert.equal(outer.connecting, false);
assert.equal(outer.listenerCount('connect'), 0);
outer.once = originalOnce;
outer.connect(12345, () => outer.destroy());
await turn(); await turn();
assert.deepEqual(reentrant.calls, ['connect', 'connect', 'close', 'close']);
reentrant.transport.assertEmpty();
''')

    def test_unconnected_and_destroyed_public_state_matches_normal_node_logical_state(self):
        self.javascript(r"""
const {Socket:NativeSocket}=await import('node:net');
for(const make of [()=>new NativeSocket(),()=>new (fixture().net.Socket)()]) {
 const socket=make();assert.equal(socket.pending,true);assert.equal(socket.readyState,'open');
 const state=()=>[socket.isPaused(),socket.readableFlowing,socket.readableLength,socket.writableNeedDrain];
 assert.deepEqual(state(),[false,null,0,false]);
 const listener=()=>{};socket.pause();assert.deepEqual(state(),[true,false,0,false]);
 socket.on('data',listener);assert.deepEqual(state(),[true,false,0,false]);
 socket.resume();assert.deepEqual(state(),[false,true,0,false]);
 socket.removeListener('data',listener);assert.deepEqual(state(),[false,true,0,false]);
 assert.equal(socket.closed,false);assert.equal(socket.timeout,undefined);socket.setTimeout(0);assert.equal(socket.timeout,0);
 socket.destroy();assert.equal(socket.destroyed,true);assert.equal(socket.pending,true);assert.equal(socket.closed,true);
 assert.equal(socket.readyState,'closed');
}
""")

    def test_selection_types_and_legacy_unselected_capture(self):
        identities = net_profile.identities(ROOT)
        self.assertIsNone(net_profile.selected({}, identities))
        for invalid in (False, 0, None, {}, ['net'], ['node:net', 'node:net']):
            with self.assertRaises(ValueError):
                net_profile.selected({'standardNetModules': invalid}, identities)
        selected = net_profile.selected({'standardNetModules': ['node:net'],
            'standardNetProfile': net_profile.PROFILE, 'standardNetIdentities': identities}, identities)
        self.assertTrue(selected['automaticCloseDrain'])
        self.assertEqual(selected['closeDrain'], 'accepted-terminal-intent-only-v1')
        self.assertEqual(selected['maximumRootCloseWaiters'], 1)
        self.assertEqual(selected['pausedEndRead'], 'one-window-until-resume')
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            self.assertEqual(net_profile.retain_selection(path, path, identities), ((), []))

    def test_actual_pinned_bundle_graph_dce_private_resolution_and_snapshot(self):
        frontend = os.environ.get('LSF_TYPESCRIPT_FRONTEND')
        if not frontend:
            self.skipTest('Explicit normal pinned frontend required for actual bundler control')
        tools = Path(frontend)
        node = shutil.which('node')
        self.assertIsNotNone(node)
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            imports = work/'imports.json'
            imports.write_text(json.dumps([net_profile.INTERFACE]), encoding='utf-8')
            configuration = {'runtimeProfile': 'spidermonkey-activation-promises-clocks-imports-v1',
                'nativeClockInterfaces': ['latent:clock/monotonic@0.1.0', 'latent:clock/wall@0.1.0'],
                'standardNetProfile': net_profile.PROFILE, 'standardNetIdentities': net_profile.identities(ROOT)}

            def bundle(source, configured=None, passed=True):
                (work/'src').mkdir(exist_ok=True)
                (work/'src/main.ts').write_text(source, encoding='utf-8')
                config = work/'config.json'
                config.write_text(json.dumps(configured or configuration), encoding='utf-8')
                output = work/'application.mjs'
                for path in (output, work/'application.mjs.inputs.json'):
                    path.unlink(missing_ok=True)
                result = subprocess.run([node, ROOT/'tools/typescript_guest/bundle.mjs',
                    tools/'node_modules/esbuild/lib/main.js', work, work/'src/main.ts', output,
                    imports, config, tools/'node_modules/acorn/dist/acorn.mjs'],
                    capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode == 0, passed, result.stdout + result.stderr)
                if not passed:
                    return result.stderr
                return output.read_text(encoding='utf-8'), json.loads((work/'application.mjs.inputs.json').read_bytes())

            unused, observation = bundle('export const answer = 7;')
            self.assertNotIn('standardNetModules', observation)
            disabled = {key: value for key, value in configuration.items() if not key.startswith('standardNet')}
            normal, _ = bundle('export const answer = 7;', disabled)
            self.assertEqual(normal, unused)
            erased, observation = bundle("import {Socket} from 'node:net'; export const answer = 7;")
            self.assertNotIn('standardNetModules', observation)
            self.assertNotIn('__lsfNetSnapshotTransport', erased)
            linked, observation = bundle("import net from 'net'; import {Socket} from 'node:net'; export const same = net.Socket === Socket; export const idle = new Socket();")
            self.assertEqual(observation['standardNetModules'], ['node:net'])
            self.assertIn('__lsfNetSnapshotTransport.assertEmpty();\n__lsfSnapshotActive = false;', linked)
            self.assertEqual(sum(name == 'lsf-owned-node-net:node:net' for name in observation['inputs']), 1)
            self.assertIn('compiler-private-node-net-transport', bundle(
                "import {reserve} from 'lsf:typescript-node-net-transport'; export const x=reserve;", passed=False))
            self.assertIn('standard-node-net-requires-exact-stream', bundle(
                "import {Socket} from 'net'; export const value=Socket;", disabled, passed=False))
            # Actual initializer and actual bundled ESM share this application
            # realm. Intrinsics/native entrypoints are host-control doubles;
            # no actual native/WIT operation is started by this constructor test.
            javascript = f"""
import {{parse}} from {json.dumps((tools/'node_modules/acorn/dist/acorn.mjs').as_uri())};
import {{nodeNetBindings,NET_PROFILE}} from {json.dumps((ROOT/net_profile.BINDINGS).as_uri())};
""" + self.captured_source() + r"""
import assert from 'node:assert/strict';import vm from 'node:vm';
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
const source=await readFile(process.argv[1],'utf8');
const context=vm.createContext({console,TextEncoder,TextDecoder,setTimeout,clearTimeout,queueMicrotask,performance:{now(){return 0},timeOrigin:0}});
const content=vm.runInContext('globalThis',context);content.__lsfAsyncImportBridge={beginOwnPlans(...v){assert.deepEqual(v,[2,0,0]);}};
const registered=new Map(),{script}=await capturedInitializer();
vm.runInNewContext(script,{contentGlobal:content,$bindings:[{buffer:new ArrayBuffer(65536)},()=>0,...Array(22).fill(()=>0)],
 defineBuiltinModule(name,exports){registered.set(name,exports)},TextEncoder,TextDecoder,console},{timeout:3000});
const privateTransport=registered.get('lsf:typescript-node-net-transport');
assert.equal(privateTransport.assertEmpty,content.__lsfNodeNetRootCheck);
assert.equal(Object.getOwnPropertyDescriptor(content,'__lsfNodeNetRootCheck').writable,false);
const modules=new Map();
const module=new vm.SourceTextModule(source,{context});
await module.link(async name=>{
 if(name!=='lsf:typescript-node-net-transport')throw Error('unexpected external '+name);
 if(!modules.has(name))modules.set(name,new vm.SyntheticModule(Object.keys(privateTransport),function(){
   for(const [key,value] of Object.entries(privateTransport))this.setExport(key,value);
 },{context}));
 return modules.get(name);
});
await module.evaluate();assert.equal(module.namespace.same,true);privateTransport.assertEmpty();
// Same immutable registry survives module evaluation. Its actual reservation
// is then visible to both the application-global and the private module check.
privateTransport.reserve();assert.throws(content.__lsfNodeNetRootCheck,/unclosed/);
assert.throws(privateTransport.assertEmpty,/unclosed/);
"""
            # Restore the actually linked source after negative builds.
            linked_path = work/'linked.mjs'
            linked_path.write_text(linked, encoding='utf-8')
            result = subprocess.run([node, '--experimental-vm-modules', '--input-type=module', '-e',
                                     javascript, linked_path], capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_pinned_typescript_ordinary_socket_declaration_and_unsupported_refusal(self):
        frontend = os.environ.get('LSF_TYPESCRIPT_FRONTEND')
        if not frontend:
            self.skipTest('Explicit normal pinned frontend required for actual TSC control')
        node = shutil.which('node')
        self.assertIsNotNone(node)
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            (work/'net.d.ts').write_bytes((ROOT/net_profile.DECLARATION).read_bytes())
            (work/'buffer.d.ts').write_bytes((ROOT/'sdk/typescript-guest/runtime/buffer.d.ts').read_bytes())
            config = {'compilerOptions': {'target': 'ES2022', 'module': 'ESNext',
                'moduleResolution': 'Bundler', 'strict': True, 'noEmit': True, 'lib': ['ES2022'],
                'types': [], 'paths': {'net': ['./net.d.ts'], 'node:net': ['./net.d.ts'],
                                      'node:buffer': ['./buffer.d.ts']}}, 'include': ['*.ts']}
            (work/'tsconfig.json').write_text(json.dumps(config), encoding='utf-8')
            source = """import net, {Socket} from 'node:net';
const socket: Socket = net.createConnection({host:'127.0.0.1',port:12345,timeout:1000,allowHalfOpen:true});
socket.on('connect',()=>socket.write('hello',error=>{if(error)socket.destroy(error);else socket.end()}));
socket.on('data',chunk=>{const copy:string=chunk.toString('utf8');if(copy==='done')socket.destroy()});
const finishWriting:()=>void=()=>socket.destroySoon();
void finishWriting;
const closed:Promise<void>=new Promise(resolve=>socket.once('close',hadError=>{if(!hadError)resolve()}));
void closed;
"""
            path = work/'main.ts'
            path.write_text(source, encoding='utf-8')
            command = [node, Path(frontend)/'node_modules/typescript/bin/tsc', '--project', work/'tsconfig.json']
            good = subprocess.run(command, capture_output=True, text=True, timeout=20)
            self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
            path.write_text(source + "socket.connect({host:'example.test',port:443,tls:true});\nnet.createServer();\n", encoding='utf-8')
            bad = subprocess.run(command, capture_output=True, text=True, timeout=20)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn('tls: boolean', bad.stdout)
            self.assertIn('createServer', bad.stdout)


class NodeNetOwningControls(unittest.TestCase):
    """Closed normal project/row guards only; no compiler or owning execution."""

    def test_normal_owning_project_keeps_exact_no_gate_sources_and_original_limits(self):
        from tools.typescript_guest import borrow_signed_controls as owner
        from tools.phase2_operator_process import WorkflowError
        from tools.rust_capsule_project import snapshot, read_file
        with tempfile.TemporaryDirectory() as temporary:
            source = owner.node_net_project(Path(temporary)/'project')
            files = owner.verify_node_net_project(source)
            value = json.loads(files['capsule-project.json'])
            self.assertEqual(value['limits'], owner.NET_LIMITS)
            self.assertEqual(value['limits']['cpuFuel'], 1_000_000_000)
            self.assertEqual(value['limits']['outboundRequests'], 8)
            self.assertEqual(value['world'].split(':',1)[0],value['tenant'])
            self.assertTrue(files['wit/world.wit'].decode().startswith('package '+value['tenant']+':'))
            self.assertEqual({name for name in files if name.startswith(('src/', 'wit/'))}, set(owner.NET_INPUTS))
            for name, path in owner.NET_INPUTS.items():
                self.assertEqual(files[name], read_file(ROOT/path))
            sdk = snapshot(source/'vendor')
            wrong_scope=dict(value,world='tests:typescript-node-net/service@1.0.0')
            (source/'capsule-project.json').write_text(json.dumps(wrong_scope),encoding='utf-8')
            with self.assertRaisesRegex(WorkflowError,'exact-normal-project'):
                owner.verify_node_net_project(source)
            (source/'capsule-project.json').write_bytes(files['capsule-project.json'])
            altered = dict(value, limits={**value['limits'], 'cpuFuel':10_000_000_000})
            (source/'capsule-project.json').write_text(json.dumps(altered), encoding='utf-8')
            with self.assertRaisesRegex(WorkflowError, 'exact-normal-project'):
                owner.verify_node_net_project(source)
            (source/'capsule-project.json').write_bytes(files['capsule-project.json'])
            (source/'src/extra.ts').write_text('export const hidden = 1;', encoding='utf-8')
            with self.assertRaisesRegex(WorkflowError, 'exact-ordinary-source'):
                owner.verify_node_net_project(source)
            self.assertEqual(snapshot(source/'vendor'), sdk)

    def test_owning_records_require_all_actual_cases_and_precise_unclosed_attribution(self):
        import copy
        from tools.typescript_guest import borrow_signed_controls as owner
        from tools.phase2_operator_process import WorkflowError
        cases = [{'case':name,'mode':mode,'index':index,
            'status':'failed-with-unclosed-stream-owners' if mode==4 else 'succeeded',
            'outboundRequests':1,'cpuFuel':100,'peakMemoryBytes':4096,'grantFuel':1_000_000_000,
            'outboundCeiling':8,'sameBackend':True,'kernelRetirementQualified':False}
            for index,(name,mode) in enumerate(owner.NET_CASES)]
        def owners(held, count=None):
            count=(2 if held else 0) if count is None else count
            return {'stream':dict.fromkeys(('owners','connections','pendingOperations','retainedChunks'),count),
                'io':{'calls':count,'streams':count,'stagedBytes':32768*count if held else 0,'buffers':2*count if held else 0,
                      'running':0,'queued':0,'resultBytes':0,'metadataBytes':0},
                'poolConnections':count,'poolRunningRequests':0,'liveStores':1 if held else 0,
                'activeActivations':1 if held else 0,'liveInstances':1 if held else 0,'queuedActivations':0,'kernelRetirementQualified':False}
        for row in cases:
            mode=row['mode']; row['outboundRequests']=0 if mode==6 else 1
            row.update(grantMemoryBytes=128*1024**2,grantWallTimeMillis=120000,
                publicErrorCode='guest-trap' if mode==4 else 'none',
                publicTrap={'kind':'unreachable-code','code':'guest-trap','phase':None,'message':'guest trapped: unreachable-code'} if mode==4 else None,
                originalFailureCause='unknown' if mode==4 else 'not-applicable',
                guardAttribution='source-only' if mode==4 else 'not-applicable',recordedAdmissionRefusal=False,
                postRoot=owners(False),heldOwnerBeforePermit=owners(True) if mode in (1,3,4) else None,
                controlPeerEOF=mode in (1,3,4),primaryReleasedAfterObservation=mode==4,
                acceptedCloseBeforeEOF=owners(True,1) if mode==5 else None)
        reference = {'name':'node-net-reference-t32-q32-n128-v1',
            'runtimeLimits':{'tasks':32,'executors':2,'queuedWork':32,'waits':8,'timers':8,'results':8,'native':128},
            'activationRuntimeProfile':'activation-owned-v1',
            'runtimeLimitsConfiguration':'RuntimeLimits { tasks: 32, executors: 2, queued_work: 32, waits: 8, timers: 8, results: 8, native_owners: 128 }',
            'preparation':{'backend':'wasmtime-component-phase-1','release':'sha256:'+'1'*64,
                'publication':'publication:sha256:'+'2'*64,'componentDigest':'sha256:'+'1'*64,
                'engineConfigurationDigest':'blake3:'+'3'*64,'engineVersion':'48.0.11',
                'targetTriple':'x86_64-unknown-linux-gnu','cpuFeatureSet':'host-baseline'}}
        for row in cases: row['referenceProfile']=copy.deepcopy(reference)
        complete = {'cases':8,'guestComponents':1,'gateComponent':False,'wholeAC7':False,
                    'wholeCostQualification':False,'productionEnablement':False,'referenceProfile':reference}

        def raw(rows, done=complete):
            return ('\n'.join('TYPESCRIPT_NODE_NET_CASE '+json.dumps(row) for row in rows)
                    +'\nTYPESCRIPT_NODE_NET_COMPLETE '+json.dumps(done)
                    +'\ntest result: ok. 1 passed; 0 failed; 0 ignored;\n').encode()

        self.assertEqual(owner.node_net_records(raw(cases)), cases)
        # No missing, mixed, boolean, expanded or relabelled stress-profile limits.
        for replacement in (None,{}, {**reference,'name':'node-net-reference-t16-q16-v1'},
                {**reference,'name':'node-net-reference-t32-q32-v1'},
                {**reference,'runtimeLimits':{**reference['runtimeLimits'],'tasks':16}},
                {**reference,'runtimeLimits':{**reference['runtimeLimits'],'queuedWork':16}},
                {**reference,'runtimeLimits':{**reference['runtimeLimits'],'native':64}},
                {**reference,'runtimeLimits':{**reference['runtimeLimits'],'executors':True}},
                {**reference,'runtimeLimits':{**reference['runtimeLimits'],'extra':0}},
                {**reference,'runtimeLimitsConfiguration':reference['runtimeLimitsConfiguration'].replace('32','16')},
                {**reference,'preparation':{**reference['preparation'],'publication':'sha256:'+'2'*64}},
                {**reference,'preparation':{**reference['preparation'],'componentDigest':'sha256:'+'4'*64}},
                {**reference,'preparation':{**reference['preparation'],'engineConfigurationDigest':'sha256:'+'3'*64}}):
            changed=copy.deepcopy(cases)
            for row in changed: row['referenceProfile']=copy.deepcopy(replacement)
            with self.subTest(profile=replacement),self.assertRaises(WorkflowError):
                owner.node_net_records(raw(changed,{**complete,'referenceProfile':replacement}))
        changed=copy.deepcopy(cases);changed[1]['referenceProfile']['preparation']['engineConfigurationDigest']='blake3:'+'4'*64
        with self.assertRaises(WorkflowError): owner.node_net_records(raw(changed))
        changed=copy.deepcopy(cases);del changed[0]['referenceProfile']
        with self.assertRaises(WorkflowError): owner.node_net_records(raw(changed))
        for done in ({k:v for k,v in complete.items() if k!='referenceProfile'},
                {**complete,'referenceProfile':{**reference,'name':'foreign'}}):
            with self.assertRaises(WorkflowError): owner.node_net_records(raw(cases,done))
        generic=copy.deepcopy(cases);generic[4]['publicTrap']={'kind':'runtime-error','code':'guest-runtime-error',
            'phase':'call-and-postreturn','message':'guest execution failed'}
        self.assertEqual(owner.node_net_records(raw(generic)),generic)
        for field,value in (('status','guest-trap'),('mode',True),('grantFuel',10_000_000_000),
                            ('outboundRequests',9),('sameBackend',1),('publicErrorCode','deadline-exceeded'),
                            ('originalFailureCause','unclosed-guard'),('guardAttribution','actual-instruction'),
                            ('heldOwnerBeforePermit',None),('controlPeerEOF',False),
                            ('primaryReleasedAfterObservation',False),('recordedAdmissionRefusal',True)):
            changed=copy.deepcopy(cases); changed[4][field]=value
            with self.subTest(field=field), self.assertRaises(WorkflowError):
                owner.node_net_records(raw(changed))
        for kind in ('stack-overflow','memory-out-of-bounds','allocation-too-large','cannot-block-sync-task'):
            changed=copy.deepcopy(cases)
            changed[4]['publicTrap']={'kind':kind,'code':'guest-trap','phase':None,'message':'guest trapped: '+kind}
            with self.subTest(knownKind=kind),self.assertRaises(WorkflowError): owner.node_net_records(raw(changed))
        changed=copy.deepcopy(cases);changed[4]['publicTrap']=None
        with self.assertRaises(WorkflowError): owner.node_net_records(raw(changed))
        changed=copy.deepcopy(cases);changed[4]['publicTrap']['message']='arbitrary/private text'
        with self.assertRaises(WorkflowError): owner.node_net_records(raw(changed))
        changed=copy.deepcopy(cases);changed[4]['heldOwnerBeforePermit']['stream']['pendingOperations']=0
        with self.assertRaises(WorkflowError): owner.node_net_records(raw(changed))
        changed=copy.deepcopy(cases);changed[4]['postRoot']['io']['calls']=1
        with self.assertRaises(WorkflowError): owner.node_net_records(raw(changed))
        changed=copy.deepcopy(cases);changed[3]['status']='guest-trap'
        with self.assertRaises(WorkflowError): owner.node_net_records(raw(changed))
        for value in (None, owners(True), {**owners(True,1),'liveStores':0}):
            changed=copy.deepcopy(cases);changed[6]['acceptedCloseBeforeEOF']=value
            with self.assertRaises(WorkflowError): owner.node_net_records(raw(changed))
        for index,value in ((6,0),(7,1)):
            changed=copy.deepcopy(cases);changed[index]['outboundRequests']=value
            with self.assertRaises(WorkflowError): owner.node_net_records(raw(changed))
        with self.assertRaises(WorkflowError): owner.node_net_records(raw(cases[:-1]))
        with self.assertRaises(WorkflowError): owner.node_net_records(raw(cases, {**complete,'gateComponent':0}))

    def test_unknown_or_cross_programme_inputs_refuse_before_filesystem_or_process(self):
        from unittest.mock import patch
        from tools.typescript_guest import borrow_signed_controls as owner
        from tools.phase2_operator_process import WorkflowError
        with patch.object(Path, 'resolve', side_effect=AssertionError('no path access')) as paths, \
                patch.object(owner, 'run_bounded_result', side_effect=AssertionError('no process')) as process:
            for programme, native in [('foreign', None), (False, None), (None, None), ('borrow', Path('foreign-native'))]:
                with self.subTest(programme=programme), self.assertRaisesRegex(WorkflowError, 'closed-signed-stream-programme'):
                    owner.qualify(Path('tools'), Path('inputs'), Path('output'), programme=programme, prepared_native=native)
            paths.assert_not_called(); process.assert_not_called()
        import contextlib
        import io
        import runpy
        import sys
        from tools.typescript_guest import borrow_signed_inputs
        from tools import java_phase_native_products
        for extra in (['--programme','node-net'], ['--prepared-native','foreign-native']):
            with patch.object(borrow_signed_inputs,'prepare',side_effect=AssertionError('no acquisition')) as acquire, \
                    patch.object(java_phase_native_products,'prepare',side_effect=AssertionError('no native acquisition')) as native, \
                    patch.object(sys,'argv',['qualify','--tools','tools','--inputs','inputs','--output','output',*extra]), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as refused:
                runpy.run_path(str(ROOT/'tools/qualify_typescript_borrow_signed.py'),run_name='__main__')
            self.assertEqual(refused.exception.code,2)
            acquire.assert_not_called(); native.assert_not_called()


if __name__ == '__main__':
    unittest.main()
