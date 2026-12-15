// One maintained frontend journey over real shared ingress. The node conductor
// selects and attests the actual guest publication before each signalled phase.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import path from 'node:path';

assert.equal(process.version, 'v24.22.3');
assert.equal(process.argv.length, 3);
const bytes = await readFile(process.argv[2]);
assert.ok(bytes.length <= 32768);
const config = JSON.parse(bytes);
assert.equal(config.schemaVersion, 'latent.stateful-reference.browser-input.v1');
assert.match(config.origin, /^http:\/\/stateful\.localhost:19092$/);
const languages = ['rust', 'c', 'typescript', 'go', 'java', 'dotnet'];
const backendCounts = new Map([
  ['single-backend', [1]], ['partial-backend-matrix', [2, 3, 4, 5]], ['six-backend-matrix', [6]],
]);
assert.ok(Array.isArray(config.backends) && backendCounts.get(config.scope)?.includes(config.backends.length),
  'backend count must match the declared scope');
assert.equal(new Set(config.backends.map(row => row.language)).size, config.backends.length);
assert.ok(config.backends.every(row => languages.includes(row.language)));
if (config.scope === 'six-backend-matrix') assert.deepEqual(config.backends.map(row => row.language).sort(), [...languages].sort());
for (const row of config.backends) {
  for (const key of ['componentDigest', 'compilerInputsDigest', 'sourceSnapshotDigest', 'hostAbiDigest'])
    assert.match(row[key], /^sha256:[0-9a-f]{64}$/);
  assert.match(row.publication, /^publication:sha256:[0-9a-f]{64}$/);
}
assert.match(config.frontend.publication, /^publication:sha256:[0-9a-f]{64}$/);
assert.match(config.frontend.client.digest, /^sha256:[0-9a-f]{64}$/);
assert.equal(config.frontend.client.path, '/client/' + config.frontend.client.digest.slice(7) + '/main.js');
assert.ok(Number.isInteger(config.frontend.client.bytes) && config.frontend.client.bytes > 0 && config.frontend.client.bytes <= 8 * 1024 * 1024);
assert.equal(config.users.length, 2);
assert.deepEqual(config.users.map(user => user.subject).sort(), ['alice', 'bob']);
for (const user of config.users) assert.ok(typeof user.token === 'string' && /^[A-Za-z0-9._~-]{16,512}$/.test(user.token));
const alice = config.users.find(user => user.subject === 'alice');
assert.ok(typeof alice.rotatedToken === 'string' && /^[A-Za-z0-9._~-]{16,512}$/.test(alice.rotatedToken) && alice.rotatedToken !== alice.token);
const forbidden = [...config.users.map(user => user.token), alice.rotatedToken];
const {chromium} = createRequire(path.join(path.resolve(config.toolchain), 'package.json'))('playwright-core');
const browser = await chromium.launch({executablePath: config.chrome, headless: true,
  args: ['--host-resolver-rules=MAP stateful.localhost 127.0.0.1', '--no-proxy-server']});
let deadline;
const observations = [], failures = [], assets = [], contexts = [];
let requests = 0;
const digest = value => 'sha256:' + createHash('sha256').update(value).digest('hex');

