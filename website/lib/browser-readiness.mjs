import assert from 'node:assert/strict';

// Docusaurus sets this attribute after the client hydrates the static document.
export async function waitForHydration(page) {
  await page.locator('html[data-has-hydrated="true"]').waitFor({state: 'attached', timeout: 15_000});
}

// The runtime and documentation commits may differ for published versions.
export async function checkLicense(page, commit) {
  const license = page.locator('[data-doc-version] a[data-runtime-license]');
  assert.equal(await license.getAttribute('href'),
    `https://github.com/KirilsTurkins/latent-service-fabric/blob/${commit}/LICENSE`);
}
