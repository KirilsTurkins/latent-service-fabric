# Ordinary host codec original-memory ownership

Admitted ordinary component invocations charge raw input backing capacity, decoded values,
actual Wasmtime dynamic result allocations and encoded output to the supplied
original activation budget. Raw input's existing allocation is charged at the
invocation ownership boundary. New decoded, lifted and encoded buffers reserve
before allocation; growth pays for old and replacement buffers while both exist.
The activation owner combines the backend's own guest-memory report with the
original ledger, whose peak includes native owners and result encoding.

The [Wasmtime extension](../runtime/wasmtime.md) reserves strings, containers, names,
flags and boxed values before allocation. Parameter copies have an independent
refundable scope. It preserves the original host-call fuel calculation for UTF-8,
UTF-16 and Latin-1 decoding. Tiny dynamic values keep the original memory and fuel
ceilings; no signature-wide maximum is reserved for each small return.

Immutable result bytes retain their original capacity and reservation through
clones and RPC handoff. Actual values are destroyed before their scope refunds.
Cancelling a call at a legal Core post-return fuel yield unwinds its native result;
the caller's shared scope remains until its last owner drops. A bounded journal
copy belongs to its existing controller admission, allowing a physically finished
child to settle after the last actual source-result owner disappears.

## Retained native execution

[The public evidence](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/host-codec-original-memory-native-2026-10-22.json)
binds [run 39685022895](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39685022895)
at `7b6365ee39dea9770591a931b96711965f8a1aaf`. Its **61 controls passed** with
exact discovery and successful names, no ignored controls, 31 command records and
62 verified log streams. The complete 71-member archive and all five ordinary
native products were independently checked against GitHub run/job/artifact
metadata, the exact source and all 148 recipe/auxiliary materials.

The controls include payload growth/refusal and parent accounting, original raw
spare capacity, wire compatibility and retained capacity, tiny dynamic values,
typed original-budget errors, partial lifting, fuel-preserving encodings,
cancellation followed by same-budget Store reuse, journal child settlement,
selected C public-async/synchronous-Core admission, and one real ordinary backend
invocation whose result outlives Store cleanup.

The subsequent twelve-path limits/documentation merge preserves the full native
identity (3,593 files) and every material. The immutable successful receipt keeps
its original source revision. This evidence is source-bound CI qualification;
`signedQualification` remains false. No guest source or JavaScript engine was
compiled by this native programme. The source record explicitly leaves implicit
compiler inputs unattested and declares `hermetic: false`.

## Actual table and selected Store ownership

[The separate v2 evidence](evidence/host-codec-table-store-native-2026-10-22.json)
binds [run 39702795582](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39702795582)
at `de0aed36f0b135d6d88fb536484e60aee978f218`. **All 81 controls passed**:
the original 61, nine table controls, ten Store controls and one existing closed
trap-classification control. Independent whole-archive checks cover all 83
members, 37 command records, 74 log streams, five products, 3,603 native source
files and 148 recipe/auxiliary materials.

Table owners cover actual dynamic backing, replacement overlap and pooled
reset/decommit lifetime. Affine owners also cover the Store Box, selected Core
and Component instance layouts and selected instance/segment buffers. They stay
charged through user-data destruction. Successful cleanup and `into_data` refund
after deallocation; destructor unwind retains still-owned backing. Cancellation
cannot credit another live Store. The tiny component executes under its
unchanged 1 MiB memory and one-billion fuel grant; the codec controls retain
64 MiB/one-billion limits.

The evidence preserves three failed attempts separately: compilation before any
control, a count-limit fixture failure (69 passed/1 failed/11 unreached), and
binary-loader fixture failures (75 passed/5 failed/1 unreached). Their repaired
sources receive no retroactive passing credit. The original v1 receipt remains
unchanged. V2 is also unsigned and native-only, with implicit compiler inputs
unattested; no guest or JavaScript-engine build ran.

