# SDK source workflow results

Pull request head `c510e970777efb479c0bceba2fb8afe4f3930f96`

Integration checkout `e4bd3d01b4d6d9df3123c8183b54e1be53454cd0`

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

## Signed runtime campaigns

Rust uses the PR head. The other jobs use the integration checkout.
A missing campaign stays separate from a successful HTTP call.

| Guest | Runtime |
| --- | --- |
| c | [passed](http.json) |
| dotnet | [passed](http.json) |
| go | [passed](http.json) |
| java | [passed](http.json) |
| rust | [passed](rust-runtime.json) |
| typescript | [passed](http.json) |

## Developer tools candidate

Source `7fcd6ebe73c324a33d550201bc8c34e1989f9080` from [run 49040415594](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49040415594).
The [outside-project builds](candidate.json) used the candidate tool payload.
The installed tests below use separate applications on clean hosts.
Counts cover the selected candidate only.

| Guest | Dependency builds | Captured objects (bytes) | WSL node tests | Windows portable tests |
| --- | ---: | ---: | ---: | ---: |
| c | 3 | 1259 | not-run | not-run |
| dotnet | 3 | 123599 | not-run | not-run |
| go | 3 | 79674 | not-run | not-run |
| java | 3 | 4404 | not-run | not-run |
| rust | 3 | 100971040 | not-run | not-run |
| typescript | 3 | 7697 | not-run | not-run |

No installed schedule was selected.

## Dependency resolution and review

Times in milliseconds include CLI startup. A native lock step applies to Cargo, Go and npm.
The offline check reads the installed lock after review. Sizes refer to the lock file alone.

| Guest | Change | Lock | Bytes | Native lock | Resolve | Review | Offline check |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638997) | initial | `eb7f7c9d20f6` | 1,636 | n/a | 388.26 | 385.71 | 396.01 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638997) | updated | `86fbda29a809` | 1,636 | n/a | 398.32 | 392.94 | 400.63 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638997) | removed | `a0975d83db8b` | 281 | n/a | 394.51 | 393.20 | 403.44 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638960) | initial | `cd38a17eec11` | 2,220 | n/a | 7440.97 | 835.33 | 699.85 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638960) | updated | `ee473ef9bad2` | 2,220 | n/a | 7926.01 | 858.31 | 735.67 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638960) | removed | `66f327cce712` | 878 | n/a | 7695.35 | 850.84 | 730.34 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145639191) | initial | `95a6cfdc82be` | 9,899 | 1087.54 | 1047.42 | 650.56 | 587.42 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145639191) | updated | `e8bbabaf1d82` | 9,899 | 1100.75 | 1068.55 | 667.67 | 598.28 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145639191) | removed | `bda4ab1b101f` | 6,719 | 1120.57 | 1071.48 | 720.78 | 630.65 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638938) | initial | `d2dd9d184e1a` | 3,580 | n/a | 1101.15 | 808.41 | 616.87 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638938) | updated | `4bdad7bd4d39` | 3,580 | n/a | 1092.60 | 713.43 | 624.50 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638938) | removed | `dbe394e161a9` | 570 | n/a | 1082.13 | 723.03 | 633.39 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638980) | initial | `4113161bf79f` | 1,585,792 | 1483.11 | 21539.55 | 1803.44 | 1756.13 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638980) | updated | `29c24a4be8f6` | 1,585,792 | 1459.29 | 24510.99 | 2553.05 | 2459.81 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638980) | removed | `f652033a5267` | 1,574,036 | 1916.35 | 19877.51 | 1997.72 | 1892.05 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638970) | initial | `e31687241684` | 5,010 | 1420.40 | 1589.47 | 633.30 | 606.91 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638970) | updated | `efcc1d8b3e2f` | 5,010 | 1446.47 | 1624.24 | 651.37 | 616.82 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638970) | removed | `96a1aaea3786` | 1,268 | 1431.93 | 1528.83 | 654.16 | 613.97 |

## Dependency changes on signed nodes

Each guest adds, updates and removes an outside dependency. Times are milliseconds.
Build and cache times include the authoring command. The first call can include preparation.
The warm peak comes from the activation ledger. Full identities and node RSS are in
[the dependency report](dependencies.json).

