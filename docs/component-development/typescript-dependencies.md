# Captured npm dependencies

Use `typescript_capsule.py add PROJECT PACKAGE --version EXACT_VERSION` or `--path LOCAL_PACKAGE` to edit the ordinary root `package.json`, then generate and review a native npm v2/v3 `package-lock.json`. Keep them separate from `vendor/lsf/sdk/typescript-guest/tools/package-lock.json`, which pins the SDK compiler. Package coordinates identify provenance; no application catalogue entry is required.

Generate the native lock in a separate fetch step with lifecycle scripts disabled. Inspect the resolved candidate before accepting its SHA-256 digest.

```powershell
python tools/typescript_capsule.py add ./my-typescript '@jridgewell/trace-mapping' --version 0.3.31
python tools/typescript_capsule.py lock ./my-typescript
python tools/typescript_capsule.py resolve ./my-typescript --candidate ./npm-candidate.json
$candidate = 'sha256:' + (Get-FileHash -LiteralPath ./npm-candidate.json -Algorithm SHA256).Hash.ToLowerInvariant()
python tools/typescript_capsule.py review-lock ./my-typescript --candidate ./npm-candidate.json --expect $candidate
python tools/typescript_capsule.py dependencies ./my-typescript
python tools/typescript_capsule.py build ./my-typescript --tools ./reviewed-typescript-tools --output ./my-typescript/target/build-1 --repository https://github.com/example/application
```

## Inspect progress without fetching

Run `typescript_capsule.py dependencies PROJECT` from the toolkit at any point.
`PROJECT` can name the directory with `latent.project.json` or its `app/`
directory. The receipt includes `status` and `nextCommand`.

| Status | Next step |
| --- | --- |
| `undeclared` | There is no npm declaration. Add a package if needed. |
| `lock-required` | Run `lock PROJECT` to create the npm lock. |
| `lock-stale` | Run `lock PROJECT` again after changing the declaration. |
| `capture-required` | Run `resolve PROJECT --candidate NEW_FILE` with a fresh file path. |
| `review-required` | Inspect the candidate and its digest, then run `review-lock PROJECT --candidate FILE --expect REVIEWED_SHA256`. |
| `verified` | The current captured inputs match the reviewed lock. Frontend trust is separate. |

The file and digest in the review hint are placeholders. Use the exact
candidate you inspected. Inspection is offline, writes only the normal
receipt and runs no package hooks. A pending edit preserves the last accepted
lock. Missing or corrupt captured objects still fail verification.

## Call a local JavaScript library from TypeScript

Create a library outside the capsule project with these three files. The
`types` entry lets the strict TypeScript compiler check the exported function
when the capsule imports it.

| File | Contents |
| --- | --- |
| `package.json` | `{"name":"outside-sdk-milestone-demo","version":"1.0.1","main":"index.js","types":"index.d.ts"}` |
| `index.js` | `exports.calculate = value => value + 17;` |
| `index.d.ts` | `export function calculate(value: number): number;` |

Set `$privatePackage` to the absolute path of the library and add it.

```powershell
python tools/typescript_capsule.py add ./my-typescript outside-sdk-milestone-demo --path $privatePackage
```

Run `lock`, `resolve`, `review-lock` and `dependencies` as above. Add this import
to the greeting capsule's `src/main.ts`.

```ts
import { calculate } from 'outside-sdk-milestone-demo';
```

Keep the handler's input checks and change its success expression to
`return String(calculate(25));`. Build from the reviewed capture, sign the
package and deploy it. Calling `greet` with `Ada` returns `42` as a string.
A blank name returns `Please enter a name.`. If the compiler reports TS7016,
check that the package exposes its declaration and that the reviewed lock
includes that file.

### Read a packaged resource in a library that uses Fetch

The signed `outside-fetch-toolkit-resource@1.7.1` example declares
`wretch@3.0.9` in its own dependencies. Its package contains `price-card.txt`
with the expected JSON response, an ES module and its TypeScript declaration.
The library reads its immutable data, waits for a standard timer, and calls
Wretch through global Fetch.