function emit(value) {
  const data = JSON.stringify(value);
  assert.ok(Buffer.byteLength(data) <= 32768);
  assert.ok(forbidden.every(secret => !data.includes(secret)));
  process.stdout.write(data + '\n');
}
function nextBackend(language) {
  return new Promise((resolve, reject) => {
    // Two application components and the renderer can each need 120 seconds
    // of native preparation. Their time is separate from the browser journey.
    const waiting = setTimeout(() => {
      process.off('SIGUSR1', selected);
      reject(new Error('Timed out waiting for the selected backend'));
    }, 420000);
    function selected() {
      clearTimeout(waiting);
      resolve();
    }
    process.once('SIGUSR1', selected);
    emit({event: 'waiting', phase: 'backend-selected', language});
  });
}
async function context(user) {
  const selected = await browser.newContext({extraHTTPHeaders: {Authorization: 'Bearer ' + user.token}, serviceWorkers: 'block'});
  contexts.push(selected);
  selected.on('page', page => {
    page.on('pageerror', error => { if (failures.length < 16) failures.push(digest(error.message)); });
    page.on('request', request => {
      assert.ok(++requests <= 256);
      const url = new URL(request.url());
      assert.equal(url.origin, config.origin);
      assert.ok(!/catalog|metadata|renderer|alice-read|bob-read|latent-effects/.test(url.pathname));
      assert.ok(['GET', 'POST'].includes(request.method()));
    });
  });
  return selected;
}
async function hydrate(selected, subject) {
  const page = await selected.newPage();
  // Capture the parser-created element before the deferred client module runs.
  // Every document and asset request still traverses the real ingress.
  await page.addInitScript(() => {
    const observer = new MutationObserver(() => {
      const draft = document.querySelector('#draft-revision');
      if (!draft || document.documentElement.dataset.orderDraftHydrated === 'true') return;
      globalThis.orderDraftBeforeHydration = draft;
      observer.disconnect();
    });
    observer.observe(document, {childList: true, subtree: true});
  });
  const script = config.origin + '/_lsf/assets/' + config.frontend.publication + config.frontend.client.path;
  const [actualAsset, response] = await Promise.all([
    page.waitForResponse(script, {timeout: 15000}),
    page.goto(config.origin + '/drafts/' + subject, {waitUntil: 'commit', timeout: 15000}),
  ]);
  assert.equal(response.status(), 200);
  assert.ok(await page.evaluate(() => isSecureContext && typeof crypto.randomUUID === 'function'),
    'the loopback fixture must support browser-generated command identities');
  const html = await response.body();
  assert.ok(html.length <= 131072 && html.includes(Buffer.from('ngh=')));
  assert.ok(forbidden.every(value => !html.includes(Buffer.from(value))));
  assert.ok(!/public|immutable/.test(response.headers()['cache-control'] ?? ''));
  assert.ok(/no-store/.test(response.headers()['cache-control'] ?? ''));
  assert.equal(response.headers()['set-cookie'], undefined);
  await page.waitForFunction(() => document.documentElement.dataset.orderDraftHydrated === 'true', undefined, {timeout: 15000});
  assert.equal(await page.evaluate(() =>
    globalThis.orderDraftBeforeHydration === document.querySelector('#draft-revision')), true);
  await page.locator('#draft-revision').waitFor({state: 'visible', timeout: 15000});
  const original = await revision(page);
  assert.equal(actualAsset.status(), 200);
  const actualBytes = await actualAsset.body();
  assert.equal(actualBytes.length, config.frontend.client.bytes);
  assert.equal(digest(actualBytes), config.frontend.client.digest);
  assert.ok(forbidden.every(value => !actualBytes.includes(Buffer.from(value))));
  assets.push(digest(actualBytes));
  return {page, original, ssrDigest: digest(html)};
}
async function revision(page) {
  const text = await page.locator('#draft-revision').textContent();
  assert.match(text, /^Revision (0|[1-9][0-9]{0,19})$/);
  const value = BigInt(text.slice(9));
  assert.ok(value < (1n << 64n));
  return value;
}
async function readCurrent(page, expectedRevision) {
  const [response] = await Promise.all([
    page.waitForResponse(response => {
      const target = new URL(response.url());
      return target.origin === config.origin && target.pathname === '/drafts/alice/query' &&
        response.request().method() === 'GET';
    }, {timeout: 15000}),
    page.locator('#query-draft').click(),
  ]);
  assert.equal(response.status(), 200);
  assert.equal((await response.json()).disposition, 'query');
  await page.waitForFunction(expected =>
    document.querySelector('#draft-revision')?.textContent === expected,
  'Revision ' + expectedRevision, {timeout: 15000});
  await idle(page);
}

