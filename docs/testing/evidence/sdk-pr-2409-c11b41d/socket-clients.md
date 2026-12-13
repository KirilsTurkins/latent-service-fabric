# Standard socket observations

The following clients ran in signed components at `c11b41d52f923403112ce059122ecf185a278787`.
This historical report grants no authority and has no role in dependency resolution.
Each row refers to one application build. Repeated clients used different outside coordinates.
The linked job supplies the runtime measurements and peer outcomes.

| Guest | Published client | Runtime profile | Permitted case | Denied case | Component |
| --- | --- | --- | --- | --- | --- |
| c | [redis/hiredis 1.5.1](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066707/job/150982851893) | `c-stream-nonblocking-stdio-v2` | echo | alternate | `6ebf55816936` |
| c | [redis/hiredis 1.5.1](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066707/job/150982851893) | `c-stream-nonblocking-stdio-v2` | echo | alternate | `da8b364d868f` |
| rust | [lettre 0.11.26](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066707/job/150982851893) | `rust-wasi-p2-tcp-timers-v1` | accepted | alternate-port | `51a8e6e4ded6` |
| rust | [lettre 0.11.26](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066707/job/150982851893) | `rust-wasi-p2-tcp-timers-v1` | accepted | alternate-port | `e1327cf2c108` |
| go | [github.com/emersion/go-smtp v0.26.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066679/job/150979119304) | `go-component-activation-v7` | delivery-accepted | alternate | `22c4317145d3` |
| go | [github.com/emersion/go-smtp v0.26.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066679/job/150979119304) | `go-component-activation-v7` | delivery-accepted | alternate | `3ad8bc16558c` |
| java | [org.eclipse.angus:angus-mail 2.0.5](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066771/job/150980357087) | `java-teavm-c` | mail-echo | mail-denied | `2391f5ac0b24` |
| dotnet | [mailkit 5.0.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066625/job/150981276430) | `dotnet-native-aot-component-v1` | message-accepted | alternate | `b056a33e5c95` |
| typescript | [is-port-reachable 4.0.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066609/job/150991777244) | `spidermonkey-activation-promises-clocks-imports-v1` | granted | alternate-port | `d615cee6584f` |

## Build and memory observations

Authoring time is in seconds. Sizes are in MiB. The guest peak belongs to the permitted case above.
RSS covers the entire node process before, during and after the indicated peer wait.
TypeScript uses the warm baseline after the first calls. A dash means no sample was recorded.
These are individual measurements on different runners. RSS includes shared code and caches.

| Guest | Component | Build (s) | Binary | Guest peak | Peer wait | Node RSS before / held / after |
| --- | --- | ---: | ---: | ---: | --- | --- |
| c | `6ebf55816936` | 21.6 | 0.23 | 2.69 | echo | 113.67 / 114.58 / 114.36 |
| c | `da8b364d868f` | 21.9 | 0.23 | 2.69 | echo | 113.36 / 114.38 / 114.16 |
| rust | `51a8e6e4ded6` | 41.8 | 0.58 | 2.55 | accepted | 122.02 / 123.26 / 122.92 |
| rust | `e1327cf2c108` | 41.6 | 0.58 | 2.55 | accepted | 122.41 / 123.68 / 123.34 |
| go | `22c4317145d3` | 30.4 | 10.04 | 11.90 | delivery-accepted | 326.39 / 330.80 / 326.56 |
| go | `3ad8bc16558c` | 29.9 | 10.04 | 11.90 | delivery-accepted | 315.85 / 320.36 / 316.11 |
| java | `2391f5ac0b24` | 82.9 | 9.01 | 14.09 | mail-cost-direct | 338.77 / 345.30 / 340.37 |
| dotnet | `b056a33e5c95` | 79.6 | 7.28 | 54.25 | message-accepted | 250.04 / 299.44 / 250.11 |
| typescript | `d615cee6584f` | 17.0 | 11.99 | 9.55 | parked | 428.82 / 433.12 / 429.85 |

## Runtime ownership

The stack columns count bytes held and released by the guarded stack allocator.
Zero means this allocator recorded no such bytes. Other stacks can contribute to RSS.
Peaks are sums of per-root reservation peaks. Each TypeScript round includes a competing
request refused by the provider after the held sample. Store counts reflect reuse decisions.

| Guest | Component | Call | Held bytes | Released bytes | Timer peaks | Native owner peaks | Stores |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| c | `6ebf55816936` | echo | 2,101,248 | 2,101,248 | 0 | 1 | 1 |
| c | `da8b364d868f` | echo | 2,101,248 | 2,101,248 | 0 | 1 | 1 |
| rust | `51a8e6e4ded6` | accepted | 0 | 0 | 1 | 0 | 1 |
| rust | `e1327cf2c108` | accepted | 0 | 0 | 1 | 0 | 1 |
| go | `22c4317145d3` | delivery-accepted | 0 | 0 | 1 | 0 | 1 |
| go | `3ad8bc16558c` | delivery-accepted | 0 | 0 | 1 | 0 | 1 |
| java | `2391f5ac0b24` | mail-cost-direct | 0 | 0 | 0 | 1 | 1 |
| dotnet | `b056a33e5c95` | message-accepted | 0 | 0 | 0 | 0 | 1 |
| dotnet | `84dcb92650df` | flush-queued | 0 | 0 | 1 | 1 | 1 |
| dotnet | `84dcb92650df` | flush-delayed | 0 | 0 | 2 | 1 | 1 |
| typescript | `d615cee6584f` | parked + refusal 1 | 0 | 0 | 4 | 92 | 2 |
| typescript | `d615cee6584f` | parked + refusal 2 | 0 | 0 | 4 | 92 | 2 |

## Scope

Read the full identities under `programmes.*.socketCatalogue` in the companion JSON.
A directory digest identifies its captured inventory. The hiredis and lettre records
also bind the upstream archive. The selected tree and transformations identify the
build inputs. A package version alone cannot reproduce a result.

The cases exercise explicit destinations on a controlled Linux node. TLS, live recovery
and resource pressure have separate observations. Production installation and other
configurations require their own qualification.
