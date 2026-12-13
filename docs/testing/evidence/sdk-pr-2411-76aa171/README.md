# SDK source workflow results

Pull request head `76aa171577677ebd0fa02299b7bc3d7bde5b4dc1`

Integration checkout `0aadf89ce6372b15ac87ef011afe4f67854151b7`

| Guest | Dependencies | Typed HTTP | Sockets |
| --- | --- | --- | --- |
| c | [passed](dependencies.json) | [passed](http.json) | [passed](sockets.json) |
| dotnet | [passed](dependencies.json) | [passed](http.json) | [passed](sockets.json) |
| go | [passed](dependencies.json) | [passed](http.json) | [passed](sockets.json) |
| java | [passed](dependencies.json) | [passed](http.json) | [passed](sockets.json) |
| rust | [passed](dependencies.json) | [passed](http.json) | [passed](sockets.json) |
| typescript | [passed](dependencies.json) | [passed](http.json) | [passed](sockets.json) |

Socket jobs use the head. Dependency and HTTP jobs use the integration checkout.
Packaged installations and production provider readiness require separate qualification.

## Dependency resolution and review

Times in milliseconds include CLI startup. A native lock step applies to Cargo, Go and npm.
The offline check reads the installed lock after review. Sizes refer to the lock file alone.

| Guest | Change | Lock | Bytes | Native lock | Resolve | Review | Offline check |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237423) | initial | `eb7f7c9d20f6` | 1,636 | n/a | 332.98 | 326.44 | 334.12 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237423) | updated | `86fbda29a809` | 1,636 | n/a | 326.48 | 331.86 | 336.06 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237423) | removed | `a0975d83db8b` | 281 | n/a | 323.52 | 335.48 | 341.05 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237389) | initial | `26bf5d4ffad7` | 2,220 | n/a | 6500.65 | 568.64 | 493.96 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237389) | updated | `ba871b6451c3` | 2,220 | n/a | 5906.75 | 583.57 | 503.96 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237389) | removed | `367dfcd33efa` | 878 | n/a | 5919.47 | 565.27 | 488.31 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237447) | initial | `cb69eb17b5b5` | 9,899 | 771.84 | 745.27 | 470.64 | 424.72 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237447) | updated | `56184e0c2694` | 9,899 | 791.00 | 744.10 | 473.91 | 432.36 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237447) | removed | `7857fd816d04` | 6,719 | 734.90 | 708.52 | 475.16 | 436.32 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237467) | initial | `d2dd9d184e1a` | 3,580 | n/a | 1865.03 | 1142.73 | 933.68 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237467) | updated | `4bdad7bd4d39` | 3,580 | n/a | 1887.44 | 1135.25 | 945.79 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237467) | removed | `dbe394e161a9` | 570 | n/a | 1913.48 | 1135.08 | 933.20 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237402) | initial | `8e479ab40c52` | 1,585,792 | 1530.12 | 23152.84 | 2593.98 | 1786.39 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237402) | updated | `9b20214fdc9a` | 1,585,792 | 1537.68 | 23065.18 | 2587.39 | 2595.66 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237402) | removed | `247899416a5a` | 1,574,036 | 1457.14 | 18275.80 | 2628.71 | 2647.30 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237488) | initial | `79d945b3db0b` | 5,010 | 1023.30 | 1124.20 | 467.80 | 448.67 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237488) | updated | `379e38060430` | 5,010 | 1036.06 | 1149.83 | 470.13 | 468.28 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237488) | removed | `51dd6a3519b6` | 1,268 | 1032.70 | 1085.85 | 468.53 | 455.04 |

## Dependency changes on signed nodes

Each guest adds, updates and removes an outside dependency. Times are milliseconds.
Build and cache times include the authoring command. The first call can include preparation.
The warm peak comes from the activation ledger. Full identities and node RSS are in
[the dependency report](dependencies.json).

