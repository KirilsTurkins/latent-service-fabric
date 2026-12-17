import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { BinaryWriter, WireType } from "@bufbuild/protobuf/wire";
import { encode, decode } from "../../dist/node/protocol/codec.js";
import { method, registry } from "../../dist/node/protocol/schema.js";
import { preflight } from "../../dist/node/protocol/preflight.js";
import { sourceDigest } from "../../dist/node/protocol/generated.js";
import { RpcClient } from "../../dist/node/index.js";
import { audit, rpcFailure } from "../../dist/node/errors.js";
import { validateRequest, validateResponse } from "../../dist/node/validation.js";
import { OutcomeKnowledge } from "../../dist/management.js";
import { peer, request, token } from "./peer.mjs";

test("compiled descriptors match normalized authoritative source identities", () => {
  const root = new URL("../../../../", import.meta.url);
  const profile = JSON.parse(readFileSync(new URL("sdk/profile/client-profile.json", root)));
  const hash = createHash("sha256");
  for (const path of Object.keys(profile.sources).sort()) {
    hash.update(path).update("\0").update(readFileSync(new URL(path, root), "utf8").replaceAll("\r\n", "\n")).update("\0");
  }
  assert.equal(sourceDigest, `sha256:${hash.digest("hex")}`);
  for (const operation of profile.operations) {
    const key = operation.name[0].toLowerCase() + operation.name.slice(1);
    const descriptor = method(key);
    assert.equal(descriptor.parent.typeName, operation.service);
    assert.equal(descriptor.input.name, operation.request);
    assert.equal(descriptor.output.name, operation.response);
  }
});

test("release preparation descriptors retain exact field numbers and lossless public selectors", () => {
  const service = registry.getService("latent.control.v1.ReleaseService");
  const prepare = service?.methods.find((candidate) => candidate.name === "PrepareRelease");
  assert.ok(prepare);
  assert.equal(prepare.methodKind, "unary");
  assert.equal(prepare.input.typeName, "latent.control.v1.PrepareReleaseRequest");
  assert.equal(prepare.output.typeName, "latent.control.v1.PrepareReleaseResponse");
  assert.deepEqual(prepare.input.fields.map((field) => [field.name, field.number]), [
    ["publication", 1], ["lifecycle_generation", 2], ["maximum_wait_millis", 3],
  ]);
  assert.deepEqual(prepare.output.fields.map((field) => [field.name, field.number]), [
    ["publication", 1], ["lifecycle_generation", 2], ["component_digest", 3], ["prepared", 4],
  ]);
  const publication = { id: `publication:sha256:${"a".repeat(64)}`, tenant: "examples" };
  const selected = { publication, lifecycleGeneration: 18446744073709551615n, maximumWaitMillis: 300000n };
  assert.deepEqual(decode(prepare.input, encode(prepare.input, selected, 4096), 4096), selected);
  const ready = { publication, lifecycleGeneration: selected.lifecycleGeneration,
    componentDigest: `sha256:${"b".repeat(64)}`, prepared: true };
  assert.deepEqual(decode(prepare.output, encode(prepare.output, ready, 4096), 4096), ready);
  for (const invalid of [1, "1", -1n, 18446744073709551616n]) {
    assert.throws(() => encode(prepare.input, { ...selected, lifecycleGeneration: invalid }, 4096));
  }
});

test("wire codec preserves empty versus absent IDs, all u64 bits and unknown enum numbers", () => {
  const schema = method("invoke").input;
  for (const activationId of [undefined, "", "known"]) {
    const value = request();
    if (activationId === undefined) delete value.activationId; else value.activationId = activationId;
    value.deadlineUnixMillis = 18446744073709551615n;
    value.budget.wallTimeLimitMillis = 0n;
    const decoded = decode(schema, encode(schema, value, 65536), 65536);
    assert.equal(decoded.activationId, activationId);
    assert.equal(decoded.deadlineUnixMillis, 18446744073709551615n);
    assert.equal(decoded.budget.wallTimeLimitMillis, 0n);
  }
  const cancel = method("cancel").output;
  assert.equal(decode(cancel, encode(cancel, { disposition: -73 }, 1024), 1024).disposition, -73);
  const invalid = request();
  invalid.budget.cpuFuel = Number.MAX_SAFE_INTEGER;
  assert.throws(() => encode(schema, invalid, 65536));
});