| Guest | Change | Component | Bytes | Build | Cache hit | Deploy | First call | Warm call | Warm peak bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638997) | initial | `2ee658a5bf43` | 2,039,276 | 29485.8 | 1222.8 | 2822.2 | 437.61 | 33.25 | 6,468,132 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638997) | updated | `e047ce442389` | 2,039,276 | 29538.2 | 1224.7 | 2816.8 | 438.11 | 33.33 | 6,468,132 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638997) | removed | `ff4c0aef65d5` | 2,021,938 | 29552.9 | 1217.1 | 2799.8 | 406.58 | 12.79 | 2,454,797 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638960) | initial | `984f7a408d15` | 2,601,478 | 105088.2 | 3603.7 | 3890.1 | 3937.59 | 96.64 | 61,727,236 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638960) | updated | `5b95c5b53aa4` | 2,601,478 | 114993.6 | 3636.2 | 3929.5 | 3958.31 | 106.93 | 61,727,236 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638960) | removed | `aa22281ffcd5` | 2,193,975 | 116831.6 | 3544.9 | 3496.4 | 3317.05 | 76.17 | 59,916,710 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145639191) | initial | `5ab3bac58178` | 2,732,298 | 28601.2 | 1490.0 | 2681.5 | 3848.93 | 67.53 | 8,958,500 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145639191) | updated | `fe564dc4c9c5` | 2,732,298 | 28835.8 | 1526.8 | 2734.7 | 4006.97 | 67.10 | 8,958,500 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145639191) | removed | `b1a9a63a98b4` | 2,610,009 | 29695.3 | 1491.0 | 2621.6 | 3720.47 | 57.90 | 9,378,326 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638938) | initial | `0805b0c0ba3a` | 1,795,620 | 54700.4 | 2024.4 | 1609.0 | 1640.67 | 54.38 | 15,249,964 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638938) | updated | `1ec076a4eb5b` | 1,795,620 | 54464.4 | 2042.5 | 1618.7 | 1658.97 | 53.90 | 14,830,108 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638938) | removed | `411562cf301d` | 740,555 | 48482.7 | 1888.7 | 1064.8 | 579.15 | 24.56 | 10,920,294 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638980) | initial | `0761c474a6c3` | 628,058 | 104890.6 | 25365.4 | 1234.4 | 812.48 | 94.35 | 7,863,221 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638980) | updated | `df50d98b7cc5` | 628,058 | 109339.8 | 20998.5 | 1656.0 | 1052.91 | 77.30 | 7,866,079 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638980) | removed | `0b4973620740` | 521,483 | 77839.3 | 17209.2 | 1103.7 | 609.62 | 12.95 | 3,476,037 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638970) | initial | `517c386c2368` | 11,328,758 | 32970.3 | 3177.7 | 9009.2 | 22976.90 | 26.15 | 9,782,904 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638970) | updated | `69a1090aaac6` | 11,328,746 | 31976.7 | 3178.6 | 8898.2 | 23224.13 | 25.96 | 9,782,904 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667516/job/151145638970) | removed | `acc9a640fcb2` | 11,325,904 | 32001.7 | 3112.1 | 8910.1 | 23169.14 | 26.40 | 9,782,904 |

## First calls after deployment with and without the dependency

Each pair compares two builds. The removed build runs the plain application on the selected runtime.
The work and component both change, so their difference does not isolate scheduler overhead.
Peak bytes come from the activation ledger. RSS covers the node after the selected tests.
The seven counts are per-call peaks. Stack bytes are guarded mappings created and released
during the call. The last two columns show native reservation and confirmation peaks
at final budget release. They overlap the ledger totals. Missing observations appear as n/a.