## Store-local registry ownership

[The separate v3 evidence](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/host-codec-registry-native-2026-10-22.json)
binds [run 39705847409](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39705847409)
at `48a6532d8e1f23e7abd8e47d2e75a4dcaf5216f9`. **All 85 native controls passed**,
including four registry controls. Independent checks cover all 87 archive members,
39 commands, 78 log streams, five products, 3,611 source files and 148 materials.

The three Store-local registry indices and sparse secondary module maps now pay
for actual backing, spare capacity and old/new replacement overlap. Registration
admits every replacement before publishing edges; refusal preserves previous
entries. Duplicate and foreign-Engine cases, sparse lookup, actual guest calls
and closed backtrace lookup are covered. Physical buffers are freed before their
owners refund. Shared Engine code metadata remains outside this Store-local slice.

Shared CI separately exposed a backend report that included native memory already
owned by the original ledger, causing finalization to charge it twice. That
integration failure remains distinct from this successful native tuple. The report
boundary correction keeps backend reports guest-only and final consumption
aggregate; a later composed source does not inherit this archive's execution claim.
V3 remains unsigned and native-only; previous receipts are unchanged.

## Store-local function reference ownership

[The separate v4 evidence](evidence/host-codec-funcrefs-native-2026-10-22.json)
binds [run 39711228748](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39711228748)
at `3e4178271b4b7fe75a69c8f0665dbe275b41d7c3`. **All 92 native controls passed**:
the previous 85 selectors, five actual function-reference controls and two
canonical C Ready handoff controls. Independent verification covers all 95
archive members, 43 commands, 86 log streams, five products, 3,615 source files
and 148 materials.

Selected function-reference boxes, arena capacity and root directories now retain
their original activation owners. All staged capacities and boxes are admitted
before publishing a root or pointer; refusal preserves earlier roots and guest
calls. InstancePre pairs admit both root slots together. Default-function lookup
preserves a defined function's original admission error. Legacy embeddings retain
their original arena behavior.

The same native run passed the strengthened backend/core reporting controls:
backend reports contain own guest memory, while the original ledger retains the
aggregate native peak. The later generic integration fixture correction at
`99be2b4275c72ee10a8f88d58d93f761cebb8d0e` equalizes request identity lengths;
the frozen v4 run did not execute that later fixture. V4 remains unsigned and
native-only; it did not compile or execute a C or TypeScript guest.

## Resource-substitution metadata ownership

[The separate v5 evidence](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/host-codec-resource-types-native-2026-10-22.json)
binds [run 39714929391](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/39714929391)
at `94f2976f2fdba0b5f1a730d9fc668e9e61571443`. **All 97 native controls passed**,
including the previous 92 selectors and five resource-substitution cases.
Independent verification checked all 99 archive members, 45 commands, 90 log
streams, five products, 3,619 source files and 148 materials.

Imported and defined resource maps preadmit their finite capacity. Escaping
type and InstancePre metadata retain the original owners after Store and factory
destruction. Private shared handles free the actual map and Arc storage before
refunding their owners, including concurrent final drops. Actual engine controls
cover both admission refusals with prior-instance preservation and retry,
independent Store budgets, concurrent metadata release and unchanged tiny-call
memory and fuel limits.

The generic tight-memory node regression is outside those selected 97 controls.
It still failed before guest entry after the request fixture correction. Source
investigation found that initial linear memory could already exist while its
ledger observation remained pending through later native initialization. The
subsequent allocator notification repair is separate work; v5 does not qualify
it. This remains unsigned native evidence, with prior receipts unchanged.

## Canonical pending continuation backing

