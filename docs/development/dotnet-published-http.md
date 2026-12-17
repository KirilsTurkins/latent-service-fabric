# Use Flurl and Refit in a C# guest

The [ordinary client fixture](../../tools/dotnet_published_http_fixture.py)
uses Flurl.Http 4.0.2 and Refit 16.4.0. Capture the NuGet graph along with
the serializer metadata and the original source generator. Review executable
generator inputs before compiling the application with NativeAOT.

| Client | Construction |
| --- | --- |
| Flurl | Create a `new FlurlClient()` and keep an explicit client lifetime. |
| Refit | Use `RestService.CreateHttpClient(endpoint, settings)`, then `RestService.ForGenerated<IDomainApi>(client, settings)` with the generated interface. |

Both paths use the [default HTTP adapter](dotnet-standard-http.md). Grant
the method, origin and path. Configure protected provider credentials on
the node. A delegating handler runs inside the guest and cannot extend the
grant. If the library follows redirects or retries, account for each outbound
attempt. A POST whose reply was lost can already have changed remote state.

## Check the failure path

- For HTTP 404 and 500, inspect the status and parse the error body only if it
  was completely read. On a truncated body, Refit can return `ApiException`
  wrapping `HttpRequestException` and `HttpIOException`. Treat that path as
  a transport failure. A partial response cannot establish the domain result.
- Distinguish cancellation before dispatch from cancellation with headers
  held by a real peer. Verify that disposal releases the original stream and
  that a fresh call starts with clean state.
- Try a different origin without a grant. A refusal should cause no peer
  contact. Check [HTTPS trust and name failures](../testing/dotnet-https-libraries.md)
  separately from HTTP status handling.

Use the [published client workflow](../../.github/workflows/dotnet-published-http.yml)
with `fresh_component` for a new build, or select `mixed_content` for
[body, task and tenant controls](../testing/dotnet-http-mixed.md).
The [library edge workflow](../../.github/workflows/dotnet-http-library-edges.yml)
checks malformed JSON, oversized and truncated responses and fresh calls.
A replay consumes existing build products.

The optional [versioned compatibility observations](../compatibility-catalogue/v3/README.md)
bind these two NuGet packages to their original graph, component, configuration,
compiler, runtime and node binary. Dependency resolution and admission remain
independent of the catalogue.