| Guest | Change | Component | Bytes | Build | Cache hit | Deploy | First call | Warm call | Warm peak bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237423) | initial | `34882d7ccb04` | 2,038,562 | 32800.3 | 1299.0 | 2882.5 | 456.46 | 23.62 | 6,887,988 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237423) | updated | `6f514e8bce6f` | 2,038,562 | 32176.1 | 1304.4 | 2882.6 | 436.31 | 23.82 | 6,887,988 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237423) | removed | `bd417f511a03` | 2,021,278 | 32030.9 | 1283.7 | 2893.7 | 416.02 | 13.26 | 2,454,797 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237389) | initial | `d8c4faaa5b1b` | 2,601,355 | 77875.4 | 2253.0 | 2025.6 | 2706.20 | 74.27 | 61,727,236 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237389) | updated | `1688c1b4956f` | 2,601,355 | 77487.4 | 2240.9 | 1993.2 | 2701.91 | 74.43 | 60,887,524 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237389) | removed | `9e3b365c6b59` | 2,193,958 | 75012.9 | 2194.3 | 1789.9 | 2245.21 | 44.59 | 58,657,142 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237447) | initial | `5955e00366c3` | 2,732,032 | 19537.9 | 1072.6 | 2111.6 | 2880.61 | 43.99 | 9,378,356 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237447) | updated | `8ca203da96fa` | 2,732,032 | 19578.9 | 1088.7 | 2125.0 | 2865.57 | 33.67 | 9,378,356 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237447) | removed | `0413fa36c4ab` | 2,609,735 | 19350.3 | 1058.3 | 2031.9 | 2741.43 | 34.48 | 8,958,470 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237467) | initial | `8c9e0b141c01` | 1,794,508 | 79233.0 | 3293.9 | 2566.4 | 2365.65 | 60.67 | 15,249,964 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237467) | updated | `6d2102c28371` | 1,794,508 | 79021.5 | 3221.9 | 2576.2 | 2386.69 | 59.88 | 15,669,820 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237467) | removed | `9d13a18fe203` | 740,257 | 69809.4 | 3100.6 | 1588.5 | 794.07 | 36.88 | 12,179,862 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237402) | initial | `a32d5c500ea0` | 627,726 | 108584.3 | 26691.6 | 1224.7 | 812.54 | 78.81 | 7,865,592 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237402) | updated | `d3e68ee0441f` | 627,572 | 112284.1 | 22380.8 | 1665.0 | 1101.62 | 88.65 | 7,863,260 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237402) | removed | `2b3c81a5266f` | 521,151 | 80389.2 | 17249.1 | 1114.5 | 609.69 | 13.20 | 3,476,037 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237488) | initial | `75fd87cbc552` | 11,328,604 | 20778.7 | 1933.4 | 5259.6 | 17040.56 | 25.07 | 9,782,904 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237488) | updated | `3a9d89520d2e` | 11,328,600 | 20700.0 | 1920.0 | 5524.9 | 17009.05 | 25.10 | 9,782,904 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943910/job/151067237488) | removed | `839b44dd98f8` | 11,324,685 | 20889.1 | 1891.6 | 5252.7 | 16887.52 | 23.88 | 9,782,904 |

## Warm calls with and without the dependency

Each pair compares two builds. The removed build runs the plain application on the selected runtime.
The work and component both change, so their difference does not isolate scheduler overhead.
Peak bytes come from the activation ledger. RSS covers the node after the selected tests.
The seven counts are per-call peaks. Stack bytes are guarded mappings created and released
during the call. The last two columns show native reservation and confirmation peaks
at final budget release. They overlap the ledger totals. Missing observations appear as n/a.

| Guest | Runtime | Change | Fuel | Peak bytes | RSS bytes | Tasks | Executors | Queued | Waits | Timers | Results | Native | Stack bytes | Reserved bytes | Confirmed bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | `c-context144-sync-cooperative-v1` | initial | 101,959 | 6,887,988 | 126,255,104 | 2 | 0 | 0 | 2 | 0 | 1 | 4 | 4,202,496 | 11,014,210 | 4,344,045 |
| c | `c-context144-sync-cooperative-v1` | removed | 8,372 | 2,454,797 | 123,269,120 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 | 2,192,653 | 2,192,653 |
| dotnet | `runtime-managed` | initial | 51,477,886 | 61,727,236 | 162,533,376 | 3 | 0 | 1 | 1 | 2 | 0 | 1 | 0 | 6,843,026 | 166,534 |
| dotnet | `runtime-managed` | removed | 51,038,524 | 58,657,142 | 152,952,832 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 3,462,568 | 132,659 |
| go | `go-component-activation-v3` | initial | 1,245,480 | 9,378,356 | 171,429,888 | 2 | 0 | 0 | 1 | 1 | 0 | 0 | 0 | 6,864,856 | 192,070 |
| go | `go-component-activation-v3` | removed | 914,080 | 8,958,470 | 169,295,872 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6,853,375 | 183,153 |
| java | `teavm-activation-fibers-v1` | initial | 5,162,472 | 15,249,964 | 208,642,048 | 2 | 0 | 0 | 2 | 1 | 0 | 0 | 0 | 6,761,093 | 91,270 |
| java | `teavm-activation-fibers-v1` | removed | 4,923,536 | 12,179,862 | 124,743,680 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3,399,248 | 66,703 |
| rust | `rust-standard-owned-thread-v1` | initial | 412,931 | 7,865,592 | 113,238,016 | 4 | 2 | 2 | 4 | 2 | 3 | 10 | 6,303,744 | 15,265,556 | 6,489,336 |
| rust | `rust-standard-owned-thread-v1` | removed | 3,583 | 3,476,037 | 116,281,344 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 | 2,230,853 | 2,230,853 |
| typescript | `spidermonkey-public-sync-v1` | initial | 1,365,346 | 9,782,904 | 447,377,408 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| typescript | `spidermonkey-public-sync-v1` | removed | 1,319,311 | 9,782,904 | 454,172,672 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