[The focused v12 evidence](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/canonical-pending-future-native-2026-10-26.json)
binds [run 40252236378](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40252236378)
at `5d72ee7886bfd4ed737d02d49e7f85a60c00f0cd`: all four new private controls and
the actual fourth-admission/refusal/fresh-42 control passed with no ignored cases.
All 25 archive members, 22 raw command channels and 8,906 Git source bindings were
checked. The exact continuation-output layout is reserved before the first poll;
Ready releases unused capacity, while Pending retains the same owner until its
Box is destroyed. These two host-libtest builds did not replay the v11 five or
the Java twelve. This is unsigned native qualification of that Box only, not an
allocator/RSS ceiling or completion of #736; completion WorkerFunction boxes,
queue/node backing and other opaque/transitive allocations remain separate gaps.

## Canonical completion closure backing

[The focused v13 evidence](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/canonical-worker-function-native-2026-10-26.json)
binds [run 40259061940](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40259061940)
at `1f8eb3411c87454d19fd543339cd6e9b07342b20`: four new private controls and
the actual request-5/refusal/fresh-42 control passed, with no ignored cases.
All 25 archive members, 22 raw channels and 8,907 source bindings were checked.
The selected completion closure now reserves its exact layout after pending
admission 4 and before polling, keeping its original owner through queue/drop
and one-shot invocation. The initial `743cf2c4` attempt failed compilation with
E0308 and executed zero controls; wrapping its separate old stream callback in
the infallible Legacy adapter preserved that callback's body and allocation.
That Legacy stream Box, queue/node backing and other opaque/transitive backing
remain unpaid gaps. This unsigned native result does not close #736 or establish
an allocator/RSS ceiling, and does not replay the v11/v12 or Java qualifications.

## Canonical scheduler queue backing

[The focused v14 evidence](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/canonical-queue-nodes-native-2026-10-26.json)
binds [run 40270862197](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40270862197)
at `b5fc40c2703621c23c0107434c46933ef78846ec`: four new private queue controls
and seven affected/new actual canonical cases passed, each with zero failures
or ignored cases. The actual cases cover eight typed memory-refusal/fresh-42
scenarios, including both upstream nodes before guest fuel consumption. All 37
archive members, 34 raw channels, 17 zero-exit commands and 8,914 before/after
source bindings were checked; the declared `tools/intellij.cmd` checkout line
ending conversion is retained. The compiled queue entry is 120 bytes, aligned
to 8; this is a backing-layout witness, not a new memory grant or RSS ceiling.

Queue nodes are admitted before effects and the same physical node survives
pending calls, promotion, waits, cancellation and fiber/worker execution. Both
completion and initial PushFuture nodes precede the first host poll, with
independent unused refunds on Ready. The original host-local owner positions
2–5 remain identifiable at global requests 4–7 after the two new upstream
nodes; the new host nodes are local 6/7 at globals 8/9. Those four affected
actual controls were deliberately re-executed. The first `c4a1afeb` attempt
failed private compilation (E0576/E0502), executed zero controls, and remains
separately recorded. The corrected programme kept the original two locked
targets and all job, command, cleanup, activation and compile-job limits.

This unsigned native result covers the queue-entry owner and its bounded
integration cases. FuturesUnordered task/stub/ready-queue and weak backing,
other scheduler collections, the Legacy stream callback Box and transitive
allocations remain open. It does not close #736 or qualify a whole allocator,
runtime or signed-language path.

## Owned unordered futures backing

[The focused v15 evidence](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/canonical-unordered-backing-native-2026-10-26.json)
binds [run 40294127180](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40294127180)
at `a32624956270c6e18f3f108b831574e22368704b`: six new private ownership
controls, eight canonical cases and six affected ordinary host cases passed,
with zero failures or ignored cases. The canonical cases cover nine typed
refusal/fresh-42 scenarios. All 67 archive members, 64 raw channels, 32 zero-exit
commands and 8,932 before/after source rows were checked. The compiled Task,
ready-queue and scheduler-entry headers are 120, 80 and 120 bytes (alignment 8);
JoinState is 80 bytes. These exact layouts are witnesses, not new grants.

