// borrower.js - borrower.html (add a borrower + loan, see your borrowers) and
// loan.html (record a payment, remove a loan). The page decides which parts run.

// Server file/photo URLs and plain document/image data only; never html, svg or script data.
const safeUrl = u => /^\/api\/lendings\/\d+\/(photo|agreement)$/.test(u || '') ||
  /^data:(?!text\/html|image\/svg|application\/(x-)?javascript)[\w.+\/-]*;base64,/i.test(u || '') ? u : '#';

const MAX_FILE = 1.5 * 1024 * 1024;   // agreement size limit (the backend enforces it too)

// The four details that identify a loan record.
const creds = f => ({
  name: f.elements.name.value.trim(), aadhaar: f.elements.aadhaar.value,
  mobile: f.elements.mobile.value, password: f.elements.password.value
});
const line = (label, text) => {
  const p = document.createElement('p'), b = document.createElement('b');
  b.textContent = label + ' '; p.append(b, text); return p;
};

// =====================================================================  borrower.html
const borrowerForm = $('#borrowerForm');
if (borrowerForm) {
  let photo = null;   // JPEG data URL of the borrower's picture

  async function toJpeg(file) {   // shrink to max 600px so the upload stays small
    const url = URL.createObjectURL(file);
    const img = await new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = url; });
    const s = Math.min(1, 600 / Math.max(img.width, img.height)), c = document.createElement('canvas');
    c.width = img.width * s; c.height = img.height * s;
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    URL.revokeObjectURL(url);
    return c.toDataURL('image/jpeg', 0.8);
  }

  // Face check: is this face already registered under other details? (server feature; skipped if not enabled)
  async function faceNote() {
    const el = $('#faceNote'), f = borrowerForm;
    el.textContent = ''; el.classList.remove('bad');
    try {
      const r = await api.faceCheck({ photo, aadhaar: f.elements.aadhaar.value, mobile: f.elements.mobile.value });
      if (!r.matched) el.textContent = 'Face check: no earlier record found for this face.';
      else if (r.sameAsEntered === false) { el.classList.add('bad'); el.textContent = 'Warning: this face is already registered as ' + r.borrower.name + ' under different Aadhaar/mobile details.'; }
      else el.textContent = 'Face check: matches the existing record of ' + r.borrower.name + '.';
    } catch (e) { el.textContent = e.status === 400 ? e.message : ''; el.classList.toggle('bad', e.status === 400); }
  }
  async function setPhoto(file) {
    if (!file) return;
    try {
      photo = await toJpeg(file);
      const p = $('#photoPreview'); p.src = photo; p.hidden = false;
      clearErrors(borrowerForm); faceNote();
    } catch { photo = null; showMsg($('.msg', borrowerForm), 'That image could not be read. Try another one.', true); }
  }
  $('#photoCam').addEventListener('change', e => setPhoto(e.target.files[0]));
  $('#photoPick').addEventListener('change', e => setPhoto(e.target.files[0]));

  // Typing name + Aadhaar + mobile shows loans this borrower already has with other lenders.
  (function existing() {
    const box = $('#existing'), f = borrowerForm;
    let timer, run = 0;
    function render(rec) {
      box.replaceChildren(); box.classList.remove('warn');
      if (!rec || !rec.exists) { box.hidden = true; return; }
      box.hidden = false;
      if (!rec.confirmed) { box.classList.add('warn'); box.append(line('Details do not match.', rec.message)); return; }
      box.append(line('Existing borrower:', rec.borrower.name + ' (Aadhaar ending ' + rec.borrower.aadhaarLast4 + ', mobile ' + rec.borrower.mobile + ')'));
      rec.loans.forEach(l => box.append(line('Rs. ' + l.amount + (l.isMine ? ' (your loan)' : ''),
        'lent on ' + l.date + ' at ' + l.time + ' by ' + l.lenderName + ', phone ' + l.lenderPhone + '. Still due: Rs. ' + l.due + '.')));
      box.append(line('Total still due across lenders:', 'Rs. ' + rec.totalDue));
    }
    async function refresh() {
      const mine = ++run, d = { name: f.elements.name.value.trim(), aadhaar: f.elements.aadhaar.value, mobile: f.elements.mobile.value };
      if (!d.name || !RULES.aadhaar.test(d.aadhaar) || !RULES.mobile.test(d.mobile)) { render(null); return; }
      const rec = await api.borrowerCheck(d).catch(() => null);
      if (mine === run) render(rec);
    }
    ['name', 'aadhaar', 'mobile'].forEach(n => f.elements[n].addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(refresh, 400); }));
  })();

  // ----- list of this lender's borrowers -----
  async function loadList() {
    const grid = $('#borrowerList'), empty = $('#emptyNote');
    let items = [];
    try { items = (await api.lendingList()).items; } catch (e) { if (e.status !== 401) showMsg($('#listMsg'), e.message, true); return; }
    grid.replaceChildren();
    empty.hidden = items.length > 0;
    items.forEach(r => {
      const card = document.createElement('div'); card.className = 'file';
      const img = new Image(56, 56); img.loading = 'lazy'; img.src = safeUrl(r.photoUrl); img.alt = 'Photo of ' + r.name;
      const b = document.createElement('b'); b.textContent = r.name;
      const s = document.createElement('small'); s.textContent = (r.date ? r.date + ' - ' : '') + r.fileName;
      const acts = document.createElement('div'); acts.className = 'acts';
      const dl = document.createElement('a'); dl.className = 'btn dk'; dl.textContent = 'Agreement'; dl.href = safeUrl(r.fileUrl); dl.download = r.fileName;
      const ph = document.createElement('a'); ph.className = 'note'; ph.textContent = 'Photo'; ph.href = safeUrl(r.photoUrl); ph.download = r.name + '.jpg';
      acts.append(dl, ph); card.append(img, b, s, acts); grid.append(card);
    });
  }

  borrowerForm.addEventListener('submit', async e => {
    e.preventDefault();
    const f = borrowerForm, msg = $('.msg', f), v = formValues(f);
    clearErrors(f);
    const errors = validateBorrower(v), file = f.elements.agreement.files[0];
    if (!file) errors.agreement = 'Choose the loan agreement file.';
    else if (file.size > MAX_FILE) errors.agreement = 'The agreement file must be 1.5 MB or smaller.';
    if (!photo) errors.photo = 'Add the borrower image (camera or file).';
    if (showErrors(f, errors)) return;
    const btn = $('button.btn.dk[type=submit]', f); btn.disabled = true;
    try {
      await api.lendingCreate({
        name: v.name, email: v.email, aadhaar: v.aadhaar, mobile: v.mobile, password: v.password,
        status: v.status, occupation: v.occupation, age: Number(v.age),
        income: toPaise(v.income), amount: toPaise(v.amount)      // paise
      }, file, photo);
      f.reset(); photo = null; $('#photoPreview').hidden = true; $('#existing').hidden = true; $('#faceNote').textContent = '';
      showMsg(msg, 'Borrower and loan saved.');
      loadList();
    } catch (ex) { showMsg(msg, ex.message, true); }
    finally { btn.disabled = false; }
  });
  loadList();
}

