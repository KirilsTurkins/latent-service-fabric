// Explicit caller-scope refusal on a separately provisioned node.
import assert from "node:assert/strict";
import test from "node:test";
import { RpcClient } from "../../dist/node/index.js";
import { currentProfile } from "../../dist/transactions.js";
function required(name) { const value = process.env[name]; assert.ok(value, `missing fixture field: ${name}`); return value; }
test("different caller cannot recover original command", { skip: process.env.LSF_401_LIVE !== "1" }, async () => {
  const tenant = required("LSF_401_TENANT");
  const client = new RpcClient({ endpoint: `http://${required("LSF_401_ENDPOINT")}`, tenant, credential: Buffer.from(required("LSF_401_SCOPE_TOKEN")) });
  try {
    let failure;
    const command = {
      namespace: { tenant, namespace: required("LSF_401_NAMESPACE"), incarnation: required("LSF_401_INCARNATION") },
      operation: process.env.LSF_401_OPERATION ?? "update",
      entity: process.env.LSF_401_ENTITY,
      clientKey: required("LSF_401_COMMAND_KEY"),
      sharedRecoveryScope: process.env.LSF_401_SCOPE_SELECTOR,
    };
    const request = { profile: currentProfile(), command, authorizationPublication: { tenant, id: required("LSF_401_PUBLICATION") } };
    if (process.env.LSF_401_ORIGINAL_ID !== undefined) {
      const c = (await client.lookupCommand(request)).value.command;
      const committed = process.env.LSF_401_ORIGINAL_RECEIPT !== undefined;
      assert.equal(c.commandId, required("LSF_401_ORIGINAL_ID"));
      assert.equal(c.attemptId, required("LSF_401_ORIGINAL_ATTEMPT"));
      assert.ok(c.metadataDurable && c.retention?.payloadAvailable);
      assert.equal(c.applicationStateCommitted, committed);
      assert.equal(Boolean(c.commit), committed);
      assert.equal(Boolean(c.businessRejection), !committed);
      console.log("DELEGATED_RESULT_RECOVERED");
      return;
    }
    try { await client.lookupCommand(request); }
    catch (error) { failure = error?.failure; }
    assert.ok(failure); assert.equal(failure.grpcStatus, 7); assert.equal(failure.observedTransaction, undefined);
    console.log("SCOPE_REFUSED grpc=7");
  } finally { await client.shutdown(); const usage = client.usage(); assert.equal(usage.activeCalls, 0); assert.equal(usage.reservedMessageBytes, 0); assert.equal(usage.sessions, 0); assert.equal(usage.sockets, 0); assert.equal(usage.closed, true); }
});
