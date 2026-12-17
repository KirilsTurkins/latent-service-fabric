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

function region(page, id, name, version = 'development') {
  return page.locator(`[data-example="${id}"][data-example-region="${name}"][data-document-version="${version}"]`);
}

async function checkSource(page, id, name, key, revision, bundle, version) {
  const block = region(page, id, name, version);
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

async function command(page, target, key, fragments, copy = false) {
  const commands = page.locator(`[data-command-target="${target}"]:visible`);
  await expect(commands).toHaveCount(fragments.length);
  const language = key === 'csharp' ? 'dotnet' : key;
  for (const [index, fragment] of fragments.entries()) {
    const block = commands.nth(index);
    const picker = block.getByRole('combobox', {name: target === 'guest' ? 'Guest language' : 'Client language'});
    await expect(picker).toHaveValue(key);
    const argument = fragment.replace('{language}', language);
    await expect(block.locator('pre code')).toContainText(argument);
    if (copy) {
      await block.hover();
      await block.getByRole('button', {name: 'Copy code to clipboard'}).click();
      await expect.poll(() => page.evaluate(() => window.__lsfCopiedText)).toContain(argument);
    }
  }
}

async function setupCommands(page, aggregate, base, copy) {
  const guest = page.locator('[data-command-target="guest"]:visible').first();
  await page.getByRole('tab', {name: 'Windows and WSL2', exact: true}).click();
  await command(page, 'guest', 'csharp', ['-Language dotnet -Workspace test-stateful'], copy);
  await page.getByRole('tab', {name: 'SSH', exact: true}).click();
  await guest.getByRole('combobox').selectOption('go');
  await selected(aggregate, 'go');
  await command(page, 'guest', 'go',
    ['"$WorkspaceScript" go test-stateful', '-Language go -Workspace test-stateful'], copy);
  await page.getByRole('tab', {name: 'Linux', exact: true}).click();
  await expect(guest.getByRole('combobox')).toHaveValue('go');
  for (const [slug, parts] of [
    ['start/developer-setup', ['--backend linux --language dotnet', '--backend wsl2 --language dotnet']],
    ['development/windows-developer-workflow', ['--reopen dotnet test-stateful', '-Language dotnet -Workspace test-stateful']],
  ]) {
    const url = new URL(`docs/${slug}/?lsf-guest-language=csharp`, base);
    const response = await page.goto(url.href, {waitUntil: 'domcontentloaded'});
    assert.equal(response.status(), 200);
    await waitForHydration(page);
    await command(page, 'guest', 'csharp', parts, copy);
  }
}

// Released guides must keep the original snapshot's code and language choices.
export async function releasedTransactions(page, base, snapshot) {
  const {version, exampleSource} = snapshot.manifest;
  const root = new URL(`docs/${version}/`, base);
  const query = '?lsf-guest-language=java&lsf-client-language=go';
  for (const [slug, id, name, language] of [
    ['create-a-stateful-capsule', 'guest/transactional-aggregate', 'capsule', 'java'],
    ['recover-a-draft', 'client/order-draft-recovery', 'recover-order-draft', 'go'],
  ]) {
    const response = await page.goto(new URL(`learn/${slug}/${query}`, root).href, {waitUntil: 'domcontentloaded'});
    assert.equal(response.status(), 200);
    await waitForHydration(page);
    const block = region(page, id, name, version);
    await selected(block, language);
    if (language === 'java') {
      const setup = page.getByRole('link', {name: 'signed release toolkit', exact: true});
      await expect(setup).toHaveAttribute('href', root.pathname + 'how-to/verify-candidate/' + query + '#download-a-release-with-a-signed-toolkit');
    }
    for (const key of Object.keys(languages)) {
      await tab(block, key).click();
      await checkSource(page, id, name, key, exampleSource, undefined, version);
    }
  }
  return {version, source: exampleSource, guestLanguages: 6, clientLanguages: 6};
}
async function operatorSections(page, base) {
  const targets = [
    ['native-counter', 'installation', 'check-a-native-counter-after-installation'],
    ['transaction-inbox', 'operations/transaction-recovery', 'recover-an-original-inbox-delivery'],
    ['transaction-store', 'operations/transaction-recovery', 'stage-and-review-an-older-history-restore'],
  ];
  for (const [task, route, anchor] of targets) {
    const response = await page.goto(base + 'guides/?topic=transactions-effects&audience=operator', {waitUntil: 'domcontentloaded'});
    assert.equal(response.status(), 200);
    await waitForHydration(page);
    await expect(page.locator('#guide-audience')).toHaveValue('operator');
    const link = page.locator(`[data-guide="${task}"] a[href$="#${anchor}"]`);
    const url = new URL(`docs/${route}/#${anchor}`, base);
    await expect(link).toHaveAttribute('href', url.pathname + url.hash);
    await link.click();
    await page.waitForURL(url.href);
    await expect(page.locator('article #' + anchor)).toBeVisible();
  }
  return targets.length;
}

export async function transactionGuides(page, base, revision, bundle) {
  const operatorLinks = await operatorSections(page, base);
  await openGuide(page, base, 'transactional-guest', 'create-a-stateful-capsule', 'java', 'guest');
  const aggregate = region(page, 'guest/transactional-aggregate', 'capsule');
  await selected(aggregate, 'java');
  await page.getByRole('tab', {name: 'Linux', exact: true}).click();
  await command(page, 'guest', 'java', ['"$WorkspaceScript" java test-stateful']);
  const viewport = page.viewportSize();
  await page.setViewportSize({width: 390, height: 844});
  const hosts = page.locator('.lsf-setup-hosts').getByRole('tab');
  await expect(hosts).toHaveCount(4);
  const visible = await hosts.evaluateAll(tabs => tabs.every(button => {
    const box = button.getBoundingClientRect();
    return box.width > 0 && box.left >= 0 && box.right <= innerWidth + 1;
  }));
  assert.ok(visible, 'Every setup host must fit the mobile viewport');
  await page.setViewportSize(viewport);
  const download = page.getByRole('link', {name: 'Download a transaction candidate', exact: true});
  const requested = new URL('docs/start/developer-setup/?lsf-guest-language=java#download-development-candidates', base);
  await expect(download).toHaveAttribute('href', requested.pathname + requested.search + requested.hash);
  await download.click();
  await page.waitForURL(requested.href);
  await command(page, 'guest', 'java', ['--backend linux --language java', '--backend wsl2 --language java']);
  await page.getByRole('combobox', {name: 'Linux backend'}).selectOption('ssh');
  await command(page, 'guest', 'java', ['--backend ssh --language java', '--backend ssh --language java'], Boolean(bundle));
  await page.goBack();
  await waitForHydration(page);
  await expect(page.getByRole('tab', {name: 'SSH', exact: true})).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('tab', {name: 'Devcontainer', exact: true}).click();
  await download.click();
  await page.waitForURL(requested.href);
  await command(page, 'guest', 'java', ['--backend linux --language java', '--backend devcontainer --language java'], Boolean(bundle));
  await page.getByRole('combobox', {name: 'Windows backend'}).selectOption('windows');
  await command(page, 'guest', 'java', ['--backend linux --language java', '--backend wsl2 --language java']);
  await page.goBack();
  await waitForHydration(page);
  await expect(page.getByRole('tab', {name: 'Windows and WSL2', exact: true})).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('tab', {name: 'Linux', exact: true}).click();
  await selected(aggregate, 'java');
  const keys = Object.keys(languages);
  for (const key of keys) {
    await tab(aggregate, key).click();
    const snippet = await checkSource(page, 'guest/transactional-aggregate', 'capsule', key, revision, bundle);
    await command(page, 'guest', key, ['"$WorkspaceScript" {language} test-stateful'], Boolean(bundle));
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
  await setupCommands(page, aggregate, base, Boolean(bundle));
  await openGuide(page, base, 'transaction-client', 'install-a-transaction-client', 'csharp', 'client');
  await selected(page.locator('article'), 'csharp');
  await command(page, 'client', 'csharp', ['Language=dotnet']);
  for (const key of keys) {
    await page.getByRole('combobox', {name: 'Client language'}).selectOption(key);
    await selected(page.locator('article'), key);
    await command(page, 'client', key, ['Language={language}'], Boolean(bundle));
  }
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
  return {operatorLinks, guestLanguages: keys.length, clientLanguages: keys.length,
    guestSetupMatchesSource: true, clientSetupMatchesBuild: true, downloadKeepsLanguage: true,
    mobileSetupHosts: 4, downloadBackends: 4, editorMatchesBuildTab: true, sharedQueryAndRecovery: true, separateTargetsAfterReload: true};
}