| Guest | Runtime | Change | Fuel | Peak bytes | RSS bytes | Tasks | Executors | Queued | Waits | Timers | Results | Native | Stack bytes | Reserved bytes | Confirmed bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | `c-context144-sync-cooperative-v1` | initial | 101,978 | 6,887,988 | 115,318,784 | 2 | 0 | 0 | 2 | 0 | 1 | 4 | 4,202,496 | 11,014,210 | 4,344,029 |
| c | `c-context144-sync-cooperative-v1` | removed | 8,397 | 2,454,797 | 114,085,888 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 | 2,192,653 | 2,192,653 |
| dotnet | `runtime-managed` | initial | 51,477,901 | 61,727,236 | 163,172,352 | 3 | 0 | 1 | 1 | 2 | 0 | 1 | 0 | 6,843,462 | 168,384 |
| dotnet | `runtime-managed` | removed | 51,038,539 | 59,496,854 | 149,073,920 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 4,302,280 | 137,919 |
| go | `go-component-activation-v3` | initial | 1,206,200 | 8,958,500 | 168,034,304 | 2 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 6,856,077 | 186,241 |
| go | `go-component-activation-v3` | removed | 913,145 | 8,958,470 | 170,168,320 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6,853,375 | 183,103 |
| java | `teavm-activation-fibers-v1` | initial | 5,162,834 | 15,249,964 | 211,734,528 | 2 | 0 | 0 | 2 | 1 | 0 | 0 | 0 | 6,761,093 | 91,274 |
| java | `teavm-activation-fibers-v1` | removed | 4,923,611 | 10,920,294 | 120,520,704 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2,139,680 | 61,453 |
| rust | `rust-standard-owned-thread-v1` | initial | 412,941 | 7,866,022 | 113,451,008 | 4 | 2 | 2 | 4 | 2 | 3 | 10 | 6,303,744 | 15,265,992 | 6,489,766 |
| rust | `rust-standard-owned-thread-v1` | removed | 3,593 | 3,476,037 | 115,728,384 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 | 2,230,853 | 2,230,853 |

## Warm calls with and without the dependency

Each pair compares two builds. The removed build runs the plain application on the selected runtime.
The work and component both change, so their difference does not isolate scheduler overhead.
Peak bytes come from the activation ledger. RSS covers the node after the selected tests.
The seven counts are per-call peaks. Stack bytes are guarded mappings created and released
during the call. The last two columns show native reservation and confirmation peaks
at final budget release. They overlap the ledger totals. Missing observations appear as n/a.

| Guest | Runtime | Change | Fuel | Peak bytes | RSS bytes | Tasks | Executors | Queued | Waits | Timers | Results | Native | Stack bytes | Reserved bytes | Confirmed bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | `c-context144-sync-cooperative-v1` | initial | 101,978 | 6,468,132 | 115,503,104 | 2 | 0 | 0 | 2 | 0 | 1 | 4 | 4,202,496 | 11,014,210 | 4,344,029 |
| c | `c-context144-sync-cooperative-v1` | removed | 8,397 | 2,454,797 | 114,487,296 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 | 2,192,653 | 2,192,653 |
| dotnet | `runtime-managed` | initial | 51,477,901 | 61,727,236 | 163,405,824 | 3 | 0 | 1 | 1 | 2 | 0 | 1 | 0 | 6,843,462 | 168,394 |
| dotnet | `runtime-managed` | removed | 51,038,539 | 59,916,710 | 149,295,104 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 4,302,280 | 137,919 |
| go | `go-component-activation-v3` | initial | 1,078,154 | 8,958,500 | 168,226,816 | 2 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 6,856,077 | 186,238 |
| go | `go-component-activation-v3` | removed | 915,984 | 9,378,326 | 170,266,624 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6,853,375 | 183,446 |
| java | `teavm-activation-fibers-v1` | initial | 5,162,834 | 15,249,964 | 211,853,312 | 2 | 0 | 0 | 2 | 1 | 0 | 0 | 0 | 6,761,092 | 91,276 |
| java | `teavm-activation-fibers-v1` | removed | 4,923,611 | 10,920,294 | 120,958,976 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2,139,680 | 61,453 |
| rust | `rust-standard-owned-thread-v1` | initial | 411,164 | 7,863,221 | 113,528,832 | 4 | 2 | 2 | 3 | 2 | 3 | 10 | 6,303,744 | 15,258,394 | 6,486,965 |
| rust | `rust-standard-owned-thread-v1` | removed | 3,593 | 3,476,037 | 115,757,056 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 | 2,230,853 | 2,230,853 |
| typescript | `spidermonkey-public-sync-v1` | initial | 1,365,793 | 9,782,904 | 448,421,888 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| typescript | `spidermonkey-public-sync-v1` | removed | 1,318,357 | 9,782,904 | 454,496,256 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

## Same-component controls

The warm call runs the selected workload. A fresh activation then returns a short string
without calling the library. Both use the same signed component, grants and node.
The runtime may still start internal workers. Each timing includes one CLI invocation.
The two calls do different work, so their difference includes application costs.

