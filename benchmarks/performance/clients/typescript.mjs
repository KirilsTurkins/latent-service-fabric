// Run from the extracted examples directory, with no browser polyfills.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { hrtime } from "node:process";
import { RpcClient } from "../dist/node/index.js";
import { CommandOutcome, currentProfile } from "../dist/transactions.js";

const [address, publication] = process.argv.slice(2);
const tenant = "examples";
const namespace = { tenant, namespace: "transactional-aggregate", incarnation: "1" };
const authorizationPublication = { tenant, id: publication };

function request(fn, i) {
  const echo = fn === "echo", write = fn === "update";
  const name = echo ? "echo" : "native-counter";
  const version = echo ? "0.1.0" : "1.0.0";
  return {
    activationId: "external-" + fn + "-" + i,
    target: { tenant, service: tenant + "/" + name, contract: tenant + ":" + name + "/api@" + version,
      function: fn, route: echo ? "client-echo" : name },
    payload: Buffer.from(echo ? '["hello"]' : write ? "[1,false]" : "[]"),
    mediaType: "application/vnd.latent.wit-values.v1+json", priority: 0, metadata: {},
    budget: { cpuFuel: echo ? 1000000n : 100000000n, memoryBytes: echo ? 4194304n : 67108864n,
      wallTimeLimitMillis: 10000n, stateReadBytes: echo ? 0n : 4194304n, stateWriteBytes: write ? 2097152n : 0n,
      effectCount: 0, childCalls: 0, outboundRequests: 0, blobReadBytes: 0n, blobWriteBytes: 0n, logBytes: 0n },
  };
}

async function run(client) {
  const profile = currentProfile();
  async function echo(i) {
    const { value } = await client.invoke(request("echo", i));
    assert.equal(Buffer.from(value.success.payload).toString(), '[{"ok":"hello"}]');
  }
  for (let i = 1; i <= 8; ++i) {
    const start = hrtime.bigint();
    await echo(i);
    const invoked = hrtime.bigint();
    const command = { namespace, operation: "update", clientKey: "external-" + i };
    const { value } = await client.invokeCommand({ profile, command, invocation: request("update", i),
      inputFormat: "lsf-wit-values-v1", expectedVersions: [] });
    const row = value.command;
    assert.ok(!value.replayed && row.metadataDurable && row.applicationStateCommitted &&
      row.outcome === CommandOutcome.Committed && row.commit && row.commandId);
    const written = hrtime.bigint();
    const original = (await client.lookupCommand({ profile, command, authorizationPublication })).value.command;
    assert.equal(original.commandId, row.commandId);
    assert.deepEqual(original.commit, row.commit);
    const expected = JSON.stringify([{ ok: String(i) }]);
    assert.equal(Buffer.from(original.success.payload).toString(), expected);
    const recovered = hrtime.bigint();
    const read = (await client.query({ profile, namespace, invocation: request("query", i) })).value;
    assert.ok(read.view.version.length > 0);
    assert.equal(Buffer.from(read.invocation.success.payload).toString(), expected);
    console.log([invoked - start, written - invoked, recovered - written, hrtime.bigint() - recovered].join(" "));
  }
  const start = hrtime.bigint();
  await Promise.all([echo(9), echo(10)]);
  console.log((hrtime.bigint() - start).toString());
}

const line = readFileSync(0);
let client;
try {
  assert.ok(line.length > 1 && line.length <= 257 && line.at(-1) === 10);
  client = new RpcClient({ endpoint: "http://" + address, tenant, credential: line.subarray(0, -1) });
  await run(client);
} catch {
  process.exitCode = 1;
} finally {
  line.fill(0);
  await client?.shutdown();
}
