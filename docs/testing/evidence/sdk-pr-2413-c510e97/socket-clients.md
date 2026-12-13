# Standard socket observations

The following clients ran in signed components at `c510e970777efb479c0bceba2fb8afe4f3930f96`.
This historical report grants no authority and has no role in dependency resolution.
Each row refers to one application build. Repeated clients used different outside coordinates.
The linked job supplies the runtime measurements and peer outcomes.

| Guest | Published client | Runtime profile | Permitted case | Denied case | Component |
| --- | --- | --- | --- | --- | --- |
| c | [redis/hiredis 1.5.1](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667222/job/151146852787) | `c-stream-nonblocking-stdio-v2` | echo | alternate | `6ebf55816936` |
| c | [redis/hiredis 1.5.1](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667222/job/151146852787) | `c-stream-nonblocking-stdio-v2` | echo | alternate | `da8b364d868f` |
| rust | [lettre 0.11.26](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667222/job/151146852755) | `rust-wasi-p2-tcp-timers-v1` | accepted | alternate-port | `6e6667bdf3be` |
| rust | [lettre 0.11.26](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667222/job/151146852755) | `rust-wasi-p2-tcp-timers-v1` | accepted | alternate-port | `d17c7cdbec09` |
| go | [github.com/emersion/go-smtp v0.26.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667583/job/151145536553) | `go-component-activation-v7` | delivery-accepted | alternate | `6718f5f0e875` |
| go | [github.com/emersion/go-smtp v0.26.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667583/job/151145536553) | `go-component-activation-v7` | delivery-accepted | alternate | `44adffaa9b98` |
| java | [org.eclipse.angus:angus-mail 2.0.5](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667558/job/151152212135) | `java-teavm-c` | mail-echo | mail-denied | `2391f5ac0b24` |
| dotnet | [mailkit 5.0.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667552/job/151145536528) | `dotnet-native-aot-component-v1` | message-accepted | alternate | `b056a33e5c95` |
| typescript | [is-port-reachable 4.0.0](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667488/job/151158821758) | `spidermonkey-activation-promises-clocks-imports-v1` | granted | alternate-port | `5d8a513f0318` |

## Preparing installed releases

The CLI prepared each listed publication before deployment. This interval includes
process startup and the prepare RPC. The node still requires execution grants.
Components without a recorded preparation are omitted.

| Guest | Component | Lifecycle generation | Prepare (ms) |
| --- | --- | ---: | ---: |
| c | `6ebf55816936` | 1 | 438.88 |
| c | `da8b364d868f` | 1 | 438.84 |
| rust | `6e6667bdf3be` | 1 | 1,503.21 |
| rust | `d17c7cdbec09` | 1 | 1,550.46 |
| go | `6718f5f0e875` | 1 | 21,809.09 |
| go | `44adffaa9b98` | 1 | 21,451.58 |
| java | `2391f5ac0b24` | 1 | 17,859.82 |
| dotnet | `b056a33e5c95` | 1 | 17,410.88 |
| typescript | `5d8a513f0318` | 1 | 23,199.68 |

## Build and memory observations

Authoring time is in seconds. Sizes are in MiB. The guest peak belongs to the permitted case above.
RSS covers the entire node process before, during and after the indicated peer wait.
TypeScript uses the warm baseline after the first calls. A dash means no sample was recorded.
These are individual measurements on different runners. RSS includes shared code and caches.

| Guest | Component | Build (s) | Binary | Guest peak | Peer wait | Node RSS before / held / after |
| --- | --- | ---: | ---: | ---: | --- | --- |
| c | `6ebf55816936` | 27.7 | 0.23 | 2.70 | echo | 111.15 / 112.31 / 112.11 |
| c | `da8b364d868f` | 26.2 | 0.23 | 2.70 | echo | 111.17 / 112.39 / 112.23 |
| rust | `6e6667bdf3be` | 58.1 | 0.58 | 2.56 | accepted | 120.76 / 121.88 / 121.54 |
| rust | `d17c7cdbec09` | 58.7 | 0.58 | 2.56 | accepted | 120.75 / 121.91 / 121.58 |
| go | `6718f5f0e875` | 41.4 | 10.04 | 11.90 | delivery-accepted | 325.75 / 330.16 / 325.89 |
| go | `44adffaa9b98` | 40.5 | 10.04 | 11.90 | delivery-accepted | 315.87 / 320.28 / 316.00 |
| java | `2391f5ac0b24` | 83.1 | 9.01 | 14.09 | mail-cost-direct | 339.74 / 346.52 / 341.51 |
| dotnet | `b056a33e5c95` | 114.3 | 7.28 | 54.25 | message-accepted | 258.31 / 307.70 / 258.36 |
| typescript | `5d8a513f0318` | 15.9 | 11.99 | 13.47 | parked | 444.07 / 448.05 / 444.95 |

## Session memory during the peer wait

