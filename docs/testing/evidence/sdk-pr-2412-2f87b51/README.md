# SDK source workflow results

Pull request head `2f87b519a036d232a3ff429834984749da5ca4fa`

Integration checkout `a9283782bf783155ea5426805bc181ad92e05172`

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
| c | [not-run](http.json) |
| dotnet | [passed](http.json) |
| go | [not-run](http.json) |
| java | [not-run](http.json) |
| rust | [passed](rust-runtime.json) |
| typescript | [passed](http.json) |

## Dependency resolution and review

Times in milliseconds include CLI startup. A native lock step applies to Cargo, Go and npm.
The offline check reads the installed lock after review. Sizes refer to the lock file alone.

| Guest | Change | Lock | Bytes | Native lock | Resolve | Review | Offline check |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744525) | initial | `eb7f7c9d20f6` | 1,636 | n/a | 341.67 | 333.71 | 337.21 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744525) | updated | `86fbda29a809` | 1,636 | n/a | 337.24 | 343.17 | 366.03 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744525) | removed | `a0975d83db8b` | 281 | n/a | 329.71 | 338.59 | 351.15 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744556) | initial | `b50fe3b04827` | 2,220 | n/a | 8054.18 | 852.00 | 700.21 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744556) | updated | `6952da6a2f23` | 2,220 | n/a | 8114.12 | 875.70 | 733.18 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744556) | removed | `666516c4bbe4` | 878 | n/a | 7950.73 | 863.98 | 711.75 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744607) | initial | `08bec9ebb83c` | 9,899 | 1079.94 | 1086.57 | 629.59 | 569.78 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744607) | updated | `6bc3148b9c1b` | 9,899 | 1124.80 | 1099.37 | 650.95 | 582.67 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744607) | removed | `9f2b6cba58c3` | 6,719 | 1056.32 | 1065.54 | 643.39 | 574.43 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744527) | initial | `d2dd9d184e1a` | 3,580 | n/a | 1315.65 | 828.05 | 693.50 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744527) | updated | `4bdad7bd4d39` | 3,580 | n/a | 1544.88 | 839.58 | 712.28 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744527) | removed | `dbe394e161a9` | 570 | n/a | 1333.21 | 862.50 | 696.76 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744594) | initial | `136fbfc74d1a` | 1,585,792 | 2017.60 | 31262.15 | 1737.15 | 1790.54 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744594) | updated | `4a868e3d19c4` | 1,585,792 | 1719.78 | 23368.65 | 2627.44 | 2370.51 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744594) | removed | `b2abb764dffa` | 1,574,036 | 1867.91 | 23075.21 | 2628.73 | 2547.03 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744737) | initial | `e058f69a8c84` | 5,010 | 1006.28 | 1099.23 | 460.06 | 444.43 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744737) | updated | `5ba68507303f` | 5,010 | 1029.24 | 1104.86 | 459.92 | 453.69 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744737) | removed | `c36eb1552b53` | 1,268 | 1012.08 | 1097.92 | 468.46 | 453.55 |

## Dependency changes on signed nodes

Each guest adds, updates and removes an outside dependency. Times are milliseconds.
Build and cache times include the authoring command. The first call can include preparation.
The warm peak comes from the activation ledger. Full identities and node RSS are in
[the dependency report](dependencies.json).