| Guest | Build | Component | Call | ms | Fuel | Peak bytes | Tasks | Timers | Native owners | Stack bytes |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | initial | `2ee658a5bf43` | warm | 33.25 | 101,978 | 6,468,132 | 2 | 0 | 4 | 4,202,496 |
| c | initial | `2ee658a5bf43` | plain | 13.87 | 8,104 | 2,454,933 | 0 | 0 | 1 | 2,101,248 |
| c | updated | `e047ce442389` | warm | 33.33 | 101,978 | 6,468,132 | 2 | 0 | 4 | 4,202,496 |
| c | updated | `e047ce442389` | plain | 12.84 | 8,104 | 2,454,933 | 0 | 0 | 1 | 2,101,248 |
| c | removed | `ff4c0aef65d5` | warm | 12.79 | 8,397 | 2,454,797 | 0 | 0 | 1 | 2,101,248 |
| c | removed | `ff4c0aef65d5` | plain | 12.81 | 8,104 | 2,454,797 | 0 | 0 | 1 | 2,101,248 |
| dotnet | initial | `984f7a408d15` | warm | 96.64 | 51,477,901 | 61,727,236 | 3 | 2 | 1 | 0 |
| dotnet | initial | `984f7a408d15` | plain | 66.39 | 51,103,884 | 59,562,368 | 1 | 0 | 1 | 0 |
| dotnet | updated | `5b95c5b53aa4` | warm | 106.93 | 51,477,901 | 61,727,236 | 3 | 2 | 1 | 0 |
| dotnet | updated | `5b95c5b53aa4` | plain | 79.98 | 51,103,884 | 59,982,224 | 1 | 0 | 1 | 0 |
| dotnet | removed | `aa22281ffcd5` | warm | 76.17 | 51,038,539 | 59,916,710 | 1 | 0 | 1 | 0 |
| dotnet | removed | `aa22281ffcd5` | plain | 68.23 | 51,037,845 | 60,336,544 | 1 | 0 | 1 | 0 |
| go | initial | `5ab3bac58178` | warm | 67.53 | 1,078,154 | 8,958,500 | 2 | 1 | 0 | 0 |
| go | initial | `5ab3bac58178` | plain | 46.51 | 916,639 | 9,378,304 | 1 | 0 | 0 | 0 |
| go | updated | `fe564dc4c9c5` | warm | 67.10 | 1,083,100 | 8,958,500 | 2 | 1 | 0 | 0 |
| go | updated | `fe564dc4c9c5` | plain | 45.44 | 914,733 | 9,378,304 | 1 | 0 | 0 | 0 |
| go | removed | `b1a9a63a98b4` | warm | 57.90 | 915,984 | 9,378,326 | 1 | 0 | 0 | 0 |
| go | removed | `b1a9a63a98b4` | plain | 45.66 | 912,541 | 8,958,448 | 1 | 0 | 0 | 0 |
| java | initial | `0805b0c0ba3a` | warm | 54.38 | 5,162,834 | 15,249,964 | 2 | 1 | 0 | 0 |
| java | initial | `0805b0c0ba3a` | plain | 23.98 | 4,988,508 | 10,631,488 | 1 | 0 | 0 | 0 |
| java | updated | `1ec076a4eb5b` | warm | 53.90 | 5,162,834 | 14,830,108 | 2 | 1 | 0 | 0 |
| java | updated | `1ec076a4eb5b` | plain | 23.57 | 4,988,508 | 11,051,344 | 1 | 0 | 0 | 0 |
| java | removed | `411562cf301d` | warm | 24.56 | 4,923,611 | 10,920,294 | 1 | 0 | 0 | 0 |
| java | removed | `411562cf301d` | plain | 23.34 | 4,920,406 | 11,340,128 | 1 | 0 | 0 | 0 |
| rust | initial | `0761c474a6c3` | warm | 94.35 | 411,164 | 7,863,221 | 4 | 2 | 10 | 6,303,744 |
| rust | initial | `0761c474a6c3` | plain | 13.19 | 2,921 | 3,476,925 | 0 | 0 | 1 | 2,101,248 |
| rust | updated | `df50d98b7cc5` | warm | 77.30 | 412,941 | 7,866,079 | 4 | 2 | 10 | 6,303,744 |
| rust | updated | `df50d98b7cc5` | plain | 26.66 | 2,921 | 3,476,925 | 0 | 0 | 1 | 2,101,248 |
| rust | removed | `0b4973620740` | warm | 12.95 | 3,593 | 3,476,037 | 0 | 0 | 1 | 2,101,248 |
| rust | removed | `0b4973620740` | plain | 13.36 | 2,921 | 3,476,037 | 0 | 0 | 1 | 2,101,248 |
| typescript | initial | `517c386c2368` | warm | 26.15 | 1,365,793 | 9,782,904 | n/a | n/a | n/a | n/a |
| typescript | initial | `517c386c2368` | plain | 26.15 | 1,226,404 | 9,782,904 | n/a | n/a | n/a | n/a |
| typescript | updated | `69a1090aaac6` | warm | 25.96 | 1,365,446 | 9,782,904 | n/a | n/a | n/a | n/a |
| typescript | updated | `69a1090aaac6` | plain | 36.23 | 1,226,057 | 9,782,904 | n/a | n/a | n/a | n/a |
| typescript | removed | `acc9a640fcb2` | warm | 26.40 | 1,318,357 | 9,782,904 | n/a | n/a | n/a | n/a |
| typescript | removed | `acc9a640fcb2` | plain | 26.37 | 1,225,642 | 9,782,904 | n/a | n/a | n/a | n/a |