test("provider usage maps retain full-width unsigned counters and reject lossy input", () => {
  const schema = method("listCapabilities").output;
  const usage = { scope: "tenant", counters: { empty: 0n, maximum: 18446744073709551615n }, unavailable: [] };
  const value = decode(schema, encode(schema, { capabilities: [], page: {}, tenantUsage: usage }, 65536), 65536);
  assert.equal(value.tenantUsage.counters.empty, 0n);
  assert.equal(value.tenantUsage.counters.maximum, 18446744073709551615n);
  for (const invalid of [-1n, 18446744073709551616n, Number.MAX_SAFE_INTEGER, "1"]) {
    assert.throws(() => encode(schema, { tenantUsage: { ...usage, counters: { invalid } } }, 65536));
  }
});

test("stream observations preserve absent, observed zero and retained counts on the wire", () => {
  const schema = method("listCapabilities").output;
  for (const count of [undefined, 0n, 2n]) {
    const nodeUsage = { scope: "node", counters: { stream_owners: 2n, stream_connections: 2n }, unavailable: [] };
    if (count !== undefined) {
      nodeUsage.streamQuarantinedConnections = count;
      nodeUsage.streamWaitingReads = count;
      nodeUsage.streamAvailableConnectionSlots = count;
    }
    const decoded = decode(schema, encode(schema, { nodeUsage }, 65536), 65536);
    assert.equal(decoded.nodeUsage.streamQuarantinedConnections, count);
    assert.equal(decoded.nodeUsage.streamWaitingReads, count);
    assert.equal(decoded.nodeUsage.streamAvailableConnectionSlots, count);
    assert.equal(decoded.nodeUsage.counters.stream_owners, 2n);
    assert.equal(decoded.nodeUsage.counters.stream_connections, 2n);
  }
});

test("packed repeated target reasons retain unknown numbers and share bounded segment accounting", () => {
  const schema = registry.getMessage("latent.control.v1.TargetCandidate");
  const field = schema.field.reasons.number;
  const packed = new BinaryWriter().int32(-73).int32(777).finish();
  const mixed = new BinaryWriter().tag(field, WireType.LengthDelimited).bytes(packed).tag(field, WireType.Varint).int32(1).finish();
  assert.deepEqual(decode(schema, mixed, 65536).reasons, [-73, 777, 1]);
  assert.doesNotThrow(() => preflight(schema, mixed, true));
  const overflowing = new BinaryWriter().tag(field, WireType.LengthDelimited)
    .bytes(Uint8Array.of(255, 255, 255, 255, 255, 255, 255, 255, 255, 2)).finish();
  assert.throws(() => preflight(schema, overflowing, true));
  const full = new BinaryWriter();
  for (let index = 0; index < 128; index++) full.int32(1);
  const exhausted = new BinaryWriter().tag(field, WireType.LengthDelimited).bytes(full.finish()).tag(field, WireType.Varint).int32(1).finish();
  assert.throws(() => decode(schema, exhausted, 65536));
  const malformed = new BinaryWriter().tag(field, WireType.LengthDelimited).bytes(Uint8Array.of(0x80)).finish();
  assert.throws(() => decode(schema, malformed, 65536));
});

test("policy and capability pages preserve their different authoritative defaults", () => {
  for (const page of [undefined, {}, { pageSize: 0 }, { pageSize: 128 }]) {
    validateRequest("listCapabilities", { deploymentId: "owned", page }, "tests");
    validateResponse("listCapabilities", { page }, { capabilities: [], page: {} }, "tests");
  }
  for (const page of [undefined, {}, { pageSize: 0 }, { pageSize: 33 }]) {
    assert.throws(() => validateRequest("listPolicies", { recordKind: 1, page }, "tests"));
  }
  assert.throws(() => validateRequest("listCapabilities", { page: { pageSize: 129 } }, "tests"));
  assert.throws(() => validateRequest("listCapabilities", { page: { pageSize: 1, pageToken: "x".repeat(161) } }, "tests"));
  assert.throws(() => validateResponse("listPolicies", { page: { pageSize: 1 } }, { policies: [{}, {}], page: {} }, "tests"));
});

test("a recovery read RPC not-found never proves nonexecution", () => {
  const request = { operationId: "original" };
  const failure = rpcFailure(5, new Map(), request, true).failure;
  assert.equal(failure.outcome, OutcomeKnowledge.Unknown);
  assert.equal(failure.identity.operationId, "original");
  assert.equal(rpcFailure(5, new Map(), request).failure.outcome, OutcomeKnowledge.Observed);
});

test("returned payloads own only their exact bytes, not the reserved receive buffer", () => {
  const schema = method("invoke").input;
  const encoded = encode(schema, request("owned", "bytes"), 65536);
  const allocation = Buffer.alloc(65536);
  allocation.set(encoded);
  const decoded = decode(schema, allocation.subarray(0, encoded.length), 65536);
  assert.equal(decoded.payload.buffer.byteLength, 5);
  allocation.fill(0);
  assert.equal(Buffer.from(decoded.payload).toString(), "bytes");
});