| Guest | Change | Component | Bytes | Build | Cache hit | Deploy | First call | Warm call | Warm peak bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744525) | initial | `ada46a74201a` | 2,039,276 | 34378.0 | 1366.1 | 2984.2 | 446.46 | 23.83 | 6,887,988 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744525) | updated | `7f1af661daa8` | 2,039,276 | 35354.8 | 1383.5 | 2913.6 | 446.55 | 34.02 | 6,887,988 |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744525) | removed | `aa25d5425de9` | 2,021,938 | 34001.2 | 1327.1 | 2953.4 | 436.27 | 23.75 | 2,454,797 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744556) | initial | `984f7a408d15` | 2,601,478 | 103749.8 | 3509.0 | 3283.8 | 3749.22 | 98.08 | 62,147,092 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744556) | updated | `5b95c5b53aa4` | 2,601,478 | 123477.2 | 3501.3 | 3315.5 | 3813.19 | 108.35 | 61,727,236 |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744556) | removed | `aa22281ffcd5` | 2,193,975 | 108672.8 | 3478.8 | 2941.2 | 3236.76 | 78.36 | 60,336,566 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744607) | initial | `b0150738d997` | 2,732,298 | 28152.3 | 1490.4 | 2648.4 | 3816.71 | 65.68 | 8,958,500 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744607) | updated | `91c13233355a` | 2,732,298 | 27960.6 | 1479.9 | 2637.6 | 3781.40 | 55.34 | 9,378,356 |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744607) | removed | `83fcf2288a85` | 2,610,009 | 27988.6 | 1468.7 | 2546.7 | 3615.86 | 47.28 | 8,958,470 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744527) | initial | `0805b0c0ba3a` | 1,795,620 | 62101.0 | 2545.0 | 2446.3 | 1972.95 | 45.31 | 15,249,964 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744527) | updated | `1ec076a4eb5b` | 1,795,620 | 67753.8 | 2549.0 | 2759.8 | 1992.94 | 55.29 | 15,669,820 |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744527) | removed | `411562cf301d` | 740,555 | 54184.5 | 2416.5 | 1448.5 | 670.28 | 35.16 | 12,179,862 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744594) | initial | `ecca6fe75047` | 628,058 | 102773.4 | 23585.7 | 1414.5 | 1176.46 | 74.72 | 7,866,087 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744594) | updated | `4ffbc2f7058c` | 628,058 | 117582.9 | 23421.8 | 1535.9 | 1064.48 | 74.77 | 7,864,358 |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744594) | removed | `0b4973620740` | 521,483 | 80803.5 | 16449.2 | 1132.5 | 567.21 | 12.69 | 3,476,037 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744737) | initial | `b05bb121e64a` | 11,328,782 | 21754.1 | 1917.2 | 5228.8 | 16676.06 | 23.40 | 9,782,904 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744737) | updated | `35d950444b20` | 11,328,715 | 21446.7 | 1932.4 | 5326.3 | 16804.85 | 23.66 | 9,782,904 |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725320/job/151110744737) | removed | `44ed4dba7420` | 11,325,865 | 21296.4 | 1882.0 | 5761.6 | 16959.58 | 23.68 | 9,782,904 |

## First calls after deployment with and without the dependency

Each pair compares two builds. The removed build runs the plain application on the selected runtime.
The work and component both change, so their difference does not isolate scheduler overhead.
Peak bytes come from the activation ledger. RSS covers the node after the selected tests.
The seven counts are per-call peaks. Stack bytes are guarded mappings created and released
during the call. The last two columns show native reservation and confirmation peaks
at final budget release. They overlap the ledger totals. Missing observations appear as n/a.

| Guest | Runtime | Change | Fuel | Peak bytes | RSS bytes | Tasks | Executors | Queued | Waits | Timers | Results | Native | Stack bytes | Reserved bytes | Confirmed bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | `c-context144-sync-cooperative-v1` | initial | 101,978 | 6,468,132 | 123,932,672 | 2 | 0 | 0 | 2 | 0 | 1 | 4 | 4,202,496 | 11,014,210 | 4,344,045 |
| c | `c-context144-sync-cooperative-v1` | removed | 8,397 | 2,454,797 | 122,990,592 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 | 2,192,653 | 2,192,653 |
| dotnet | `runtime-managed` | initial | 51,477,901 | 62,147,092 | 167,301,120 | 3 | 0 | 1 | 1 | 2 | 0 | 1 | 0 | 6,843,462 | 168,394 |
| dotnet | `runtime-managed` | removed | 51,038,539 | 59,916,710 | 152,850,432 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 4,302,280 | 137,919 |
| go | `go-component-activation-v3` | initial | 1,204,613 | 9,378,356 | 169,984,000 | 2 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 6,856,077 | 186,238 |
| go | `go-component-activation-v3` | removed | 914,300 | 8,958,470 | 167,780,352 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6,853,375 | 183,119 |
| java | `teavm-activation-fibers-v1` | initial | 5,197,929 | 15,669,820 | 210,849,792 | 2 | 0 | 0 | 3 | 1 | 0 | 0 | 0 | 6,769,144 | 94,179 |
| java | `teavm-activation-fibers-v1` | removed | 4,923,611 | 13,439,430 | 124,567,552 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 4,238,960 | 74,563 |
| rust | `rust-standard-owned-thread-v1` | initial | 412,941 | 7,866,073 | 114,384,896 | 4 | 2 | 2 | 4 | 2 | 3 | 10 | 6,303,744 | 15,265,992 | 6,489,817 |
| rust | `rust-standard-owned-thread-v1` | removed | 3,593 | 3,476,037 | 116,338,688 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 | 2,230,853 | 2,230,853 |