// =====================================================================  loan.html
const payForm = $('#paymentForm'), removeForm = $('#removeForm');

if (payForm) {
  const note = $('#dueNote');
  let timer, run = 0;
  // Preview only: confirms the loan belongs to this borrower and shows outstanding / due after paying.
  async function refresh() {
    const mine = ++run, f = payForm, name = f.elements.name.value.trim();
    const ready = name && RULES.aadhaar.test(f.elements.aadhaar.value) && RULES.mobile.test(f.elements.mobile.value);
    let rec = null;
    if (ready) rec = await api.lendingLookup({ name, aadhaar: f.elements.aadhaar.value, mobile: f.elements.mobile.value }).catch(() => null);
    if (mine !== run) return;
    const ok = !!(rec && rec.confirmed), paying = f.elements.paid.value;
    const due = ok && paying !== '' ? rec.due - toPaise(paying) : null;
    f.elements.loan.value = ok ? rupees(rec.due) : '';
    f.elements.due.value = due !== null && due >= 0 ? rupees(due) : '';
    note.classList.toggle('bad', (!ok && !!ready) || (due !== null && due < 0));
    note.textContent = !ready ? '' :
      !rec ? 'No matching loan found for this name, Aadhaar and mobile number.' :
      !ok ? (rec.message || 'These details do not match.') :
      due !== null && due < 0 ? 'Paid amount cannot be more than the amount still owed.' :
      'Confirmed: loan of ' + rec.name + ' (Aadhaar ending ' + rec.aadhaarLast4 + (rec.date ? ', lent on ' + rec.date : '') + ').';
  }
  ['name', 'aadhaar', 'mobile', 'paid'].forEach(n =>
    payForm.elements[n].addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(refresh, 250); }));

  payForm.addEventListener('submit', async e => {
    e.preventDefault();
    const f = payForm, msg = $('.msg', f), v = formValues(f);
    clearErrors(f);
    if (showErrors(f, validateLoanAction(v, true))) return;
    try {
      const rec = await api.lendingFind(creds(f)), paying = toPaise(v.paid);   // checks the loan password
      if (paying > rec.due) throw new Error('Paid amount cannot be more than the amount still owed (Rs. ' + rupees(rec.due) + ').');
      await api.lendingUpdate(creds(f), paying);      // server works out due = old loan - paying now
      f.reset(); note.textContent = '';
      showMsg(msg, 'Payment of Rs. ' + rupees(paying) + ' recorded for ' + rec.name + '. Still due: Rs. ' + rupees(rec.due - paying) + '.');
    } catch (ex) { showMsg(msg, ex.message, true); }
  });
}

if (removeForm) {
  removeForm.addEventListener('submit', async e => {
    e.preventDefault();
    const f = removeForm, msg = $('.msg', f), v = formValues(f);
    clearErrors(f);
    if (showErrors(f, validateLoanAction(v, false))) return;
    try {
      const rec = await api.lendingFind(creds(f));
      if (!confirm('Remove the loan record for ' + rec.name + '? This cannot be undone.')) throw new Error('Nothing was removed.');
      await api.lendingRemove(creds(f));
      f.reset();
      showMsg(msg, 'Loan record for ' + rec.name + ' removed.');
    } catch (ex) { showMsg(msg, ex.message, true); }
  });
}
