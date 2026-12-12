// dashboard.js - dashboard.html: welcome name, stat cards and the list of loans (results).
const setText = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v ?? '-'; };

(async function load() {
  const msg = $('.msg');
  try {
    const u = await sessionPromise;                      // /me, already requested by main.js
    setText('userName', u.first);
    setText('statApps', u.stats?.active);
    setText('statApproved', u.stats?.approved);
    setText('statPending', u.stats?.pending);

    const body = $('#resultsBody');
    let page = 1;
    const more = document.createElement('button');
    more.type = 'button'; more.className = 'btn'; more.textContent = 'Load more'; more.hidden = true;
    body.closest('.table-wrap').after(more);

    const show = async () => {
      const r = await api.results(page);
      if (page === 1) body.innerHTML = '';
      if (!r.items.length && page === 1) body.innerHTML = '<tr><td colspan="4">No loans yet. <a href="borrower.html">Add your first borrower</a>.</td></tr>';
      r.items.forEach(row => {
        const tr = body.insertRow();
        [row.ref, row.type, row.amount].forEach(v => { tr.insertCell().textContent = v; });
        const badge = document.createElement('span');
        badge.className = 'badge ' + (row.status === 'Paid' ? 'ok' : row.status === 'Part paid' ? 'mid' : 'wait');
        badge.textContent = row.status;
        tr.insertCell().append(badge);
      });
      more.hidden = !r.hasMore;
    };
    more.addEventListener('click', () => { page += 1; show().catch(err => showMsg(msg, err.message, true)); });
    await show();
  } catch (err) {
    if (err.status !== 401) showMsg(msg, err.message, true);   // 401 is handled globally (redirect to login)
  }
})();