```js
import wretch from 'wretch';
import expectedCard from './price-card.txt';

export async function read(url) {
  const expected = JSON.parse(expectedCard);
  await new Promise(resolve => setTimeout(resolve, 1));
  const result = await wretch(url).get().json();
  if (JSON.stringify(result) !== JSON.stringify(expected)) {
    throw new Error('unexpected price card');
  }
  return result;
}
```

The capsule declares `latent:http/phase-timing@0.4.0` and its activation
and clock requirements. Each tenant grants its own HTTP destination.
The normal add, lock, resolve and review steps captured the private package
before the build. Its original directory was moved away before compilation.
Both tenants then called the private library on the same node. The evidence
includes the resource and component digests, tenant outcomes and peer counts.

## Use Node byte streams and POSIX paths

An activation-enabled guest can import `Transform`, `PassThrough`, `pipeline` and `finished` from `node:stream`. The callback forms of `pipeline` accept an array or a sequence of maintained byte streams and return the destination. The cleanup returned by `finished` removes its listeners. Each activation can register up to 64 stream lifecycle records. A pipeline charges one record per stage and a completion observer charges one. The installed stream implementation can retain listeners after completion, so the charge covers the activation lifetime.

The compiler also provides the lexical POSIX operations `basename`, `dirname`, `extname`, `isAbsolute`, `join`, `normalize` and `parse` through `path`, `node:path` and their `/posix` aliases. The module operates on strings up to 65,536 UTF-16 code units. A join accepts up to 256 parts and applies the same length budget to their concatenation. These operations need no filesystem grant or working directory. Builds that select them retain the source and declaration identities in `typescript-path-selection.json`.

The signed Nodemailer workload covers MIME header encoding, attachment type lookup, SMTP DATA framing across split lines and pipeline error cleanup.

## What capture and build verify

`add`, `update` and `remove` edit only application declarations and preserve the accepted lock and SDK. Versions are exact; `--section` selects dependencies, development, optional or peer declarations. `lock` explicitly regenerates the native lock in a private fetch attempt with ignored lifecycle scripts, executable links disabled and strict peer resolution. It observes direct and transitive local inputs, mirrors their relative layout, rejects SDK/project overlap and unobserved local selections, and rechecks source, tools and registry policy before atomic native-lock replacement. Native failure leaves the previous lock intact. This step does not accept a captured closure: run `resolve`, inspect its fresh candidate and explicitly `review-lock` afterward.

The project-owned explicit runtime profile is inherited by direct resolution as well as the CLI. An explicit conflicting capture profile fails before a native command. Candidate profile selection retains its current qualification state; it does not establish Promise, timer or networking support.

Capture uses pinned Node 24.22.3 and the observed npm CLI in an owned directory and empty home/cache. It runs native `npm ci` with ignored scripts, disabled executable links and strict peer resolution. Relative local dependencies keep their native layout in an owned mirror; absolute file paths are relocated only for that fetch attempt, with original and selected declaration digests retained. Local original source bytes, original integrity-checked package archives, the selected regular module tree, exact physical transitive/peer/optional edges and platform selection are captured separately. Unsafe archive entries and unobserved links fail even when npm has expanded the package. Directory dependencies containing bundled `node_modules` currently require an explicitly packed native archive so their original input boundary is complete.

New captures select each dependency from the observed installed packages, walking the nearest package's ancestors as [Node 24.22.3 specifies](https://nodejs.org/download/release/v24.22.3/docs/api/modules.html#loading-from-node_modules-folders). A lock entry alone cannot satisfy a required dependency or peer. Genuinely omitted optional dependencies and optional peers retain an unselected edge; [`optionalDependencies` replaces a same-name `dependencies` declaration](https://docs.npmjs.com/cli/v11/configuring-npm/package-json/#optionaldependencies). Resolution never fills a missing edge from a sibling package or ambient/global installation. Missing required or peer packages fail before a candidate or accepted capture is replaced. Existing accepted captures keep their original identity; resolve and review a new candidate to obtain this installed-graph observation.

The default module recipe uses neutral ESM output with the native `exports`/`imports` order and import/require/default branches. Static CommonJS `require` is supported for captured modules. `--condition <name>` records explicit custom conditions; the recipe does not force a browser branch. Reachable dynamic module/code loading and native addons fail concretely. A reachable standard runtime module reports the missing operation/profile until its maintained implementation is installed. Bundling does not qualify pending Promise exports, timers, Node processes, or network authority; `spidermonkey-public-sync-v1` remains the current selected profile.

