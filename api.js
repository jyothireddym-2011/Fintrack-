// api.js - every backend call lives here. Load this file FIRST on every page.
//
// Two modes:
//   * REAL mode  - talks to the Flask backend at API_BASE (session = HttpOnly cookie).
//   * DEMO mode  - no server needed; data is stored in this browser (localStorage).
//     It switches on automatically when you open the pages straight from disk (file://),
//     or when you run   localStorage.setItem('fintrack_demo','1')   in the browser console.
//     Remove it again with   localStorage.removeItem('fintrack_demo').
// Money is always whole paise (integers) between the pages and the API.

const API_BASE = '/api';
const DEMO_MODE = location.protocol === 'file:' || localStorage.getItem('fintrack_demo') === '1';

const auth = {   // demo-only "logged in" flag; in real mode the cookie is invisible to JavaScript
  set: () => { if (DEMO_MODE) sessionStorage.setItem('demoAuth', '1'); },
  get: () => (DEMO_MODE ? sessionStorage.getItem('demoAuth') : null),
  clear: () => { sessionStorage.removeItem('demoAuth'); sessionStorage.removeItem('ft_session'); }
};

async function request(path, options = {}) {
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), 20000);
  let res;
  try {
    res = await fetch(API_BASE + path, {
      ...options,
      credentials: 'same-origin',
      signal: ctl.signal,
      headers: { 'X-Requested-With': 'fintrack', 'Content-Type': 'application/json' }   // header the backend's CSRF check expects
    });
  } catch (e) {
    throw new Error(e.name === 'AbortError' ? 'The server took too long to answer. Please try again.' : 'Cannot reach the server. Check your connection and try again.');
  } finally { clearTimeout(timer); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && path !== '/login') window.dispatchEvent(new Event('fintrack:unauthorized'));
    const err = new Error(data.message || 'Something went wrong. Please try again.');
    err.status = res.status;
    throw err;
  }
  return data;
}
const post = (path, body) => request(path, { method: 'POST', body: JSON.stringify(body) });
const readFile = f => new Promise((ok, no) => {
  const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = no; r.readAsDataURL(f);
});

