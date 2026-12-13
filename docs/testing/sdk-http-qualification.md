# Collect signed HTTP results across six SDKs

Use the GitHub CLI with read access to the repository. Supply the pull
request head and the actual checkout from its build jobs. GitHub builds
the merge commit in these jobs, so the two hashes can differ. The report
only combines runs with the same head and the same checkout.

To see all six guests across dependency builds, typed HTTP and outbound
sockets, use a fresh directory and let the collector find the PR workflows.

```sh
python tools/sdk_pr_qualification.py --head "$head" --checkout "$checkout" --output sdk-results
```

Open `sdk-results/README.md` for the table or read `summary.json` in a
script. Exit code 2 means the table has gaps or a workflow did not pass.
Exit code 0 requires all 18 cells and their workflows to pass. Socket jobs
test the PR head directly. The other jobs test the integration checkout.
Ambiguous runs and mixed revisions stop collection. The table covers
source workflows only. Packaged installation and production provider
qualification remain separate.

To collect only HTTP results, specify each workflow run explicitly.

```sh
python tools/sdk_http_qualification.py --head "$head" --checkout "$checkout" \
  --run "$c" --run "$dotnet" --run "$go" --run "$java" \
  --run "$rust" --run "$typescript" --output http.json
```

| Guest | Workflow | Observations |
| --- | --- | --- |
| C | c-guest-authoring | libfetch and libucl with the same native products and standard runtime inputs |
| .NET | dotnet-guest | HttpClient.Send, SendAsync, cancellation before dispatch and uncertain mutations |
| Go | go-guest | Standard and adversarial requests with one component, then the original and renamed client graphs |
| Java | java-guest-feasibility | Two published factories and two outside private JAR graphs, including separately named handler cases |
| Rust | rust-worker-http-sdk | waki and golem-wasi-http client archives, sibling progress and a worker still outstanding at root return |
| TypeScript | typescript-guest | Signed default Fetch and one-shot bodies, with the original node report bound to the build |

Pull requests from `sdk/` branches retain the small JSON reports for seven
days alongside the language jobs' existing diagnostic archives. Rust already
has a compact archive. Collection verifies the workflow, build checkout,
job attempt, archive size and digest before reading the reports in memory.
No build or service starts during collection.

Omit a run to see its language marked `not-run`. An earlier job without the
compact upload is marked `report-not-produced`. The command exits with 2 for
partial coverage. Failed workflows keep their conclusion and job link.
Missing or mismatched evidence in a reported success stops collection.

A complete result covers the named cases. It does not grant opaque TCP
access, cover every middleware retry or prove a remote rollback. Keep the
[separate socket observations](sdk-network-qualification.md) with their
original client, provider and authority identities.
