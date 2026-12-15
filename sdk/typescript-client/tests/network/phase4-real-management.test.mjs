// A separate signed Linux installation provides the original selectors.
import assert from "node:assert/strict";
import test from "node:test";
import { RpcClient } from "../../dist/node/index.js";
import {
  CommandCancelDisposition, CommandOutcome, currentProfile, DispatcherAction,
  DispatcherScope, EffectDisposition,
} from "../../dist/transactions.js";

function field(name) {
  const value = process.env[`LSF_401_${name}`];
  assert.ok(value, `missing live field ${name}`);
  return value;
}

function dispatcher() {
  return { profile: currentProfile(), scope: DispatcherScope.Node };
}

function checkLink(row) {
  assert.equal(row.commandId, field("ORIGINAL_ID"));
  assert.equal(row.commandAttemptId, field("ORIGINAL_ATTEMPT"));
  assert.equal(row.effectId, field("ORIGINAL_EFFECT"));
}

async function inspectOriginal(client, base) {
  const receiptId = field("ORIGINAL_RECEIPT");
  const { value: { command } } = await client.lookupCommit({ ...base, receiptId });
  assert.equal(command.commandId, field("ORIGINAL_ID"));
  assert.equal(command.attemptId, field("ORIGINAL_ATTEMPT"));
  assert.equal(command.outcome, CommandOutcome.Committed);
  assert.equal(command.commit.receiptId, receiptId);
  const { value: cancelled } = await client.cancelCommand({
    command: { ...base, attemptId: command.attemptId }, reason: "external-observed-commit",
  });
  assert.equal(cancelled.disposition, CommandCancelDisposition.AlreadyCommitted);
  assert.equal(cancelled.command.commandId, command.commandId);
  await assert.rejects(client.inspectDispatcher(dispatcher()), error => error.failure?.grpcStatus === 7);
}

async function inspectEffect(client, selector, settled) {
  const { namespace, profile, authorizationPublication } = selector;
  const command = { namespace, operation: "update", clientKey: field("COMMAND_KEY") };
  const base = { command, profile, authorizationPublication };
  if (!settled) await inspectOriginal(client, base);
  const effect = { ...base, effectId: field("ORIGINAL_EFFECT") };
  const { value } = await client.getEffect(effect);
  checkLink(value.effect);
  const expected = settled ? EffectDisposition.ProviderAcknowledged : EffectDisposition.Pending;
  assert.equal(value.effect.disposition, expected);
  assert.equal(value.effect.providerReceipt !== undefined, settled);
  let cursor, last;
  for (let index = 0; index < 8; index++) {
    const { value: { page, receipts } } = await client.listEffectHistory({
      effect, page: { limit: 1, cursor },
    });
    assert.ok(page.encodedBytes > 0n && page.returnedCount <= 1);
    assert.equal(page.returnedCount, receipts.length);
    for (const receipt of receipts) {
      checkLink(receipt);
      last = receipt.disposition;
    }
    cursor = page.nextCursor;
    if (cursor === undefined) {
      assert.equal(last, settled ? expected : undefined);
      return;
    }
  }
  assert.fail("history did not terminate");
}

async function manage(client, selector) {
  const { value: { namespace } } = await client.inspectNamespace(selector);
  assert.equal(namespace.commandCount, 19n);
  assert.equal(namespace.pendingEffectCount, 7n);
  const before = { ownerEpoch: BigInt(field("OWNER_EPOCH")), revision: BigInt(field("REVISION")) };
  const { value: status } = await client.inspectDispatcher(dispatcher());
  assert.ok(status.auditAck && status.dispatcher.paused);
  assert.equal(status.dispatcher.pendingEffects, 7n);
  assert.deepEqual(status.dispatcher.generation, before);
  const request = { ...dispatcher(), operationId: field("CONTROL_ID"),
    expectedGeneration: before, action: DispatcherAction.Pause };
  await assert.rejects(async () => client.controlDispatcher({
    ...request, profile: { ...request.profile, profile: "lsf-transaction-invalid" },
  }));
  const { value: result } = await client.controlDispatcher(request);
  assert.ok(result.paused && result.published && !result.replayed && result.auditAck);
  assert.equal(result.receipt.operationId, request.operationId);
  assert.deepEqual(result.receipt.beforeGeneration, before);
  assert.deepEqual(result.receipt.afterGeneration, { ...before, revision: before.revision + 1n });
  const { value: recovered } = await client.getDispatcherOperation({ original: request });
  assert.ok(recovered.auditAck);
  assert.deepEqual(recovered.receipt, result.receipt);
}

test("original effect history and guarded operator pause", { skip: process.env.LSF_401_LIVE !== "1" }, async () => {
  const tenant = field("TENANT");
  const client = new RpcClient({ endpoint: `http://${field("ENDPOINT")}`, tenant, credential: Buffer.from(field("TOKEN")) });
  const selector = {
    profile: currentProfile(),
    namespace: { tenant, namespace: field("NAMESPACE"), incarnation: field("INCARNATION") },
    authorizationPublication: { tenant, id: field("PUBLICATION") },
  };
  try {
    switch (field("MODE")) {
      case "pending":
        await inspectEffect(client, selector, false);
        console.log("ORIGINAL_EFFECT_PENDING");
        break;
      case "settled":
        await inspectEffect(client, selector, true);
        console.log("EFFECT_HISTORY_ACKNOWLEDGED");
        break;
      case "management":
        await manage(client, selector);
        console.log("GUARDED_PAUSE_RECOVERED");
        break;
      default:
        assert.fail("missing explicit mode");
    }
  } finally {
    await client.shutdown();
    const usage = client.usage();
    assert.equal(usage.activeCalls, 0);
    assert.equal(usage.reservedMessageBytes, 0);
    assert.equal(usage.sessions, 0);
    assert.equal(usage.sockets, 0);
    assert.equal(usage.closed, true);
  }
});
