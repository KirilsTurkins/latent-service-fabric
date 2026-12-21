import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import AxeBuilder from '@axe-core/playwright';
import {chromium} from '@playwright/test';
import {serveBuiltSite, validateBuiltInputs} from '../lib/built-site.mjs';
import {validateSearch} from '../lib/search-build.mjs';
import {generatedDirectory} from '../lib/prepare.mjs';
import {repositoryRoot, websiteRoot} from '../lib/repository.mjs';

// A channel index can approach 8 MiB. Give its first parse a finite, separate
// allowance under shared-runner load without changing the result assertion.
const DEVELOPMENT_SEARCH_TIMEOUT_MS = 30_000;
const SEARCH_DIAGNOSTIC_TIMEOUT_MS = 2_000;
const MAX_SEARCH_REQUESTS = 4;

function watchSearchRequests(page) {
  const observation = {requests: [], additionalRequests: false};
  const watched = new WeakMap();
  page.on('request', request => {
    if (!/\/search-index(?:-[0-9][a-zA-Z0-9._-]{0,79})?\.json$/.test(new URL(request.url()).pathname)) return;
    if (observation.requests.length === MAX_SEARCH_REQUESTS) { observation.additionalRequests = true; return; }
    const entry = {name: new URL(request.url()).pathname.split('/').at(-1), state: 'pending', status: null, durationMs: null, started: Date.now()};
    observation.requests.push(entry);
    watched.set(request, entry);
  });
  page.on('response', response => { const entry = watched.get(response.request()); if (entry) entry.status = response.status(); });
  page.on('requestfinished', request => {
    const entry = watched.get(request);
    if (entry) { entry.state = 'finished'; entry.durationMs = Date.now() - entry.started; }
  });
  page.on('requestfailed', request => {
    const entry = watched.get(request);
    if (entry) { entry.state = 'failed'; entry.durationMs = Date.now() - entry.started; entry.error = (request.failure()?.errorText ?? '').slice(0, 128); }
  });
  return observation;
}

async function waitForDevelopmentSearch(page, observation, errors) {
  try {
    await page.getByRole('status').getByText(/results? in development\./).waitFor({timeout: DEVELOPMENT_SEARCH_TIMEOUT_MS});
  } catch (error) {
    let timer;
    const state = await Promise.race([
      page.evaluate(() => ({
        path: location.pathname + location.search,
        input: document.querySelector('#documentation-query')?.value?.slice(0, 128) ?? null,
        status: document.querySelector('[role="status"]')?.textContent?.slice(0, 512) ?? null,
      })).catch(failure => ({captureError: String(failure).slice(0, 256)})),
      new Promise(resolve => { timer = setTimeout(() => resolve({captureError: 'page state timed out'}), SEARCH_DIAGNOSTIC_TIMEOUT_MS); }),
    ]);
    clearTimeout(timer);
    const requests = observation.requests.map(({started, ...request}) => ({...request, elapsedMs: Date.now() - started}));
    console.error('Development search wait failed:', JSON.stringify({state, requests,
      additionalRequests: observation.additionalRequests, browserErrors: errors.slice(-4).map(value => value.slice(0, 256))}));
    throw error;
  }
}

