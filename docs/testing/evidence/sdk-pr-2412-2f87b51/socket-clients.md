# Standard socket observations

The following clients ran in signed components at `2f87b519a036d232a3ff429834984749da5ca4fa`.
This historical report grants no authority and has no role in dependency resolution.
Each row refers to one application build. Repeated clients used different outside coordinates.
The linked job supplies the runtime measurements and peer outcomes.

| Guest | Published client | Runtime profile | Permitted case | Denied case | Component |
| --- | --- | --- | --- | --- | --- |
| c | [redis/hiredis 1.5.1](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725331/job/151115702155) | `c-stream-nonblocking-stdio-v2` | echo | alternate | `6ebf55816936` |
| c | [redis/hiredis 1.5.1](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725331/job/151115702155) | `c-stream-nonblocking-stdio-v2` | echo | alternate | `da8b364d868f` |
| rust | [lettre 0.11.26](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725331/job/151115702113) | `rust-wasi-p2-tcp-timers-v1` | accepted | alternate-port | `8e716dcb14b0` |
| rust | [lettre 0.11.26](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725331/job/151115702113) | `rust-wasi-p2-tcp-timers-v1` | accepted | alternate-port | `74ffc881e387` |
| go | [github.com/emersion/go-smtp v0.26.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725596/job/151110733823) | `go-component-activation-v7` | delivery-accepted | alternate | `5aba733f871e` |
| go | [github.com/emersion/go-smtp v0.26.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725596/job/151110733823) | `go-component-activation-v7` | delivery-accepted | alternate | `5e17a51748fc` |
| java | [org.eclipse.angus:angus-mail 2.0.5](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725473/job/151117785997) | `java-teavm-c` | mail-echo | mail-denied | `2391f5ac0b24` |
| dotnet | [mailkit 5.0.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725402/job/151115747727) | `dotnet-native-aot-component-v1` | message-accepted | alternate | `b056a33e5c95` |
| typescript | [is-port-reachable 4.0.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725392/job/151122984881) | `spidermonkey-activation-promises-clocks-imports-v1` | granted | alternate-port | `b78f6bd21060` |

## Build and memory observations

Authoring time is in seconds. Sizes are in MiB. The guest peak belongs to the permitted case above.
RSS covers the entire node process before, during and after the indicated peer wait.
TypeScript uses the warm baseline after the first calls. A dash means no sample was recorded.
These are individual measurements on different runners. RSS includes shared code and caches.

| Guest | Component | Build (s) | Binary | Guest peak | Peer wait | Node RSS before / held / after |
| --- | --- | ---: | ---: | ---: | --- | --- |
| c | `6ebf55816936` | 32.2 | 0.23 | 2.70 | echo | 111.27 / 112.50 / 112.29 |
| c | `da8b364d868f` | 32.1 | 0.23 | 2.70 | echo | 111.09 / 112.33 / 112.12 |
| rust | `8e716dcb14b0` | 67.1 | 0.58 | 2.56 | accepted | 119.80 / 121.06 / 120.73 |
| rust | `74ffc881e387` | 67.4 | 0.58 | 2.56 | accepted | 120.38 / 121.44 / 121.11 |
| go | `5aba733f871e` | 48.5 | 10.04 | 12.31 | delivery-accepted | 332.21 / 336.63 / 332.36 |
| go | `5e17a51748fc` | 48.3 | 10.04 | 12.31 | delivery-accepted | 315.75 / 320.16 / 315.89 |
| java | `2391f5ac0b24` | 117.9 | 9.01 | 14.09 | mail-cost-direct | 351.70 / 358.16 / 353.32 |
| dotnet | `b056a33e5c95` | 112.3 | 7.28 | 54.25 | message-accepted | 250.35 / 299.73 / 250.40 |
| typescript | `b78f6bd21060` | 27.0 | 11.99 | 9.86 | parked | 442.63 / 446.95 / 443.87 |

## Session memory during the peer wait

The tenant had one occupied session. All values are bytes. Confirmed native allocations
are included in the reservation. Runtime peaks and pending growth can overlap these values.
A busy ledger has no reading. Node RSS includes other allocations and shared mappings.

| Guest | Component | Native reserved | Native confirmed | Runtime peak sum | Pending growth |
| --- | --- | ---: | ---: | ---: | ---: |
| c | `6ebf55816936` | 3,202,882 | 2,358,702 | 458,752 | 0 |
| c | `da8b364d868f` | 3,202,882 | 2,358,430 | 458,752 | 0 |
| rust | `8e716dcb14b0` | 1,050,043 | 222,093 | 2,424,832 | 0 |
| rust | `74ffc881e387` | 1,050,043 | 222,093 | 2,424,832 | 0 |
| go | `5aba733f871e` | 1,272,987 | 440,816 | 7,340,032 | 0 |
| go | `5e17a51748fc` | 1,272,987 | 440,816 | 7,340,032 | 0 |
| java | `2391f5ac0b24` | 1,027,244 | 199,225 | 10,158,080 | 0 |
| dotnet | `b056a33e5c95` | 1,195,854 | 367,916 | 56,492,032 | 0 |
| typescript | `b78f6bd21060` | 1,726,578 | 465,560 | 9,502,720 | 0 |

