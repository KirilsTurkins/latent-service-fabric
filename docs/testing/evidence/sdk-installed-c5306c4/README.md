# Installed SDK results for 0.1.0-alpha.5

The [summary](summary.json) combines three sets of tests. Each row identifies the code that ran.
The applications use disposable test profiles. The results cover neither production
deployment nor unrestricted native execution.

| What ran | Source and results |
| --- | --- |
| Six dependency, typed HTTP and socket suites and six signed runtime campaigns | [PR #2413 comparison](../sdk-pr-2413-c510e97/README.md) at head `c510e970777efb479c0bceba2fb8afe4f3930f96` and integration checkout `e4bd3d01b4d6d9df3123c8183b54e1be53454cd0` |
| Java SMTP delivery and denial using the public Angus transport | [PR #2416 observations](../sdk-java-smtp-ae87b53.json) at `ae87b53a1ec3ad38064214675548d7a4baa50a0c` |
| Eighteen dependency builds and clean installations on two hosts | [Developer and test runtime inputs](candidates.json) from development at `c5306c41de57e00bed8444533f1aa45908a52f7a` |

The earlier comparison retains its own candidate and installation status.
It contains the [per-language measurements](../sdk-pr-2413-c510e97/README.md#same-component-controls),
[HTTP attempt counts](../sdk-pr-2413-c510e97/README.md#http-requests-observed-by-the-peer)
and [Linux ownership tests](../sdk-pr-2413-c510e97/README.md#linux-stream-ownership).
See the [protocol matrix](../../outbound-stream-conformance.md#finite-protocol-and-language-matrix)
for the scope of each client and the separate provider tests.

The installed Rust test moved 100,775,569 bytes of captured objects after
removing the original local crates. The frontend refused the old trust decision.
The new project ran under trusted-local admission and returned `From local crates, Ada!`.
The [walkthrough](../../../development/packaged-developer-qualification.md)
describes the two crates and the resource. The six native Windows comparisons
ran the greeting projects after WSL removal. They measure portable execution only.

## Developer tools candidate

Source `c5306c41de57e00bed8444533f1aa45908a52f7a` from [run 49246164512](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49246164512).
The [outside-project builds](candidate.json) used the candidate tool payload.
The installed tests below used separate applications on clean hosts.
Counts cover the selected candidate only.

| Guest | Dependency builds | Captured objects (bytes) | WSL node tests | Windows portable tests |
| --- | ---: | ---: | ---: | ---: |
| c | 3 | 2172 | 3 | 3 |
| dotnet | 3 | 123599 | 5 | 5 |
| go | 3 | 79674 | 5 | 5 |
| java | 3 | 4404 | 5 | 5 |
| rust | 3 | 101059047 | 3 | 3 |
| typescript | 3 | 7697 | 3 | 3 |
| **Total** | **18** | | **24** | **24** |

[Installed schedule 49287359131](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49287359131) used conductor `5a3c5dc2123a18d99d3164d2cad8731338525a4b`. [Platform results](installed.json)

- [windows](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49287359131/job/151646219841) — passed
- [linux](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49287359131/job/151646219811) — passed
- [Native runtime candidate 49246170318](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49246170318)

The installed WSL Rust tools built a relocated application with 135 captured artifacts. All 3 node tests passed. The deployed component returned the greeting from the transitive crate.

Windows preserved the concurrent deployment. Both unresolved operations stayed uncertain through shutdown without replay.

| Recovery workspace | Node tests | Original operation |
| --- | ---: | --- |
| expiry | 3 | `original-activation-receipt-unavailable-no-replay` |
| unknown | 3 | `original-operation-unknown-or-expired-no-replay` |

Rust ran 3 direct Linux and 3 SSH cases. The disconnected resolver transferred 135 artifacts from a separate local graph.
The container did not compile that graph.

The devcontainer ran 3 Rust node cases, restarted the remote node and reaped it after the retained invocation.

## Earlier attempts

- [First attempt](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49222193010) passed Linux. Windows stopped at the original graph transfer cap.
- [Second attempt](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49223985344) transferred the graph. The Windows copy reached five minutes.
- [Third attempt](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49226571283) reached the Windows copy and Linux schedule deadlines.
- [Rust watch](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49246164512/job/151504548394) did not confirm shutdown on its first attempt. The [Rust retry](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49246164512/job/151561244799) passed. The other five languages retain their original job IDs and attempts.
- [First installation of the replacement candidate](https://github.com/KirilsTurkins/latent-service-fabric/actions/runs/49271954765) passed all three relocated Rust cases. Its retained WSL signing fixture expired while installing later toolchains. Linux reached the 80-minute outer deadline before starting the devcontainer.