async function idle(page) {
  await page.waitForFunction(() => !document.querySelector('#query-draft').disabled, undefined, {timeout: 15000});
}
async function status(page, expected) {
  try {
    await page.waitForFunction(value => document.querySelector('#command-status').textContent === value,
      expected, {timeout: 15000});
  } catch (error) {
    const actual = page.isClosed() ? null : await page.locator('#command-status').textContent({timeout: 1000}).catch(() => null);
    const known = ['idle', 'prepared', 'pending', 'committed', 'rejected', 'permission-denied', 'uncertain', 'aborted'];
    throw new Error('expected command status ' + expected + ', received ' + (known.includes(actual) ? actual : 'unavailable'), {cause: error});
  }
  await idle(page);
}
async function submit(page, units) {
  await page.locator('#units').fill(String(units));
  await page.locator('#submit-draft').click();
}
async function deliveredCommit(page, units) {
  const route = config.origin + '/drafts/alice/edit';
  const [reply] = await Promise.all([
    page.waitForResponse(r => r.url() === route && r.request().method() === 'POST', {timeout: 15000}),
    submit(page, units),
  ]);
  assert.equal(reply.status(), 200);
  assert.equal(reply.headers()['set-cookie'], undefined);
  const bytes = await reply.body();
  assert.ok(bytes.length <= 192 * 1024 && forbidden.every(value => !bytes.includes(Buffer.from(value))));
  const envelope = JSON.parse(bytes);
  assert.equal(envelope.profile, 'transaction-http-v1');
  assert.equal(envelope.disposition, 'committed');
  const request = reply.request();
  assert.match(request.headers()['if-match'], /^"(?:absent|[A-Za-z0-9+/]{90}==)"$/);
  await status(page, 'committed');
  return {commandId: envelope['command-id'], clientKey: request.headers()['idempotency-key'],
    bodyDigest: digest(request.postDataBuffer()),
    resultDigest: digest(Buffer.from(envelope.result['body-base64'], 'base64')), effectIds: envelope['effect-ids']};
}
async function responseLoss(page, expectedDisposition) {
  const route = config.origin + '/drafts/alice/edit';
  const observed = {};
  let calls = 0;
  await page.route(route, async intercepted => {
    assert.equal(++calls, 1);
    const request = intercepted.request();
    observed.key = request.headers()['idempotency-key'];
    assert.match(request.headers()['if-match'], /^"(?:absent|[A-Za-z0-9+/]{90}==)"$/);
    observed.bodyDigest = digest(request.postDataBuffer());
    // Obtain the actual node's terminal reply, then deliberately lose delivery.
    // No substitute response is produced and the browser receives an error.
    const headers = await request.allHeaders();
    headers.host = new URL(config.origin).host;
    // Playwright's API transport does not use Chromium's host-resolver rules.
    // Reach the same listener directly while retaining the original signed
    // Host, Origin, credentials, method, body and original command headers.
    const actual = await intercepted.fetch({url: 'http://127.0.0.1:19092/drafts/alice/edit',
      headers, maxRetries: 0, maxRedirects: 0, timeout: 15000});
    assert.equal(actual.status(), expectedDisposition === 'committed' ? 200 : 422);
    const body = await actual.body(); assert.ok(body.length <= 192 * 1024);
    assert.ok(forbidden.every(value => !body.includes(Buffer.from(value))));
    const envelope = JSON.parse(body);
    assert.equal(envelope.profile, 'transaction-http-v1');
    assert.equal(envelope.disposition, expectedDisposition);
    assert.match(envelope['command-id'], /^[0-9a-f]{64}$/);
    observed.commandId = envelope['command-id'];
    observed.effectIds = envelope['effect-ids'];
    observed.resultDigest = digest(Buffer.from(envelope.result['body-base64'], 'base64'));
    observed.result = envelope.result;
    assert.equal(actual.headers()['set-cookie'], undefined);
    await intercepted.abort('failed');
  });
  return {observed, close: async () => { assert.equal(calls, 1); await page.unroute(route); }};
}
async function recover(page, observed, expectedDisposition) {
  const url = config.origin + '/drafts/alice/result';
  const arrived = page.waitForResponse(url, {timeout: 15000});
  const refreshed = expectedDisposition === 'committed' ? page.waitForResponse(response => {
    const target = new URL(response.url());
    return target.origin === config.origin && target.pathname === '/drafts/alice/query' &&
      response.request().method() === 'GET';
  }, {timeout: 15000}) : undefined;
  await page.locator('#recover-draft').click();
  const response = await arrived;
  assert.equal(response.request().method(), 'GET');
  assert.equal(response.request().headers()['idempotency-key'], observed.key);
  assert.equal(response.headers()['set-cookie'], undefined);
  const value = await response.json();
  assert.equal(value.disposition, expectedDisposition);
  assert.equal(value['command-id'], observed.commandId);
  assert.deepEqual(value['effect-ids'], observed.effectIds);
  assert.deepEqual(value.result, observed.result);
  if (refreshed) {
    const query = await refreshed;
    assert.equal(query.status(), 200);
    assert.match(query.request().headers()['if-state-view'], /^[A-Za-z0-9+/]{90}==$/);
    assert.equal((await query.json()).disposition, 'query');
  }
  await status(page, expectedDisposition);
  return value;
}