## Linux node memory after each call

Each row samples the live node through smaps_rollup in KiB. Private and shared pages
sum to RSS. PSS apportions shared pages. Anonymous pages overlap those counts.
The same node runs all three calls in order. These samples include the engine and caches
and cannot attribute individual allocations to a guest or establish a peak.

| Guest | Build | Call | RSS | PSS | Private | Shared | Anonymous | Swap |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c | initial | first | 112,616 | 110,150 | 110,024 | 2,592 | 22,352 | 0 |
| c | initial | warm | 112,796 | 110,327 | 110,204 | 2,592 | 22,532 | 0 |
| c | initial | plain | 112,860 | 110,391 | 110,268 | 2,592 | 22,596 | 0 |
| c | updated | first | 124,280 | 121,824 | 121,708 | 2,572 | 34,564 | 0 |
| c | updated | warm | 124,568 | 122,109 | 121,996 | 2,572 | 34,724 | 0 |
| c | updated | plain | 124,620 | 122,161 | 122,048 | 2,572 | 34,776 | 0 |
| c | removed | first | 111,412 | 108,890 | 108,764 | 2,648 | 21,876 | 0 |
| c | removed | warm | 111,804 | 109,279 | 109,156 | 2,648 | 22,140 | 0 |
| c | removed | plain | 111,908 | 109,384 | 109,260 | 2,648 | 22,244 | 0 |
| dotnet | initial | first | 159,348 | 156,961 | 156,848 | 2,500 | 71,084 | 0 |
| dotnet | initial | warm | 159,576 | 157,189 | 157,076 | 2,500 | 71,184 | 0 |
| dotnet | initial | plain | 159,636 | 157,249 | 157,136 | 2,500 | 71,244 | 0 |
| dotnet | updated | first | 154,672 | 152,381 | 152,284 | 2,388 | 70,984 | 0 |
| dotnet | updated | warm | 154,916 | 152,625 | 152,528 | 2,388 | 71,176 | 0 |
| dotnet | updated | plain | 154,956 | 152,665 | 152,568 | 2,388 | 71,216 | 0 |
| dotnet | removed | first | 145,580 | 143,251 | 143,144 | 2,436 | 62,484 | 0 |
| dotnet | removed | warm | 145,796 | 143,467 | 143,360 | 2,436 | 62,648 | 0 |
| dotnet | removed | plain | 145,900 | 143,571 | 143,464 | 2,436 | 62,752 | 0 |
| go | initial | first | 164,096 | 161,553 | 161,440 | 2,656 | 76,020 | 0 |
| go | initial | warm | 164,284 | 161,738 | 161,628 | 2,656 | 76,208 | 0 |
| go | initial | plain | 164,384 | 161,841 | 161,728 | 2,656 | 76,308 | 0 |
| go | updated | first | 164,052 | 161,592 | 161,488 | 2,564 | 75,800 | 0 |
| go | updated | warm | 164,124 | 161,664 | 161,560 | 2,564 | 75,872 | 0 |
| go | updated | plain | 164,188 | 161,728 | 161,624 | 2,564 | 75,936 | 0 |
| go | removed | first | 166,180 | 163,732 | 163,620 | 2,560 | 77,872 | 0 |
| go | removed | warm | 166,276 | 163,828 | 163,716 | 2,560 | 77,968 | 0 |
| go | removed | plain | 166,372 | 163,922 | 163,812 | 2,560 | 78,064 | 0 |
| java | initial | first | 206,772 | 204,274 | 204,136 | 2,636 | 118,520 | 0 |
| java | initial | warm | 206,888 | 204,387 | 204,252 | 2,636 | 118,636 | 0 |
| java | initial | plain | 206,996 | 204,496 | 204,360 | 2,636 | 118,744 | 0 |
| java | updated | first | 204,228 | 201,841 | 201,728 | 2,500 | 119,080 | 0 |
| java | updated | warm | 204,528 | 202,138 | 202,028 | 2,500 | 119,248 | 0 |
| java | updated | plain | 204,624 | 202,237 | 202,124 | 2,500 | 119,344 | 0 |
| java | removed | first | 117,696 | 115,203 | 115,064 | 2,632 | 33,496 | 0 |
| java | removed | warm | 118,124 | 115,625 | 115,492 | 2,632 | 33,800 | 0 |
| java | removed | plain | 118,172 | 115,679 | 115,540 | 2,632 | 33,848 | 0 |
| rust | initial | first | 110,792 | 108,331 | 108,212 | 2,580 | 26,516 | 0 |
| rust | initial | warm | 110,868 | 108,407 | 108,288 | 2,580 | 26,592 | 0 |
| rust | initial | plain | 110,924 | 108,454 | 108,344 | 2,580 | 26,648 | 0 |
| rust | updated | first | 110,044 | 107,599 | 107,512 | 2,532 | 26,308 | 0 |
| rust | updated | warm | 110,176 | 107,731 | 107,644 | 2,532 | 26,412 | 0 |
| rust | updated | plain | 110,224 | 107,779 | 107,692 | 2,532 | 26,460 | 0 |
| rust | removed | first | 113,016 | 110,532 | 110,420 | 2,596 | 24,296 | 0 |
| rust | removed | warm | 113,044 | 110,560 | 110,448 | 2,596 | 24,324 | 0 |
| rust | removed | plain | 113,132 | 110,648 | 110,536 | 2,596 | 24,412 | 0 |
| typescript | initial | first | 437,708 | 435,374 | 435,272 | 2,436 | 350,808 | 0 |
| typescript | initial | warm | 437,912 | 435,578 | 435,476 | 2,436 | 351,012 | 0 |
| typescript | initial | plain | 438,048 | 435,712 | 435,612 | 2,436 | 351,148 | 0 |
| typescript | updated | first | 436,896 | 434,575 | 434,472 | 2,424 | 350,500 | 0 |
| typescript | updated | warm | 437,212 | 434,889 | 434,788 | 2,424 | 350,688 | 0 |
| typescript | updated | plain | 437,320 | 434,997 | 434,896 | 2,424 | 350,796 | 0 |
| typescript | removed | first | 443,668 | 441,392 | 441,300 | 2,368 | 356,256 | 0 |
| typescript | removed | warm | 443,844 | 441,565 | 441,476 | 2,368 | 356,432 | 0 |
| typescript | removed | plain | 443,964 | 441,685 | 441,596 | 2,368 | 356,552 | 0 |

