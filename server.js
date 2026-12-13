// Reference backend for the Fintrack frontend. Dependency-free (Node 18+).
// It does what the browser cannot be trusted to do:
//   * authentication with an HttpOnly + SameSite=Strict session cookie (JavaScript never sees it)
//   * refuses to serve protected pages / API calls without a valid session (access control on the server)
//   * re-validates every input, hashes passwords with scrypt, rate-limits logins, sets security headers
// Run:  npm run build (in frontend/) then  node server/server.js   ->  http://localhost:4173
// Env:  PORT, DATA_FILE, STATIC_DIR, COOKIE_SECURE=1 (set when served over https)
const http = require('http'), fs = require('fs'), path = require('path'), crypto = require('crypto'), zlib = require('zlib');
const { promisify } = require('util');
const V = require('../frontend/js/validate.js');

const PORT = Number(process.env.PORT) || 4173;
const STATIC_DIR = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '..', 'frontend', 'dist'));
const DATA_FILE = process.env.DATA_FILE || path.join(__dirname, 'data.json');
const SECURE = process.env.COOKIE_SECURE === '1' || process.env.NODE_ENV === 'production';
const COOKIE = 'sid', SESSION_MS = 2 * 60 * 60 * 1000;
const MAX_BODY = 4 * 1024 * 1024, LOGIN_MAX = 5, LOCK_MS = 15 * 60 * 1000;
const scrypt = promisify(crypto.scrypt);

// Pages that need a logged-in user (the server redirects to login.html otherwise).
const PROTECTED = new Set(['/services.html', '/dashboard.html', '/profile.html', '/pages/results.html', '/pages/feedback.html',
  '/pages/enter-lending.html', '/pages/edit-lending.html', '/pages/remove-lending.html']);

// ---------- storage (JSON file, written atomically) ----------
let db = { users: [], lendings: [], contacts: [] };
try { db = { ...db, ...JSON.parse(fs.readFileSync(DATA_FILE, 'utf8')) }; } catch { /* first run */ }
const persist = () => { const t = DATA_FILE + '.tmp'; fs.writeFileSync(t, JSON.stringify(db)); fs.renameSync(t, DATA_FILE); };

// ---------- helpers ----------
const sessions = new Map();          // sid -> { uid, exp }
const attempts = new Map();          // ip|email -> { n, until }
const sha = t => crypto.createHash('sha256').update(t).digest('hex');
async function hashPw(pw, salt = crypto.randomBytes(16).toString('hex')) {
  return { salt, hash: (await scrypt(pw, salt, 64)).toString('hex') };
}
async function checkPw(pw, salt, hash) {
  const a = Buffer.from((await scrypt(pw, salt, 64)).toString('hex')), b = Buffer.from(hash);
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}
const DUMMY = { salt: '00'.repeat(16), hash: '00'.repeat(64) };

class HttpError extends Error { constructor(status, message) { super(message); this.status = status; } }

const SEC_HEADERS = {
  'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
  'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'strict-origin-when-cross-origin',
  'Permissions-Policy': 'camera=(self), microphone=(), geolocation=()', 'Cross-Origin-Opener-Policy': 'same-origin',
  ...(SECURE && { 'Strict-Transport-Security': 'max-age=31536000; includeSubDomains' })
};

function cookies(req) {
  const out = {};
  (req.headers.cookie || '').split(';').forEach(p => { const i = p.indexOf('='); if (i > 0) out[p.slice(0, i).trim()] = decodeURIComponent(p.slice(i + 1).trim()); });
  return out;
}
function sessionOf(req) {
  const sid = cookies(req)[COOKIE], s = sid && sessions.get(sid);
  if (!s) return null;
  if (s.exp < Date.now()) { sessions.delete(sid); return null; }
  return { sid, user: db.users.find(u => u.id === s.uid) };
}
const cookieHeader = (value, maxAge) =>
  `${COOKIE}=${value}; HttpOnly; SameSite=Strict; Path=/; Max-Age=${maxAge}${SECURE ? '; Secure' : ''}`;

