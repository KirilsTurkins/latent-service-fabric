# Standard socket observations

The following clients ran in signed components at `76aa171577677ebd0fa02299b7bc3d7bde5b4dc1`.
This historical report grants no authority and has no role in dependency resolution.
Each row refers to one application build. Repeated clients used different outside coordinates.
The linked job supplies the runtime measurements and peer outcomes.

| Guest | Published client | Runtime profile | Permitted case | Denied case | Component |
| --- | --- | --- | --- | --- | --- |
| c | [redis/hiredis 1.5.1](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943809/job/151071341303) | `c-stream-nonblocking-stdio-v2` | echo | alternate | `6ebf55816936` |
| c | [redis/hiredis 1.5.1](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943809/job/151071341303) | `c-stream-nonblocking-stdio-v2` | echo | alternate | `da8b364d868f` |
| rust | [lettre 0.11.26](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943809/job/151071341237) | `rust-wasi-p2-tcp-timers-v1` | accepted | alternate-port | `c412d7427dcc` |
| rust | [lettre 0.11.26](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943809/job/151071341237) | `rust-wasi-p2-tcp-timers-v1` | accepted | alternate-port | `cc0b905016cc` |
| go | [github.com/emersion/go-smtp v0.26.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943789/job/151067132381) | `go-component-activation-v7` | delivery-accepted | alternate | `4b79b4a179be` |
| go | [github.com/emersion/go-smtp v0.26.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943789/job/151067132381) | `go-component-activation-v7` | delivery-accepted | alternate | `7b6be8c4f125` |
| java | [org.eclipse.angus:angus-mail 2.0.5](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943800/job/151070615147) | `java-teavm-c` | mail-echo | mail-denied | `2391f5ac0b24` |
| dotnet | [mailkit 5.0.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943798/job/151068397232) | `dotnet-native-aot-component-v1` | message-accepted | alternate | `b056a33e5c95` |
| typescript | [is-port-reachable 4.0.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943807/job/151078838630) | `spidermonkey-activation-promises-clocks-imports-v1` | granted | alternate-port | `bf7c69221c11` |

## Build and memory observations

Authoring time is in seconds. Sizes are in MiB. The guest peak belongs to the permitted case above.
RSS covers the entire node process before, during and after the indicated peer wait.
TypeScript uses the warm baseline after the first calls. A dash means no sample was recorded.
These are individual measurements on different runners. RSS includes shared code and caches.

| Guest | Component | Build (s) | Binary | Guest peak | Peer wait | Node RSS before / held / after |
| --- | --- | ---: | ---: | ---: | --- | --- |
| c | `6ebf55816936` | 22.9 | 0.23 | 2.69 | echo | 110.66 / 111.88 / 111.67 |
| c | `da8b364d868f` | 22.3 | 0.23 | 2.69 | echo | 111.08 / 112.16 / 112.00 |
| rust | `c412d7427dcc` | 67.1 | 0.58 | 2.56 | accepted | 120.22 / 121.54 / 121.20 |
| rust | `cc0b905016cc` | 66.3 | 0.58 | 2.56 | accepted | 120.50 / 121.64 / 121.30 |
| go | `4b79b4a179be` | 29.7 | 10.04 | 11.90 | delivery-accepted | 332.40 / 336.82 / 332.57 |
| go | `7b6be8c4f125` | 30.0 | 10.04 | 11.90 | delivery-accepted | 316.71 / 321.25 / 316.98 |
| java | `2391f5ac0b24` | 73.1 | 9.01 | 14.49 | mail-cost-direct | 373.31 / 379.72 / 374.65 |
| dotnet | `b056a33e5c95` | 78.8 | 7.28 | 54.25 | message-accepted | 250.65 / 300.06 / 250.73 |
| typescript | `bf7c69221c11` | 17.0 | 11.99 | 9.55 | parked | 438.41 / 442.72 / 439.59 |

## Session memory during the peer wait

The tenant had one occupied session. All values are bytes. Confirmed native allocations
are included in the reservation. Runtime peaks and pending growth can overlap these values.
A busy ledger has no reading. Node RSS includes other allocations and shared mappings.