The builder typechecks ordinary application imports against the captured tree, bundles immutable JSON/text/binary assets and records exact reachable source digests, selected files, module conditions and an external source map. Application initializers cannot observe clock/entropy through the recipe's guarded standard intrinsics during snapshot creation. This guard is a current profile control, not qualification of all clock/entropy APIs or arbitrary metaprogramming. Fresh activation/runtime semantics retain their separate component gates.

Captured builds require the maintained Linux namespace profile. The builder stages the complete reviewed SDK compiler, records native helper/loader bytes, and isolates Node, bundling and component initialization without network, ambient home or inherited registry/signing credentials. Captured source/module/compiler mounts are read-only during application initialization; bounded commands reap owned descendants. No application package plugin or install script is executed by this recipe. [Explicitly approved generators and script launchers](typescript-generators.md) capture TypeScript source in a separate isolated stage; capture alone does not authorize execution. The boundary targets a trusted single-user build host and does not claim hardened multitenant or fully hermetic execution.

For private registries, pass the same explicit `--registry-config` to `lock` and `resolve` with `{"registries":[{"scope":"@private","url":"https://registry.example.com","authorizationEnv":"LSF_PRIVATE_NPM_AUTH"}]}`. Credentials reach only that explicit resolver; ordinary compilation consumes verified objects and does not read project/home npm configuration. An update, removal, lock edit, selected condition/profile change, missing object or altered dependency invalidates relevant input identities and requires capture/review again.

