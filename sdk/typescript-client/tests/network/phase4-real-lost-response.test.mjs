// Explicit lost-response and fresh-client recovery on a provisioned node.
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { setTimeout as delay } from "node:timers/promises";
import test from "node:test";
import { aggregateTarget, fixtureWallLimitMillis } from "./phase4-aggregate.mjs";
import { RpcClient } from "../../dist/node/index.js";
import { FailureCategory, OutcomeKnowledge } from "../../dist/management.js";
import { currentProfile, CommandOutcome } from "../../dist/transactions.js";
function required(name) { const value = process.env[name]; assert.ok(value, `missing fixture field: ${name}`); return value; }
function bytes(value) { assert.match(value, /^(?:[0-9a-f]{2})+$/); return Buffer.from(value, "hex"); }
test("lost committed response preserves unknown outcome and explicit recovery", { skip: process.env.LSF_401_LIVE !== "1" }, async () => {
  const tenant = required("LSF_401_TENANT");
  const drain = process.env.LSF_401_DRAIN_SIGNAL;
  const key = drain ? "typescript-sdk-shutdown" :
    process.env.LSF_401_BEFORE_COMMIT === "1" ? "typescript-sdk-before-commit" : "typescript-sdk-lost-response";
  const command = { namespace: { tenant, namespace: required("LSF_401_NAMESPACE"), incarnation: required("LSF_401_INCARNATION") }, operation: "update", clientKey: key };
  const client = new RpcClient({ endpoint: `http://${required("LSF_401_ENDPOINT")}`, tenant, credential: Buffer.from(required("LSF_401_TOKEN")) });
  try {
    if (required("LSF_401_MODE") === "recover") {
      const value = (await client.lookupCommand({ profile: currentProfile(), command, authorizationPublication: { tenant, id: required("LSF_401_PUBLICATION") } })).value.command;
      assert.ok(value && value.outcome === CommandOutcome.Committed && value.metadataDurable && value.applicationStateCommitted && value.commit);
      assert.equal(value.commandId, required("LSF_401_ORIGINAL_ID")); assert.equal(value.attemptId, required("LSF_401_ORIGINAL_ATTEMPT"));
      assert.deepEqual(Buffer.from(value.fingerprintSha256), bytes(required("LSF_401_ORIGINAL_FINGERPRINT")));
      assert.equal(value.commit.receiptId, required("LSF_401_ORIGINAL_RECEIPT")); assert.deepEqual(value.commit.effectIds, [required("LSF_401_ORIGINAL_EFFECT")]);
      console.log("LOST_COMMIT_RECOVERED");
    } else {
      assert.equal(required("LSF_401_MODE"), "invoke");
      const request = { profile: currentProfile(), command, invocation: { activationId: key, target: aggregateTarget(tenant, "update"),
        payload: Buffer.from('[{"delta":1,"reject":false}]'), mediaType: "application/vnd.latent.wit-values.v1+json", priority: 0, metadata: {},
        budget: { cpuFuel: 1000000000n, memoryBytes: 67108864n, childCalls: 0, outboundRequests: 0, stateReadBytes: 4194304n, stateWriteBytes: 2097152n, blobReadBytes: 0n, blobWriteBytes: 0n, logBytes: 0n, effectCount: 1, wallTimeLimitMillis: fixtureWallLimitMillis() } }, inputFormat: "lsf-wit-values-v1", expectedVersions: [{ key: Buffer.from("aggregate/count"), version: bytes(required("LSF_401_EXPECTED_VERSION_HEX")) }] };
      const cancellation = process.env.LSF_401_CANCEL_AFTER_DISPATCH === "1";
      const controller = cancellation ? new AbortController() : undefined;
      const timer = cancellation ? setTimeout(() => controller.abort(), 5000) : undefined;
      let failure;
      try {
        const pending = client.invokeCommand(request, cancellation ? { signal: controller.signal } : undefined)
          .then(() => assert.fail("response-blocked call unexpectedly succeeded"), error => error?.failure);
        if (drain) {
          const until = performance.now() + 10000;
          while (!existsSync(drain)) {
            assert.ok(performance.now() < until, "missing held command");
            await delay(10);
          }
          assert.equal(client.usage().activeCalls, 1);
          await client.shutdown();
        }
        failure = await pending;
      } finally { if (timer) clearTimeout(timer); }
      assert.ok(failure); assert.equal(failure.dispatched, true); assert.equal(failure.outcome, OutcomeKnowledge.Unknown);
      if (cancellation) { assert.equal(failure.category, FailureCategory.LocalCancelled); console.log("CANCELLED_COMMIT_UNKNOWN"); }
      assert.equal(failure.transactionIdentity?.command?.clientKey, key); assert.equal(failure.observedTransaction, undefined);
      if (drain) console.log("SHUTDOWN_COMMIT_UNKNOWN");
      console.log("LOST_RESPONSE_UNKNOWN");
    }
  } finally {
    await client.shutdown(); const usage = client.usage();
    assert.equal(usage.activeCalls, 0); assert.equal(usage.reservedMessageBytes, 0); assert.equal(usage.sessions, 0); assert.equal(usage.sockets, 0); assert.equal(usage.closed, true);
  }
});