| Guest | Component | Native reserved | Native confirmed | Runtime peak sum | Pending growth |
| --- | --- | ---: | ---: | ---: | ---: |
| c | `6ebf55816936` | 3,202,818 | 2,358,366 | 458,752 | 0 |
| c | `da8b364d868f` | 3,202,818 | 2,358,366 | 458,752 | 0 |
| rust | `c412d7427dcc` | 1,050,043 | 222,093 | 2,424,832 | 0 |
| rust | `cc0b905016cc` | 1,050,043 | 222,093 | 2,424,832 | 0 |
| go | `4b79b4a179be` | 1,272,923 | 440,752 | 7,340,032 | 0 |
| go | `7b6be8c4f125` | 1,272,923 | 440,752 | 7,340,032 | 0 |
| java | `2391f5ac0b24` | 1,027,180 | 199,161 | 10,158,080 | 0 |
| dotnet | `b056a33e5c95` | 1,195,854 | 367,916 | 56,492,032 | 0 |
| typescript | `bf7c69221c11` | 1,726,514 | 465,496 | 9,502,720 | 0 |

## Runtime ownership

The stack columns count bytes held and released by the guarded stack allocator.
Zero means this allocator recorded no such bytes. Other stacks can contribute to RSS.
Peaks are sums of per-root reservation peaks. Each TypeScript round includes a competing
request refused by the provider after the held sample. Store counts reflect reuse decisions.
The last two columns sum the native peaks recorded at final ledger release. A missing
measurement appears as n/a. The peak sums can exceed simultaneous usage.

| Guest | Component | Call | Held bytes | Released bytes | Timer peaks | Native owner peaks | Stores | Reserved bytes | Confirmed bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | `6ebf55816936` | echo | 2,101,248 | 2,101,248 | 0 | 1 | 1 | 5,266,987 | 2,365,832 |
| c | `da8b364d868f` | echo | 2,101,248 | 2,101,248 | 0 | 1 | 1 | 5,686,843 | 2,365,832 |
| rust | `c412d7427dcc` | accepted | 0 | 0 | 1 | 0 | 1 | 6,085,855 | 261,545 |
| rust | `cc0b905016cc` | accepted | 0 | 0 | 1 | 0 | 1 | 5,665,999 | 261,545 |
| go | `4b79b4a179be` | delivery-accepted | 0 | 0 | 1 | 0 | 1 | 6,732,756 | 481,897 |
| go | `7b6be8c4f125` | delivery-accepted | 0 | 0 | 1 | 0 | 1 | 6,724,289 | 478,837 |
| java | `2391f5ac0b24` | mail-cost-direct | 0 | 0 | 0 | 1 | 1 | 6,486,256 | 239,620 |
| dotnet | `b056a33e5c95` | message-accepted | 0 | 0 | 0 | 0 | 1 | 4,143,289 | 392,232 |
| dotnet | `271767b19873` | flush-queued | 0 | 0 | 1 | 1 | 1 | 5,835,504 | 417,812 |
| dotnet | `271767b19873` | flush-delayed | 0 | 0 | 2 | 1 | 1 | 6,258,776 | 419,829 |
| typescript | `bf7c69221c11` | parked + refusal 1 | 0 | 0 | 4 | 92 | 2 | 14,197,671 | 870,461 |
| typescript | `bf7c69221c11` | parked + refusal 2 | 0 | 0 | 4 | 92 | 2 | 14,197,671 | 870,457 |

## Go client certificate rotation

The [signed client](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943789/job/151067132381) used component `sha256:755d00be584492044c10a6d58a7a64e6d67af39ffdb04b96dfc5bce5bc55ac56`.
The protected reader supplied the client key to guest Go code. The peer verified
both identities with TLS 1.2 and TLS 1.3. It refused the original certificate
after rotation. The replaced grant denied the old secret before another dial.

Original certificate `sha256:a3a62c42598b0c83e76771f110578a93a3a4ba7da7281b7408ef13c362128be2`

Replacement certificate `sha256:8b9d047e8bf0cc87bd3fc17028a59b9384d35082d442c4a9428b476c6c67878c`

The last write at sequence 954 had an unknown outcome.
Only close followed it, completing at sequence 963.

## Scope

Read the full identities under `programmes.*.socketCatalogue` in the companion JSON.
A directory digest identifies its captured inventory. The hiredis and lettre records
also bind the upstream archive. The selected tree and transformations identify the
build inputs. A package version alone cannot reproduce a result.

The cases exercise explicit destinations on a controlled Linux node. TLS, live recovery
and resource pressure have separate observations. Production installation and other
configurations require their own qualification.