## Observing final budget release

The first and plain calls use read-only node queries after the invocation returns.
Each interval includes the queries and any wait for deferred release. The tenant check
runs separately after the initial warm call. An absent measurement appears as n/a.

| Guest | Build | First queries | First ms | Plain queries | Plain ms | Tenant queries | Outstanding ledgers |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c | initial | 1 | 13.40 | 1 | 14.16 | 1 | 0 |
| c | updated | 1 | 13.43 | 1 | 12.97 | n/a | n/a |
| c | removed | 1 | 13.66 | 1 | 12.95 | n/a | n/a |
| dotnet | initial | 1 | 25.54 | 1 | 25.50 | 1 | 0 |
| dotnet | updated | 1 | 25.62 | 1 | 27.82 | n/a | n/a |
| dotnet | removed | 1 | 26.49 | 1 | 25.60 | n/a | n/a |
| go | initial | 2 | 74.92 | 2 | 64.51 | 1 | 0 |
| go | updated | 2 | 75.03 | 2 | 77.90 | n/a | n/a |
| go | removed | 1 | 24.92 | 2 | 77.63 | n/a | n/a |
| java | initial | 1 | 13.69 | 1 | 13.31 | 1 | 0 |
| java | updated | 1 | 13.58 | 1 | 13.14 | n/a | n/a |
| java | removed | 1 | 13.75 | 1 | 13.18 | n/a | n/a |
| rust | initial | 1 | 13.59 | 1 | 13.01 | 1 | 0 |
| rust | updated | 1 | 27.00 | 1 | 19.14 | n/a | n/a |
| rust | removed | 1 | 13.70 | 1 | 12.97 | n/a | n/a |

