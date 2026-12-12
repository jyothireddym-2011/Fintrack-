// main.js - shared by every page: helpers, form validation, nav, logout, session guard, eye buttons.
// Load order on each page:  api.js -> main.js -> (auth.js | dashboard.js | borrower.js)

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const root = new URL('.', location.href).href;   // all pages live in one folder

// ---------- navigation + logout + session ----------
$$('nav a').forEach(a => {
  if (a.pathname === location.pathname) { a.classList.add('on'); a.setAttribute('aria-current', 'page'); }
});
function toLogin() { auth.clear(); location.replace(root + 'login.html'); }
$('#logout')?.addEventListener('click', async e => {
  e.preventDefault();
  await api.logout().catch(() => {});
  toLogin();
});
window.addEventListener('fintrack:unauthorized', toLogin);   // any API call answering 401 sends the user to login

const isProtected = document.body.hasAttribute('data-protected');
if (isProtected && DEMO_MODE && !auth.get()) toLogin();
// Protected pages confirm the session once; dashboard.js reuses this promise for the user's name + stats.
const sessionPromise = isProtected && (!DEMO_MODE || auth.get()) ? api.me() : null;
sessionPromise?.catch(() => {});

// ---------- form helpers ----------
function showMsg(el, text, bad) {
  if (!el) return;
  el.textContent = text; el.classList.toggle('bad', !!bad); el.style.display = 'block';
}
function formValues(f) {   // passwords stay exactly as typed, everything else is trimmed
  const out = {};
  for (const [k, v] of new FormData(f)) out[k] = typeof v === 'string' && !/^(password|confirm)$/.test(k) ? v.trim() : v;
  return out;
}
function clearErrors(form) {
  $$('.err', form).forEach(n => n.remove());
  $$('[aria-invalid]', form).forEach(n => n.removeAttribute('aria-invalid'));
  const msg = $('.msg', form);
  if (msg) { msg.style.display = 'none'; msg.classList.remove('bad'); }
}
// errors = { fieldName: message }. Returns true when there was at least one error.
function showErrors(form, errors) {
  const names = Object.keys(errors);
  if (!names.length) return false;
  let first = null;
  names.forEach(name => {
    const el = form.elements[name] || $('[data-field="' + name + '"]', form);
    if (!el) return;
    const span = document.createElement('span');
    span.className = 'err'; span.textContent = errors[name];
    (el.closest?.('.pw') || el).after(span);
    el.setAttribute('aria-invalid', 'true');
    const clear = () => { span.remove(); el.removeAttribute('aria-invalid'); };
    el.addEventListener('input', clear, { once: true });
    el.addEventListener('change', clear, { once: true });
    if (!first) first = el;
  });
  showMsg($('.msg', form), 'Please fix the ' + names.length + ' highlighted field' + (names.length > 1 ? 's' : '') + ' and try again.', true);
  if (first && first.focus) { first.tabIndex = first.tabIndex < 0 ? 0 : first.tabIndex; first.focus(); }
  return true;
}

// ---------- validation + money (money = whole paise, so no floating-point errors) ----------
const RULES = {
  email: /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/,
  aadhaar: /^[0-9]{12}$/,
  mobile: /^[0-9]{10}$/,
  phone: /^\+?[0-9][0-9\s-]{8,14}$/
};
const EMAIL_MSG = 'Enter a valid email address, for example name@example.com.';
const toPaise = v => Math.round(Number(v) * 100);
const rupees = p => (p / 100).toFixed(2);
const blank = v => v === undefined || v === null || String(v).trim() === '';

function validateLogin(v) {
  const e = {};
  if (!RULES.email.test(v.email || '')) e.email = EMAIL_MSG;
  if (!v.password) e.password = 'Enter your password.';
  return e;
}
function validateSignup(v) {
  const e = {};
  if (blank(v.first)) e.first = 'Enter your first name.';
  if (blank(v.last)) e.last = 'Enter your last name.';
  if (!RULES.email.test(v.email || '')) e.email = EMAIL_MSG;
  if (!RULES.phone.test(v.phone || '')) e.phone = 'Enter a valid phone number (9 to 15 digits).';
  if ((v.password || '').length < 8) e.password = 'Password must be at least 8 characters.';
  if (v.password !== v.confirm) e.confirm = 'The passwords do not match.';
  return e;
}
// name + Aadhaar + mobile + the loan record's password (used by every borrower/loan form)
function validateIdentity(v) {
  const e = {};
  if (blank(v.name)) e.name = 'Enter the borrower name.';
  if (!RULES.aadhaar.test(v.aadhaar || '')) e.aadhaar = 'Aadhaar number must be exactly 12 digits.';
  if (!RULES.mobile.test(v.mobile || '')) e.mobile = 'Mobile number must be exactly 10 digits.';
  return e;
}
const STATUSES = ['Low class', 'Middle class', 'High class'];
function validateBorrower(v) {
  const e = validateIdentity(v), tail = {};
  if (!RULES.email.test(v.email || '')) e.email = EMAIL_MSG;
  if (!STATUSES.includes(v.status)) e.status = 'Select the borrower status.';
  if (!v.occupation) e.occupation = 'Select the borrower occupation.';
  if (!(/^[0-9]{1,3}$/.test(v.age || '') && +v.age >= 18 && +v.age <= 100)) e.age = 'Age must be a whole number from 18 to 100.';
  if (blank(v.income) || !(Number(v.income) >= 0)) e.income = 'Enter the monthly income (0 or more).';
  if (!(toPaise(v.amount) > 0)) e.amount = 'Enter a loan amount greater than 0.';
  if ((v.password || '').length < 8) tail.password = 'Password must be at least 8 characters.';
  if (v.password !== v.confirm) tail.confirm = 'The passwords do not match.';
  return { ...e, ...tail };
}
function validateLoanAction(v, needPaying) {
  const e = validateIdentity(v);
  if ((v.password || '').length < 8) e.password = 'Enter the loan record password (8+ characters).';
  if (needPaying && !(toPaise(v.paid) > 0)) e.paid = 'Enter the amount being paid now (more than 0).';
  return e;
}

// ---------- small UI helpers ----------
$$('[data-digits]').forEach(i => i.addEventListener('input', () => { i.value = i.value.replace(/[^0-9]/g, ''); }));

const eyeSvg = p => `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${p}</svg>`;
const EYE = eyeSvg('<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8S1 12 1 12z"/><circle cx="12" cy="12" r="3"/>');
const EYE_OFF = eyeSvg('<path d="M17.94 17.94A10.9 10.9 0 0 1 12 20C5 20 1 12 1 12a18.5 18.5 0 0 1 5.06-5.94M9.9 4.24A10.9 10.9 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19M14.12 14.12a3 3 0 1 1-4.24-4.24"/><path d="M1 1l22 22"/>');
$$('.eye').forEach(btn => {
  btn.innerHTML = EYE;
  btn.addEventListener('click', () => {
    const input = btn.previousElementSibling, show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    btn.innerHTML = show ? EYE_OFF : EYE;
    btn.setAttribute('aria-label', (show ? 'Hide ' : 'Show ') + (input.name === 'aadhaar' ? 'Aadhaar number' : 'password'));
  });
});

// Demo-mode banner so nobody mistakes browser-only data for server data
if (DEMO_MODE) {
  const b = document.createElement('div');
  b.className = 'demo-banner';
  b.textContent = 'Demo mode: data is saved only in this browser.';
  document.body.prepend(b);
}
