import assert from 'node:assert/strict';
import {expect} from '@playwright/test';
import {waitForHydration} from '../lib/browser-readiness.mjs';

const languages = {rust: 'Rust', typescript: 'TypeScript', go: 'Go', c: 'C', java: 'Java', csharp: 'C#/.NET'};
const tab = (section, language) => section.getByRole('tab', {name: languages[language], exact: true});
const selected = (section, language) => expect(tab(section, language)).toHaveAttribute('aria-selected', 'true');

// Start from a filtered link, including on the public deployment. Only inspect
// rendered documentation and copy code. No node credentials or SDK calls.
async function openGuide(page, base, task, slug, language, target) {
  const params = new URLSearchParams({topic: 'transactions-effects', language: languages[language]});
  const response = await page.goto(base + 'guides/?' + params, {waitUntil: 'domcontentloaded'});
  assert.equal(response.status(), 200);
  await waitForHydration(page);
  await expect(page.locator('#guide-language')).toHaveValue(languages[language]);
  const link = page.locator(`[data-guide="${task}"] a[href*="/${slug}/"]`);
  const url = new URL(`docs/learn/${slug}/?lsf-${target}-language=${language}`, base);
  await expect(link).toHaveAttribute('href', url.pathname + url.search);
  await link.click();
  await page.waitForURL(url.href);
  await page.locator('[data-doc-version="development"]').waitFor();
}

function region(page, id, name) {
  return page.locator(`[data-example="${id}"][data-example-region="${name}"][data-document-version="development"]`);
}

async function checkSource(page, id, name, key, revision, bundle) {
  const block = region(page, id, name);
  await selected(block, key);
  const control = tab(block, key);
  const panel = block.getByRole('tabpanel');
  await expect(panel.locator(`[data-example-language="${key}"]`)).toBeVisible();
  assert.equal(await control.getAttribute('aria-controls'), await panel.getAttribute('id'));
  assert.equal(await panel.getAttribute('aria-labelledby'), await control.getAttribute('id'));
  const link = panel.getByRole('link', {name: `View complete ${languages[key]} source`, exact: true});
  if (revision) assert.ok((await link.getAttribute('href')).includes(`/blob/${revision}/`));
  if (bundle) {
    const expected = bundle.examples.find(item => item.id === id).regions.find(item => item.id === name)
      .variants.find(variant => variant.language === key);
    if (expected.source.url) await expect(link).toHaveAttribute('href', expected.source.url);
    await panel.getByRole('button', {name: `Copy ${languages[key]} snippet`, exact: true}).click();
    await panel.getByText(languages[key] + ' snippet copied.', {exact: true}).waitFor();
    assert.equal(await page.evaluate(() => window.__lsfCopiedText), expected.snippet.code);
    return expected.snippet.code;
  }
}

export async function transactionGuides(page, base, revision, bundle) {
  await openGuide(page, base, 'transactional-guest', 'create-a-stateful-capsule', 'java', 'guest');
  const aggregate = region(page, 'guest/transactional-aggregate', 'capsule');
  await selected(aggregate, 'java');
  const keys = Object.keys(languages);
  for (const key of keys) {
    await tab(aggregate, key).click();
    const snippet = await checkSource(page, 'guest/transactional-aggregate', 'capsule', key, revision, bundle);
    // Exercise the rendered table as a reader would. An unescaped logical OR
    // splits a Markdown row and silently truncates the replacement code.
    const row = page.getByRole('table').filter({has: page.getByRole('columnheader', {name: 'Replace with'})})
      .getByRole('row').filter({has: page.getByRole('cell', {name: languages[key], exact: true})});
    const cells = row.getByRole('cell');
    await expect(cells).toHaveCount(4);
    const [, file, guard, edit] = await cells.allTextContents();
    assert.ok(file.startsWith('app/src/'));
    assert.ok(guard.length && edit.startsWith(guard + ' || '));
    assert.match(edit, /[dD]elta(?:\(\))? ===? 0$/);
    if (snippet) assert.ok(snippet.includes(guard));
  }
  await openGuide(page, base, 'transaction-client', 'install-a-transaction-client', 'csharp', 'client');
  await selected(page.locator('article'), 'csharp');
  await openGuide(page, base, 'transaction-client', 'call-a-stateful-capsule', 'c', 'client');
  const edit = region(page, 'client/order-draft-edit', 'edit-order-draft');
  const build = page.locator('article .lsf-example-languages').first();
  await selected(edit, 'c');
  for (const key of keys) {
    await tab(edit, key).click();
    await selected(build, key);
    await checkSource(page, 'client/order-draft-edit', 'edit-order-draft', key, revision, bundle);
  }
  await openGuide(page, base, 'transaction-client', 'recover-a-draft', 'go', 'client');
  const client = 'client/order-draft-recovery';
  const guest = region(page, 'guest/order-draft', 'order-draft');
  const recovery = region(page, client, 'recover-order-draft');
  const query = region(page, client, 'query-order-draft');
  await selected(recovery, 'go');
  await selected(query, 'go');
  for (const [index, key] of keys.entries()) {
    const external = keys[(index + 1) % keys.length];
    await tab(guest, key).click();
    await tab(index % 2 ? query : recovery, external).click();
    await checkSource(page, 'guest/order-draft', 'order-draft', key, revision, bundle);
    await checkSource(page, client, 'recover-order-draft', external, revision, bundle);
    await checkSource(page, client, 'query-order-draft', external, revision, bundle);
  }
  const params = new URL(page.url()).searchParams;
  assert.equal(params.get('lsf-guest-language'), 'csharp');
  assert.equal(params.get('lsf-client-language'), 'rust');
  assert.equal((await page.reload({waitUntil: 'domcontentloaded'})).status(), 200);
  await waitForHydration(page);
  await selected(guest, 'csharp');
  await selected(recovery, 'rust');
  await selected(query, 'rust');
  return {guestLanguages: keys.length, clientLanguages: keys.length, editorMatchesBuildTab: true, sharedQueryAndRecovery: true, separateTargetsAfterReload: true};
}
