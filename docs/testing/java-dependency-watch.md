# Java dependency watch qualification

Use the delivered compiler and frontend in a network-disabled Linux
container. Run as an unprivileged user without the source checkout or
a system tool path. Use the [library ingestion checks](java-library-ingestion.md)
for acquisition, private feeds and recovery.
An independently compiled local JAR calls a transitive local JAR and reads its
classpath resource. Normal `add-local`, `resolve`, `review-lock`, `dependencies`,
frontend build, Java `watch`, deployment and selected node tests produce
`42/SDK/captured watch resource`. Updating the transitive JAR produces `43`, and
removing both declarations plus their application use produces `removed/SDK`.
The original JARs, source and classes are absent during compilation. Update
resolution explicitly reselects the unchanged original primary JAR bytes, then
removes that file again before compilation.

Unreviewed edits fail without changing the last deployment. Reviewing a new
closure still requires explicit `dev trust`. Granting that trust retries the
current source without another edit. The original signed fixture then refuses
the changed build: fixture signing remains bound to one exact build. The
supported test workflow stops the node normally, selects a fresh `test-`
workspace and explicitly runs `prepare-test --consent-test-fixtures --admission
signed-fixture`. Its watcher deploys and tests only that newly signed build.
There are exactly three successful watcher deployments and three clean normal
shutdowns; all authoring watchers exit zero. No signing or admission guard is
relaxed and no uncertain deployment is retried.

Run the [qualifier](../../tools/qualify_java_dependency_watch.py) with the
delivered SDK Python in an isolated Linux host. Supply the exact verified local
compiler candidate, source helper, contributor source-node probe and ordinary
native source fixture explicitly:

```bash
"$JAVA_TOOLS/sdk/bin/python" -I -B tools/qualify_java_dependency_watch.py \
  --installed "$JAVA_TOOLS" \
  --helper "$HELPER" --helper-sha256 "$HELPER_SHA256" \
  --source-probe "$SOURCE_NODE_PROBE" --source-probe-sha256 "$SOURCE_NODE_PROBE_SHA256" \
  --source-node "$SOURCE_NODE" --output "$FRESH_OUTPUT"
```

The fixture uses a local compiler candidate and a source-built node.
Verify publisher authentication separately during installation.
