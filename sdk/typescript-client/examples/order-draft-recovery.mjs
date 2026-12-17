// Run with Node. The authenticated management transport stays out of browser bundles.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { RpcClient } from "../dist/node/index.js";
import { CommandOutcome, EffectDisposition, currentProfile } from "../dist/transactions.js";

const tenant = "examples", entity = "alice";
const [endpoint, incarnation, publication, committedKey, rejectedKey, commandId, attemptId, route, mode] =
  process.argv.slice(2);
const namespace = { tenant, namespace: "order-drafts-alice", incarnation };
const authorizationPublication = { tenant, id: publication };

async function credentials() {
  const values = [Buffer.alloc(8192), Buffer.alloc(8192)];
  let line = 0, length = 0;
  try {
    for await (const chunk of process.stdin) {
      for (const byte of chunk) {
        if (byte === 10 && length > 0) {
          values[line] = values[line].subarray(0, length);
          if (++line === 2) return values;
          length = 0;
        } else {
          if (byte < 33 || byte > 126 || length === 8192) throw new Error("invalid credential line");
          values[line][length++] = byte;
        }
      }
    }
    throw new Error("missing credentials");
  } catch (error) {
    for (const value of values) value.fill(0);
    throw error;
  }
}

function requireExpiredBody(row) {
  const window = row.retention;
  assert.ok(window && !window.payloadAvailable && window.requiredRecordIds.includes(row.commandId));
  assert.ok(window.payloadExpiresAtUnixMillis < window.identityExpiresAtUnixMillis);
  assert.equal(row.success, undefined);
  assert.equal(row.businessRejection, undefined);
}

// lsf-example-begin: recover-order-draft
async function recover(client, other) {
  const lookup = clientKey => ({
    profile: currentProfile(), authorizationPublication,
    command: { namespace, operation: "edit", entity, clientKey },
  });
  const request = lookup(committedKey);
  const original = (await client.lookupCommand(request)).value.command;
  assert.ok(original?.outcome === CommandOutcome.Committed && original.metadataDurable &&
    original.applicationStateCommitted && original.commit);
  assert.equal(original.commandId, commandId);
  assert.equal(original.attemptId, attemptId);

  if (mode === "--verify-expired") requireExpiredBody(original);
  const receipt = original.commit;
  const exact = await client.lookupCommit({ ...request, receiptId: receipt.receiptId });
  assert.deepEqual(exact.value.command?.commit, receipt);
  assert.equal(receipt.effectIds.length, 2);
  assert.equal(new Set(receipt.effectIds).size, 2);
  for (const effectId of receipt.effectIds) {
    const effect = (await client.getEffect({ ...request, effectId })).value.effect;
    assert.equal(effect?.effectId, effectId);
    assert.equal(effect.commandId, commandId);
    assert.equal(effect.commandAttemptId, attemptId);
    if (mode === "--verify-expired") assert.equal(effect.disposition, EffectDisposition.Pending);
  }

  const rejected = (await client.lookupCommand(lookup(rejectedKey))).value.command;
  assert.ok(rejected?.outcome === CommandOutcome.Rejected && rejected.metadataDurable &&
    !rejected.applicationStateCommitted && rejected.commit === undefined);
  if (mode === "--verify-expired") requireExpiredBody(rejected);
  else assert.ok(rejected.businessRejection);
  await assert.rejects(other.lookupCommand(request), error =>
    error?.failure?.grpcStatus === 7 && error.failure.observedTransaction === undefined);
  return receipt.committedVersion;
}
// lsf-example-end: recover-order-draft

// lsf-example-begin: query-order-draft
async function query(client, minimumViewVersion) {
  const invocation = {
    activationId: "typescript-order-draft-" + randomUUID(),
    target: { tenant, service: tenant + "/" + route, contract: "examples:order-draft/api@1.0.0", function: "query", route },
    payload: Buffer.from('["alice"]'), mediaType: "application/vnd.latent.wit-values.v1+json",
    priority: 0, metadata: {},
    budget: {
      cpuFuel: 1_000_000_000n, memoryBytes: 67_108_864n, childCalls: 0, outboundRequests: 0,
      stateReadBytes: 1_048_576n, stateWriteBytes: 0n, blobReadBytes: 0n, blobWriteBytes: 0n,
      logBytes: 0n, effectCount: 0, wallTimeLimitMillis: 10_000n,
    },
  };
  const request = { profile: currentProfile(), namespace, entity, invocation };
  const original = client.query({ ...request, minimumViewVersion });
  let response;
  if (mode === "--verify-restored") {
    await assert.rejects(original, error =>
      error?.failure?.grpcStatus === 10 && error.failure.observedTransaction === undefined);
    response = await client.query({ ...request,
      invocation: { ...invocation, activationId: "typescript-order-draft-" + randomUUID() } });
    assert.notDeepEqual(Array.from(response.value.view.version), Array.from(minimumViewVersion));
  } else {
    response = await original;
  }
  const { value } = response;
  assert.equal(value.source?.publicationId, publication);
  assert.deepEqual(value.view?.namespace, namespace);
  const success = value.invocation?.success;
  assert.ok(success && value.view.version.length > 0 && success.committedStateVersion === undefined);
  assert.equal(success.effectIds.length, 0);
  const frame = JSON.parse(Buffer.from(success.payload).toString("utf8"));
  assert.equal(frame.length, 1);
  assert.equal(frame[0].ok["draft-id"], entity);
  assert.deepEqual(frame[0].ok["namespace-view"], Array.from(value.view.version));
}
// lsf-example-end: query-order-draft

async function run() {
  const [alice, bob] = await credentials();
  let client, other;
  try {
    client = new RpcClient({ endpoint, tenant, credential: alice });
    other = new RpcClient({ endpoint, tenant, credential: bob });
    await query(client, await recover(client, other));
  } finally {
    alice.fill(0);
    bob.fill(0);
    const stopped = await Promise.allSettled([client?.shutdown(), other?.shutdown()]);
    assert.ok(stopped.every(result => result.status === "fulfilled"));
  }
}

if (process.argv.length !== 10 && !(process.argv.length === 11 && ["--verify-restored", "--verify-expired"].includes(mode))) {
  console.error("Usage: node order-draft-recovery.mjs ENDPOINT INCARNATION PUBLICATION COMMITTED_KEY REJECTED_KEY COMMAND ATTEMPT ROUTE [--verify-restored | --verify-expired]");
  process.exitCode = 2;
} else {
  try {
    await run();
    console.log("Recovered commit, effects and rejection, verified subject isolation and queried the draft.");
  } catch {
    console.error("Order Draft recovery failed.");
    process.exitCode = 1;
  }
}
