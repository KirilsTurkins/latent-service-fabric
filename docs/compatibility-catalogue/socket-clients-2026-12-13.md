# Standard socket observations

The following clients ran in signed components at `ea73487fb67e0b9be5d60522929bb3bb51d8e9dd`.
This historical report grants no authority and has no role in dependency resolution.
Each row refers to one application build. Repeated clients used different outside coordinates.
The linked job supplies the runtime measurements and peer outcomes.

| Guest | Published client | Runtime profile | Permitted case | Denied case | Component |
| --- | --- | --- | --- | --- | --- |
| c | [redis/hiredis 1.5.1](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968469/job/150902927262) | `c-stream-nonblocking-stdio-v2` | echo | alternate | `6ebf55816936` |
| c | [redis/hiredis 1.5.1](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968469/job/150902927262) | `c-stream-nonblocking-stdio-v2` | echo | alternate | `da8b364d868f` |
| rust | [lettre 0.11.26](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968469/job/150902927262) | `rust-wasi-p2-tcp-timers-v1` | accepted | alternate-port | `25d8c11d3fc2` |
| rust | [lettre 0.11.26](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968469/job/150902927262) | `rust-wasi-p2-tcp-timers-v1` | accepted | alternate-port | `8ca50fa197ef` |
| go | [github.com/emersion/go-smtp v0.26.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968517/job/150899294151) | `go-component-activation-v7` | delivery-accepted | alternate | `24cb0f1260f2` |
| go | [github.com/emersion/go-smtp v0.26.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968517/job/150899294151) | `go-component-activation-v7` | delivery-accepted | alternate | `8dbaa5b49010` |
| java | [org.eclipse.angus:angus-mail 2.0.5](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968537/job/150899294178) | `java-teavm-c` | mail-echo | mail-denied | `2391f5ac0b24` |
| dotnet | [mailkit 5.0.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968465/job/150901041644) | `dotnet-native-aot-component-v1` | message-accepted | alternate | `b056a33e5c95` |
| typescript | [is-port-reachable 4.0.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49056968518/job/150909237246) | `spidermonkey-activation-promises-clocks-imports-v1` | granted | alternate-port | `a06388e1c42d` |

## Build and memory observations

Authoring time is in seconds. Sizes are in MiB. The guest peak belongs to the permitted case above.
RSS covers the entire node process before, during and after the indicated peer wait.
TypeScript uses the warm baseline after the first calls. A dash means no sample was recorded.
These are individual measurements on different runners. RSS includes shared code and caches.

| Guest | Component | Build (s) | Binary | Guest peak | Peer wait | Node RSS before / held / after |
| --- | --- | ---: | ---: | ---: | --- | --- |
| c | `6ebf55816936` | 21.5 | 0.23 | 2.69 | echo | 112.88 / 113.84 / 113.63 |
| c | `da8b364d868f` | 21.7 | 0.23 | 2.69 | echo | 113.82 / 114.91 / 114.70 |
| rust | `25d8c11d3fc2` | 40.8 | 0.58 | 2.55 | accepted | 122.45 / 123.70 / 123.36 |
| rust | `8ca50fa197ef` | 40.6 | 0.58 | 2.55 | accepted | 122.91 / 124.04 / 123.70 |
| go | `24cb0f1260f2` | 49.6 | 10.04 | 12.31 | delivery-accepted | 329.79 / 334.20 / 329.94 |
| go | `8dbaa5b49010` | 49.3 | 10.04 | 12.31 | delivery-accepted | 315.92 / 320.36 / 316.06 |
| java | `2391f5ac0b24` | 89.9 | 9.01 | 14.09 | mail-cost-direct | 370.84 / 377.15 / 372.17 |
| dotnet | `b056a33e5c95` | 114.1 | 7.28 | 54.25 | message-accepted | 257.77 / 307.16 / 257.84 |
| typescript | `a06388e1c42d` | 16.6 | 11.99 | 12.67 | parked | 427.88 / 432.02 / 428.86 |

## Scope

Read the full identities under `programmes.*.socketCatalogue` in the companion JSON.
A directory digest identifies its captured inventory. The hiredis and lettre records
also bind the upstream archive. The selected tree and transformations identify the
build inputs. A package version alone cannot reproduce a result.

The cases exercise explicit destinations on a controlled Linux node. TLS, live recovery
and resource pressure have separate observations. Production installation and other
configurations require their own qualification.