// ---------------------------------------------------------------- DEMO backend (browser only)
const demo = (() => {
  const U = 'ft_users', L = 'ft_loans', S = 'ft_session';
  const read = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } };
  const write = (k, v) => localStorage.setItem(k, JSON.stringify(v));
  const fail = (msg, status = 400) => { const e = new Error(msg); e.status = status; throw e; };
  const rs = p => 'Rs. ' + (p / 100).toFixed(2);
  const same = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();

  async function sha(text) {   // passwords are only ever stored as salted hashes
    if (window.crypto?.subtle) {
      const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
      return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('');
    }
    return [...text].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7).toString(16);   // fallback for old browsers
  }
  const user = () => {
    const u = read(U, []).find(x => x.email === sessionStorage.getItem(S));
    if (!u) { window.dispatchEvent(new Event('fintrack:unauthorized')); fail('Please log in.', 401); }
    return u;
  };
  const mine = () => read(L, []).filter(l => l.owner === user().email);

  async function locate(c) {   // name + Aadhaar + mobile + loan password -> one loan, or one generic error
    const all = read(L, []), me = user().email;
    for (const rec of all) {
      if (rec.owner === me && rec.aadhaar === c.aadhaar && rec.mobile === c.mobile && same(rec.name, c.name) && rec.pw === await sha(rec.salt + c.password))
        return { all, rec };
    }
    fail('No matching record. Check the name, Aadhaar, mobile and password.');
  }

  return {
    async signup(d) {
      const users = read(U, []);
      if (users.some(u => u.email === d.email.toLowerCase() || u.phone === d.phone)) fail('An account already exists for this email or phone.');
      const salt = crypto.randomUUID ? crypto.randomUUID() : String(Math.random());
      users.push({ first: d.first, last: d.last, email: d.email.toLowerCase(), phone: d.phone, salt, pw: await sha(salt + d.password) });
      write(U, users); return {};
    },
    async login(d) {
      const u = read(U, []).find(x => x.email === d.email.toLowerCase());
      if (!u || u.pw !== await sha(u.salt + d.password)) fail('Incorrect email or password.', 401);
      sessionStorage.setItem(S, u.email); return { ok: true };
    },
    async logout() { sessionStorage.removeItem(S); return {}; },
    async me() {
      const u = user(), l = mine(), paid = l.filter(x => x.paid >= x.amount).length;
      return { first: u.first, last: u.last, email: u.email, phone: u.phone, stats: { active: l.length, approved: paid, pending: l.length - paid } };
    },
    async results() {
      const items = mine().map((l, i) => ({ ref: 'FT-' + String(i).padStart(4, '0'), type: 'Lending - ' + l.name, amount: rs(l.amount), status: l.paid >= l.amount ? 'Paid' : l.paid ? 'Part paid' : 'Pending' }));
      return { items, page: 1, perPage: items.length, total: items.length, hasMore: false };
    },
    async borrowerCheck(c) {
      const loans = read(L, []).filter(l => l.aadhaar === c.aadhaar && l.mobile === c.mobile);
      if (!loans.length) return { exists: false };
      if (!same(loans[0].name, c.name)) return { exists: true, confirmed: false, message: 'These details belong to a borrower with a different name.' };
      const me = user().email, owners = read(U, []);
      return {
        exists: true, confirmed: true,
        borrower: { name: loans[0].name, aadhaarLast4: c.aadhaar.slice(-4), mobile: c.mobile },
        loans: loans.map(l => { const o = owners.find(u => u.email === l.owner) || {};
          return { amount: (l.amount / 100).toFixed(2), due: ((l.amount - l.paid) / 100).toFixed(2), date: l.date, time: l.time, lenderName: (o.first || '') + ' ' + (o.last || ''), lenderPhone: o.phone || '', isMine: l.owner === me }; }),
        totalDue: (loans.reduce((s, l) => s + l.amount - l.paid, 0) / 100).toFixed(2)
      };
    },
    async faceCheck() { fail('Face matching is not available in demo mode.', 503); },
    async lendingCreate(d, file, photo) {
      const all = read(L, []), me = user().email;
      if (all.some(l => l.owner === me && l.aadhaar === d.aadhaar && l.mobile === d.mobile)) fail('You already have a loan record for this Aadhaar and mobile number.');
      const salt = crypto.randomUUID ? crypto.randomUUID() : String(Math.random()), now = new Date();
      all.push({ id: Date.now(), owner: me, salt, pw: await sha(salt + d.password), name: d.name, email: d.email, aadhaar: d.aadhaar, mobile: d.mobile,
        status: d.status, occupation: d.occupation, age: d.age, income: d.income, amount: d.amount, paid: 0,
        date: now.toLocaleDateString(), time: now.toLocaleTimeString(), fileName: file.name, fileData: await readFile(file), photo });
      try { write(L, all); } catch (e) { fail('Browser storage is full. Remove a record or use smaller files.'); }
      return {};
    },
    async lendingLookup(c) {
      const me = user().email, rec = read(L, []).find(l => l.owner === me && l.aadhaar === c.aadhaar && l.mobile === c.mobile && same(l.name, c.name));
      return rec ? { confirmed: true, name: rec.name, aadhaarLast4: rec.aadhaar.slice(-4), mobile: rec.mobile, amount: rec.amount, paid: rec.paid, due: rec.amount - rec.paid, date: rec.date, time: rec.time } : null;
    },
    async lendingFind(c) { const { rec } = await locate(c); return { name: rec.name, amount: rec.amount, paid: rec.paid, due: rec.amount - rec.paid }; },
    async lendingUpdate(c, paying) {
      const { all, rec } = await locate(c);
      if (paying > rec.amount - rec.paid) fail('Paid amount cannot be more than the old loan amount.');
      rec.paid += paying; write(L, all); return {};
    },
    async lendingRemove(c) { const { all, rec } = await locate(c); write(L, all.filter(l => l !== rec)); return {}; },
    async lendingList() {
      const items = mine().reverse().map(l => ({ id: l.id, name: l.name, fileName: l.fileName, date: l.date, photoUrl: l.photo, fileUrl: l.fileData }));
      return { items, page: 1, perPage: items.length, total: items.length, hasMore: false };
    }
  };
})();

const api = DEMO_MODE ? {
  signup: demo.signup, login: demo.login, logout: demo.logout, me: demo.me, results: demo.results,
  borrowerCheck: demo.borrowerCheck, faceCheck: demo.faceCheck,
  lendingCreate: demo.lendingCreate, lendingLookup: demo.lendingLookup, lendingFind: demo.lendingFind,
  lendingUpdate: demo.lendingUpdate, lendingRemove: demo.lendingRemove, lendingList: demo.lendingList
} : {
  signup:  d => post('/signup', d),                    // { first, last, email, phone, password }
  login:   d => post('/login', d),                     // { email, password }
  logout:  () => post('/logout', {}),
  me:      () => request('/me'),                       // { first, last, email, phone, stats:{ active, approved, pending } }
  results: (page = 1) => request(`/results?page=${page}&per_page=50`),   // { items:[{ ref, type, amount, status }], hasMore }
  borrowerCheck: c => post('/borrowers/check', c),     // { name, aadhaar, mobile }
  faceCheck:     d => post('/borrowers/face-check', d),// { photo, aadhaar, mobile }
  // d = { name, email, aadhaar, mobile, password, status, occupation, age, income (paise), amount (paise) }
  lendingCreate: async (d, file, photo) =>
    post('/lendings', { ...d, agreementName: file.name, agreementData: await readFile(file), photo }),
  lendingLookup: c => post('/lendings/lookup', c),     // preview of an existing loan (no password needed)
  lendingFind:   c => post('/lendings/find', c),       // { name, amount, paid, due } - needs the loan password
  lendingUpdate: (c, paying) => post('/lendings/update', { ...c, paying }),   // paying = paise
  lendingRemove: c => post('/lendings/remove', c),
  lendingList:   (page = 1) => request(`/lendings?page=${page}&per_page=20`)
};
