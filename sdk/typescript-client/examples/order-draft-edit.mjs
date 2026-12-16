// A create-only first edit. Use the same key with --lookup after an interruption.
import { RpcClient } from "../dist/node/index.js";
import { CommandOutcome, currentProfile } from "../dist/transactions.js";

const tenant = "examples", entity = "alice";
const [endpoint, incarnation, route, clientKey, action, argument] = process.argv.slice(2);

async function credential() {
  const token = Buffer.alloc(8192);
  let length = 0;
  try {
    for await (const chunk of process.stdin) {
      for (const byte of chunk) {
        if (byte === 10 && length) return token.subarray(0, length);
        if (byte < 33 || byte > 126 || length === token.length) throw new Error("credential");
        token[length++] = byte;
      }
    }
    throw new Error("credential");
  } catch (error) {
    token.fill(0);
    throw error;
  }
}

// lsf-example-begin: edit-order-draft
async function submitOrLookup(client) {
  const profile = currentProfile();
  const command = {
    namespace: { tenant, namespace: "order-drafts-alice", incarnation },
    operation: "edit", entity, clientKey,
  };
  if (action === "--lookup") {
    const authorizationPublication = { tenant, id: argument };
    return (await client.lookupCommand({ profile, command, authorizationPublication })).value.command;
  }

  const input = [{ "draft-id": entity, "expected-revision": "0", units: Number(argument), reject: action === "--reject" }];
  const invocation = {
    activationId: clientKey,
    target: { tenant, service: tenant + "/" + route, contract: "examples:order-draft/api@1.0.0", function: "edit", route },
    payload: Buffer.from(JSON.stringify(input)), mediaType: "application/vnd.latent.wit-values.v1+json",
    priority: 0, metadata: {},
    budget: { cpuFuel: 1000000000n, memoryBytes: 67108864n, wallTimeLimitMillis: 10000n,
      stateReadBytes: 4194304n, stateWriteBytes: 2097152n, effectCount: 2,
      childCalls: 0, outboundRequests: 0, blobReadBytes: 0n, blobWriteBytes: 0n, logBytes: 0n },
  };
  const expectedVersions = ["draft", "summary"].map(key => ({ key: Buffer.from("drafts/alice/" + key), absent: true }));
  const result = await client.invokeCommand({ profile, command, invocation, expectedVersions, inputFormat: "lsf-wit-values-v1" });
  return result.value.command;
}
// lsf-example-end: edit-order-draft

async function run() {
  const token = await credential();
  let client;
  try {
    client = new RpcClient({ endpoint, tenant, credential: token });
    const row = await submitOrLookup(client);
    if (!row?.metadataDurable || !row.commandId || !row.attemptId) throw new Error("unresolved");
    if (row.outcome === CommandOutcome.Committed && row.applicationStateCommitted && row.commit?.effectIds.length === 2) {
      return ["committed", row.commandId, row.attemptId];
    }
    if (row.outcome === CommandOutcome.Rejected && !row.applicationStateCommitted && !row.commit) {
      return ["rejected", row.commandId, row.attemptId];
    }
    throw new Error("unresolved");
  } finally {
    token.fill(0);
    await client?.shutdown();
  }
}

if (process.argv.length !== 8 || !/^http:\/\/127\.0\.0\.1:[1-9][0-9]{0,4}$/.test(endpoint) ||
    !/^[a-z][a-z0-9-]{0,62}$/.test(clientKey) || (action === "--lookup" ? !argument :
      !["--create", "--reject"].includes(action) || !/^(?:0|[1-9][0-9]{0,3}|10000)$/.test(argument))) {
  console.error("Usage: node order-draft-edit.mjs ENDPOINT INCARNATION ROUTE CLIENT_KEY (--create UNITS | --reject UNITS | --lookup PUBLICATION)");
  process.exitCode = 2;
} else {
  try {
    console.log(...await run());
  } catch {
    console.error("No confirmed result. Keep the original key and input. Use --lookup before any further edit.");
    process.exitCode = 1;
  }
}