function send(res, status, body, headers = {}) {
  res.writeHead(status, { ...SEC_HEADERS, ...headers });
  res.end(body);
}
const json = (res, status, data, headers = {}) =>
  send(res, status, JSON.stringify(data), { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...headers });

function readJson(req) {
  return new Promise((ok, no) => {
    const chunks = []; let size = 0;
    req.on('data', c => { size += c.length; if (size > MAX_BODY) { no(new HttpError(413, 'That upload is too large.')); req.destroy(); } else chunks.push(c); });
    req.on('end', () => { try { ok(JSON.parse(Buffer.concat(chunks).toString() || '{}')); } catch { no(new HttpError(400, 'Invalid request.')); } });
    req.on('error', no);
  });
}
const str = (v, max = 200) => (typeof v === 'string' ? v.trim().slice(0, max) : '');
const fail = (errors) => new HttpError(400, Object.values(errors)[0]);

// ---------- API ----------
const ALLOWED_AGREEMENT = /^data:(application\/pdf|application\/msword|application\/vnd\.openxmlformats-officedocument\.wordprocessingml\.document|text\/plain|application\/octet-stream|image\/(png|jpeg|gif|webp))?;base64,[A-Za-z0-9+/=]+$/;
const PHOTO = /^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/;

async function findLending(user, c) {
  const id = sha(user.id + '|' + str(c.aadhaar, 12) + '|' + str(c.mobile, 10));
  const rec = db.lendings.find(r => r.id === id && r.name.toLowerCase() === str(c.name, 100).toLowerCase());
  const pw = typeof c.password === 'string' ? c.password : '';
  const ok = await checkPw(pw, (rec || DUMMY).salt, (rec || DUMMY).pw || DUMMY.hash);
  if (!rec || !ok) throw new HttpError(404, 'No matching record. Check the name, Aadhaar, mobile and password.');
  return rec;
}
function creds(c) {   // same rules as the browser, applied again here
  const e = V.validateLendingFields({ name: str(c.name, 100), aadhaar: str(c.aadhaar, 12), mobile: str(c.mobile, 10),
    password: typeof c.password === 'string' ? c.password : '', confirm: c.password });
  if (Object.keys(e).length) throw fail(e);
}

