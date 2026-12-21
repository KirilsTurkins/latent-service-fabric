# Add a library and keep a clone small

Start in a [small application](small-application-projects.md). Use the
language's own manifest and lockfile where one exists. Keep them in Git
alongside `lsf.toml`, `lsf.lock`, source and tests. LSF uses one more pin
to identify the exact compiler inputs, including transformations, resource
files, notices and executable content. The bytes live in private storage.

## Try a local C header

Check the **Linux build host** first. C builds with library inputs use
Bubblewrap and require permission to create a private user namespace.
The managed WSL2 image supplies Bubblewrap. For SSH and development
containers, check the Linux machine that runs the compiler. Some container
policies block a nested sandbox even when a plain greeting builds. If the
library passes review but the build fails, check the sandbox prerequisites
with the host operator or use a supported host. Keep the compiler sandbox
and the container's security policy enabled.

In a C greeting project, put an application-owned header in
`libraries/phrase/greeting.h`. Use the actual license for your file.

```sh
lsf library add phrase --path libraries/phrase --license MIT
lsf library review
lsf library review --apply
lsf build
lsf test
```

The first command asks to use the verified C tools. The resolver can
read the chosen project inputs. It cannot reach the Internet by default.
Review shows what would change, including direct dependencies, package
versions, license information and build tools. Apply accepts this exact
candidate. If another edit won the race, resolve and review again.
Include the header in the handler with `#include "greeting.h"`. Editing a
handler keeps the accepted graph. After changing the library itself, use
`lsf library resolve`, review and apply before rebuilding.

## Choose a native input

These are independent examples. Choose a package your guest target
supports and use its actual name and version.

| Language | Example selection |
| --- | --- |
| Rust | `lsf library add phrase --path libraries/phrase --version 1.0.0` |
| C | `lsf library add phrase --path libraries/phrase --license MIT` |
| TypeScript | `lsf library add phrase --path libraries/phrase` |
| Go | `lsf library add example.org/phrase --path libraries/phrase --version v1.0.0` |
| Java | `lsf library add phrase --path libraries/phrase.jar` |
| C# | `lsf library add Newtonsoft.Json --version 13.0.3 --online` |

Use `--online` explicitly to fetch a registry package. A Maven dependency
takes `group:artifact` and `--version`. Use `--feature` for a Cargo feature
or `--tag` for a Go build tag. Review the native diff. Keep package names
and public source references portable. Store credentials outside the
repository and never put private registry tokens in a URL.

Use `lsf library list` to see the accepted selection. To propose a change,
replace `add` with `update` and specify the desired version or local path.
For example, `lsf library update phrase --path libraries/phrase --license MIT`
selects an edited copy of the C library above. To propose removing it, use
`lsf library remove phrase`. Follow each proposal with review and apply. A
package can be available and still require an unsupported runtime.
The build checks compiler compatibility. If a reviewed compiler needs
executable dependency inputs, it stops for a separate decision on those
tools and this exact source revision. Normal builds stay offline.
Stop a watcher before reviewing any new authority.

## Make the selection portable before sharing the commit

A graph pin cannot recreate a deleted private JAR. Keep an authorized
copy of the exact selected graph. On the donor, export outside both
the checkout and the installation. Use `--include-private` only for a
recipient allowed to read all included application-owned bytes.

```sh
lsf library pack --out ../inputs.lsf --include-private
lsf library inspect --from ../inputs.lsf
lsf library verify --from ../inputs.lsf
```

On a new clone, check `lsf restore --plan` and use
`lsf restore --frozen --libraries ../inputs.lsf`. If the toolkit is
already installed and only the pinned library graph is missing, use
`lsf library restore --from ../inputs.lsf --offline`. Neither operation
authorizes a build.

For an authenticated mirror, use
`lsf restore --frozen --registry ../mirror.json`. The private
file has a `url` for an HTTPS directory and an optional `authorizationEnv`
naming a bearer-token environment variable. Publish the exact pack there
as `graph-<hex of the dependencies pin>.lsf`. LSF checks every byte against
the committed pin and rejects redirects. Only this explicit command
selects a mirror. A clean clone has no mirror credentials or approvals.

## Move a whole toolchain without network access

Use [the installer](install-lsf.md) for the independently trusted
launcher and GitHub verifier. Select the same host, backend and project
on both machines. This transfer covers one selection. Repeat for another
host or language.

```sh
lsf offline pack --output ../offline-kit --include-private
lsf offline inspect --from ../offline-kit
lsf offline verify --from ../offline-kit
lsf restore --offline --frozen --from ../offline-kit
lsf test --offline
```

Run the first command on the donor and the rest beside the recipient's
clone. Inspect checks inventory. Verify also checks publisher evidence and
the project pin. Restore validates again into private storage. You can
disconnect the transfer medium before the final test. No test node,
operator credentials, workspace trust, command history or signing keys
move with these inputs.
