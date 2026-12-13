# SDK source workflow results

Pull request head `c11b41d52f923403112ce059122ecf185a278787`

Integration checkout `50367e7b5b048e7a5e2f82c01a72f982a4ca0312`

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

## Dependency changes on signed nodes

Each guest adds, updates and removes an outside dependency. Times are milliseconds.
Build and cache times include the authoring command. The first call can include preparation.
The warm peak comes from the activation ledger. Full identities and node RSS are in
[the dependency report](dependencies.json).

| Guest | Change | Component | Bytes | Build | Cache hit | Deploy | First call | Warm call | Warm peak bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219425) | initial | `794f7cfc074d` | 2,028,459 | 30251.6 | 1236.9 | 2818.6 | 448.29 | 33.75 | 6,468,132 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219425) | updated | `4d9913c303b0` | 2,028,459 | 30251.3 | 1230.0 | 2809.8 | 448.82 | 33.40 | 6,468,132 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219425) | removed | `ca956accc587` | 2,021,278 | 30093.2 | 1225.7 | 2799.8 | 427.12 | 12.86 | 2,454,797 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219510) | initial | `d8c4faaa5b1b` | 2,601,355 | 78441.1 | 2244.4 | 2009.8 | 4448.49 | 74.34 | 60,887,524 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219510) | updated | `1688c1b4956f` | 2,601,355 | 76329.8 | 2220.5 | 1992.8 | 4445.14 | 74.17 | 61,727,236 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219510) | removed | `9e3b365c6b59` | 2,193,958 | 73923.0 | 2193.0 | 1821.3 | 3709.81 | 44.43 | 59,496,854 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219502) | initial | `a4c8e0326801` | 2,732,032 | 26280.0 | 1471.1 | 2685.0 | 5868.70 | 44.56 | 9,378,356 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219502) | updated | `8b72d7a46fa2` | 2,732,032 | 26391.4 | 1436.7 | 2705.1 | 5858.93 | 53.99 | 8,958,500 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219502) | removed | `8f8d7f3e8763` | 2,609,735 | 26590.4 | 1401.3 | 2605.9 | 5595.54 | 45.94 | 9,378,326 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219544) | initial | `8c9e0b141c01` | 1,794,508 | 52881.6 | 1992.4 | 1567.1 | 3364.55 | 43.42 | 15,249,964 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219544) | updated | `6d2102c28371` | 1,794,508 | 52792.6 | 2001.0 | 1597.3 | 3342.07 | 43.60 | 15,249,964 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219544) | removed | `9d13a18fe203` | 740,257 | 46810.8 | 1849.5 | 1032.7 | 1013.04 | 22.84 | 10,920,294 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219342) | initial | `36901ad6c109` | 627,700 | 82348.7 | 17233.9 | 1185.1 | 1082.99 | 105.68 | 7,863,203 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219342) | updated | `2a4446cd479d` | 627,572 | 81287.5 | 17159.4 | 1216.5 | 1116.24 | 94.22 | 7,864,332 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219342) | removed | `2b3c81a5266f` | 521,151 | 80048.1 | 17341.0 | 1135.0 | 893.32 | 12.99 | 3,476,037 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219414) | initial | `a53b9bb6d2e9` | 11,328,560 | 21243.0 | 1994.2 | 5622.7 | 24702.24 | 24.06 | 9,782,904 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219414) | updated | `fcf9f3ffe003` | 11,328,545 | 20839.3 | 2116.4 | 6864.3 | 25438.35 | 23.70 | 9,782,904 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066708/job/150979219414) | removed | `45319f174658` | 11,324,671 | 19903.0 | 1993.2 | 5795.4 | 25059.47 | 23.97 | 9,782,904 |

## Warm calls with and without the dependency

Each pair compares two builds. The removed build runs the plain application on the selected runtime.
The work and component both change, so their difference does not isolate scheduler overhead.
Peak bytes come from the activation ledger. RSS covers the whole node after the call.
The seven counts are per-call peaks. Stack bytes are guarded mappings created and released
during the call. A missing broker observation is shown as n/a.