const routes = {
  async 'POST /api/signup'(req, res, body) {
    const v = { first: str(body.first, 60), last: str(body.last, 60), email: str(body.email, 120).toLowerCase(), phone: str(body.phone, 20),
      password: typeof body.password === 'string' ? body.password : '' };
    const e = V.validateSignupFields({ ...v, confirm: v.password });
    if (Object.keys(e).length) throw fail(e);
    if (db.users.some(u => u.email === v.email)) throw new HttpError(409, 'An account with this email already exists. Try logging in.');
    const { salt, hash } = await hashPw(v.password);
    db.users.push({ id: crypto.randomUUID(), first: v.first, last: v.last, email: v.email, phone: v.phone, salt, hash });
    persist();
    json(res, 201, {});
  },

  async 'POST /api/login'(req, res, body) {
    const email = str(body.email, 120).toLowerCase(), key = req.socket.remoteAddress + '|' + email;
    const a = attempts.get(key);
    if (a && a.until > Date.now()) throw new HttpError(429, 'Too many failed attempts. Try again in 15 minutes.');
    const user = db.users.find(u => u.email === email);
    const ok = await checkPw(typeof body.password === 'string' ? body.password : '', (user || DUMMY).salt, (user || DUMMY).hash);
    if (!user || !ok) {
      const expired = a && a.until && a.until <= Date.now();   // an old lock has run out: start counting again
      const n = (expired ? 0 : a?.n || 0) + 1;
      attempts.set(key, { n, until: n >= LOGIN_MAX ? Date.now() + LOCK_MS : 0 });
      throw new HttpError(401, 'Incorrect email or password.');
    }
    attempts.delete(key);
    const sid = crypto.randomBytes(32).toString('hex');   // new id on every login (no session fixation)
    sessions.set(sid, { uid: user.id, exp: Date.now() + SESSION_MS });
    json(res, 200, { ok: true }, { 'Set-Cookie': cookieHeader(sid, SESSION_MS / 1000) });
  },

  async 'POST /api/logout'(req, res) {
    const s = sessionOf(req);
    if (s) sessions.delete(s.sid);
    json(res, 200, {}, { 'Set-Cookie': cookieHeader('', 0) });
  },

  async 'POST /api/contact'(req, res, body) {
    const v = { first: str(body.first, 60), last: str(body.last, 60), email: str(body.email, 120), phone: str(body.phone, 20), message: str(body.message, 2000) };
    const e = V.validateContactFields(v);
    if (Object.keys(e).length) throw fail(e);
    db.contacts.push({ ...v, at: new Date().toISOString() });
    persist();
    json(res, 201, {});
  },

  async 'GET /api/me'(req, res, _b, user) {
    const mine = db.lendings.filter(r => r.owner === user.id);
    json(res, 200, { first: user.first, last: user.last, email: user.email, phone: user.phone, stats: { active: mine.length, approved: 0, pending: mine.length } });
  },
  async 'GET /api/results'(req, res, _b, user) {
    json(res, 200, db.lendings.filter(r => r.owner === user.id).map((r, i) => ({ ref: 'FT-' + String(i + 1).padStart(4, '0'), type: 'Lending', amount: V.rupees(r.amount), status: 'Pending' })));
  },

  async 'POST /api/lendings'(req, res, b, user) {
    creds(b);
    const d = { name: str(b.name, 100), email: str(b.email, 120), aadhaar: str(b.aadhaar, 12), mobile: str(b.mobile, 10), status: b.status,
      occupation: str(b.occupation, 60), age: b.age, income: b.income, amount: b.amount };
    const e = {};
    if (!V.RULES.email.test(d.email)) e.email = 'Enter a valid email address.';
    if (!V.STATUSES.includes(d.status)) e.status = 'Select the borrower status.';
    if (!d.occupation) e.occupation = 'Enter the borrower occupation.';
    if (!Number.isInteger(d.age) || d.age < 18 || d.age > 100) e.age = 'Age must be a whole number from 18 to 100.';
    if (!Number.isSafeInteger(d.income) || d.income < 0) e.income = 'Enter the monthly income (0 or more).';
    if (!Number.isSafeInteger(d.amount) || d.amount <= 0) e.amount = 'Enter a loan amount greater than 0.';
    if (typeof b.agreementData !== 'string' || !ALLOWED_AGREEMENT.test(b.agreementData)) e.agreement = 'That agreement file type is not allowed.';
    else if (b.agreementData.length > 2.1 * 1024 * 1024) e.agreement = 'The agreement file must be 1.5 MB or smaller.';
    if (typeof b.photo !== 'string' || !PHOTO.test(b.photo) || b.photo.length > 1024 * 1024) e.photo = 'The borrower image must be a JPEG under 1 MB.';
    if (Object.keys(e).length) throw fail(e);
    const id = sha(user.id + '|' + d.aadhaar + '|' + d.mobile);
    if (db.lendings.some(r => r.id === id)) throw new HttpError(409, 'A record already exists for this Aadhaar and mobile number.');
    const { salt, hash } = await hashPw(b.password);
    db.lendings.push({ id, owner: user.id, salt, pw: hash, name: d.name, email: d.email, aadhaarLast4: d.aadhaar.slice(-4), status: d.status,
      occupation: d.occupation, age: d.age, income: d.income, amount: d.amount, paid: 0, due: d.amount,
      fileName: str(b.agreementName, 120).replace(/[^\w .()-]/g, '_') || 'agreement', fileData: b.agreementData, photo: b.photo });
    persist();
    json(res, 201, {});
  },
  async 'POST /api/lendings/lookup'(req, res, b, user) {
    const id = sha(user.id + '|' + str(b.aadhaar, 12) + '|' + str(b.mobile, 10));
    const rec = db.lendings.find(r => r.id === id && r.name.toLowerCase() === str(b.name, 100).toLowerCase());
    json(res, 200, rec ? { amount: rec.amount } : null);
  },
  async 'POST /api/lendings/find'(req, res, b, user) {
    const r = await findLending(user, b);
    json(res, 200, { name: r.name, amount: r.amount, paid: r.paid, due: r.due });
  },
  async 'POST /api/lendings/update'(req, res, b, user) {
    const r = await findLending(user, b);
    if (!Number.isSafeInteger(b.paid) || b.paid < 0 || b.paid > r.amount) throw new HttpError(400, 'Paid amount must be between 0 and the loan amount.');
    r.paid = b.paid; r.due = r.amount - b.paid;      // the server, not the browser, decides the due amount
    persist();
    json(res, 200, {});
  },
  async 'POST /api/lendings/remove'(req, res, b, user) {
    const r = await findLending(user, b);
    db.lendings = db.lendings.filter(x => x !== r);
    persist();
    json(res, 200, {});
  },
  async 'GET /api/lendings'(req, res, _b, user) {
    json(res, 200, db.lendings.filter(r => r.owner === user.id).map(({ name, fileName, fileData, photo }) => ({ name, fileName, fileData, photo })));
  }
};
const PUBLIC_API = new Set(['POST /api/signup', 'POST /api/login', 'POST /api/logout', 'POST /api/contact']);