## Signed HTTP programmes

A single call can make several requests. [The HTTP report](http.json) gives case names,
component identities and the recorded worker outcomes.

| Guest | Programme | Component | Bytes | Coverage |
| --- | --- | --- | ---: | --- |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667645/job/151145633036) | `libfetch` | `6f60c17489e2` | 139,190 | 5 cases |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667645/job/151145633036) | `libucl` | `3e3d95a915de` | 344,371 | 5 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667314/job/151145679500) | `async` | `f1a31a05e0cc` | 5,105,579 | 14 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667314/job/151145679500) | `send` | `9db6f2c7f256` | 5,096,987 | 15 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667314/job/151145679500) | `pre-cancelled` | `a79bb85dfb33` | 5,105,248 | 15 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667313/job/151145613794) | `standard` | `5d5b990fe61b` | 12,087,841 | 33 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667313/job/151145613794) | `adversarial` | `7a0da590871a` | 12,272,957 | 9 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667313/job/151145613794) | `libraries-0` | `e77e25199a31` | 10,560,881 | 30 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667313/job/151145613794) | `libraries-1` | `a9b2149d8cd5` | 10,560,829 | 30 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667040/job/151145987162) | `httpRequest` | `0a5b91c23f21` | 1,378,446 | 13 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667040/job/151145987162) | `webb` | `061514328bbf` | 2,465,765 | 13 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667040/job/151145987162) | `private-0` | `86c8af78977b` | 1,103,384 | 15 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667040/job/151145987162) | `private-1` | `86c8af78977b` | 1,103,384 | 15 cases |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667429/job/151145535705) | `worker` | `03c31712b1be` | 1,687,902 | 7 worker calls |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667488/job/151163678485) | `fetch` | `12b530e3e66c` | 12,439,263 | 24 cases |

## Signed C workers

[The C job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667645/job/151145633036) ran 20 calls using the same five native products as libfetch and libucl.
The programme covers pthreads, C11, mixed synchronization, grant refusals,
terminal traps, cancellation and deadlines. Each call retired its physical owners
and left zero active provider counters. [Call outcomes](http.json)

## Signed .NET tasks

The task jobs check the denied runtime grant, inspect cells after every task call
and observe a clean node stop. The [call table](http.json) keeps expected root faults distinct.

- [dotnet-ordinary-runtime](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667314/job/151168128996) ran 37 task calls with 1 expected root failure and zero active or quarantined cells after each call.
- [dotnet-published-tasks](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667314/job/151168128973) ran 4 task calls with 0 expected root failures and zero active or quarantined cells after each call.

## Signed Java workers

[The Java job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667040/job/151145987162) ran four modes three times per component.
The peaks below are activation budget observations. The [per-call results](http.json)
include fuel, elapsed time and the selected TeaVM profile.

| Programme | Component | Signed calls | Highest budgeted bytes |
| --- | --- | ---: | ---: |
| threads | `55f28bf4e803` | 12 | 9,627,723 |
| fiber-io | `288f0c65f2e2` | 12 | 9,439,257 |
| worker-libraries | `e5220c0b145e` | 12 | 10,099,705 |
| timers | `8cf363c47340` | 12 | 9,563,979 |

## Signed Go scheduler

[The Go job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667313/job/151145613794) ran the v5 programmes and a v1 control without checkpoints.
Admission and queue tests share one cell across two tenants.
The queue reached 7 entries. The timer limit was two.
The [original outcomes](http.json) distinguish calls from observations of one call.

| Programme | Signed calls | Observations |
| --- | ---: | ---: |
| admission | 8 | 12 |
| queued | 20 | 34 |
| managed-timers | 43 | 43 |
| synchronization | 33 | 33 |

## Signed TypeScript scheduler

The Fetch node and engine ran 24 lifecycle calls and 15 limit calls. Each refusal was followed by a fresh invocation.

| Tasks admitted | Queue entries | Native owners | Timers | Memory boundary peak |
| ---: | ---: | ---: | ---: | ---: |
| 12 | 14 | 16 | 8 | 66,426,291 bytes |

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