## Warm calls with and without the dependency

Each pair compares two builds. The removed build runs the plain application on the selected runtime.
The work and component both change, so their difference does not isolate scheduler overhead.
Peak bytes come from the activation ledger. RSS covers the node after the selected tests.
The seven counts are per-call peaks. Stack bytes are guarded mappings created and released
during the call. The last two columns show native reservation and confirmation peaks
at final budget release. They overlap the ledger totals. Missing observations appear as n/a.

| Guest | Runtime | Change | Fuel | Peak bytes | RSS bytes | Tasks | Executors | Queued | Waits | Timers | Results | Native | Stack bytes | Reserved bytes | Confirmed bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | `c-context144-sync-cooperative-v1` | initial | 101,978 | 6,887,988 | 124,096,512 | 2 | 0 | 0 | 2 | 0 | 1 | 4 | 4,202,496 | 11,014,210 | 4,344,049 |
| c | `c-context144-sync-cooperative-v1` | removed | 8,397 | 2,454,797 | 123,195,392 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 | 2,192,653 | 2,192,653 |
| dotnet | `runtime-managed` | initial | 51,477,901 | 62,147,092 | 167,534,592 | 3 | 0 | 1 | 1 | 2 | 0 | 1 | 0 | 6,843,462 | 168,396 |
| dotnet | `runtime-managed` | removed | 51,038,539 | 60,336,566 | 152,965,120 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 4,722,136 | 140,548 |
| go | `go-component-activation-v3` | initial | 1,079,688 | 8,958,500 | 170,119,168 | 2 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 6,856,077 | 186,245 |
| go | `go-component-activation-v3` | removed | 915,031 | 8,958,470 | 167,862,272 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 6,853,375 | 183,378 |
| java | `teavm-activation-fibers-v1` | initial | 5,197,929 | 15,249,964 | 211,087,360 | 2 | 0 | 0 | 3 | 1 | 0 | 0 | 0 | 6,769,144 | 94,174 |
| java | `teavm-activation-fibers-v1` | removed | 4,923,611 | 12,179,862 | 124,760,064 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 3,399,248 | 66,839 |
| rust | `rust-standard-owned-thread-v1` | initial | 418,461 | 7,866,087 | 114,483,200 | 4 | 2 | 2 | 4 | 2 | 3 | 10 | 6,303,744 | 15,265,992 | 6,489,831 |
| rust | `rust-standard-owned-thread-v1` | removed | 3,593 | 3,476,037 | 116,367,360 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 2,101,248 | 2,230,853 | 2,230,853 |
| typescript | `spidermonkey-public-sync-v1` | initial | 1,366,141 | 9,782,904 | 453,525,504 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| typescript | `spidermonkey-public-sync-v1` | removed | 1,318,684 | 9,782,904 | 452,153,344 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

## Same-component controls

The warm call runs the selected workload. A fresh activation then returns a short string
without calling the library. Both use the same signed component, grants and node.
The runtime may still start internal workers. Each timing includes one CLI invocation.
The two calls do different work, so their difference includes application costs.