async function readOriginalEffects(page, original) {
  const url = config.origin + '/drafts/alice/result';
  assert.equal(original.effectIds.length, 2);
  assert.equal(new Set(original.effectIds).size, 2);
  const replies = original.effectIds.map(id => page.waitForResponse(response =>
    response.url() === url && response.request().headers()['effect-id'] === id,
  {timeout: 15000}));
  const [responses] = await Promise.all([
    Promise.all(replies),
    page.locator('#check-effects').click(),
  ]);
  const dispositions = [];
  for (const [index, response] of responses.entries()) {
    assert.equal(response.status(), 200);
    assert.equal(response.request().method(), 'GET');
    assert.equal(response.request().headers()['idempotency-key'], original.key);
    assert.equal(response.headers()['set-cookie'], undefined);
    const body = await response.body();
    assert.ok(body.length <= 192 * 1024);
    assert.ok(forbidden.every(value => !body.includes(Buffer.from(value))));
    const value = JSON.parse(body);
    assert.equal(value.profile, 'transaction-http-v1');
    assert.equal(value.disposition, 'effect');
    assert.equal(value.effect['effect-id'], original.effectIds[index]);
    dispositions.push(value.effect.disposition);
  }
  await status(page, 'committed');
  const rendered = await page.locator('#effect-dispositions').textContent();
  assert.equal(rendered.trim(), dispositions.join(', '));
  return dispositions;
}