| Guest | Runtime | Change | Fuel | Peak bytes | RSS bytes | Tasks | Executors | Queued | Waits | Timers | Results | Native | Stack bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | `c-context144-sync-cooperative-v1` | initial | 95,731 | 6,468,132 | 128,339,968 | 2 | 0 | 0 | 1 | 0 | 1 | 4 | 4,202,496 |
| c | `c-context144-sync-cooperative-v1` | removed | 8,372 | 2,454,797 | 127,414,272 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 |
| dotnet | `runtime-managed` | initial | 51,477,886 | 60,887,524 | 167,497,728 | 3 | 0 | 1 | 1 | 2 | 0 | 1 | 0 |
| dotnet | `runtime-managed` | removed | 51,038,524 | 59,496,854 | 153,522,176 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| go | `go-component-activation-v3` | initial | 1,213,139 | 9,378,356 | 175,558,656 | 2 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| go | `go-component-activation-v3` | removed | 913,127 | 9,378,326 | 173,244,416 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| java | `teavm-activation-fibers-v1` | initial | 5,162,472 | 15,249,964 | 214,351,872 | 2 | 0 | 0 | 2 | 1 | 0 | 0 | 0 |
| java | `teavm-activation-fibers-v1` | removed | 4,923,536 | 10,920,294 | 129,978,368 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| rust | `rust-standard-owned-thread-v1` | initial | 411,154 | 7,863,203 | 122,433,536 | 4 | 2 | 2 | 3 | 2 | 3 | 10 | 6,303,744 |
| rust | `rust-standard-owned-thread-v1` | removed | 3,583 | 3,476,037 | 117,456,896 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 |
| typescript | `spidermonkey-public-sync-v1` | initial | 1,365,019 | 9,782,904 | 457,781,248 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| typescript | `spidermonkey-public-sync-v1` | removed | 1,319,348 | 9,782,904 | 457,154,560 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

## Signed HTTP programmes

A single call can make several requests. [The HTTP report](http.json) gives case names,
component identities and the recorded worker outcomes.

| Guest | Programme | Component | Bytes | Coverage |
| --- | --- | --- | ---: | --- |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066724/job/150979197927) | `libfetch` | `6f60c17489e2` | 139,190 | 5 cases |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066724/job/150979197927) | `libucl` | `3e3d95a915de` | 344,371 | 5 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066612/job/150979223005) | `async` | `f1a31a05e0cc` | 5,105,579 | 14 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066612/job/150979223005) | `send` | `9db6f2c7f256` | 5,096,987 | 15 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066612/job/150979223005) | `pre-cancelled` | `a79bb85dfb33` | 5,105,248 | 15 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066782/job/150979476486) | `standard` | `2afe39a75dea` | 12,087,841 | 33 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066782/job/150979476486) | `adversarial` | `e897d7bd37fb` | 12,272,957 | 9 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066782/job/150979476486) | `libraries-0` | `f66430324121` | 10,560,881 | 30 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066782/job/150979476486) | `libraries-1` | `fedc5bd00947` | 10,560,829 | 30 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066637/job/150979560252) | `httpRequest` | `308abf69e008` | 1,378,446 | 13 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066637/job/150979560252) | `webb` | `1a5a82a61162` | 2,465,765 | 13 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066637/job/150979560252) | `private-0` | `86c8af78977b` | 1,103,384 | 15 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066637/job/150979560252) | `private-1` | `86c8af78977b` | 1,103,384 | 15 cases |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066768/job/150979119717) | `worker` | `3196f5eb02ed` | 1,687,905 | 7 worker calls |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066609/job/151007427331) | `fetch` | `261bf86cc979` | 12,439,218 | 24 cases |

See [the signed socket clients](socket-clients.md) for grants, peer waits and retirement.

## Rust worker and timer measurements

[Signed job results](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49082066769) and [per-call costs](rust-runtime.json)

Times include the client round trip. The no-worker call returns a greeting on the warm node.
Stack bytes count all mappings created and released during the warm pool call.

| Programme | Cold ms | Warm ms | No workers ms | Warm guest peak bytes | Stack bytes | Native owners |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Waits | 1277.34 | 63.92 | 12.49 | 7806346 | 6303744 | 8 |
| Timer reuse 1 | 1460.55 | 553.48 | 12.60 | 10070573 | 8404992 | 13 |
| Timer reuse 2 | 1450.78 | 547.87 | 12.44 | 10070573 | 8404992 | 13 |
| Timer overlap 1 | 956.83 | 53.57 | 12.47 | 10059683 | 8404992 | 12 |
| Timer overlap 2 | 954.16 | 53.60 | 12.45 | 10059683 | 8404992 | 12 |

Keeping a 2 MiB allocation parked added 2,162,677 bytes to the observed guest peak. Both timer programmes exercised seven resource limits each, with a foreign and local call after each refusal.
