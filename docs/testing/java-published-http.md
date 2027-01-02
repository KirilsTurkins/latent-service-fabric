# Check a Java HTTP dependency

Use [HttpURLConnection](../component-development/java-httpurlconnection.md)
when a JAR relies on the standard URL factory. Capture the full dependency
graph, including transitive resources and the selected SDK. Build from
reviewed inputs with the original directories unavailable.

| Client path | How to exercise it |
| --- | --- |
| Default connection factory | The [published client runner](../../tools/qualify_java_published_http.py) uses `http-request:6.0` and `com.goebl:david-webb:1.3.0` with its JSON dependency. For default DavidWebb timeouts use [phase timing](java-http-phase-timing.md). |
| Private or local dependency | The [private JAR fixture](../../tools/qualify_java_private_http.py) changes the library identities while retaining ordinary URL construction and resource lookup. Check the reviewed graph and repeat offline. |
| Public library extension | The [factory fixture](../../tools/qualify_java_http_spi.py) implements `HttpRequest.ConnectionFactory` and registers it with `setConnectionFactory`. The factory delegates to `URL.openConnection()` and has only the authority of the guest. |

For each selected path, exercise a successful request, an HTTP error with a
body, a denied destination and an attempted reserved header. Inspect the
actual contacts and body bytes at the peer. Invoke again after failure to
check that handler state and pending work are local to the original Store.
Use the [fiber checks](java-http-fiber-lifecycle.md) for progress and
cancellation while headers or a body are held.

The [Java guest workflow](../../.github/workflows/java-guest-feasibility.yml)
runs the published clients with the current native runtime and compiler
cache. It checks the source identities of the selected native products.
