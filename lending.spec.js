const { test, expect } = require('@playwright/test');
const { freshSession, fillBorrower, addBorrower, borrower, ids, newIds, PASSWORD } = require('./helpers');

let me;
test.beforeEach(async ({ page }) => { newIds(); me = await freshSession(page); });

test('services page lists the three actions', async ({ page }) => {
  await expect(page.locator('.svc')).toHaveCount(3);
});

test('enter: empty submit shows field errors, including file and photo', async ({ page }) => {
  await page.goto('/pages/enter-lending.html');
  await page.click('#enterForm button.btn');
  for (const n of ['name', 'email', 'aadhaar', 'mobile', 'status', 'occupation', 'age', 'income', 'amount', 'password', 'agreement', 'photo'])
    await expect(page.locator(`#enterForm-${n}-err`)).toBeVisible();
  await expect(page.locator('#enterForm [name=name]')).toBeFocused();
});

test('enter: format rules are explained next to the field', async ({ page }) => {
  await page.goto('/pages/enter-lending.html');
  await fillBorrower(page, borrower());
  await page.fill('[name=aadhaar]', '12345');
  await page.fill('[name=mobile]', '98');
  await page.fill('[name=age]', '15');
  await page.click('#enterForm button.btn');
  await expect(page.locator('#enterForm-aadhaar-err')).toContainText('12 digits');
  await expect(page.locator('#enterForm-mobile-err')).toContainText('10 digits');
  await expect(page.locator('#enterForm-age-err')).toContainText('18 to 100');
  await expect(page.locator('#enterForm-email-err')).toHaveCount(0);   // yahoo address is fine
});

test('enter: digits-only fields drop letters as you type', async ({ page }) => {
  await page.goto('/pages/enter-lending.html');
  await page.fill('[name=mobile]', '98ab76');
  await expect(page.locator('[name=mobile]')).toHaveValue('9876');
});

test('enter: saved borrower appears in the services carousel', async ({ page }) => {
  await addBorrower(page, { name: 'Meena Iyer' });
  await expect(page.locator('#track .file b', { hasText: 'Meena Iyer' }).first()).toBeAttached();
  await expect(page.locator('#track .file img').first()).toHaveAttribute('loading', 'lazy');
  await expect(page.locator('#emptyNote')).toBeHidden();
});

test('enter: the same Aadhaar + mobile cannot be added twice', async ({ page }) => {
  await addBorrower(page);
  await page.goto('/pages/enter-lending.html');
  await fillBorrower(page, borrower());
  await page.click('#enterForm button.btn');
  await expect(page.locator('#enterForm .msg')).toContainText('already exists');
});

test('enter: markup in the name is shown as text, never executed (XSS)', async ({ page }) => {
  let dialog = false;
  page.on('dialog', d => { dialog = true; d.dismiss(); });
  await addBorrower(page, { name: '<img src=x onerror=alert(1)>' });
  await expect(page.locator('#track .file b').first()).toHaveText('<img src=x onerror=alert(1)>');
  expect(dialog).toBe(false);
  expect(await page.locator('#track .file b img').count()).toBe(0);
});

test('edit: old loan is confirmed, due = old loan - paying now, and the payment is saved', async ({ page }) => {
  await addBorrower(page);
  await page.goto('/pages/edit-lending.html');
  await page.fill('[name=name]', 'Ravi Kumar');
  await page.fill('[name=aadhaar]', ids.aadhaar);
  await page.fill('[name=mobile]', ids.mobile);
  await page.fill('[name=paid]', '250.50');
  await expect(page.locator('[name=loan]')).toHaveValue('1000.00');
  await expect(page.locator('[name=due]')).toHaveValue('749.50');
  await page.fill('[name=password]', PASSWORD); await page.fill('[name=confirm]', PASSWORD);
  await page.click('#editForm button.btn');
  await expect(page.locator('#dueNote')).toContainText('belongs to Ravi Kumar');
  await expect(page.locator('#editForm .msg')).toContainText('updated');
  await page.waitForURL('**/thankyou.html*');
  await expect(page.locator('#thanksText')).toContainText('due amount was updated');
});

test('enter: an existing borrower is recognised and the earlier loan is shown with lender name and phone', async ({ page, browser }) => {
  await addBorrower(page);                                    // first lender (signed up with a phone of their own: me.phone)
  const other = await browser.newPage({ baseURL: page.url().split('/services')[0] });
  await freshSession(other);                                  // a second lender
  await other.goto('/pages/enter-lending.html');
  await other.fill('[name=name]', 'Ravi Kumar'); await other.fill('[name=aadhaar]', ids.aadhaar); await other.fill('[name=mobile]', ids.mobile);
  const box = other.locator('#existing');
  await expect(box).toContainText('Existing borrower confirmed');
  await expect(box).toContainText('Rs. 1000.00');
  await expect(box).toContainText('Asha Rao');
  await expect(box).toContainText(me.phone);
  await other.close();
});

test('edit: paid above the loan amount is refused', async ({ page }) => {
  await addBorrower(page);
  await page.goto('/pages/edit-lending.html');
  await page.fill('[name=name]', 'Ravi Kumar'); await page.fill('[name=aadhaar]', ids.aadhaar); await page.fill('[name=mobile]', ids.mobile);
  await page.fill('[name=paid]', '5000');
  await page.fill('[name=password]', PASSWORD); await page.fill('[name=confirm]', PASSWORD);
  await page.click('#editForm button.btn');
  await expect(page.locator('#editForm .msg')).toContainText('cannot be more than');
});

test('edit: a wrong record password gives one generic error', async ({ page }) => {
  await addBorrower(page);
  await page.goto('/pages/edit-lending.html');
  await page.fill('[name=name]', 'Ravi Kumar'); await page.fill('[name=aadhaar]', ids.aadhaar); await page.fill('[name=mobile]', ids.mobile);
  await page.fill('[name=paid]', '10');
  await page.fill('[name=password]', 'WrongPass1'); await page.fill('[name=confirm]', 'WrongPass1');
  await page.click('#editForm button.btn');
  await expect(page.locator('#editForm .msg')).toContainText('No matching record');
});

test('remove: confirm dialog, then the record is gone', async ({ page }) => {
  await addBorrower(page, { name: 'Gone Soon' });
  await page.goto('/pages/remove-lending.html');
  await page.fill('[name=name]', 'Gone Soon'); await page.fill('[name=aadhaar]', ids.aadhaar); await page.fill('[name=mobile]', ids.mobile);
  await page.fill('[name=password]', PASSWORD); await page.fill('[name=confirm]', PASSWORD);
  page.once('dialog', d => d.accept());
  await page.click('#removeForm button.btn');
  await page.waitForURL('**/thankyou.html*');
  await expect(page.locator('#thanksText')).toContainText('removed');
  await page.goto('/services.html');
  await expect(page.locator('#track .file b', { hasText: 'Gone Soon' })).toHaveCount(0);
  await expect(page.locator('#emptyNote')).toBeVisible();
});

test("one user cannot see or change another user's borrowers", async ({ page, browser }) => {
  await addBorrower(page, { name: 'Private Person' });
  const other = await browser.newPage({ baseURL: page.url().split('/services')[0] });
  await freshSession(other);
  await expect(other.locator('#emptyNote')).toBeVisible();
  await expect(other.locator('#track .file')).toHaveCount(0);
  await other.close();
});
