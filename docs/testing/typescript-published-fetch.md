# Verify Ky and Wretch in a TypeScript guest

Use the [Fetch profile guide](../component-development/typescript-fetch-profiles.md)
to choose the WIT interface and grant the destination. The published client
test runs Ky 2.2.0 and Wretch 3.0.9 through the global Fetch implementation.
Two differently named and versioned outside packages also import Wretch
transitively. The build removes the original sources after capture and uses
no catalogue lookup, application-supplied transport or custom Promise pump.

## Current-source rerun

With GitHub Actions access to the repository, run the opt-in check on the
current development revision.

```sh
gh workflow run typescript-guest.yml --ref development -f qualify-current-published-fetch=true
```

The [workflow](../../.github/workflows/typescript-guest.yml) uses its own
splicer, import engine and native node. Check the source revision and read
`PUBLISHED-FETCH-CURRENT.json` in the matching artifact. A `FAILED.json`
records a failed stage. Inspect the first failure before starting another run.

## Interpret the results

The guest initializes Fetch before dependency code. Unknown dictionary members
are ignored without reading their values. Recognized unsupported settings
reject. Dependency options cannot grant transport access.

In the legacy `latent:http/streaming@0.3.0` profile, plain Fetch returns
a normal Response on HTTP 404. Wretch reads the cloned body and raises
`WretchError` with status 404. Ky reads `statusText` while constructing
its HTTP error. That getter rejects because the legacy interface carries no
reason phrase. Count this as an explicit refusal. To exercise ordinary Ky
HTTP errors, select [the phase interface](../component-development/typescript-fetch-profiles.md#select-the-phase-contract-for-a-new-project)
and check an observed reason, empty text and unavailable metadata separately.

For each outside package, check JSON parsing by Ky, Wretch and the transitive
wrapper, both 404 paths and a fresh Ky activation. Remove the runtime and
HTTP grants separately. Each denial must consume zero guest fuel and make
no outbound request. Count six peer requests per identity and check that all
call owners retire before node and peer shutdown.

The `typescript-published-client-owners-v1` profile allows 64 tasks, 64
queue entries, 256 Native owners, two executors and eight each of Wait,
Timer and Result. Each call has one outbound request. The smaller Fetch
defaults of 16 tasks, 16 queue entries and 64 Native owners did not run
this workload. The passing configuration establishes no minimum.
The [original signed comparison](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/typescript-published-fetch-signed-2026-10-20.json)
records both package identities and all 16 observations.

The declaration files include erased Blob and FormData result types.
They do not install constructors or accept those body formats. A dependency
whose declarations require Node-only types can fail during type checking,
before any guest runs.

Fetch exposes a buffered body with a 1 MiB ceiling. A default reader pulls
at most 64 KiB at a time. Test locking, cancellation, cloning and one-shot
consumption against the same body state. The underlying HTTP body has
already retired by the time the guest reads those bytes. A successful read
therefore provides no evidence of streaming upload or network backpressure.