| Guest | Build | Component | Call | ms | Fuel | Peak bytes | Tasks | Timers | Native owners | Stack bytes |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | initial | `ada46a74201a` | warm | 23.83 | 101,978 | 6,887,988 | 2 | 0 | 4 | 4,202,496 |
| c | initial | `ada46a74201a` | plain | 13.39 | 8,104 | 2,454,933 | 0 | 0 | 1 | 2,101,248 |
| c | updated | `7f1af661daa8` | warm | 34.02 | 101,978 | 6,887,988 | 2 | 0 | 4 | 4,202,496 |
| c | updated | `7f1af661daa8` | plain | 13.19 | 8,104 | 2,454,933 | 0 | 0 | 1 | 2,101,248 |
| c | removed | `aa25d5425de9` | warm | 23.75 | 8,397 | 2,454,797 | 0 | 0 | 1 | 2,101,248 |
| c | removed | `aa25d5425de9` | plain | 13.31 | 8,104 | 2,454,797 | 0 | 0 | 1 | 2,101,248 |
| dotnet | initial | `984f7a408d15` | warm | 98.08 | 51,477,901 | 62,147,092 | 3 | 2 | 1 | 0 |
| dotnet | initial | `984f7a408d15` | plain | 77.14 | 51,103,884 | 58,722,656 | 1 | 0 | 1 | 0 |
| dotnet | updated | `5b95c5b53aa4` | warm | 108.35 | 51,477,901 | 61,727,236 | 3 | 2 | 1 | 0 |
| dotnet | updated | `5b95c5b53aa4` | plain | 79.28 | 51,103,884 | 60,402,080 | 1 | 0 | 1 | 0 |
| dotnet | removed | `aa22281ffcd5` | warm | 78.36 | 51,038,539 | 60,336,566 | 1 | 0 | 1 | 0 |
| dotnet | removed | `aa22281ffcd5` | plain | 77.15 | 51,037,845 | 59,496,832 | 1 | 0 | 1 | 0 |
| go | initial | `b0150738d997` | warm | 65.68 | 1,079,688 | 8,958,500 | 2 | 1 | 0 | 0 |
| go | initial | `b0150738d997` | plain | 46.18 | 916,659 | 8,958,448 | 1 | 0 | 0 | 0 |
| go | updated | `91c13233355a` | warm | 55.34 | 1,207,640 | 9,378,356 | 2 | 1 | 0 | 0 |
| go | updated | `91c13233355a` | plain | 45.26 | 915,666 | 8,958,448 | 1 | 0 | 0 | 0 |
| go | removed | `83fcf2288a85` | warm | 47.28 | 915,031 | 8,958,470 | 1 | 0 | 0 | 0 |
| go | removed | `83fcf2288a85` | plain | 45.50 | 911,608 | 8,958,448 | 1 | 0 | 0 | 0 |
| java | initial | `0805b0c0ba3a` | warm | 45.31 | 5,197,929 | 15,249,964 | 2 | 1 | 0 | 0 |
| java | initial | `0805b0c0ba3a` | plain | 24.54 | 4,988,508 | 11,891,056 | 1 | 0 | 0 | 0 |
| java | updated | `1ec076a4eb5b` | warm | 55.29 | 5,197,849 | 15,669,820 | 2 | 1 | 0 | 0 |
| java | updated | `1ec076a4eb5b` | plain | 34.61 | 4,988,508 | 11,891,056 | 1 | 0 | 0 | 0 |
| java | removed | `411562cf301d` | warm | 35.16 | 4,923,611 | 12,179,862 | 1 | 0 | 0 | 0 |
| java | removed | `411562cf301d` | plain | 24.39 | 4,920,406 | 12,179,840 | 1 | 0 | 0 | 0 |
| rust | initial | `ecca6fe75047` | warm | 74.72 | 418,461 | 7,866,087 | 4 | 2 | 10 | 6,303,744 |
| rust | initial | `ecca6fe75047` | plain | 24.55 | 2,921 | 3,476,925 | 0 | 0 | 1 | 2,101,248 |
| rust | updated | `4ffbc2f7058c` | warm | 74.77 | 412,941 | 7,864,358 | 4 | 2 | 10 | 6,303,744 |
| rust | updated | `4ffbc2f7058c` | plain | 13.24 | 2,921 | 3,476,925 | 0 | 0 | 1 | 2,101,248 |
| rust | removed | `0b4973620740` | warm | 12.69 | 3,593 | 3,476,037 | 0 | 0 | 1 | 2,101,248 |
| rust | removed | `0b4973620740` | plain | 12.95 | 2,921 | 3,476,037 | 0 | 0 | 1 | 2,101,248 |
| typescript | initial | `b05bb121e64a` | warm | 23.40 | 1,366,141 | 9,782,904 | n/a | n/a | n/a | n/a |
| typescript | initial | `b05bb121e64a` | plain | 23.66 | 1,226,752 | 9,782,904 | n/a | n/a | n/a | n/a |
| typescript | updated | `35d950444b20` | warm | 23.66 | 1,365,973 | 9,782,904 | n/a | n/a | n/a | n/a |
| typescript | updated | `35d950444b20` | plain | 23.75 | 1,226,584 | 9,782,904 | n/a | n/a | n/a | n/a |
| typescript | removed | `44ed4dba7420` | warm | 23.68 | 1,318,684 | 9,782,904 | n/a | n/a | n/a | n/a |
| typescript | removed | `44ed4dba7420` | plain | 23.78 | 1,225,969 | 9,782,904 | n/a | n/a | n/a | n/a |