## Runtime ownership

The stack columns count bytes held and released by the guarded stack allocator.
Zero means this allocator recorded no such bytes. Other stacks can contribute to RSS.
Peaks are sums of per-root reservation peaks. Each TypeScript round includes a competing
request refused by the provider after the held sample. Store counts reflect reuse decisions.
The last two columns sum the native peaks recorded at final ledger release. A missing
measurement appears as n/a. The peak sums can exceed simultaneous usage.

| Guest | Component | Call | Held bytes | Released bytes | Timer peaks | Native owner peaks | Stores | Reserved bytes | Confirmed bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | `6ebf55816936` | echo | 2,101,248 | 2,101,248 | 0 | 1 | 1 | 5,689,419 | 2,368,503 |
| c | `da8b364d868f` | echo | 2,101,248 | 2,101,248 | 0 | 1 | 1 | 6,106,811 | 2,371,062 |
| rust | `8e716dcb14b0` | accepted | 0 | 0 | 1 | 0 | 1 | 6,085,967 | 264,225 |
| rust | `74ffc881e387` | accepted | 0 | 0 | 1 | 0 | 1 | 5,666,111 | 259,091 |
| go | `5aba733f871e` | delivery-accepted | 0 | 0 | 1 | 0 | 1 | 6,312,959 | 478,979 |
| go | `5e17a51748fc` | delivery-accepted | 0 | 0 | 1 | 0 | 1 | 6,728,207 | 478,951 |
| java | `2391f5ac0b24` | mail-cost-direct | 0 | 0 | 0 | 1 | 1 | 6,066,464 | 237,060 |
| dotnet | `b056a33e5c95` | message-accepted | 0 | 0 | 0 | 0 | 1 | 4,983,065 | 397,446 |
| dotnet | `86ae11736c37` | flush-queued | 0 | 0 | 1 | 1 | 1 | 6,255,472 | 419,545 |
| dotnet | `86ae11736c37` | flush-delayed | 0 | 0 | 2 | 1 | 1 | 6,258,776 | 420,235 |
| typescript | `b78f6bd21060` | parked + refusal 1 | 0 | 0 | 4 | 92 | 2 | 14,197,719 | 870,521 |
| typescript | `b78f6bd21060` | parked + refusal 2 | 0 | 0 | 4 | 92 | 2 | 14,197,719 | 870,517 |

## Go client certificate rotation

The [signed client](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49123725596/job/151110733823) used component `sha256:1602a0b552fec19f3c5ab501ba67fc2dcfeb07998a1ca45084d8b6431efafe6f`.
The protected reader supplied the client key to guest Go code. The peer verified
both identities with TLS 1.2 and TLS 1.3. It refused the original certificate
after rotation. The replaced grant denied the old secret before another dial.

Original certificate `sha256:c416070678769d230ffa77405144db1f0dbfc4543bdaf4045e7764b80a242d98`

Replacement certificate `sha256:f7b8c2a4d287ab753b49f03e25724c9e4d94672fad71d14c768b694404dcbd14`

Startup refused a missing bundle, a group-writable file, a symbolic link
and an oversized bundle. After successful startup both files were replaced
with public placeholders. The two handshakes per identity used the credentials
loaded at startup under the original secret provider generation.

The peer switched trust from Ed25519 to ECDSA P-256 after receiving
the original TLS 1.2 NOOP and before replying. The original session
completed QUIT with its existing identity. The next handshake with that
identity failed before the peer accepted an encrypted SMTP command.

The last write at sequence 822 had an unknown outcome.
Only close followed it, completing at sequence 830.

The operator matched 14 stream attempts and their outcomes
against 15 tenant journal page(s) for the refused handshake.

A second tenant completed 9 calls on the same cell.
It held no stream or secret grant. It read its own resource after each refusal,
trapped after the retired certificate was rejected and read the resource again
without contacting either peer.

## Scope

Read the full identities under `programmes.*.socketCatalogue` in the companion JSON.
A directory digest identifies its captured inventory. The hiredis and lettre records
also bind the upstream archive. The selected tree and transformations identify the
build inputs. A package version alone cannot reproduce a result.

The cases exercise explicit destinations on a controlled Linux node. TLS, live recovery
and resource pressure have separate observations. Production installation and other
configurations require their own qualification.