test("preflight rejects oneof ambiguity, duplicate maps, overlong varints, groups and bounded collection exhaustion", () => {
  const invocation = method("invoke").output;
  const ambiguous = new BinaryWriter().tag(5, WireType.LengthDelimited).bytes(new Uint8Array()).tag(8, WireType.LengthDelimited).bytes(new Uint8Array()).finish();
  assert.throws(() => decode(invocation, ambiguous, 65536));
  assert.throws(() => decode(invocation, Uint8Array.from([0x28, ...new Array(20).fill(0x80)]), 65536));
  assert.throws(() => decode(invocation, Uint8Array.from([0x0b, 0x0c]), 65536));
  const metadata = registry.getMessage("latent.control.v1.ObjectMetadata");
  const entry = new BinaryWriter().tag(1, WireType.LengthDelimited).string("duplicate").tag(2, WireType.LengthDelimited).string("value").finish();
  const duplicate = new BinaryWriter().tag(4, WireType.LengthDelimited).bytes(entry).tag(4, WireType.LengthDelimited).bytes(entry).finish();
  assert.throws(() => decode(metadata, duplicate, 65536));
  const list = method("listCapabilities").output;
  const writer = new BinaryWriter();
  for (let index = 0; index < 129; index++) writer.tag(1, WireType.LengthDelimited).bytes(new Uint8Array());
  assert.throws(() => decode(list, writer.finish(), 65536));
  const unknown = new BinaryWriter().tag(150, WireType.Varint).uint32(17).finish();
  assert.equal(decode(method("cancel").output, unknown, 65536).disposition, 0);
});

test("input collections, map keys and invalid UTF16 fail before encoding work can grow", () => {
  const schema = method("invoke").input;
  const value = request();
  value.metadata = { ["a".repeat(129)]: "value" };
  assert.throws(() => encode(schema, value, 65536));
  value.metadata = {};
  value.activationId = "\ud800";
  assert.throws(() => encode(schema, value, 65536));
  const capabilities = method("listCapabilities").output;
  const sparse = new Array(2);
  sparse[1] = {};
  assert.throws(() => encode(capabilities, { capabilities: sparse }, 65536));
});

test("audit absence, uncertainty and future values remain distinct without fabricated acknowledgement", () => {
  assert.deepEqual(audit(new Map()), {});
  const known = audit(new Map([["latent-audit-status", "durable"], ["latent-audit-attempt", "18446744073709551615"]]));
  assert.equal(known.auditAck.attemptSequence, 18446744073709551615n);
  assert.deepEqual(audit(new Map([["latent-audit-status", "future-state"]])), { auditStatus: "future-state" });
  assert.deepEqual(audit(new Map([["latent-audit-status", "future-durable-v2"], ["latent-audit-attempt", "18446744073709551615"]])),
    { auditStatus: "future-durable-v2", auditAttemptSequence: 18446744073709551615n });
  for (const attempt of ["0", "01", "18446744073709551616"]) assert.throws(() => audit(new Map([["latent-audit-status", "durable"], ["latent-audit-attempt", attempt]])));
  assert.throws(() => audit(new Map([["latent-audit-attempt", "1"]])));
});

test("private entry configuration rejects ambient/remote authority and local failures open no sockets", async () => {
  const config = { endpoint: "http://127.0.0.1:9080", tenant: "tests", credential: Buffer.from(token) };
  for (const endpoint of ["http://example.com:9080", "http://192.0.2.1:9080", "http://user:private@127.0.0.1:9080", "http://127.1:9080", "http://127.0.0.1:9080/path", "http://[::ffff:127.0.0.1]:9080"]) {
    assert.throws(() => new RpcClient({ ...config, endpoint }), (error) => !String(error).includes("private@"));
  }
  const client = new RpcClient(config);
  await assert.rejects(client.invoke(request(), { timeoutMillis: 0n }), (error) => !error.failure.dispatched);
  await assert.rejects(client.invoke(request(), { timeoutMillis: 18446744073709551615n }), (error) => !error.failure.dispatched);
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(client.invoke(request(), { signal: controller.signal }), (error) => !error.failure.dispatched);
  await assert.rejects(client.listPolicies({ recordKind: 1, page: { pageSize: 0 } }));
  assert.equal(client.usage().sockets, 0);
  await client.shutdown();
});

test("caller mutations cannot change retained request identity or owned credential", async () => {
  const server = await peer();
  const credential = Buffer.from(token);
  const client = server.client({ credential });
  try {
    credential.fill(0);
    const original = request("captured");
    const pending = client.invoke(original);
    original.activationId = "mutated";
    original.payload.fill(0);
    assert.equal((await pending).value.activationId, "captured");
  } finally { await client.shutdown(); await server.stop(); }
});