The tenant had one occupied session. All values are bytes. Confirmed native allocations
are included in the reservation. Runtime peaks and pending growth can overlap these values.
A busy ledger has no reading. Node RSS includes other allocations and shared mappings.

| Guest | Component | Native reserved | Native confirmed | Runtime peak sum | Pending growth |
| --- | --- | ---: | ---: | ---: | ---: |
| c | `6ebf55816936` | 4,882,306 | 2,368,874 | 458,752 | 0 |
| c | `da8b364d868f` | 3,202,882 | 2,358,430 | 458,752 | 0 |
| rust | `6e6667bdf3be` | 2,309,611 | 230,075 | 2,424,832 | 0 |
| rust | `d17c7cdbec09` | 2,309,611 | 229,803 | 2,424,832 | 0 |
| go | `6718f5f0e875` | 2,532,555 | 448,525 | 7,340,032 | 0 |
| go | `44adffaa9b98` | 2,532,555 | 448,525 | 7,340,032 | 0 |
| java | `2391f5ac0b24` | 5,645,660 | 227,833 | 10,158,080 | 0 |
| dotnet | `b056a33e5c95` | 1,195,854 | 367,916 | 56,492,032 | 0 |
| typescript | `5d8a513f0318` | 2,986,146 | 473,375 | 9,502,720 | 0 |

## Runtime ownership

The stack columns count bytes held and released by the guarded stack allocator.
Zero means this allocator recorded no such bytes. Other stacks can contribute to RSS.
Peaks are sums of per-root reservation peaks. Each TypeScript round includes a competing
request refused by the provider after the held sample. Store counts reflect reuse decisions.
The last two columns sum the native peaks recorded at final ledger release. A missing
measurement appears as n/a. The peak sums can exceed simultaneous usage.

| Guest | Component | Call | Held bytes | Released bytes | Timer peaks | Native owner peaks | Stores | Reserved bytes | Confirmed bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| c | `6ebf55816936` | echo | 2,101,248 | 2,101,248 | 0 | 1 | 1 | 6,109,275 | 2,373,210 |
| c | `da8b364d868f` | echo | 2,101,248 | 2,101,248 | 0 | 1 | 1 | 6,106,811 | 2,368,503 |
| rust | `6e6667bdf3be` | accepted | 0 | 0 | 1 | 0 | 1 | 6,085,967 | 264,231 |
| rust | `d17c7cdbec09` | accepted | 0 | 0 | 1 | 0 | 1 | 6,085,967 | 261,659 |
| go | `6718f5f0e875` | delivery-accepted | 0 | 0 | 1 | 0 | 1 | 6,732,815 | 481,478 |
| go | `44adffaa9b98` | delivery-accepted | 0 | 0 | 1 | 0 | 1 | 6,732,815 | 481,488 |
| java | `2391f5ac0b24` | mail-cost-direct | 0 | 0 | 0 | 1 | 1 | 6,066,464 | 237,024 |
| dotnet | `b056a33e5c95` | message-accepted | 0 | 0 | 0 | 0 | 1 | 4,983,065 | 394,870 |
| dotnet | `a11760319d93` | flush-queued | 0 | 0 | 1 | 1 | 1 | 6,255,472 | 420,538 |
| dotnet | `a11760319d93` | flush-delayed | 0 | 0 | 2 | 1 | 1 | 6,258,776 | 420,931 |
| typescript | `5d8a513f0318` | parked + refusal 1 | 0 | 0 | 4 | 92 | 2 | 14,199,829 | 870,545 |
| typescript | `5d8a513f0318` | parked + refusal 2 | 0 | 0 | 4 | 92 | 2 | 14,199,829 | 870,551 |

## Go client certificate rotation

The [signed client](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49134667583/job/151145536553) used component `sha256:424a1172e36df124f7b2fffbcfc4ebcfbaecd7fa73a6b79194380c5df87982e2`.
The protected reader supplied the client key to guest Go code. The peer verified
both identities with TLS 1.2 and TLS 1.3. It refused the original certificate
after rotation. The replaced grant denied the old secret before another dial.

Original certificate `sha256:97e6dfcf883f657369278eba68f76c954f989b56902143ffce67999c04d316f4`

Replacement certificate `sha256:85a811da20515fbff79f11fc25d321350b938489c5e752c3e83580658ad6b200`

Startup refused a missing bundle, a group-writable file, a symbolic link
and an oversized bundle. After successful startup both files were replaced
with public placeholders. The two handshakes per identity used the credentials
loaded at startup under the original secret provider generation.

The peer switched trust from Ed25519 to ECDSA P-256 after receiving
the original TLS 1.2 NOOP and before replying. The original session
completed QUIT with its existing identity. The next handshake with that
identity failed before the peer accepted an encrypted SMTP command.

The last write at sequence 678 had an unknown outcome.
Only close followed it, completing at sequence 685.

The operator matched 14 stream attempts and their outcomes
against 13 tenant journal page(s) for the refused handshake.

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
