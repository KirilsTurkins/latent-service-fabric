# Serve a site with a local API

Use the [installed command](install-lsf.md) on Linux or Windows with WSL2.
For a site without guest code, run `lsf web new homepage`, edit
`homepage/site/index.html` and run `lsf web serve` inside `homepage`.
Review the private test signature and open the printed URL. The static
profile downloads the verified route engine and test signer alongside the
frontend and node. It needs no guest compiler, npm install or language SDK.
Press Ctrl+C to stop.

For a real capsule behind the browser, select the API profile at creation.
It adds the TypeScript compiler and a small HTTP handler.

```sh
lsf web new status --api
cd status
lsf web plan
lsf web serve
```

Review the routes, private test signing and the one outbound GET to the
loopback health fixture. Open the printed URL on the development machine.
Click **Check status**. The page should say **Service is available.**
The script, stylesheet and HTML are static. The status button calls
`api/status.ts` through the local node's HTTP ingress. The fixture supplies
the backend reply, so the example also works offline with restored tools.
A public backend needs its own approved HTTPS provider and protected
credentials. The local example has no such grant.

The plan reports configuration, handlers and public assets separately.
Only `lsf.toml` and `lsf.lock` describe the project. The starter also adds
Git line-ending rules. Generated manifests, provenance, keys, route
journals and browser state stay outside the source tree.

## Change a site or handler

Edit `site/style.css`. In another terminal in the project run the following.

```sh
lsf web refresh
lsf web refresh --apply
lsf web status
```

Review the exact revision. Editing files alone never signs or deploys
anything. The foreground server prepares the candidate while serving the
old site. A style change can reuse a verified API build. An API edit can
reuse the static package. Reuse requires the same installed tools and
previous owned revision. LSF checks the route set and site before accepting
the candidate. Expect a brief interruption when switching the loopback
port. A failed switch reopens the prior verified routes if still valid.

Use Ctrl+C or `lsf stop`. After an uncertain cutover, stop the server, keep
the original inputs, and inspect `lsf web recover`. This starts the original
private node to look up its journal. Use `lsf web recover --apply` only to
finish a reviewed route set. For example, a partial result can mean that
GET was installed and HEAD is still missing. Recovery checks the first
receipt and finishes the missing route. Resolve an unknown API operation
before attempting another deployment. Use `lsf clean` to review removal.

`lsf build` assembles without signing. `lsf test` checks a disposable
publication and stops it. Use `lsf web serve --port 18742` for an explicit
nonprivileged port. The listener binds IPv4 loopback on the selected
development host. On a remote host use an explicitly configured private
tunnel to the same port.

## Attach existing output

Build your framework normally. From the repository root preview
`lsf web init --name portal`. If multiple outputs exist, supply the public
directory, for example `lsf web init --name portal --site dist/client/browser`.
Repeat with `--apply` and run `lsf web plan`. LSF never runs project scripts
to discover assets. Keep generated framework output ignored using the
framework's existing rules and rebuild it on a fresh checkout.

If the existing site needs server code, include `--api` in the preview
and apply commands. This selects the API toolkit and writes a new
`api/status.ts` without replacing the existing page. A static-only lock
cannot run a handler. To try the API separately, point a fresh project at
a copy of the output.

In an API project, add `api/echo.ts` exporting a synchronous `handle(request)`
for the buffered web interface and append a route to `lsf.toml`. Use the
generated status example as the full handler reference.

```toml
[[route]]
method = "GET"
path = "/api/echo"
handler = "echo"
```

Declare HEAD separately when needed. The API owns the `/api` prefix and
returns 404 for an unknown path or 405 for an unmatched method. Site
fallback never turns an API miss into successful HTML. In `[site]`,
`fallback = "spa"` selects navigation fallback, `index = "redirect"`
enables directory redirects and `notFound = "/404.html"` selects an
error page in the public directory.

To check the custom 404, leave SPA fallback disabled and open a missing page
in a browser tab. A plain HTTP request can return an empty 404. For a tool
that sends no Fetch Metadata headers, request `text/html` explicitly to see
the error page. See [static site routing](../component-development/static-sites.md)
for how navigation and asset requests differ.

Supply at most 252 public files, 8 MiB each and 16 MiB total, within
the package and manifest budgets. Remove links, secrets, server files,
unrecognized MIME types and reserved `/_lsf` paths. Keep scripts in
separate files. Only reviewed inline style hashes belong in `styleHashes`.
Cross-origin access is denied. See the [small project guide](small-application-projects.md).
