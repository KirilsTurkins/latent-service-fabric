# Check buffered TypeScript response bodies

Use this check for backpressure over an already buffered `Response` body.
The [Fetch profile](../component-development/typescript-fetch-profiles.md)
describes the separate network behavior. The buffered cases open no
connections and send no requests.

## Run the signed checks

Dispatch [TypeScript guest qualification](../../.github/workflows/typescript-guest.yml)
on `development` with `qualify-current-buffered-fetch=true`. The job takes the
source splicer, import engine and native products from that same run. It
checks their identities, builds and signs the captured component, and sends
seven cases plus a fresh activation through the node. For another attempt,
start a fresh dispatch. The source check requires attempt 1.

## Read the results

- Read 131,073 bytes in windows of 65,536, 65,536 and 1 byte. Mutating the
  original input must leave the copied body unchanged. Run microtasks before
  reading, including after acquiring a reader. `bodyUsed` must stay false.
- Cancel after one window. Expect end-of-stream and refusal to consume the
  body again. Check the separate null and empty-body cases, rejection of
  tee, pipe and iteration, and the 1,048,576-byte body API ceiling.
- Check both `ResponseInit` conversion and ordering cases. Repeat the first
  read in a fresh activation to detect any retained reader or module state.

Both missing-grant controls must fail before entry. Every entered case
must consume zero outbound requests, even though the manifest permits
one. Check the peer saw no contact or mutation, both providers returned
to idle, and the node and peer shut down cleanly. The selected limits are
16 tasks, 16 queue entries and 64 native owners.

Keep the default network suite for HTTP and lifecycle testing. A successful
buffered run cannot establish network streaming, upload behavior or engine
heap exhaustion.