[Signed job results](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667248) and [per-call costs](rust-runtime.json)

Times include the client round trip. The no-worker call returns a greeting on the warm node.
Stack bytes count all mappings created and released during the warm pool call.

| Programme | Cold ms | Warm ms | No workers ms | Warm guest peak bytes | Stack bytes | Native owners |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Waits | 915.08 | 68.52 | 12.33 | 7806346 | 6303744 | 8 |
| Timer reuse 1 | 1185.90 | 542.96 | 12.51 | 10070573 | 8404992 | 13 |
| Timer reuse 2 | 1219.26 | 578.97 | 12.57 | 10070573 | 8404992 | 13 |
| Timer overlap 1 | 698.58 | 53.63 | 12.47 | 10059679 | 8404992 | 12 |
| Timer overlap 2 | 701.52 | 53.49 | 12.32 | 10059683 | 8404992 | 12 |

Keeping a 2 MiB allocation parked added 2,162,677 bytes to the observed guest peak. Both timer programmes exercised seven resource limits each, with a foreign and local call after each refusal.

## Linux stream ownership

[Booted x86 job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667344/job/151145535734) and [measurements](linux-streams.json).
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
| provider-max-tls12 | 90,112 | 16,896 | 100,880 | 0 | 10,240 | 196 | 0 |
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
| provider-slot-reuse | 4,096 | 0 | 0 | 0 | 10,240 | 8 | 0 |

Four TCP connections used the same slot. The first request had no reply when it was
cancelled. Each later connection received only its own reply after attempts to read
through every earlier identity and scope. The final row is also in the table above.

| Round | Owner generation | Pending bytes | Final frees |
| ---: | ---: | ---: | ---: |
| 1 | 44 | 10,240 | 8 |
| 2 | 45 | 10,240 | 8 |
| 3 | 46 | 10,240 | 8 |
| 4 | 47 | 10,240 | 8 |

The first tenant cancelled a pending read after a partial reply.
The activation reserved 117,456 additional bytes. The kernel retained 10,240 tracked bytes at the first retirement poll and observed 8 final frees.
The next tenant received a new socket generation on the same slot and a different scope.

The sealed broker session used the test factory in the same boot.
The activation held 3,281 bytes before connecting and added 117,456 bytes while connected.
The kernel still held 10,240 tracked bytes on the first retirement poll. It reported 8 final frees.
The activation charge and connection count returned to their starting values.
The activation charge is a reservation. The kernel observation covers registered allocations.

The host TLS test repeated the handoff with an independent trust root and two handshakes.
The first tenant cancelled after one decrypted byte. The next tenant read a split reply and EOF.

| Host TLS session | Initial bytes | Additional reservation | Pending kernel bytes | Final frees |
| --- | ---: | ---: | ---: | ---: |
| Cancelled | 3,277 | 379,602 | 10,240 | 14 |
| Fresh tenant | 3,281 | 379,602 | 10,240 | 14 |

## Shared stream provider tests

Both suites use the integration checkout. The host TLS provider runs in a private test binary.
The allocation measurements cover the indicated groups. Production installation remains disabled.

- [host-stream-tls-parser](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667252/job/151145889292) passed 206 provider cases and 2 signed TLS cases. The maximum-chain transport peaked at 100,804 bytes and released all tracked bytes. The same binary passed 15 signed node cases, including fresh work under a second tenant after five failures. The broker admitted stateless network plans and denied them in strict transactions. [Details](host-stream-tls-parser.json)
- [nonblocking-streams](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667506/job/151145536088) passed 8 signed socket tests. The three v2 calls made one, one and zero outbound requests. Each finished with zero live connections and zero held host bytes. [Details](nonblocking-streams.json)

The maximum-chain exchange runs on two threads. These stack samples include
earlier work and the test harness. They show resident bytes at each barrier.

| Protocol | Thread | Mapping | Before | Established | Retired |
| --- | --- | ---: | ---: | ---: | ---: |
| TLS 1.3 | Provider | 2,097,152 | 32,768 | 229,376 | 229,376 |
| TLS 1.3 | Peer | 2,097,152 | 45,056 | 106,496 | 106,496 |
| TLS 1.2 | Provider | 2,097,152 | 229,376 | 237,568 | 237,568 |
| TLS 1.2 | Peer | 2,097,152 | 106,496 | 106,496 | 106,496 |
