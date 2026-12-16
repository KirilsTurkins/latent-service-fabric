# Go application module inputs

Keep ordinary module declarations in `go.mod` and their exact native checksums in
`go.sum`. The SDK's `sdk-lock.json`, `vendor/lsf` and component compiler locks stay
immutable. The maintained authoring command captures the native selected graph,
verifies an explicit review and builds from the offline closure. Module names
describe provenance and never determine application eligibility.

## Select the installed resolver

On a direct Linux x86-64 build host, start with a fresh Go greeting from the
[standard Development candidate](creating-a-capsule.md#use-a-standard-development-candidate).
The released alpha.5 toolkit predates `--installed-go`. The maintained component compiler uses
`go-component-async-v1`. Its native module resolver version comes from
`app/vendor/lsf/sdk/go-guest/toolchain.lock.json`, checked against `app/sdk-lock.json`.

Keep Linux Bubblewrap and `ldd` available for the isolated build. In your
standard candidate Bash session, point the resolver at the installed compiler
and the outer project. For a manual installation use `result.directory` from
`dev install-tools` and the same project path.

```bash
set -euo pipefail
umask 077
GO_TOOLS="${GO_TOOLS:-${StandardTools:?Set the verified Go compiler directory}}"
GO_PROJECT="${GO_PROJECT:-${Project:?Set the outer frontend project}}"
go_sdk() {
  "$GO_TOOLS/sdk/bin/python" -I -B "$GO_TOOLS/recipe/tools/go_capsule.py" "$@"
}
go_sdk add --help
```

With `--installed-go`, the recipe checks its inventory against the project,
verifies the managed archive and expands it for one operation. It never
falls back to `PATH`. If a tool changed, reinstall the matching tools.
For a [standalone source project](go-authoring.md), use the SDK checkout's
`tools/go_capsule.py` and `--go /absolute/path/to/go` instead. A wrong
version reports `requiredGo` before editing the declaration.

## Add and resolve

Create a local module outside the project. This example keeps the greeting's
existing replies and uses the same Go directive as the application.

```bash
ModuleDir=$(mktemp -d)
printf 'module example.com/words\n\n' > "$ModuleDir/go.mod"
grep '^go ' "$GO_PROJECT/app/go.mod" >> "$ModuleDir/go.mod"
cat > "$ModuleDir/words.go" <<'GO'
package words

func Say(name string) string { return "Hello, " + name + "!" }
GO
go_sdk add "$GO_PROJECT" example.com/words --version v0.0.0 --path "$ModuleDir" --installed-go
```

In `app/src/main.go`, import `"example.com/words"` and replace
`"Hello, " + name + "!"` with `words.Say(name)`. Keep the blank name
and length checks. The edit only changes declarations. Explicitly lock
and resolve the module inputs to a fresh candidate.

```bash
ReviewDir=$(mktemp -d)
Candidate="$ReviewDir/add.json"
go_sdk lock "$GO_PROJECT" --installed-go
go_sdk resolve "$GO_PROJECT" --installed-go --candidate "$Candidate"
```

Both commands can fetch dependencies. Use the same tags and proxy policy
for both. Resolution rejects unlocked inputs. It cannot update SDK modules,
repair checksums or run `go generate`.

Resolution is an explicit acquisition stage. It uses an owned module cache,
forces `GOTOOLCHAIN=local`, `GOWORK=off`, `GOENV=off`, `CGO_ENABLED=0` and read-only
native declarations, and disables ambient Git configuration and prompts. It
records MVS edges, replace/exclude directives, original `h1` archive and manifest
checksums, local source bytes, selected versions and exact resolver identity.
Local replacements are relocated in separately captured derived `go.mod` bytes;
their original source declaration and SDK remain unchanged.

For an authenticated frontend project with an `app` subdirectory, edit native
inputs in `app` and pass either directory to the authoring command. The outer
project owns the capture declaration, accepted lock and immutable object store.
Native input names retain the `app/` prefix. An inner application descriptor or
second capture is rejected.

Use a fresh candidate path for each attempt. It must be outside original local
module roots and project sources, or beneath the project's `target` directory.
Resolution preserves the accepted lock and writes separate bounded successful
or failed receipts. Failed operations retain their original outcome.

## Review exact bytes

Inspect the candidate, native graph and `.receipt.json` sibling. Review target,
tags, proxy/checksum policy, selected module graph and original/derived bytes.
Check the candidate's digest against the receipt and keep the digest you
reviewed. Accept those exact bytes.

```bash
sha256sum "$Candidate"
: "${ReviewedSha256:?Set the reviewed sha256 digest including its sha256 prefix}"
go_sdk review-lock "$GO_PROJECT" --candidate "$Candidate" --expect "$ReviewedSha256"
go_sdk dependencies "$GO_PROJECT"
```

Review verifies native declarations, module/selected-root identities, captured
originals and transformations, target/tags and immutable SDK bytes before atomic
lock acceptance. Changed or missing inputs fail before acceptance. Upstream
feeds and original local directories are unnecessary for review or a captured
offline build. Capturing a generator directive never executes it; Go tool
declarations require their separate approved isolated execution stage.

## Build, test and watch

Keep the original module outside the build. With the reviewed capture,
build offline in the selected workspace. The compiler uses captured
module sources and checks the final WIT interface.

```bash
: "${GO_WORKSPACE:?Set the connected test workspace}"
dev trust --workspace "$GO_WORKSPACE" --project "$GO_PROJECT"
dev build --workspace "$GO_WORKSPACE" --project "$GO_PROJECT"
```

Use the [signed Go fixture](../learn/deliver-and-recover-a-capsule.md) for
this build. After admission and deployment run the focused test. For a
separate watch session keep the signed build and its fixture limits in mind.
Use the same state directory as the connected frontend.

```bash
: "${LATENT_FRONTEND:?Set the absolute authenticated latent-dev executable}"
: "${LATENT_FRONTEND_SHA256:?Set its exact reviewed sha256 digest}"
: "${State:?Set the frontend state directory}"
go_sdk test "$GO_PROJECT" --state-root "$State" \
  --workspace "$GO_WORKSPACE" --select greeting-0 \
  --frontend "$LATENT_FRONTEND" --frontend-sha256 "$LATENT_FRONTEND_SHA256"
go_sdk watch "$GO_PROJECT" --state-root "$State" \
  --workspace "$GO_WORKSPACE" --select greeting-0 \
  --frontend "$LATENT_FRONTEND" --frontend-sha256 "$LATENT_FRONTEND_SHA256"
```

The selected frontend is a regular executable outside the project, held and
rechecked by its exact digest. Its finite wrapper lifetime defaults to 600
seconds; `--frontend-timeout` accepts 1..3600 without changing remote budgets.
Unknown exit 5 and interrupted exit 130 remain intact even if local receipt
writing fails. Inspect status and recover the original operation; no automatic
mutation replay occurs.

A contributor source tree can delegate to its own observed controller. Staged
compiler recipes omit that controller and require explicit frontend selection.
An executable digest does not replace publisher authentication or installation
integrity checks.

## Update, remove and private inputs

Use `go_sdk update "$GO_PROJECT" example.com/words --version v0.0.1 --path "$ModuleDir" --installed-go`
or `go_sdk remove "$GO_PROJECT" example.com/words --installed-go`. Update
imports to match and run `lock` again. Resolve a new candidate, review it and explicitly
trust the resulting frontend identity. A local or embedded resource change also
requires new capture/review when the module version stays unchanged. The prior
accepted lock remains intact until review and fails against changed native
inputs. Watch observes the reviewed captured identity before new builds.

Keep private policy in a separate file outside the project:

```json
{"proxy":"https://proxy.example.invalid","sumdb":"off","private":["team.example.invalid/*"],"authorizationEnv":"TEAM_GO_TOKEN","username":"token"}
```

Pass `--proxy-config /absolute/private-proxy.json` to `lock` and `resolve` and provide the named
authorization value only to the explicit resolver environment. The resolver
writes a private owned netrc and treats its value as an opaque credential; it
cannot replace Go control flags or ambient credential paths. Checksum policy is
explicit, native `go.sum` identities remain required, selected configuration and
resolver bytes are rechecked, and public outcomes contain credential-free
digests and static failure categories.