The private sized header keeps its original charge through the last weak
reference and refunds only after physical deallocation returns. Escaped wakers
retain both Task and weak ready-queue backing; destructor unwind intentionally
retains the same original charge. Lazy initialization and prepared task slots
precede effects at all six producers, and wake/publication adds no fallible
allocation. None keeps the original FuturesUnordered path. Callback-local
owners 2 through 7 now remain identifiable at globals 6 through 11 after two
queue entries and two shared headers; the new task owner is local 8/global 12.
The two initialization refusals occur before guest fuel consumption.

The cancellation cases observe each Store's actual six-owner sequence. After
Store destruction, an escaped Task waker retains 712 bytes: the observed Task
120 and ready-queue 80 plus two original 256-byte owner escrows. A real late wake
releases those same owners without admissions or changes to the foreign Store's
bytes/reservations. The lift-cancellation case warms the real two shared headers
without consuming guest fuel before taking its original Store baseline; every
original post-cancellation/foreign-Store subtraction and final-zero assertion
remains. Ordinary cases retain their original 1 MiB host-memory grant; canonical
cases retain 64 MiB, with the same fuel, wall and process limits.
The lift-cancellation case keeps its stricter pre-existing 1,000,000 installed
guest-fuel cap within the unchanged 1,000,000,000 grant.

The earlier `4eca00b9` focused run passed 18 controls. Its broader Rust CI then
reported 481 passed, two failed and 11 ignored: those two old cancellation
oracles omitted correctly retained backing. Their test-only correction and
inclusion produced the current 20-pass result, without production changes.
The first `ce233c98` attempt had failed private compilation with one E0599 and
executed zero tests; its missing is_empty adapter and failed receipt remain
separate history. No unrelated private or signed-language/Java campaign was
replayed. This unsigned native result leaves Legacy future/stream Boxes, other
collections and transitive backing open; it does not close #736 or establish
an allocator/RSS ceiling.

## Owned concurrent outer and sync-result backing

Check callback failures as well as successful returns. The
[focused host cases](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40309368682)
cover the physical peak on callback error, ordinary `None` embedding,
`Accessor` spawn and a fresh Store after a typed result refusal. The
peak must include all backing still live at that point.

Both outer Future Boxes are admitted through the original NativeMemory before
polling. The sync-lowered result has its own affine guard in CalleeFinished,
so outer completion or a set-event error cannot refund a still-live result Box.
Exact downcast, raw move and matching nonzero Global deallocation precede the
same original guard's refund. Wrong type retains its envelope; destructor unwind
retains the charge conservatively. ZST and ordinary None keep their original
physical routes. Inline HostTask/outer metadata may enlarge and is not all
claimed paid by this slice; transitive R buffers remain outside its Box charge.

The corrected test distinguishes reserved capacity from confirmed physical
usage. On input Err, result backing was never allocated, while its real boxed
owner's 256-byte escrow existed. The test asserts the actual `(u32,)` or
`Vec<Val>` layout before excluding **only that unallocated backing** from the
peak lower bound; all eight admissions, original error, Gate poll and final-zero
assertions remain. Pending and late-waker/foreign-Store controls passed in the
first attempt and were not replayed. Original 1 MiB/one-billion-fuel/five-second
host grants and job/command/cleanup bounds remain unchanged.

Subsequent current-main dependency/action/metadata composition does not retag
these outcomes or their executed lock/source identities. The earlier v15 result
also remains historical. This unsigned native slice leaves remaining stream
Boxes, collections, transitive/inline metadata, stack/GC/lowering and full
allocator/RSS/cost ownership open; it does not close #736 or #745.

## Finite stream outer source qualification

The [six stream checks](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40339377974)
use two different limits. Four private checks exercise a bounded native
memory counter with a 64 MiB payload ceiling, one billion fuel units and a
120-second limit. The two public `HostReady` checks use an activation
budget of 1 MiB, one billion fuel units and five seconds. Compare a refusal
only with other calls under the same budget.

