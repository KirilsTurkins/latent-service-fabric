// Exercise the installed TypeScript 7 language server as an editor would.
import {spawn} from "node:child_process";
import {readFileSync} from "node:fs";
import {pathToFileURL} from "node:url";
import {resolve} from "node:path";

const [compiler, root] = process.argv.slice(2);
const main = resolve(root, "app/src/main.ts");
const source = readFileSync(main, "utf8");
const doc = {uri: pathToFileURL(main).href};
const child = spawn(compiler, ["--lsp", "--stdio"], {cwd: root, stdio: ["pipe", "pipe", "inherit"]});
const guard = setTimeout(() => child.kill(), 45000);
child.on("exit", () => clearTimeout(guard));
const pending = new Map();
let buffer = Buffer.alloc(0);
let sequence = 0;
function send(message) {
  const data = Buffer.from(JSON.stringify({jsonrpc: "2.0", ...message}));
  child.stdin.write(Buffer.concat([Buffer.from("Content-Length: " + data.length + "\r\n\r\n"), data]));
}
function request(method, params) {
  return new Promise((ok, fail) => {
    const id = ++sequence;
    pending.set(id, {ok, fail});
    send({id, method, params});
  });
}
child.stdout.on("data", chunk => {
  buffer = Buffer.concat([buffer, chunk]);
  while (buffer.length) {
    const end = buffer.indexOf("\r\n\r\n");
    if (end < 0) break;
    const length = Number(/Content-Length: (\d+)/i.exec(buffer.subarray(0, end).toString())[1]);
    if (buffer.length < end + 4 + length) break;
    const msg = JSON.parse(buffer.subarray(end + 4, end + 4 + length));
    buffer = buffer.subarray(end + 4 + length);
    if (msg.method) {
      if (msg.id !== undefined) {
        const result = msg.method === "workspace/configuration" ? msg.params.items.map(() => ({})) : null;
        send({id: msg.id, result});
      }
    } else if (pending.has(msg.id)) {
      const waiter = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) waiter.fail(new Error(msg.error.message));
      else waiter.ok(msg.result);
    }
  }
});
child.on("exit", () => {
  for (const waiter of pending.values()) waiter.fail(new Error("TypeScript exited before its response"));
});
const rootUri = pathToFileURL(root).href;
await request("initialize", {processId: process.pid, rootUri, workspaceFolders: [{uri: rootUri, name: "test"}],
  capabilities: {textDocument: {diagnostic: {}, hover: {contentFormat: ["markdown"]}}}});
send({method: "initialized", params: {}});
send({method: "textDocument/didOpen", params: {
  textDocument: {...doc, languageId: "typescript", version: 1, text: source}
}});
const lines = source.split("\n");
const line = lines.findIndex(row => row.includes("greet(name)"));
const position = {line, character: lines[line].indexOf("name")};
const hover = await request("textDocument/hover", {textDocument: doc, position});
const errors = async () => (await request("textDocument/diagnostic", {textDocument: doc})).items;
const diagnostics = await errors();
send({method: "textDocument/didChange", params: {textDocument: {...doc, version: 2},
  contentChanges: [{text: source + "\ndocument.title;\nprocess.version;\n"}]}});
const ambient = await errors();
await request("shutdown");
send({method: "exit"});
child.stdin.end();
console.log(JSON.stringify({hover, diagnostics, ambient}));