try {
  for (const backend of config.backends) {
    await nextBackend(backend.language);
    deadline = setTimeout(() => { process.exitCode = 1; void browser.close(); }, 240000);
    const first = await context(alice), second = await context(alice);
    const a = await hydrate(first, 'alice'), b = await hydrate(second, 'alice');
    assert.equal(a.original, b.original);
    let commandPosts = 0;
    for (const selected of [first, second]) selected.on('request', request => {
      if (new URL(request.url()).pathname === '/drafts/alice/edit' && request.method() === 'POST') commandPosts++;
    });
    const firstCommit = await deliveredCommit(a.page, 3);
    assert.equal(await revision(a.page), a.original + 1n);
    assert.equal(await a.page.locator('#draft-units').textContent(), 'Units 3');
    const effects = await a.page.locator('#effect-status').textContent();
    assert.match(effects.trim(), /^2 original effects/);
    const unchecked = await a.page.locator('#effect-dispositions').textContent();
    assert.equal(unchecked.trim(), 'not checked, not checked');

    const staleResponse = b.page.waitForResponse(config.origin + '/drafts/alice/edit', {timeout: 15000});
    await submit(b.page, 4);
    const stale = await staleResponse;
    assert.equal(stale.status(), 409);
    assert.match(stale.request().headers()['if-match'], /^"(?:absent|[A-Za-z0-9+/]{90}==)"$/);
    const staleReceipt = await stale.json();
    assert.equal(staleReceipt.disposition, 'aborted');
    assert.equal(staleReceipt.result, null);
    assert.deepEqual(staleReceipt['effect-ids'], []);
    assert.equal(staleReceipt['abort-fence']['command-id'], staleReceipt['command-id']);
    await status(b.page, 'aborted');
    await b.page.locator('#finish-original-draft').click();
    await readCurrent(b.page, a.original + 1n);

    await b.page.locator('#reject-edit').check();
    const lostRejection = await responseLoss(b.page, 'rejected');
    await submit(b.page, 4); await status(b.page, 'uncertain'); await lostRejection.close();
    // Rehydrate from the real SSR page before looking up the lost rejection.
    const reloaded = await b.page.reload({waitUntil: 'domcontentloaded', timeout: 15000});
    assert.equal(reloaded?.status(), 200);
    await status(b.page, 'uncertain');
    assert.equal(await b.page.locator('#submit-draft').isDisabled(), true);
    await a.page.locator('#finish-original-draft').click();
    const secondCommit = await deliveredCommit(a.page, 5);
    assert.equal(await revision(a.page), a.original + 2n);
    await readCurrent(b.page, a.original + 2n);
    assert.equal(await revision(b.page), a.original + 2n);
    await recover(b.page, lostRejection.observed, 'rejected');
    assert.equal(await b.page.locator('#application-message').textContent(), 'rejected');
    assert.equal(await b.page.locator('#retry-aborted-draft').isDisabled(), true);

    await a.page.locator('#finish-original-draft').click();
    const lostCommit = await responseLoss(a.page, 'committed');
    await submit(a.page, 6); await status(a.page, 'uncertain'); await lostCommit.close();
    await first.setExtraHTTPHeaders({Authorization: 'Bearer ' + alice.rotatedToken});
    await recover(a.page, lostCommit.observed, 'committed');
    const originalEffectDispositions = await readOriginalEffects(a.page, lostCommit.observed);
    await readCurrent(a.page, a.original + 3n);
    assert.equal(await revision(a.page), a.original + 3n);
    assert.equal(await a.page.locator('#draft-units').textContent(), 'Units 6');
    assert.equal(commandPosts, 5);

    const bob = await context(config.users.find(user => user.subject === 'bob'));
    const own = await hydrate(bob, 'bob');
    const denied = await bob.request.get('http://127.0.0.1:19092/drafts/alice/result', {
      headers: {host: new URL(config.origin).host, 'idempotency-key': lostCommit.observed.key},
      maxRetries: 0, maxRedirects: 0, timeout: 15000});
    assert.equal(denied.status(), 403);
    const refusal = await denied.body(); assert.ok(refusal.length <= 192 * 1024);
    assert.ok(!refusal.includes(Buffer.from(lostCommit.observed.commandId)));
    assert.equal(denied.headers()['set-cookie'], undefined);
    const deniedEffect = await bob.request.get('http://127.0.0.1:19092/drafts/alice/result', {
      headers: {host: new URL(config.origin).host, 'idempotency-key': lostCommit.observed.key,
        'effect-id': lostCommit.observed.effectIds[0]},
      maxRetries: 0, maxRedirects: 0, timeout: 15000});
    assert.equal(deniedEffect.status(), 403);
    const effectRefusal = await deniedEffect.body(); assert.ok(effectRefusal.length <= 192 * 1024);
    assert.ok(!effectRefusal.includes(Buffer.from(lostCommit.observed.effectIds[0])));
    assert.equal(deniedEffect.headers()['set-cookie'], undefined);
    observations.push({language: backend.language, backendInput: backend, ssrDigest: a.ssrDigest,
      revisions: [a.original.toString(), (a.original + 3n).toString()], commandPosts,
      deliveredCommits: [firstCommit, secondCommit],
      lostCommit: {commandId: lostCommit.observed.commandId, clientKey: lostCommit.observed.key,
        bodyDigest: lostCommit.observed.bodyDigest, resultDigest: lostCommit.observed.resultDigest,
        effectIds: lostCommit.observed.effectIds},
      lostRejection: {commandId: lostRejection.observed.commandId, clientKey: lostRejection.observed.key,
        bodyDigest: lostRejection.observed.bodyDigest, resultDigest: lostRejection.observed.resultDigest,
        effectIds: lostRejection.observed.effectIds, reloadedBeforeLookup: true},
      staleCommand: {commandId: staleReceipt['command-id'], status: stale.status(), effectCount: 0},
      originalEffectDispositions, bobSsrDigest: own.ssrDigest, sameTenantForeignResultStatus: denied.status(),
      sameTenantForeignEffectStatus: deniedEffect.status(), tokenRotationSameCommand: true});
    for (const selected of [first, second, bob]) await selected.close();
    clearTimeout(deadline);
    emit({event: 'complete', phase: 'backend-browser', language: backend.language,
      originalCommandIds: [lostCommit.observed.commandId, lostRejection.observed.commandId]});
  }
  assert.deepEqual(failures, []);
  assert.ok(assets.every(value => value === config.frontend.client.digest));
  emit({schemaVersion: 'latent.stateful-reference.browser.v2', passed: true, scope: config.scope,
    transport: 'real-node-http', responseLoss: 'actual-terminal-reply-then-abort', requests,
    observedFrontendAssetDigest: config.frontend.client.digest, observations,
    backendSelectionRequiresConductorAttestation: true});
} finally {
  clearTimeout(deadline);
  for (const selected of contexts) await selected.close();
  await browser.close();
}