## Observing final budget release

The first and plain calls use read-only node queries after the invocation returns.
Each interval includes the queries and any wait for deferred release. The tenant check
runs separately after the initial warm call. An absent measurement appears as n/a.

| Guest | Build | First queries | First ms | Plain queries | Plain ms | Tenant queries | Outstanding ledgers |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c | initial | n/a | n/a | n/a | n/a | 1 | 0 |
| dotnet | initial | n/a | n/a | n/a | n/a | 1 | 0 |
| go | initial | n/a | n/a | n/a | n/a | 1 | 0 |
| java | initial | n/a | n/a | n/a | n/a | 1 | 0 |
| rust | initial | n/a | n/a | n/a | n/a | 1 | 0 |

## Signed HTTP programmes

A single call can make several requests. [The HTTP report](http.json) gives case names,
component identities and the recorded worker outcomes.

| Guest | Programme | Component | Bytes | Coverage |
| --- | --- | --- | ---: | --- |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943777/job/151067501480) | `libfetch` | `6f60c17489e2` | 139,190 | 5 cases |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943777/job/151067501480) | `libucl` | `3e3d95a915de` | 344,371 | 5 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943847/job/151067373722) | `async` | `f1a31a05e0cc` | 5,105,579 | 14 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943847/job/151067373722) | `send` | `9db6f2c7f256` | 5,096,987 | 15 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943847/job/151067373722) | `pre-cancelled` | `a79bb85dfb33` | 5,105,248 | 15 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943890/job/151067365646) | `standard` | `d270fbae26dd` | 12,087,841 | 33 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943890/job/151067365646) | `adversarial` | `43b1351aed5f` | 12,272,957 | 9 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943890/job/151067365646) | `libraries-0` | `05622b661382` | 10,560,881 | 30 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943890/job/151067365646) | `libraries-1` | `5ea5b500e227` | 10,560,829 | 30 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943871/job/151067903581) | `httpRequest` | `308abf69e008` | 1,378,446 | 13 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943871/job/151067903581) | `webb` | `1a5a82a61162` | 2,465,765 | 13 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943871/job/151067903581) | `private-0` | `86c8af78977b` | 1,103,384 | 15 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943871/job/151067903581) | `private-1` | `86c8af78977b` | 1,103,384 | 15 cases |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943790/job/151067132339) | `worker` | `6df70917ab54` | 1,687,986 | 7 worker calls |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943807/job/151087009897) | `fetch` | `8891a9bba333` | 12,439,246 | 24 cases |

## HTTP requests observed by the peer

A peer can commit a POST and close before answering. The client then sees an uncertain outcome.
Response writes count completed writes at the peer. They do not prove the client read the reply.
A redirect target counts only when the peer saw a separate request for it.

| Guest | Programme | Fixture | Requests | Response writes | Commits | Redirects | Target requests |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| c | `libfetch` | primary | 6 | 5 | 0 | 0 | 0 |
| c | `libucl` | primary | 2 | 2 | 0 | 0 | 0 |
| dotnet | `async` | primary | 12 | 7 | 1 | 0 | 0 |
| dotnet | `send` | primary | 12 | 7 | 1 | 0 | 0 |
| dotnet | `pre-cancelled` | primary | 12 | 7 | 1 | 0 | 0 |
| go | `standard` | primary | 18 | 12 | 1 | 0 | 0 |
| go | `adversarial` | primary | 9 | 7 | 0 | 3 | 1 |
| go | `libraries-0` | primary | 24 | 14 | 2 | 0 | 0 |
| go | `libraries-1` | primary | 24 | 14 | 2 | 0 | 0 |
| java | `httpRequest` | primary | 11 | 8 | 1 | 1 | 0 |
| java | `webb` | primary | 11 | 8 | 1 | 1 | 0 |
| java | `private-0` | primary | 12 | 9 | 1 | 1 | 0 |
| java | `private-1` | primary | 12 | 9 | 1 | 1 | 0 |
| rust | `worker` | examples | 20 | 15 | 0 | 0 | 0 |
| rust | `worker` | foreign | 8 | 8 | 0 | 0 | 0 |
| typescript | `fetch` | primary | 3 | 3 | 0 | 0 | 0 |

