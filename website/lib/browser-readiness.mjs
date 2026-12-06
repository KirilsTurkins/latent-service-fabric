// Docusaurus sets this attribute after the client hydrates the static document.
export async function waitForHydration(page) {
  await page.locator('html[data-has-hydrated="true"]').waitFor({state: 'attached', timeout: 15_000});
}