| Actual route | Local queue/Task/outer owners | Observed global requests | Refusal boundary |
| --- | --- | --- | --- |
| Private guest write |1/2/3|24/25/26|Before Busy and transmit mutation; polls0|
| Private guest read |1/2/3|23/24/25|Before Busy and transmit mutation; polls0|
| Private reverse host pipe |1/2/3|24/25/26|Existing Busy/GuestReady preserved; consumer polls0|
| Public HostReady loop |1/2/3|6/7/8|Original grant refusal before consumer effects; polls0|

These twelve refusal vectors retain their actual source/owner identities.
Private ready/pending/error and None variants passed in both directions and
the reverse caller. Read checks actual byte42 at offset512 in the SAME memory;
write consumes actual byte42. Fresh-Store answer42 is a separate reuse check.
Reverse await-error does not invent settled state or handle rollback: physical
Store destruction still must retire the genuine remaining owners.

Public ready/pending, producer/consumer original errors and pending teardown
passed. The original map cleanup destroys the consumer before Store destruction
on success/error. Genuine escaped waker ownership stays paid until real late
wake/drop, with no new admission or credit against the live foreign Store.
The pending-byte assertion is a lower bound for the measured scopes, not a
complete allocator census. None retains its original physical helper/loop order.

Inner producer/consume/accept boxes, consumer Arc/pinned consumer, buffers,
tables, collections, transitive backing and full CPU/memory accounting remain
open. Exact outer Layout payloads are not allocator RSS quotas. This unsigned
native slice neither closes #736 nor claims a full vendor/runtime suite; no
prior v15/v16 or language programme was replayed.

## Check consumer backing

Keep the producer and consumer unpolled while checking refusals at the
queue, task, outer future, pinned consumer and shared consumer cell.
The [consumer controls](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40372424379/job/121746381721)
cover those five positions and two public `HostReady` cases.

After a refusal, a fresh operation with the same budget must return 42.
The ready and pending-complete paths deliver the same payload. For a
producer error, consumer error or pending Store drop, check cleanup without
assuming delivery. Exercise the real late wake after a pending Store drop.
Every path must preserve the other Store and release its own charges.

These counters cover the selected backing. Measure buffers, collections,
inner closures, serialized frames and process RSS separately. An isolated
Cargo cache check has no activation budget and cannot measure guest quotas.

## Producer shared-cell and closed Future adapter result, 2026-10-26

The [dated producer result](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/canonical-producer-cell-native-2026-10-26.json)
records eleven passing native controls at source 5b9fa5e8, run 40387684318 /
job 121800213039. The authenticated artifact binds 55 members, 26 completed
commands and 52 raw channels, including six private implementation controls,
three new public creation/conversion cases and two affected public stream cases.
The initial 83329299 attempt failed compilation before any test; the explicit
private conversion-method correction is retained separately.

These cases cover shared-cell preadmission, only the private Future adapter's
known body custody, repeated failed conversions, owning escape, Pending payload 42
and physical guard cleanup. Public controls retain the original 1 MiB memory / 1 billion fuel / 5 s
budget declaration. Private 64 MiB instrumentation is not ActivationBudget,
a generic memory ceiling, installed fuel or signed-component qualification.
General StreamProducer bodies, Buffer heaps and factory/inner-future backing
remain unpaid at this execution source. Executable identities were reported by
the owning build; executable bytes are not retained in the public ZIP.

The separate full-CI publication attempt refused audit query 46 with
resource-exhausted and no retained public subtype. Its exact cause remains
unproven. A publication-local fixed-reason diagnostic preserved the fatal
decision and all limits; the retry publication job 121827412736 and all seven
Security jobs passed at 6d666762. No native eleven-case replay was needed for
that Python-only diagnostic. PR 1517 was squash-merged into development as 87eb5d1d,
with its 29 feature paths and the six incoming builder paths independently joined.
The native execution remains dated 5b9fa5e8, not retagged to the merged source.
