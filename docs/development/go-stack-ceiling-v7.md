# Go v7 stack limits

The `go-component-activation-v7` profile sets a 1,048,576-byte ceiling on each
dynamic Go stack. It also bounds the physical pages Go reserves for all goroutine
stacks in the current Wasm Store. Set `managedStackBytes` in `capsule-project.json`
to a positive integer up to `limits.memoryBytes`. Omitting it uses the original
invocation memory limit. The setting follows the runtime profile selected by the
project or its captured Go module graph. Project and dependency selections must
agree. The project default is `go-component-async-v1`. V1 through v6 keep their
existing stack behavior.

Go charges pages when it acquires a small-stack pool span or a dedicated larger
span. A cached span continues to count. The original Go free and GC paths
release the charge once the allocator returns those pages. Growing a stack can
temporarily charge both allocations during the copy. A refusal traps the current
invocation before allocation. The original Store also limits total guest memory.

In the signed standalone qualification, a 768 KiB budget admitted one worker
with 22 live recursive frames. Go reported 425,984 stack bytes while parked
and 163,840 after collection, then repeated the work in the same invocation.
Four simultaneous workers exceeded that budget. They succeeded with 4 MiB,
reached 1,212,416 live stack bytes and returned the expected checksum. The same
four workers ran as package initializers under both limits. The four programs
shared a 64 MiB Store budget, one billion fuel and a 120-second deadline.
The sixteen-task runtime envelope also applied to their initializer work.
[Signed stack-span observations](../testing/evidence/go-aggregate-stack-spans-2026-12-04.json).

## Individual stack ceiling