## Linux node memory after each call

Each row samples the live node through smaps_rollup in KiB. Private and shared pages
sum to RSS. PSS apportions shared pages. Anonymous pages overlap those counts.
The same node runs all three calls in order. These samples include the engine and caches
and cannot attribute individual allocations to a guest or establish a peak.

| Guest | Build | Call | RSS | PSS | Private | Shared | Anonymous | Swap |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c | initial | first | 121,028 | 118,582 | 118,476 | 2,552 | 31,588 | 0 |
| c | initial | warm | 121,188 | 118,739 | 118,636 | 2,552 | 31,684 | 0 |
| c | initial | plain | 121,208 | 118,759 | 118,656 | 2,552 | 31,704 | 0 |
| c | updated | first | 123,740 | 121,336 | 121,244 | 2,496 | 34,540 | 0 |
| c | updated | warm | 123,956 | 121,550 | 121,460 | 2,496 | 34,628 | 0 |
| c | updated | plain | 124,052 | 121,648 | 121,556 | 2,496 | 34,724 | 0 |
| c | removed | first | 120,108 | 117,661 | 117,556 | 2,552 | 31,364 | 0 |
| c | removed | warm | 120,308 | 117,859 | 117,756 | 2,552 | 31,436 | 0 |
| c | removed | plain | 120,356 | 117,909 | 117,804 | 2,552 | 31,484 | 0 |
| dotnet | initial | first | 163,380 | 161,046 | 160,944 | 2,436 | 75,004 | 0 |
| dotnet | initial | warm | 163,608 | 161,274 | 161,172 | 2,436 | 75,104 | 0 |
| dotnet | initial | plain | 163,764 | 161,430 | 161,328 | 2,436 | 75,260 | 0 |
| dotnet | updated | first | 161,220 | 158,812 | 158,692 | 2,528 | 75,800 | 0 |
| dotnet | updated | warm | 161,448 | 159,040 | 158,920 | 2,528 | 75,952 | 0 |
| dotnet | updated | plain | 161,496 | 159,088 | 158,968 | 2,528 | 76,000 | 0 |
| dotnet | removed | first | 149,268 | 146,908 | 146,800 | 2,468 | 66,228 | 0 |
| dotnet | removed | warm | 149,380 | 147,020 | 146,912 | 2,468 | 66,324 | 0 |
| dotnet | removed | plain | 149,544 | 147,184 | 147,076 | 2,468 | 66,488 | 0 |
| go | initial | first | 166,000 | 163,540 | 163,436 | 2,564 | 78,332 | 0 |
| go | initial | warm | 166,132 | 163,670 | 163,568 | 2,564 | 78,464 | 0 |
| go | initial | plain | 166,220 | 163,760 | 163,656 | 2,564 | 78,552 | 0 |
| go | updated | first | 165,596 | 163,135 | 163,032 | 2,564 | 78,000 | 0 |
| go | updated | warm | 165,660 | 163,197 | 163,096 | 2,564 | 78,064 | 0 |
| go | updated | plain | 165,852 | 163,389 | 163,288 | 2,564 | 78,256 | 0 |
| go | removed | first | 163,848 | 161,448 | 161,352 | 2,496 | 76,636 | 0 |
| go | removed | warm | 163,928 | 161,528 | 161,432 | 2,496 | 76,716 | 0 |
| go | removed | plain | 164,136 | 161,734 | 161,640 | 2,496 | 76,924 | 0 |
| java | initial | first | 205,908 | 203,452 | 203,344 | 2,564 | 117,792 | 0 |
| java | initial | warm | 206,140 | 203,682 | 203,576 | 2,564 | 117,896 | 0 |
| java | initial | plain | 206,252 | 203,796 | 203,688 | 2,564 | 118,008 | 0 |
| java | updated | first | 198,828 | 196,426 | 196,332 | 2,496 | 110,100 | 0 |
| java | updated | warm | 199,116 | 196,711 | 196,620 | 2,496 | 110,260 | 0 |
| java | updated | plain | 199,168 | 196,766 | 196,672 | 2,496 | 110,312 | 0 |
| java | removed | first | 121,648 | 119,134 | 119,020 | 2,628 | 33,592 | 0 |
| java | removed | warm | 121,836 | 119,319 | 119,208 | 2,628 | 33,652 | 0 |
| java | removed | plain | 121,956 | 119,441 | 119,328 | 2,628 | 33,772 | 0 |
| rust | initial | first | 111,704 | 109,200 | 109,092 | 2,612 | 26,544 | 0 |
| rust | initial | warm | 111,800 | 109,296 | 109,188 | 2,612 | 26,640 | 0 |
| rust | initial | plain | 111,892 | 109,388 | 109,280 | 2,612 | 26,732 | 0 |
| rust | updated | first | 110,208 | 107,741 | 107,648 | 2,560 | 26,156 | 0 |
| rust | updated | warm | 110,360 | 107,896 | 107,800 | 2,560 | 26,276 | 0 |
| rust | updated | plain | 110,412 | 107,948 | 107,852 | 2,560 | 26,328 | 0 |
| rust | removed | first | 113,612 | 111,170 | 111,052 | 2,560 | 24,828 | 0 |
| rust | removed | warm | 113,640 | 111,198 | 111,080 | 2,560 | 24,856 | 0 |
| rust | removed | plain | 113,720 | 111,278 | 111,160 | 2,560 | 24,936 | 0 |
| typescript | initial | first | 442,408 | 439,887 | 439,764 | 2,644 | 355,800 | 0 |
| typescript | initial | warm | 442,896 | 440,371 | 440,252 | 2,644 | 356,160 | 0 |
| typescript | initial | plain | 443,076 | 440,555 | 440,432 | 2,644 | 356,340 | 0 |
| typescript | updated | first | 442,020 | 439,519 | 439,408 | 2,612 | 355,380 | 0 |
| typescript | updated | warm | 442,292 | 439,787 | 439,680 | 2,612 | 355,524 | 0 |
| typescript | updated | plain | 442,456 | 439,953 | 439,844 | 2,612 | 355,688 | 0 |
| typescript | removed | first | 441,068 | 438,671 | 438,568 | 2,500 | 355,324 | 0 |
| typescript | removed | warm | 441,556 | 439,155 | 439,056 | 2,500 | 355,684 | 0 |
| typescript | removed | plain | 441,720 | 439,321 | 439,220 | 2,500 | 355,848 | 0 |

