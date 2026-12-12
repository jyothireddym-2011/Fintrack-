const { test, expect } = require('@playwright/test');
const { newUser, signup, login, freshSession } = require('./helpers');

test.describe('signup', () => {
  test('empty submit shows an error next to every field, linked with aria', async ({ page }) => {
    await page.goto('/signup.html');
    await page.click('#signupForm button.btn');
    for (const n of ['first', 'last', 'email', 'phone', 'password']) {
      const input = page.locator(`#signupForm [name=${n}]`);
      await expect(input).toHaveAttribute('aria-invalid', 'true');
      const id = await input.getAttribute('aria-describedby');
      await expect(page.locator('#' + id)).toHaveClass(/err/);
      await expect(page.locator('#' + id)).not.toBeEmpty();
    }
    await expect(page.locator('#signupForm [name=first]')).toBeFocused();
    await expect(page.locator('#signupForm .msg')).toContainText('highlighted');
  });

  test('typing in a field clears just its error', async ({ page }) => {
    await page.goto('/signup.html');
    await page.click('#signupForm button.btn');
    await page.fill('[name=first]', 'Asha');
    await expect(page.locator('#signupForm [name=first]')).not.toHaveAttribute('aria-invalid', 'true');
    await expect(page.locator('#signupForm [name=last]')).toHaveAttribute('aria-invalid', 'true');
  });

  test('bad email and mismatched passwords are explained', async ({ page }) => {
    await page.goto('/signup.html');
    await page.fill('[name=email]', 'not-an-email');
    await page.fill('[name=password]', 'abcdefgh');
    await page.fill('[name=confirm]', 'different');
    await page.click('#signupForm button.btn');
    await expect(page.locator('#signupForm-email-err')).toContainText('valid email');
    await expect(page.locator('#signupForm-confirm-err')).toContainText('do not match');
  });

  test('a non-gmail address is accepted', async ({ page }) => {
    await signup(page, newUser());   // example.org
    await expect(page).toHaveURL(/login\.html$/);
  });

  test('duplicate email is refused by the server', async ({ page }) => {
    const u = newUser();
    await signup(page, u);
    await page.goto('/signup.html');
    for (const k of ['first', 'last', 'email', 'phone', 'password']) await page.fill(`[name=${k}]`, u[k]);
    await page.fill('[name=confirm]', u.password);
    await page.click('#signupForm button.btn');
    await expect(page.locator('#signupForm .msg')).toContainText('already exists');
  });
});

test.describe('login and session', () => {
  test('validation errors appear inline', async ({ page }) => {
    await page.goto('/login.html');
    await page.click('#loginForm button.btn');
    await expect(page.locator('#loginForm-email-err')).toBeVisible();
    await expect(page.locator('#loginForm-password-err')).toBeVisible();
  });

  test('wrong password gives a generic message and stays on login', async ({ page }) => {
    const u = newUser();
    await signup(page, u);
    await page.fill('[name=email]', u.email);
    await page.fill('[name=password]', 'wrong-password');
    await page.click('#loginForm button.btn');
    await expect(page.locator('#loginForm .msg')).toContainText('Incorrect email or password');
    await expect(page).toHaveURL(/login\.html$/);
  });

  test('an unknown e-mail gets the same generic message (no account enumeration)', async ({ page }) => {
    await page.goto('/login.html');
    await page.fill('[name=email]', `nobody.${Date.now()}@example.org`);
    await page.fill('[name=password]', 'whatever123');
    await page.click('#loginForm button.btn');
    await expect(page.locator('#loginForm .msg')).toContainText('Incorrect email or password');
  });

  test('forgot password page: asks for the e-mail first, then the code', async ({ page }) => {
    await page.goto('/login.html');
    await page.click('text=Forgot password?');
    await expect(page.locator('#forgotForm')).toBeVisible();
    await expect(page.locator('#otpForm')).toBeHidden();
    await page.fill('#forgotForm [name=email]', 'not-an-email');
    await page.click('#forgotForm button.btn');
    await expect(page.locator('#forgotForm-email-err')).toBeVisible();
  });

  test('successful login lands on services; the cookie is HttpOnly and no token is exposed to scripts', async ({ page, context }) => {
    await freshSession(page);
    const cookie = (await context.cookies()).find(c => c.name === 'sid');
    expect(cookie.httpOnly).toBe(true);
    expect(cookie.sameSite).toBe('Strict');
    expect(await page.evaluate(() => document.cookie)).not.toContain('sid');
    expect(await page.evaluate(() => JSON.stringify([{ ...sessionStorage }, { ...localStorage }]))).not.toMatch(/sid|token/i);
  });

  test('protected pages redirect to login without a session (enforced by the server)', async ({ page }) => {
    for (const p of ['/services.html', '/dashboard.html', '/profile.html', '/pages/results.html', '/pages/enter-lending.html']) {
      await page.goto(p);
      await expect(page).toHaveURL(/login\.html$/);
    }
  });

  test('API refuses anonymous calls', async ({ request }) => {
    for (const p of ['/api/me', '/api/lendings', '/api/results']) expect((await request.get(p)).status()).toBe(401);
  });

  test('logout ends the session on the server', async ({ page }) => {
    await freshSession(page);
    await page.click('#logout');
    await expect(page).toHaveURL(/login\.html$/);
    await page.goto('/dashboard.html');
    await expect(page).toHaveURL(/login\.html$/);
  });

  test('dashboard and profile show the logged-in user', async ({ page }) => {
    const u = await freshSession(page);
    await page.goto('/profile.html');
    await expect(page.locator('#profileEmail')).toHaveText(u.email);
    await expect(page.locator('#profileName')).toHaveText('Asha Rao');
  });

  test('requests without the CSRF header are blocked', async ({ request }) => {
    const r = await request.post('/api/login', { data: { email: 'a@b.co', password: 'x' } });
    expect(r.status()).toBe(403);
  });

  test('five wrong passwords lock the account for a while', async ({ request }) => {
    const email = newUser().email, headers = { 'X-Requested-With': 'fintrack' };
    for (let i = 0; i < 5; i++) expect((await request.post('/api/login', { headers, data: { email, password: 'bad-pass-' + i } })).status()).toBe(401);
    expect((await request.post('/api/login', { headers, data: { email, password: 'bad' } })).status()).toBe(429);
  });
});

test('contact form validates and submits', async ({ page }) => {
  await page.goto('/pages/contact.html');
  await page.click('#contactForm button.btn');
  await expect(page.locator('#contactForm-message-err')).toBeVisible();
  await page.fill('[name=first]', 'Asha'); await page.fill('[name=last]', 'Rao');
  await page.fill('[name=email]', 'asha@example.org'); await page.fill('[name=phone]', '9876543210');
  await page.fill('[name=message]', 'Please call me about a home loan.');
  await page.click('#contactForm button.btn');
  await expect(page.locator('#contactForm .msg')).toContainText('Thanks');
});

test('feedback form validates, saves and lists feedback', async ({ page }) => {
  await freshSession(page);
  await page.goto('/pages/feedback.html');
  await page.click('#feedbackForm button.btn');
  await expect(page.locator('#feedbackForm-rating-err')).toBeVisible();
  await page.fill('[name=name]', 'Asha'); await page.fill('[name=email]', 'asha@example.org');
  await page.check('[name=rating][value="4"]', { force: true });
  await page.fill('[name=message]', 'Very clear and quick.');
  await page.click('#feedbackForm button.btn');
  await expect(page.locator('#fbList .fb').first()).toContainText('Very clear and quick.');
});