On Linux, the policy can additionally select `"tlsTrust":{"caFile":"trust/roots.pem"}`. The project-relative public PEM bundle is limited to 512 KiB and 256 certificates; keys, extra data, aliases and infrastructure paths are rejected. Only the native npm child receives an owned bundle through [`cafile`](https://docs.npmjs.com/cli/v11/using-npm/config/#cafile), with [`strict-ssl`](https://docs.npmjs.com/cli/v11/using-npm/config/#strict-ssl) retained. Machine trust and Node loader settings are unchanged. Include all public roots required by the explicitly selected registries in this bundle. This explicit profile refuses on non-Linux resolver hosts.

Both native lock and capture recheck the source CA, owned copy, strict-verification setting and trust helper recipe. Capture includes the CA as a native lock input and records its logical path, size, digest and `npm-linux-explicit-registry-ca-v1` identity. Offline verification rejects changed trust bytes while preserving the accepted lock. Use the same policy for `lock` and `resolve`; keep the policy and credentials outside the project. Source controls pass with modeled native boundaries; authenticated private TLS acquisition and signed lifecycle qualification remain pending.

A registry policy may select one default registry and one entry per explicit
scope. Repeating either selector fails with `npm-registry-scope-ambiguous` before
native lock generation or capture dispatch, even when the repeated endpoints
match. One default plus distinct scopes remains supported; rejected policies
preserve the accepted closure, native locks and SDK bytes.

The required TypeScript CI qualifier uses these normal add/lock/resolve/review commands and checks that update/removal invalidates the accepted graph until exact reviewed declarations are restored. It adds an external developer-owned conditional ESM/CommonJS module using real `@jridgewell/trace-mapping` transitives and immutable UTF-8 JSON/text/binary resources, removes the original external sources, compiles the reviewed closure, and sends the result through the existing signing/admission/node workflow. Exact-head passing receipts are required before claiming that qualification. Native Node tests are controls; additional async/runtime, generator, private-feed, snapshot-effect and full denial/recovery matrices remain separate acceptance work.

The [native authoring control](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/npm-native-authoring-2026-10-16.json) records exact Windows Node/npm and source inputs for a direct/transitive local graph, exact review and offline verification after the original locations become unavailable. It does not qualify an emitted component or a Linux network namespace. The normal signed component gate remains separate.

The delivered signed-watch programme runs in the existing TypeScript developer-tools lane using the shipped Python, recipe and verified compiler archive in a fresh unprivileged account. It captures two outside ESM packages, removes their original directories before compilation, requires output42, then changes both versions and requires43 after native lock/capture/exact review. Removal requires the dependency-free result. Each changed graph must pass the normal recipe-trust boundary and refuses the previous component-bound signature; each new signed test workspace requires fresh explicit fixture consent. Exactly three deployments and normal reaped shutdowns are required. A failed or uncertain down is fenced before dispatch and is never replayed. Only a bounded public receipt is uploaded; private signing/workspace state stays on the ephemeral runner. The default synchronous runtime profile and all original workflow budgets remain unchanged. Watch scenarios retain the validated template's separate deadlines: the maintained node ceiling is 120 seconds because cold compilation is charged to the activation, while the portable guest deadline is five seconds. This maintained programme requires its own actual passing hosted receipts before it supplies watch qualification.

The maintained private-registry campaign uses previously unknown scoped parent and transitive packages,
two exact versions, required peers, a Linux-selected then platform-excluded optional package,
conditional exports, ESM/CJS, UTF-8 and binary resources. Conditional export keys retain native order.
The peer and selected optional package contribute observable values; a missing required peer must refuse.
It exercises normal add,
lock, resolve, digest review, update and remove; missing/wrong authentication, untrusted TLS, changed
archive integrity, missing/tampered captured objects and changed public CA inputs must refuse while
preserving the accepted lock. Credentials and the owned HTTPS peer are removed before offline builds.
The campaign reuses the preceding exact native five-product bundle and four companion capsules.
Both initial offline builds must preserve source, recipe, compiler and selected module inputs and
pass signed execution independently. Wizer retains owned temporary argv/home paths in its image;
byte-identical component reproducibility remains unclaimed. The campaign
retains the original normal tutorial/fault/HTTP programme, and adds three fresh signed calls per phase
and for the separately signed initial offline rebuild
with selected-revision, process-reaping, physical-owner and provider-idle checks. Source controls and
the local HTTPS peer are checked. Pinned esbuild/Node controls pass both conditional branches and
all selected resources in twelve fresh processes; these controls do not qualify npm acquisition or
an emitted component. Native capture, offline components and signed execution remain
pending until its retained hosted `latent.npm.private-dependencies.qualification.v1` receipt passes.

## Node compression streams

The activation runtime supports gzip, zlib-wrapped DEFLATE and raw DEFLATE through `node:zlib`. The synchronous APIs accept a string, an ArrayBuffer or a view. The streaming factories return byte transforms and support ordinary stream backpressure. `createUnzip` recognizes gzip and zlib headers. Gzip decoding accepts consecutive members across write boundaries and verifies their checksums.

Each codec accepts up to 1 MiB of input and output. Use `maxOutputLength` to lower the output limit. The compiled guest runs the captured Pako 3.0.3 engine entirely in its existing memory and fuel budget. The signed Nodemailer workload checks split compressed input, invalid trailers, truncation and output limits. [Stock and signed compression results](https://github.com/KirilsTurkins/latent-service-fabric/blob/c74b3fbfa1e4514aa031ded6006f05b6beff587a/docs/testing/evidence/typescript-nodemailer-compressed-mime-2026-12-08.json) [Pako source](https://github.com/nodeca/pako/tree/d0101a9cf08e5260d962e47d1a095f530231e61d)

## Read a packaged file from Node code

A project with a `capsule-resources.json` manifest can use `node:fs` on the activation runtime. Declare the attachment's logical path, source and media type in that manifest. Open the logical path from an ordinary dependency, for example `fs.createReadStream('attachments/meeting.bin')`. Relative paths resolve inside the resource root, which also has the absolute spelling `/resources/`. The source bytes and their digests become part of the signed package. Reads require no filesystem provider or network grant.

`openSync`, `readSync` and `closeSync` operate on invocation-local, read-only descriptors. Explicit-position reads leave the cursor in place. `readFile`, `readFileSync` and `fs.promises.readFile` also accept an open descriptor. `createReadStream` supports inclusive byte ranges, backpressure and automatic closure. The selected profile permits 32 open descriptors and up to 16 MiB of declared resource bytes. Further opens report `EMFILE`, and a close makes capacity available again. A missing resource reports `ENOENT`. Opening a logical file for writing reports `EROFS`.

The signed attachment workload piped an entire file one byte at a time and a selected range through the published Nodemailer encoder. It also checked missing-file callbacks, cursor position, exhausted descriptors and a fresh invocation.