The compiler authenticates the complete original Go 1.27.5
[`runtime/stack.go`](https://github.com/golang/go/blob/go1.27.5/src/runtime/stack.go)
(46,093B, SHA256 `0225942ade2eed1e4ec5a0e813c66b3ed06c142c33c987b2fd9e031a0b871d3d`),
then derives exactly three guards. The checked-in source fixture and adjacent
upstream BSD license retain that original. `stackalloc` rejects oversized
requests after the original scheduler-stack/power-of-two checks and before any
pool/cache/span/system allocation. `copystack` checks its full-width `uintptr`
before the GC delta and `uint32` narrowing. `newstack` checks before the original
growth-limit branch. Missing, changed, duplicated or already-derived source
refuses. The private bridge's exact bytes are separately recipe-pinned, so
replacing a captured bridge cannot raise the fixed constant while claiming v7.

Original `runtime/debug.SetMaxStack` implementation and return values remain
unchanged. Its lower growth limit is still checked; a larger requested value
cannot raise the independent v7 ceiling. Original stack layout, GC roots,
pointer adjustment, copying, shrinking, freeing and cache/span ownership are
unchanged. An old stack remains live while its replacement is allocated and
copied. Cached spans and metadata remain in the original Store until its actual
retirement; the ceiling neither refunds nor replaces aggregate memory charging.
Normal projects still default to the original 64MiB activation memory budget,
and source-bound custom finite project limits retain their existing meaning.
The aggregate physical stack limit above applies throughout this per-stack check.

The no-concurrency path adds no dynamic structure or per-activation owner beyond
v6. This is still the finite maintained single-threaded Wasm runtime, not native
Go or a multicore guarantee. Unsupported native operations, finalizers and
cleanup callbacks retain their existing refusals. V7 does not enable raw
networking: the existing declared-stream selector remains v5-only. No new
capability or grant is installed.

Normal project creation/capture, dependency selection, compiler staging, runtime
selection receipt and the strict signer's closed profile set all name v7.
The original Go source and derived runtime output digests are recorded by the
existing compiler transformation inventory; captured SDK and recipe inputs
remain bound to their normal signed observation. Installed historical signers
cannot be relabelled v7: the qualifying campaign built its signer from
the maintained closed-profile source.

Six focused source controls exercise the complete original/inverse derivation,
source/bridge refusal, actual overlay writer routing, incomplete-profile
refusal, normal project/distribution/receipt binding and actual host-parser
environment separation. The host checkpoint parser
is prepared in `Compiler.__init__` before the guest overlay is derived in
`compile`; its original host preparation explicitly clears GOFLAGS to
`-mod=readonly`. The GOROOT compiler copy has only its original scheduler patch;
no v7 stack source is installed there. Only the later guest overlay pairs the
three stack guards with their Wasm-runtime bridge. Existing queue/managed selector controls preserve their old
unknown-profile refusals by testing v8. These controls run no Go compiler or
guest and establish no actual stack-exhaustion result.

The owning programme builds TWO fresh normal v7 components: one
ordinary source with a depth2 initializer, and one closed depth96 initializer
variant. Real module initialization precedes the exported function, so request
mode cannot safely select initialization behavior in one immutable component.
No entropy/timing selector or extra host operation is introduced. Normal project
creation/capture and the actual public Go builder retain each original source,
SDK, WIT, recipe, transformation, component and GoCapsule build observation.
A newly source-matched native harness packages/signs those actual observations
through the strict v7 decoder and normal catalog admission. This is in-process
package/sign/admit, not a released standalone operator CLI qualification.

Exactly seven attempts are required: below-cap recursive stack/GC/checksum;
growth-cap refusal; fresh success; raised SetMaxStack plus cap refusal; fresh
success; initializer-cap refusal; then fresh ordinary success after a normal
deployment change on the SAME backend. A full idle/retirement precedes that
change. Both exact publications are authorized for the same caller/user in the
initial bounded policy, using only existing runtime capabilities. No Store,
initializer or observer is reset or retried. Every actual result must identify
its resolved release/publication, new Store and original owner/quota retirement.

Each actual package, deployment and request selects1billion fuel,64MiB and
120seconds, with zero child/network/state/blob/log/effect allowances. The
existing generic test factory/policy upper fuel ceiling remains10billion;
the normal admitted request supplies the effective Store fuel. This distinction
is recorded explicitly. V7 inherits the ACTUAL v6 baseline
Task16/Executor2/Queue16/Wait4/Timer2/Result2/Native2, including eight prepaid
managed queue owners. The earlier v5 networking programme keeps Queue2 and its
own original limits; neither existing profile is changed to fund this programme.

A read-only, nonexecuted compilation of the exact ordinary recursive function
must retain concrete SP-relative array initialization/copy, non-tail recursion,
frame bytes and absence of array heap escape. The actual emitted component is
independently parsed for that recursive function, a normal self-call and a
post-call array copy; actual live StackInuse/GC growth and checksums must agree.
Reference source or compiler diagnostics alone establish no signed stack result.
All source-only preparation, four new strict protocol/capture controls and the
earlier six production-source controls retain their separate scopes. No old
Go runtime/queue/network campaign is replayed by this owning lane.

Cap refusal attribution is a separate mandatory gate. The private `nosplit` /
`noinline` `runtime.lsfStackLimitExceeded` leaf calls the existing abort primitive
without printing, allocating, importing or trying cleanup on an exhausted
stack. Before executing cap cases, require the actual emitted component's
core-module/function-index/body-range mapping to identify that exact leaf and
its three guard call sites. Numeric collisions with any other emitted core
module are refused. A bounded development-only original Wasmtime numeric-frame
observer then authenticates its presence in the actual failure. Its module
ordinal is FIRST-SEEN IN THE BACKTRACE, never the static module index. The
one-arm observer uses three separately configured factories for three failures;
normal fresh invocations reuse each failure's original backend. Truncation of
older recursive frames is retained honestly; the positive cap leaf itself must
be among the original at-most16 captured frames. Generic
`GuestTrap`, fuel exhaustion, memory exhaustion or an unrecognised frame is not
cap evidence. That observer and concrete mapping must be reviewed before a
campaign. The eighth campaign below executed both the mapping and observer.

This is partial #742 criterion5 qualification. The eighth campaign below
passed the normal compiler/component/package and strict provenance paths,
three attributed stack-cap refusals, four successful invocations and original
user-space owner retirement. It does not complete independent aggregate/native
cost accounting, production provider/kernel requirements or the whole ticket.


The eighth owning campaign, source `f7df6c1b6da0026b1fc0ab3653f2342f4edf77fd`,
[run40087350864](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40087350864),
passed all seven signed attempts. The [public receipt](../testing/evidence/go-stack-ceiling-signed-2026-10-24.json)
retains the exact original observations, both normal build records, the numeric
mappings, policy/publication identities and selected raw artifact member hashes.
Artifact12557342920 is 4,336,364 bytes, SHA256
`ced0b991fdca512f2dd98e677488eae88f1bf8dc004250c2cd50feca90e796a6`;
all405 ZIP CRCs and6425 immutable Git input identities were checked.

| Actual attempt | Fuel consumed | Observed peak bytes | Result |
| --- | ---: | ---: | --- |
| below-cap-GC | 40,063,437 | 4,331,559 | checksum/GC/fresh success |
| growth-cap | 45,928,940 | 5,379,208 | exact private-cap frame |
| fresh-after-growth | 40,061,902 | 4,331,595 | checksum/GC/fresh success |
| raised-limit-cap | 45,922,564 | 5,379,244 | exact private-cap frame |
| fresh-after-raised-limit | 40,051,601 | 4,331,631 | checksum/GC/fresh success |
| initializer-cap | 41,307,445 | 5,379,238 | exact private-cap frame |
| fresh-after-initializer | 40,057,459 | 4,331,625 | checksum/GC/fresh success |

Both2614044-byte components passed21 normal build commands including real
package/inspect; the source-matched native programme passed8 commands and its
four mandatory source controls. Each cap trace retained nine untruncated
numeric frames; private function704 at original offset692585 maps through its
actual module origin747 into its unique core-local body. Each successful
invocation observed StackInuse262144 to655360, GC0 to1, checksum17756160 and
fresh=1. Each of seven attempts created one fresh Store and returned Store,
instance, reservation, reserved-fuel and reserved-memory counts to zero.
The initializer failure was followed by an ordinary validated publication
repoint on the same backend, then a fresh successful Store; no failed initializer
was retried or observer reset.

The admitted package and matching effective request limits were1 billion fuel,
64MiB and120 seconds; the existing global/factory upper fuel ceiling remained
10 billion. Task16/Executor2/Queue16/Wait4/Timer2/Result2/Native2 were unchanged
from the v6 baseline, including its prepaid queue owners. Every attempt reported
zero outbound requests and effects. The four successful invocations and three
cap refusals qualify this finite slice only. Build observations explicitly keep
nonhermetic, reproducibility-not-checked and incomplete-declared-dependency
labels. Native executable bytes were not retained; in-process signing/admission,
user-space retirement and observed memory are not standalone operator delivery,
kernel final-free or whole Go/native cost qualification.

All preceding failures below remain history with their original source and
artifact identities; their pending statements describe the state at that attempt.

First owning attempt: source `3c30f9c0634d60864928085b6630bd638775ad1b`,
[run40078401724](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40078401724),
failed while compiling the new native harness: Rust E0382 reported that
`consumer` had been moved into `store.apply` before its policy/budget diagnostic
read. Both normal Go component builds and the compile-only stack placement
reference completed, but no signed attempt executed. The original failed run
and artifact12554755854 remain failure evidence. Retaining a deployment clone
for that diagnostic fixes the harness ownership error; runtime qualification
remains pending the same seven-attempt owning programme.

The second owning attempt, source `7fdc0ced18a7e1c71ff16836ab52a92489ec49e6`
([run40079647085](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40079647085)),
compiled the native harness but normal packaging rejected the first manifest
before admission or guest execution: the fixture tenant `tenant-a` disagreed
with its `tests:caller` world/export namespace. The corrected closed programme
uses tenant `tests` consistently in the captured project, signing/admission,
and its explicit native fixture identities. Original shared fixture defaults
remain `tenant-a`; package namespace validation remains unchanged. Artifact
12555111269 and its failed result remain history. No runtime case is credited
from either failed attempt.

The third attempt, source `67b233b1bafdf44943499b19b42d536b837e8f75`
([run40080836178](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40080836178)),
passed normal package construction, then the strict GoCapsule observation decoder
refused `MalformedProvenance`: builds selected no packager, so their observation
correctly lacked its mandatory `packager` material. No signed attempt executed.
Artifact12554499179 remains failed history. The corrected owning driver freshly
builds both normal packaging CLI products from the current source, runs real
package and inspect commands for both Go builds, and requires completed normal
package output. It preserves the strict decoder and all existing caps. The
native fixture checks that every original CLI content layer is unchanged when
it adds its existing policy-required embedded SBOM through the normal library;
only the generated package-input receipt and added SBOM differ. Signing/admission
remains an in-process test operation, not released standalone operator delivery.

The fourth attempt, source `45710aab2d31dbbd8c7171717223cc5b373b48fd`
([run40082039137](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40082039137)),
completed both normal CLI package builds/inspection and strict observation
decoding, then the unique-module mapper refused the expected recursion symbol.
The actual Go name section spells it
`wit_component_export_tests_caller_api.stackFrame`; the source-only expectation
had used a slash instead of the emitted underscore. All four other required
runtime symbols were present. The correction binds that exact emitted literal
in the mapper and strict reader, with no normalization or fallback. Artifact
12555289147 and the failed result remain history; no signed runtime attempt
executed. The unique-module, guard-call, body-range and cap-frame predicates
remain mandatory.

The fifth attempt, source `27c4e194ccef6df2ed3201f6b473bd2217a99431`
([run40083012315](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40083012315)),
proved both actual emitted module mappings, their three cap calls and ordinary
recursive stack/copy structure, then failed before a request when the shared
fixture tried to deploy its unused second-publication role as service `callee`.
Both normal packages deliberately declare service `caller` for the later
caller-publication change. The closed Go-only fixture now asserts both actual
manifest service names, zero child-call budgets and absence of service-invocation
imports, then deploys only the real caller. Other fixture constructors keep
their normal callee deployment validation. The existing inert callee scope and
binding metadata grant no extra lifecycle credit: no callee is deployed or
invoked, and both real publications still pass ordinary admission. The later
caller repoint remains an ordinary validated deployment update. Artifact
12555674832 and the failed result remain history; no signed request executed.

The sixth attempt, source `898fd5109375c8117216425abc36c752c151eef9`
([run40084311879](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40084311879)),
completed the first actual signed below-cap recursion/GC/checksum case:
40,058,530 fuel, 4,331,564 observed peak bytes, StackInuse 262,144 to 655,360,
NumGC 0 to 1 and checksum 17,756,160. Its original Store, instance, reservation,
reserved fuel and memory counts returned to zero. The following growth case
returned an unreachable-code GuestTrap with a bounded, nonmissing, unambiguous
backtrace, but the required private-cap function/body match was absent. That
negative is not cap evidence; its exact numeric frames were not retained by the
old assertion. Artifact 12556956038 and this failed programme remain history.
The unchanged exact-leaf assertion now includes only the existing at most 16
numeric-frame snapshot in its failure message. It adds no success path, frame
limit, guest diagnostic operation, runtime owner or mapper fallback. Cap and
full seven-attempt qualification remain unknown pending the actual trace.

The seventh attempt, source `fbab8b7777aebdd7fee98339255d695a37e5c798`
([run40085853946](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/40085853946)),
retained the original bounded numeric trace. Its nine untruncated frames include
private-cap function 704 at component-stream offset 692,585. The actual core
module starts at 747, so its core-local offset 691,838 lies inside the mapped
private body range [691,793, 691,866). Newstack and recursion frames independently
show the same embedding-origin delta. The previous checker incorrectly compared
component-stream positions with core-local ranges. This remains a failed
programme, not a retroactive pass; artifact 12556973816 and its raw trace remain
unchanged. The mapper now records each actual bounded module-section origin,
subtracts that origin with checked arithmetic only for the body comparison, and
compares other modules in the original component coordinate space. Core-local
body/operator metadata and raw observed frames remain unchanged. Strict readers
require a bounded typed origin and refuse legacy unadjusted or forged origins.
No offset constant, module-ordinal assumption, guard change or fallback is used.

## Go 1.27.4 execution

At `fc82effe057c`, the signed guest completed the below-cap recursion and
collection. The observed stack grew from 262,144 to 655,360 bytes and the
checksum was 17,756,160. The qualifier identified the private cap frame on
ordinary growth, on growth with a raised guest stack setting, and during
initialization. Each refusal was followed by a successful fresh invocation.
The original Store, instance, reservation, reserved fuel and reserved memory
counts returned to zero after every attempt. The programme used its original
64 MiB and one-billion-fuel budget. Aggregate native and kernel accounting
remains open. [Seven signed results](../testing/evidence/go-stack-ceiling-current-2026-11-23.json)