## Observing final budget release

The first and plain calls use read-only node queries after the invocation returns.
Each interval includes the queries and any wait for deferred release. The tenant check
runs separately after the initial warm call. An absent measurement appears as n/a.

| Guest | Build | First queries | First ms | Plain queries | Plain ms | Tenant queries | Outstanding ledgers |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| c | initial | 2 | 51.73 | 1 | 14.72 | 1 | 0 |
| c | updated | 2 | 52.31 | 1 | 13.26 | n/a | n/a |
| c | removed | 1 | 13.51 | 1 | 13.61 | n/a | n/a |
| dotnet | initial | 1 | 26.18 | 1 | 16.05 | 1 | 0 |
| dotnet | updated | 1 | 25.92 | 1 | 26.13 | n/a | n/a |
| dotnet | removed | 1 | 25.87 | 1 | 26.21 | n/a | n/a |
| go | initial | 1 | 24.57 | 2 | 64.84 | 1 | 0 |
| go | updated | 2 | 64.26 | 1 | 24.64 | n/a | n/a |
| go | removed | 2 | 64.27 | 2 | 80.04 | n/a | n/a |
| java | initial | 2 | 64.29 | 1 | 14.49 | 1 | 0 |
| java | updated | 2 | 55.30 | 1 | 16.61 | n/a | n/a |
| java | removed | 1 | 14.50 | 1 | 14.44 | n/a | n/a |
| rust | initial | 7 | 375.74 | 1 | 24.86 | 1 | 0 |
| rust | updated | 2 | 77.44 | 1 | 33.91 | n/a | n/a |
| rust | removed | 1 | 13.07 | 1 | 12.65 | n/a | n/a |

## Signed HTTP programmes

A single call can make several requests. [The HTTP report](http.json) gives case names,
component identities and the recorded worker outcomes.

