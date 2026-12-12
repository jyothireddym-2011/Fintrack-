const { expect } = require('@playwright/test');

// 1x1 PNG, enough for the photo upload (the page converts it to JPEG).
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');
const PASSWORD = 'Passw0rd!';

let n = 0;
const uid = () => `${Date.now().toString(36)}${process.pid}${++n}${Math.random().toString(36).slice(2, 6)}`;
// The server refuses a phone number that is already registered, so every test user gets its own.
const uniquePhone = () => '9' + String(Math.floor(Math.random() * 1e8)).padStart(8, '0') + (n % 10);
const newUser = () => ({ first: 'Asha', last: 'Rao', email: `asha.${uid()}@example.org`, phone: uniquePhone(), password: PASSWORD });

async function signup(page, u) {
  await page.goto('/signup.html');
  await page.fill('[name=first]', u.first);
  await page.fill('[name=last]', u.last);
  await page.fill('[name=email]', u.email);
  await page.fill('[name=phone]', u.phone);
  await page.fill('[name=password]', u.password);
  await page.fill('[name=confirm]', u.password);
  await page.click('#signupForm button.btn');
  await page.waitForURL('**/login.html');
}

async function login(page, u) {
  await page.goto('/login.html');
  await page.fill('[name=email]', u.email);
  await page.fill('[name=password]', u.password);
  await page.click('#loginForm button.btn');
  await page.waitForURL('**/services.html');
}

// Creates a fresh account and leaves the page logged in on services.html.
async function freshSession(page) {
  const u = newUser();
  await signup(page, u);
  await login(page, u);
  return u;
}

// One borrower identity per test (call newIds() in beforeEach): the server keeps borrowers between tests, and the same
// Aadhaar + mobile under another name is refused.
const ids = { aadhaar: '123456789012', mobile: '9876543210' };
const newIds = () => {
  ids.aadhaar = String(1e11 + Math.floor(Math.random() * 9e11));
  ids.mobile = '9' + String(Math.floor(Math.random() * 1e9)).padStart(9, '0');
};

const borrower = (over = {}) => ({
  name: 'Ravi Kumar', email: 'ravi@yahoo.com', aadhaar: ids.aadhaar, mobile: ids.mobile, status: 'Middle class',
  occupation: 'employee', age: '35', income: '45000', amount: '1000', password: PASSWORD, ...over
});

async function fillBorrower(page, b) {
  for (const k of ['name', 'email', 'aadhaar', 'mobile', 'age', 'income', 'amount', 'password']) await page.fill(`[name=${k}]`, b[k]);
  await page.fill('[name=confirm]', b.password);
  await page.selectOption('[name=status]', b.status);
  await page.selectOption('[name=occupation]', b.occupation);
  await page.setInputFiles('[name=agreement]', { name: 'agreement.txt', mimeType: 'text/plain', buffer: Buffer.from('Loan agreement') });
  await page.setInputFiles('#photoPick', { name: 'face.png', mimeType: 'image/png', buffer: PNG });
  await expect(page.locator('#photoPreview')).toBeVisible();
}

async function addBorrower(page, over) {
  const b = borrower(over);
  await page.goto('/pages/enter-lending.html');
  await fillBorrower(page, b);
  await page.click('#enterForm button.btn');
  await page.waitForURL('**/thankyou.html*');   // thank-you page after saving
  await page.goto('/services.html');
  return b;
}

module.exports = { ids, newIds, PNG, PASSWORD, newUser, signup, login, freshSession, borrower, fillBorrower, addBorrower };
