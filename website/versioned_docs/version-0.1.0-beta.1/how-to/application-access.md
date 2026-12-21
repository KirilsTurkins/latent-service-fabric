# Add a resource or request a capability

[Create a small project](small-application-projects.md) first. Use
`lsf inspect` to see effective limits and their origins. Leave `access`
out for a handler that needs no provider beyond its language runtime.
Review the backend and each new permission before allowing it to run.

## Ship a file

Put a public file at `assets/notice.txt` and append this to `lsf.toml`.

```toml
[[resource]]
source = "assets/notice.txt"
path = "public/notice.txt"
media = "text/plain"
```

Read the logical path through the selected guest's resource API. The
packager binds its bytes to the immutable component build. It checks
size, case, normalized spelling and directory aliases. Keep the file
outside source, dependency, test and generated directories. Changing it
invalidates that build and leaves the lock alone. A library may also ship
resources under its captured provenance. Check `lsf library review` for
these. Packaging a file does not grant filesystem access.

## Try a scoped outbound request

Start with `lsf new rates --lang typescript`. Inside `rates` create
`assets/rate.txt` containing the single line `USD 25`. Append the
following settings to `lsf.toml`.

```toml
[[resource]]
source = "assets/rate.txt"
path = "public/rate.txt"
media = "text/plain"

[limits]
outboundRequests = 1

[access.http]
destination = "rates"
method = "GET"
path = "/usd"
```

Replace `src/main.ts` with the following handler. This example sends a
single request from a test input. The node independently enforces the
grant. Keep production destinations under operator control.

```ts
import type * as Contract from '@lsf/contract';
import { readText } from '@lsf/resources';
import { send } from '@lsf/http';

export const api: typeof Contract = {
  greet(url) {
    const price = readText('public/rate.txt').trim();
    const status = send({
      method: 'get', url, headers: [], body: undefined,
      bodyMediaType: undefined, idempotencyKey: undefined,
      timeoutMillis: 750n,
    });
    if (status.tag !== 'ok') throw status.val.tag;
    return price + ' (' + status.val.status + ')';
  },
};
```

The TypeScript starter exposes `@lsf/resources` for up to 64 KiB of
declared application data in total. `readText` takes a logical path for
UTF-8 `text/*` or `application/json`. `readBytes` returns a fresh
`Uint8Array` for any declared file. The editor offers the available names.
These reads use immutable data in the capsule. They require no host
filesystem or Node compatibility profile.

Replace `tests/cases.toml` with these cases. The last call checks that a
denied path leaves the next invocation usable.

```toml
[[case]]
name = "usd"
args = [{ http = "rates" }]
returns = "USD 25 (200)"

[[case]]
name = "other"
args = ["http://127.0.0.1:18757/other"]
error = "permission-denied"

[[case]]
name = "fresh"
args = [{ http = "rates" }]
returns = "USD 25 (200)"
```

```sh
lsf access plan
lsf access bind --allow http --http-port 18757
lsf access bind --allow http --http-port 18757 --apply
lsf review
lsf test
lsf access status
```

Bind selects a private loopback peer on the backend. The test resolves
`rates` to the selected port and exact path. Choose a free port, change
the negative example to match it, and keep the path different. The peer
returns an empty 200 response by default. Change the status with
`--http-status`. Review separately before execution. Access to HTTP or
another capsule needs an asynchronous export. Inspect the resolved WIT
and review the change with API consumers. A synchronous C greeting needs
the C SDK callback implementation before it can suspend.

## Log an event or look up a secret

A separate example uses `[access]` for logging and secret references.
When combining it with HTTP, put `[access]` before `[access.http]`.

```toml
[access]
log = ["info", "warn"]
secrets = ["dev-reading"]
optional = ["log"]
```

```sh
lsf access bind --allow secrets --deny log
lsf access bind --allow secrets --deny log --apply
lsf test
lsf access status
```

The secret provider generates local test material. The project carries
only names beginning with `dev-`. Check a public result, such as a
success flag, in your tests. Keep secret bytes out of assertions, logs,
normal outputs and return values. The test runner withholds raw fixture
results. No physical host environment variable is exposed to the guest.

Optional means that the application can work when the grant is denied.
It must handle that case. The WebAssembly import remains part of its ABI.
Required access blocks local execution until selected. A library import
can never select a provider or approve its own execution.

## Remove access

`lsf access plan` shows declared requirements. `lsf access status`
compares them to the last observed imports, providers, publication and
effective policies. An unobserved grant is unverified. A missing provider,
a denial, an expiry and an incompatible source require different fixes.
Use `lsf access request --json` to describe the application's needs to an
operator. Production policy, provider choices and credentials stay with
the operator. The request cannot authorize a deployment.

Stop any watcher and review `lsf access revoke http`. Repeat with
`--apply` to retire the disposable revisions carrying that authority.
Remove the HTTP use and declaration together, then build and check the
remaining requirements. `lsf access revoke all --apply` retires all of
this project's disposable grants. A retained state installation has its
own operator and removal command.
