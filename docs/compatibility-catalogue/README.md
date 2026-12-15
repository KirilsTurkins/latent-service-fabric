# Informational compatibility catalogue

Choose a library by the APIs it uses. A dependency can build and run without
an entry here. Neither a package name nor a successful prior run grants a
capability.

| Task | Where to start | What to check |
| --- | --- | --- |
| Add or replace a dependency | [Language recipes](../how-to/add-application-libraries.md) | Capture the graph, review the lock, trust the recipe and rebuild offline |
| Use ordinary tasks and timers | [Runtime matrix](../component-development/runtime-capabilities.md) | Check progress, limits and cancellation under the selected runtime |
| Call an HTTP API | [Network selection](../how-to/choose-network-access.md) | Check [middleware attempts](../testing/sdk-http-qualification.md#http-attempts-and-uncertain-outcomes) independently of provider calls |
| Connect a TCP client | [Protocol matrix](../testing/outbound-stream-conformance.md#finite-protocol-and-language-matrix) | Check the exact endpoint, transport, TLS owner and [provider limits](../runtime/outbound-stream-qualification.md) |
| Serve Java handlers | [Buffered HTTP registration](../component-development/java-httpserver.md) | Use the node's shared ingress and configured routes |
| Move a project to another machine | [Verify and copy the inputs](../how-to/developer-commands.md#move-a-reviewed-project-offline) | Compare both the lock digest and the source snapshot before building |

## Look up a package

Version 4 records eleven package observations across all six SDK languages.
Each entry identifies the original workflow and binds its claims to retained
documents. The three new entries cover the FreeBSD libfetch source profile and
the published Rust clients Waki and Golem WASI HTTP. The edition retains 41
original documents. [Read the catalogue](v4/README.md) ·
[Machine-readable entries](v4/catalogue.json)

An unknown coordinate has the same opportunity to build and execute as a listed
coordinate using the same implemented API/profile and explicit authority.

Read and verify the retained document bytes and entry bindings from a checkout:

```sh
python -m tools.compatibility_catalogue docs/compatibility-catalogue/v4/catalogue.json
python -m tools.compatibility_catalogue docs/compatibility-catalogue/v4/catalogue.json --json
```

The reader performs no network request, build, installation, grant or invocation.
Use the [runtime matrix](../component-development/runtime-capabilities.md)
to check features and the [network guide](../how-to/choose-network-access.md)
to identify the required provider. A catalogue entry grants no authority.