const output = generatedDirectory('.generated/discovery-review');
let results;
const browser = await chromium.launch({headless: true, timeout: 15000});
try {
  // The two builds have separate servers, browser contexts and evidence paths.
  // Wait for cleanup in both contexts even if the other one fails.
  const checks = await Promise.allSettled(['project', 'root'].map(async variant => {
    const directory = path.join(websiteRoot, 'build', variant);
    const {manifest} = validateBuiltInputs(directory);
    const searchIndex = validateSearch(directory, manifest);
    const server = await serveBuiltSite(directory, manifest.baseUrl);
    const context = await browser.newContext({viewport: {width: 1280, height: 900}, reducedMotion: 'reduce'});
    const errors = [];
    const accessibility = [];
    try {
      await context.route('**/*', route => {
        if (new URL(route.request().url()).origin !== server.origin) { errors.push('Unexpected external request'); return route.abort(); }
        return route.continue();
      });
      const page = await context.newPage();
      const searchObservation = watchSearchRequests(page);
      page.setDefaultTimeout(15000);
      page.on('pageerror', error => errors.push(error.message));
      page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
      async function audit(name) {
        const result = await new AxeBuilder({page}).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
        const serious = result.violations.filter(item => ['serious', 'critical'].includes(item.impact));
        assert.deepEqual(serious.map(item => ({id: item.id, impact: item.impact, nodes: item.nodes.map(node => node.target)})), [], `Accessibility: ${name}`);
        accessibility.push({name, serious: 0, other: result.violations.map(item => item.id)});
      }
      const prefix = server.origin + manifest.baseUrl;
      const setupDownloads = [];
      for (const slug of ['start/developer-setup', 'start/development-workspace', 'start/first-node',
        ...['rust', 'c', 'typescript', 'go', 'java', 'dotnet'].map(language => `component-development/${language}-authoring`)]) {
        await page.goto(`${prefix}docs/${slug}/`, {waitUntil: 'networkidle'});
        const document = fs.readFileSync(path.join(repositoryRoot, 'docs', `${slug}.md`), 'utf8');
        const scripts = [...document.matchAll(/<!-- lsf-download: ([a-z0-9-]+\.(?:ps1|sh|py)) -->\s*\n```[^\n]*\n([\s\S]*?)^```/gm)];
        assert.ok(scripts.length > 0, slug);
        for (const [, filename, source] of scripts) {
          const block = page.locator(`[data-setup-script="${filename}"]`);
          assert.equal(await block.locator('details').getAttribute('open'), null);
          const received = page.waitForEvent('download');
          await block.getByRole('button', {name: `Download ${filename}`, exact: true}).click();
          const download = await received;
          assert.equal(download.suggestedFilename(), filename);
          assert.equal(await download.failure(), null);
          assert.equal(fs.readFileSync(await download.path(), 'utf8'), source);
          await block.locator('summary').click();
          assert.equal(await block.locator('details').getAttribute('open'), '');
          setupDownloads.push(filename);
        }
        await page.setViewportSize({width: 390, height: 844});
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), slug);
        await audit(`${slug}-downloads-mobile`);
        await page.setViewportSize({width: 1280, height: 900});
      }
      await page.goto(prefix, {waitUntil: 'networkidle'});
      await audit('home-light');
      await page.locator('main').getByRole('link', {name: 'Start', exact: true}).click();
      await page.waitForURL(`${prefix}docs/start/`);
      await page.locator('main').getByRole('link', {name: 'Run your first node', exact: true}).click();
      await page.waitForURL(`${prefix}docs/start/first-node/`);
      await page.locator('[data-doc-version="development"]').waitFor();
      assert.equal((await page.reload({waitUntil: 'networkidle'})).status(), 200);
      await audit('first-guide');
      const search = page.getByRole('link', {name: 'Search documentation', exact: true});
      await search.focus();
      await page.keyboard.press('Enter');
      await page.waitForURL(url => url.pathname.endsWith('/search/'));
      await page.getByLabel('Search terms', {exact: true}).fill('publication');
      await page.getByRole('button', {name: 'Search', exact: true}).click();
      await waitForDevelopmentSearch(page, searchObservation, errors);
      assert.equal(new URL(page.url()).searchParams.get('q'), 'publication');
      const downloaded = () => [...new Set(searchObservation.requests.map(item => item.name))];
      assert.deepEqual(downloaded(), ['search-index.json']);
      // Exercise the oldest retained release even when the rolling window changes.
      const oldest = manifest.versions.at(-1)?.version;
      assert.ok(oldest, 'A versioned search needs at least one retained release');
      await page.getByLabel('Documentation version', {exact: true}).selectOption(oldest);
      await page.getByRole('status').getByText(new RegExp(`results? in ${RegExp.escape(oldest)}[.]`)).waitFor();
      assert.ok(await page.locator('[data-search-version]').count() > 0);
      assert.deepEqual(await page.locator('[data-search-version]').evaluateAll(nodes => [...new Set(nodes.map(node => node.dataset.searchVersion))]), [oldest]);
      assert.deepEqual(downloaded(), ['search-index.json', `search-index-${oldest}.json`]);
      await audit('released-search');
      await page.locator('.lsf-search-results a').first().click();
      await page.locator(`[data-doc-version="${oldest}"]`).waitFor();
      assert.equal((await page.reload({waitUntil: 'networkidle'})).status(), 200);
      const searchHref = await page.getByRole('link', {name: 'Search documentation', exact: true}).getAttribute('href');
      assert.equal(new URL(searchHref, page.url()).searchParams.get('version'), oldest);
      await page.getByRole('link', {name: 'Search documentation', exact: true}).click();
      await page.getByLabel('Search terms', {exact: true}).fill('zzzzmissingtermzzzz');
      await page.getByRole('button', {name: 'Search', exact: true}).click();
      await page.getByRole('status').getByText(`No results in ${oldest}.`).waitFor();
      await page.goto(`${prefix}search/?q=publication&version=not-published`, {waitUntil: 'networkidle'});
      await page.getByRole('status').getByText(/not published/).waitFor();
      assert.equal(await page.locator('[data-search-version]').count(), 0);
      await page.goto(`${prefix}guides/`, {waitUntil: 'networkidle'});
      assert.equal(await page.locator('[data-guide="client-go"] h2').innerText(), 'Connect to a node from Go');
      assert.match(await page.locator('[data-guide="later-phase-boundary"] h2').innerText(), /single-node transactions/);
      await page.getByLabel('SDK language', {exact: true}).selectOption('Go');
      assert.deepEqual((await page.locator('[data-guide]').evaluateAll(nodes => nodes.map(node => node.dataset.guide))).sort(),
        ['adopt-project', 'application-delivery', 'application-libraries', 'author-capsule', 'client-go',
          'counter', 'create-application', 'libraries-go', 'order-draft', 'packaged-resources', 'quote-orders',
          'restore-offline', 'transaction-client', 'transaction-recovery', 'transactional-guest']);
      await page.getByLabel('Topic', {exact: true}).selectOption('angular-browser');
      await page.getByRole('status').getByText(/No tasks match/).waitFor();
      await page.getByRole('link', {name: 'Clear filters', exact: true}).click();
      await page.getByRole('status').getByText(/66 tasks/).waitFor();
      await page.getByLabel('Topic', {exact: true}).selectOption('static-web-delivery');
      await page.locator('[data-guide="deliver-website"]').getByRole('link', {name: 'Deliver a website', exact: true}).click();
      await page.waitForURL(`${prefix}docs/how-to/deliver-a-website/`);
      assert.equal((await page.reload({waitUntil: 'networkidle'})).status(), 200);
      await page.goto(`${prefix}guides/?topic=container-operations`, {waitUntil: 'networkidle'});
      await page.locator('[data-guide="container-node"]').getByRole('link', {name: 'Run a node in a Linux container', exact: true}).click();
      await page.waitForURL(`${prefix}docs/operations/container-runtime/`);
      await page.goto(`${prefix}guides/`, {waitUntil: 'networkidle'});
      await page.getByLabel('Topic', {exact: true}).selectOption('application-inputs');
      await page.getByLabel('SDK language', {exact: true}).selectOption('C#/.NET');
      await page.locator('[data-guide="libraries-dotnet"]').getByRole('link').click();
      await page.waitForURL(`${prefix}docs/component-development/dotnet-dependencies/`);
      await page.goto(`${prefix}guides/?topic=transactions-effects`, {waitUntil: 'networkidle'});
      await page.locator('[data-guide="transaction-recovery"]').getByRole('link').click();
      await page.waitForURL(`${prefix}docs/operations/transaction-recovery/`);
      for (const slug of ['start/development-changes', 'how-to/add-application-libraries',
        'how-to/inspect-a-composition', 'operations/transaction-recovery', 'operations/run-stateful-order-draft',
        'learn/create-a-stateful-capsule', 'learn/install-a-transaction-client', 'learn/call-a-stateful-capsule', 'learn/recover-a-draft']) {
        await page.goto(`${prefix}docs/${slug}/`, {waitUntil: 'networkidle'});
        assert.equal((await page.reload({waitUntil: 'networkidle'})).status(), 200);
        await audit(`${slug}-desktop`);
        await page.setViewportSize({width: 390, height: 844});
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), slug);
        await audit(`${slug}-mobile`);
        await page.screenshot({path: path.join(output, `${variant}-${slug.replaceAll('/', '-')}-mobile.png`), fullPage: true});
        await page.setViewportSize({width: 1280, height: 900});
      }
      await page.goto(`${prefix}guides/`, {waitUntil: 'networkidle'});
      await audit('catalogue-light');
      const toggle = page.getByRole('button', {name: /Switch between dark and light mode/});
      for (let attempt = 0; attempt < 3 && await page.locator('html').getAttribute('data-theme') !== 'dark'; attempt++) await toggle.click();
      assert.equal(await page.locator('html').getAttribute('data-theme'), 'dark');
      await audit('catalogue-dark');
      await page.setViewportSize({width: 390, height: 844});
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      await audit('catalogue-mobile');
      await page.screenshot({path: path.join(output, `${variant}-catalogue-mobile.png`), fullPage: true});
      await page.setViewportSize({width: 640, height: 900});
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      assert.equal(await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches), true);
      await page.setViewportSize({width: 1280, height: 900});
      await page.goto(`${prefix}docs/start/`, {waitUntil: 'networkidle'});
      await page.locator('main').getByRole('link', {name: 'Application development', exact: true}).click();
      await page.waitForURL(`${prefix}docs/start/application-development/`);
      const start = page.locator('main');
      await start.getByRole('tab', {name: 'Windows', exact: true}).click();
      await start.locator('pre:visible').filter({hasText: 'lsf-requirements.txt'}).first().waitFor();
      await start.getByRole('tab', {name: 'Ubuntu', exact: true}).click();
      await start.getByRole('tab', {name: 'C#/.NET', exact: true}).click();
      await start.locator('pre:visible').filter({hasText: 'lsf new hello --lang dotnet'}).waitFor();
      await start.locator('a[href*="/docs/learn/application-recipes/"]').first().click();
      await page.locator('main pre:visible').filter({hasText: 'lsf new quotes --lang dotnet'}).waitFor();
      await page.locator('main pre:visible').filter({hasText: 'public static Result<uint, string> Quote'}).waitFor();
      await page.goto(`${prefix}docs/start/application-development/`, {waitUntil: 'networkidle'});
      await audit('application-choices');
      const applicationPages = [
        ['learn/application-recipes', 'Build a quotation service'],
        ['start/development-workspace', 'Set up your development workspace'],
        ['component-development/creating-a-capsule', 'Creating a capsule'],
        ['learn/deliver-and-recover-a-capsule', 'Edit, deploy and recover a capsule'],
        ['how-to/developer-commands', 'Developer commands'],
      ];
      for (const [slug, title] of applicationPages) {
        await page.goto(`${prefix}docs/start/application-development/`, {waitUntil: 'networkidle'});
        await page.locator(`main a[href*="/docs/${slug}/"]`).first().click();
        await page.waitForURL(url => url.pathname === new URL(`${prefix}docs/${slug}/`).pathname);
        assert.equal((await page.reload({waitUntil: 'networkidle'})).status(), 200);
        await page.getByRole('heading', {level: 1, name: title, exact: true}).waitFor();
        await audit(`${slug}-desktop`);
        await page.setViewportSize({width: 390, height: 844});
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), slug);
        await audit(`${slug}-mobile`);
        if (slug === 'how-to/developer-commands') {
          const tables = page.locator('main table');
          for (let i = 0; i < await tables.count(); i++) {
            const table = tables.nth(i);
            if (await table.evaluate(node => node.scrollWidth > node.clientWidth + 1)) {
              assert.equal(await table.getAttribute('tabindex'), '0');
              await table.focus();
              await page.keyboard.press('ArrowRight');
              await page.waitForFunction(node => node.scrollLeft > 0, await table.elementHandle());
            }
          }
        }
        await page.screenshot({path: path.join(output, `${variant}-${slug.replaceAll('/', '-')}-mobile.png`), fullPage: true});
        await page.setViewportSize({width: 1280, height: 900});
      }
      await page.goto(`${prefix}docs/component-development/creating-a-capsule/`, {waitUntil: 'networkidle'});
      await page.goto(`${prefix}docs/component-development/transactional-authoring/`, {waitUntil: 'networkidle'});
      const learnAuthoring = page.locator('.theme-doc-sidebar-menu a[href*="-authoring/"]');
      assert.deepEqual(await learnAuthoring.evaluateAll(nodes => nodes.map(node => new URL(node.href).pathname)),
        [new URL(`${prefix}docs/component-development/transactional-authoring/`).pathname]);
      await page.goto(`${prefix}docs/component-development/creating-a-capsule/`, {waitUntil: 'networkidle'});
      const greeting = page.locator('[data-example="guest/tutorial-greeting"]');
      assert.equal(await greeting.getByRole('tab').count(), 6);
      await greeting.getByRole('tab', {name: 'Go', exact: true}).click();
      for (const name of ['greeting', 'word-count', 'shipping']) {
        const example = page.locator(`[data-example="guest/tutorial-${name}"]`);
        await example.locator('[role="tabpanel"]:visible [data-example-language="go"]').waitFor();
      }
      await page.reload({waitUntil: 'networkidle'});
      await greeting.locator('[role="tabpanel"]:visible [data-example-language="go"]').waitFor();
      await page.goto(`${prefix}docs/component-development/go-authoring/`, {waitUntil: 'networkidle'});
      await page.locator('.theme-doc-sidebar-menu').getByText('Capsule language profiles', {exact: true}).waitFor();
      assert.equal(await page.locator('.theme-doc-sidebar-menu a[href*="-authoring/"]').count(), 6);
      await page.goto(`${prefix}docs/component-development/creating-a-capsule/`, {waitUntil: 'networkidle'});
      const original = new URL(page.url()).pathname;
      const next = page.locator('.pagination-nav__link--next');
      await next.click();
      await page.waitForURL(url => url.pathname !== original);
      await page.locator('.pagination-nav__link--prev').click();
      await page.waitForURL(url => url.pathname === original);
      assert.deepEqual(errors, []);
      return {variant, sourceRevision: manifest.revision, search: searchIndex,
        firstGuide: true, selectedVersionSearch: true, queryUrl: true, noResults: true, missingVersion: true,
        filteredCatalogue: true, previousNext: true, directReload: true, keyboardSearch: true,
        applicationGuides: applicationPages.map(([slug]) => slug),
        setupDownloads,
        mobileWidth: 390, reflowWidth: 640, reducedMotion: true, externalRequests: 0, browserErrors: 0, accessibility};
    } finally {
      await context.unrouteAll({behavior: 'wait'});
      await context.close();
      await server.close();
    }
  }));
  results = checks.map(check => {
    if (check.status === 'rejected') throw check.reason;
    return check.value;
  });
} finally { await browser.close(); }
fs.writeFileSync(path.join(output, 'evidence.json'), JSON.stringify({schema: 1, browser: browser.version(), results}, null, 2) + '\n');
console.log(JSON.stringify(results));
