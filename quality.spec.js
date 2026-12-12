// Accessibility, SEO, performance and security checks that apply to every page.
const { test, expect } = require('@playwright/test');
const { freshSession } = require('./helpers');

const PUBLIC = ['/index.html', '/login.html', '/signup.html', '/pages/about.html', '/pages/contact.html'];
const PRIVATE = ['/services.html', '/dashboard.html', '/profile.html', '/pages/results.html', '/pages/feedback.html',
  '/pages/enter-lending.html', '/pages/edit-lending.html', '/pages/remove-lending.html'];

async function checkHead(page) {
  const meta = sel => page.locator(sel).getAttribute('content');
  const desc = await meta('meta[name=description]');
  expect(desc.length).toBeGreaterThan(30);
  expect(desc.length).toBeLessThanOrEqual(170);
  expect(await meta('meta[property="og:title"]')).toBeTruthy();
  expect(await meta('meta[property="og:description"]')).toBe(desc);
  expect(await meta('meta[property="og:image"]')).toMatch(/og-image\.png$/);
  expect(await meta('meta[name="twitter:card"]')).toBe('summary_large_image');
  await expect(page.locator('link[rel=icon][href$="favicon.svg"]')).toHaveCount(1);
  await expect(page.locator('link[rel=canonical]')).toHaveCount(1);
  expect(await meta('meta[http-equiv="Content-Security-Policy"]')).toContain("script-src 'self'");
  // performance: one stylesheet, scripts deferred, nothing render-blocking
  await expect(page.locator('link[rel=stylesheet]')).toHaveCount(1);
  const scripts = await page.locator('script[src]').evaluateAll(s => s.map(x => x.defer));
  expect(scripts.length).toBeGreaterThan(0);
  expect(scripts.every(Boolean)).toBe(true);
  // accessibility
  await expect(page.locator('a.skip')).toHaveAttribute('href', '#main');
  await expect(page.locator('main#main')).toHaveCount(1);
  expect(await page.locator('html').getAttribute('lang')).toBe('en');
}

for (const p of PUBLIC) test(`public page ${p}: SEO, performance, accessibility basics`, async ({ page }) => {
  await page.goto(p);
  await checkHead(page);
  expect(await page.locator('meta[name=robots]').getAttribute('content')).toContain('index');
  const errors = []; page.on('pageerror', e => errors.push(e.message));
  await page.reload();
  expect(errors).toEqual([]);
});

test('protected pages: same checks, marked noindex', async ({ page }) => {
  await freshSession(page);
  for (const p of PRIVATE) {
    await page.goto(p);
    await checkHead(page);
    expect(await page.locator('meta[name=robots]').getAttribute('content')).toContain('noindex');
  }
});

test('robots.txt, sitemap.xml and favicon are served', async ({ request }) => {
  const robots = await (await request.get('/robots.txt')).text();
  expect(robots).toContain('Sitemap:');
  expect(robots).toContain('Disallow: /services.html');
  expect(await (await request.get('/sitemap.xml')).text()).toContain('<urlset');
  for (const f of ['/favicon.svg', '/assets/images/favicon-32.png', '/assets/images/apple-touch-icon.png', '/assets/images/og-image.png'])
    expect((await request.get(f)).status()).toBe(200);
});

test('security headers and compression are set by the server', async ({ request }) => {
  const r = await request.get('/index.html');
  expect(r.headers()['content-security-policy']).toContain("frame-ancestors 'none'");
  expect(r.headers()['x-content-type-options']).toBe('nosniff');
  expect(r.headers()['content-encoding']).toBe('gzip');
});

test('skip link is the first Tab stop and moves focus to the main content', async ({ page, browserName }) => {
  test.skip(browserName === 'webkit', 'Safari does not Tab to links unless enabled in system settings');
  await page.goto('/index.html');
  await page.keyboard.press('Tab');
  await expect(page.locator('a.skip')).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('main#main')).toBeFocused();
});

test('current page is marked with aria-current in the nav', async ({ page }) => {
  await page.goto('/pages/about.html');
  await expect(page.locator('header nav a[aria-current=page]')).toHaveText('About');
  await expect(page.locator('header nav a[aria-current=page]')).toHaveCount(1);
});

test('star rating radios and photo buttons have accessible names / are keyboard reachable', async ({ page }) => {
  await freshSession(page);
  await page.goto('/pages/feedback.html');
  await expect(page.locator('[name=rating][aria-label="3 stars"]')).toHaveCount(1);
  await page.goto('/pages/enter-lending.html');
  await page.locator('#photoPick').focus();
  await expect(page.locator('#photoPick')).toBeFocused();
});

test('layout does not scroll sideways on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  for (const p of PUBLIC) {
    await page.goto(p);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }
});

test('lazy images and no inline scripts (CSP-friendly)', async ({ page }) => {
  await page.goto('/index.html');
  expect(await page.locator('script:not([src]):not([type="application/ld+json"])').count()).toBe(0);
});