async function api(req, res, pathname) {
  const key = req.method + ' ' + pathname, handler = routes[key];
  if (!handler) throw new HttpError(404, 'Not found.');
  if (req.method !== 'GET') {   // CSRF: custom header + same-origin check (cookie is also SameSite=Strict)
    const origin = req.headers.origin;
    if (req.headers['x-requested-with'] !== 'fintrack' || (origin && new URL(origin).host !== req.headers.host))
      throw new HttpError(403, 'Request blocked.');
  }
  const s = sessionOf(req);
  if (!PUBLIC_API.has(key) && !(s && s.user)) throw new HttpError(401, 'Your session has expired. Please log in again.');
  const body = req.method === 'GET' ? {} : await readJson(req);
  await handler(req, res, body, s && s.user);
}

// ---------- static files ----------
const MIME = { '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml',
  '.png': 'image/png', '.txt': 'text/plain; charset=utf-8', '.xml': 'application/xml', '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', '.ico': 'image/x-icon' };
const COMPRESS = new Set(['.html', '.css', '.js', '.svg', '.txt', '.xml']);

function serveStatic(req, res, pathname) {
  let rel = pathname === '/' ? '/index.html' : pathname;
  const file = path.join(STATIC_DIR, rel);
  if (!file.startsWith(STATIC_DIR + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
    return send(res, 404, 'Page not found.', { 'Content-Type': 'text/plain; charset=utf-8' });
  }
  const ext = path.extname(file), isProtected = PROTECTED.has(rel);
  const hashed = /^\/(css|js)\/.+\.[0-9a-f]{8}\.(css|js)$/.test(rel);
  const headers = { 'Content-Type': MIME[ext] || 'application/octet-stream',
    'Cache-Control': isProtected ? 'no-store' : hashed ? 'public, max-age=31536000, immutable' : 'no-cache' };
  let data = fs.readFileSync(file);
  if (COMPRESS.has(ext) && /\bgzip\b/.test(req.headers['accept-encoding'] || '')) { data = zlib.gzipSync(data); headers['Content-Encoding'] = 'gzip'; headers.Vary = 'Accept-Encoding'; }
  send(res, 200, req.method === 'HEAD' ? '' : data, headers);
}

const server = http.createServer(async (req, res) => {
  try {
    const pathname = decodeURIComponent(new URL(req.url, 'http://x').pathname);
    if (pathname.startsWith('/api/')) return await api(req, res, pathname);
    if (req.method !== 'GET' && req.method !== 'HEAD') throw new HttpError(405, 'Method not allowed.');
    if (PROTECTED.has(pathname) && !(sessionOf(req)?.user)) return send(res, 302, '', { Location: '/login.html', 'Cache-Control': 'no-store' });
    serveStatic(req, res, pathname);
  } catch (e) {
    if (e instanceof HttpError) return json(res, e.status, { message: e.message });
    console.error(e);
    json(res, 500, { message: 'Something went wrong. Please try again.' });
  }
});

if (require.main === module) server.listen(PORT, () => console.log('Fintrack server on http://localhost:' + PORT + '  (static: ' + STATIC_DIR + ')'));
module.exports = { server };