See [the signed socket clients](socket-clients.md) for grants, peer waits and retirement.

## Rust worker and timer measurements

[Signed job results](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943861) and [per-call costs](rust-runtime.json)

Times include the client round trip. The no-worker call returns a greeting on the warm node.
Stack bytes count all mappings created and released during the warm pool call.

| Programme | Cold ms | Warm ms | No workers ms | Warm guest peak bytes | Stack bytes | Native owners |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Waits | 917.37 | 68.81 | 12.41 | 7806346 | 6303744 | 8 |
| Timer reuse 1 | 1203.47 | 564.59 | 12.49 | 10070573 | 8404992 | 13 |
| Timer reuse 2 | 1192.13 | 558.86 | 12.41 | 10070570 | 8404992 | 13 |
| Timer overlap 1 | 696.51 | 53.08 | 12.87 | 10059603 | 8404992 | 12 |
| Timer overlap 2 | 692.71 | 48.10 | 12.31 | 10059603 | 8404992 | 12 |

Keeping a 2 MiB allocation parked added 2,162,670 bytes to the observed guest peak. Both timer programmes exercised seven resource limits each, with a foreign and local call after each refusal.

## Linux stream ownership

[Booted x86 job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943783/job/151067132171) and [measurements](linux-streams.json).
Pending bytes were still charged at the first retirement poll for the last transport.
The last two columns count its tracked frees and those of a separately retired resolver.
Stack residency and the three peak allocations are bytes. The peaks occur at different times.
These controlled loopback cases cover registered allocations only. Production remains disabled.

| Case | Stack | Trust | TLS | DNS | Pending | Final frees | Prior DNS frees |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| provider | 4,096 | 0 | 0 | 0 | 10,240 | 8 | 0 |
| provider-dns | 4,096 | 0 | 0 | 0 | 12,288 | 12 | 0 |
| provider-cache | 32,768 | 0 | 0 | 5,472 | 10,240 | 26 | 0 |
| provider-address-denied | 32,768 | 0 | 0 | 5,472 | 12,288 | 18 | 0 |
| provider-alias | 32,768 | 0 | 0 | 5,472 | 10,240 | 34 | 0 |
| provider-tls12 | 57,344 | 16,112 | 15,264 | 0 | 10,240 | 58 | 0 |
| provider-tls13 | 61,440 | 16,112 | 16,048 | 0 | 10,240 | 56 | 0 |
| provider-wrong-name | 61,440 | 16,112 | 15,264 | 0 | 10,240 | 10 | 0 |
| provider-untrusted | 61,440 | 16,096 | 15,264 | 0 | 10,240 | 10 | 0 |
| provider-max-tls12 | 86,016 | 16,896 | 100,880 | 0 | 10,240 | 196 | 0 |
| provider-max-tls13 | 81,920 | 16,896 | 100,944 | 0 | 10,240 | 194 | 0 |
| provider-no-notify | 57,344 | 16,112 | 15,264 | 0 | 10,240 | 56 | 0 |
| provider-partial | 61,440 | 16,112 | 16,048 | 0 | 10,240 | 54 | 0 |
| provider-cancel-before-connect | 4,096 | 0 | 0 | 0 | 10,240 | 4 | 0 |
| provider-cancel-after-write | 4,096 | 0 | 0 | 0 | 10,240 | 8 | 0 |
| provider-named-tls12 | 57,344 | 16,112 | 15,264 | 5,472 | 10,240 | 58 | 34 |
| provider-named-tls13 | 61,440 | 16,112 | 16,048 | 5,472 | 10,240 | 56 | 34 |
| provider-alias-cert-denied | 61,440 | 16,112 | 15,264 | 5,472 | 10,240 | 10 | 34 |
| provider-cancel-tls12 | 57,344 | 16,112 | 15,264 | 5,472 | 10,240 | 56 | 34 |
| provider-cancel-tls13 | 61,440 | 16,112 | 16,048 | 5,472 | 10,240 | 54 | 34 |
| provider-named-address-denied | 32,768 | 0 | 0 | 5,472 | 12,288 | 18 | 0 |

## Shared stream provider tests

Both suites use the integration checkout. The host TLS provider runs in a private test binary.
The allocation measurements cover the indicated groups. Production installation remains disabled.

- [host-stream-tls-parser](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943864/job/151067432029) passed 191 provider cases and 2 signed TLS cases. The maximum-chain transport peaked at 100,804 bytes and released all tracked bytes. [Details](host-stream-tls-parser.json)
- [nonblocking-streams](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49109943782/job/151067131793) passed 8 signed socket tests. The three v2 calls made one, one and zero outbound requests. Each finished with zero live connections and zero held host bytes. [Details](nonblocking-streams.json)