| Guest | Programme | Component | Bytes | Coverage |
| --- | --- | --- | ---: | --- |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725487/job/151110797340) | `libfetch` | `6f60c17489e2` | 139,190 | 5 cases |
| [c](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725487/job/151110797340) | `libucl` | `3e3d95a915de` | 344,371 | 5 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725312/job/151110725961) | `async` | `f1a31a05e0cc` | 5,105,579 | 14 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725312/job/151110725961) | `send` | `9db6f2c7f256` | 5,096,987 | 15 cases |
| [dotnet](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725312/job/151110725961) | `pre-cancelled` | `a79bb85dfb33` | 5,105,248 | 15 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725382/job/151110739991) | `standard` | `7e2c53d31a5b` | 12,087,841 | 33 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725382/job/151110739991) | `adversarial` | `ba9f2801c2f2` | 12,272,957 | 9 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725382/job/151110739991) | `libraries-0` | `9a2532e2c88d` | 10,560,881 | 30 cases |
| [go](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725382/job/151110739991) | `libraries-1` | `abd5471a13ab` | 10,560,829 | 30 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725414/job/151110814507) | `httpRequest` | `308abf69e008` | 1,378,446 | 13 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725414/job/151110814507) | `webb` | `ed305e9a9427` | 2,465,765 | 13 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725414/job/151110814507) | `private-0` | `86c8af78977b` | 1,103,384 | 15 cases |
| [java](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725414/job/151110814507) | `private-1` | `86c8af78977b` | 1,103,384 | 15 cases |
| [rust](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725288/job/151111175038) | `worker` | `ba2481db66a9` | 1,688,334 | 7 worker calls |
| [typescript](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725392/job/151127223718) | `fetch` | `bd3f77ee6587` | 12,439,207 | 24 cases |

## Signed .NET tasks

The task jobs check the denied runtime grant, inspect cells after every task call
and observe a clean node stop. The [call table](http.json) keeps expected root faults distinct.

- [dotnet-ordinary-runtime](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725312/job/151126273049) ran 37 task calls with 1 expected root failure and zero active or quarantined cells after each call.
- [dotnet-published-tasks](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725312/job/151126273073) ran 4 task calls with 0 expected root failures and zero active or quarantined cells after each call.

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

[Signed job results](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725309) and [per-call costs](rust-runtime.json)

Times include the client round trip. The no-worker call returns a greeting on the warm node.
Stack bytes count all mappings created and released during the warm pool call.

| Programme | Cold ms | Warm ms | No workers ms | Warm guest peak bytes | Stack bytes | Native owners |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Waits | 1371.77 | 91.65 | 20.19 | 7806344 | 6303744 | 8 |
| Timer reuse 1 | 1090.52 | 522.80 | 17.99 | 10070573 | 8404992 | 13 |
| Timer reuse 2 | 1143.96 | 516.97 | 19.24 | 10070573 | 8404992 | 13 |
| Timer overlap 1 | 611.09 | 43.48 | 18.15 | 10062266 | 8404992 | 12 |
| Timer overlap 2 | 606.30 | 43.45 | 12.83 | 10062268 | 8404992 | 12 |

Keeping a 2 MiB allocation parked added 2,162,684 bytes to the observed guest peak. Both timer programmes exercised seven resource limits each, with a foreign and local call after each refusal.

## Linux stream ownership

[Booted x86 job](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725343/job/151110723541) and [measurements](linux-streams.json).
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

## Shared stream provider tests

Both suites use the integration checkout. The host TLS provider runs in a private test binary.
The allocation measurements cover the indicated groups. Production installation remains disabled.

- [host-stream-tls-parser](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725606/job/151111054371) passed 198 provider cases and 2 signed TLS cases. The maximum-chain transport peaked at 100,804 bytes and released all tracked bytes. [Details](host-stream-tls-parser.json)
- [nonblocking-streams](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725376/job/151110629108) passed 8 signed socket tests. The three v2 calls made one, one and zero outbound requests. Each finished with zero live connections and zero held host bytes. [Details](nonblocking-streams.json)

The maximum-chain exchange runs on two threads. These stack samples include
earlier work and the test harness. They show resident bytes at each barrier.

| Protocol | Thread | Mapping | Before | Established | Retired |
| --- | --- | ---: | ---: | ---: | ---: |
| TLS 1.3 | Provider | 2,097,152 | 32,768 | 229,376 | 229,376 |
| TLS 1.3 | Peer | 2,097,152 | 45,056 | 106,496 | 106,496 |
| TLS 1.2 | Provider | 2,097,152 | 229,376 | 237,568 | 237,568 |
| TLS 1.2 | Peer | 2,097,152 | 106,496 | 106,496 | 106,496 |
