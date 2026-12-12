// auth.js - login.html: log in and sign up forms (tabs). Both talk to the backend through api.js.
const tabs = $$('[data-tab]'), panels = { login: $('#loginPanel'), signup: $('#signupPanel') };

function showTab(name) {
  tabs.forEach(t => { const on = t.dataset.tab === name; t.classList.toggle('on', on); t.setAttribute('aria-selected', on); });
  Object.entries(panels).forEach(([k, p]) => { p.hidden = k !== name; });
  history.replaceState(null, '', '#' + name);
}
tabs.forEach(t => t.addEventListener('click', () => showTab(t.dataset.tab)));
showTab(location.hash === '#signup' ? 'signup' : 'login');

$('#loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, msg = $('.msg', f), v = formValues(f);
  clearErrors(f);
  if (showErrors(f, validateLogin(v))) return;
  try {
    await api.login(v);          // real mode: server replies with an HttpOnly session cookie
    auth.set();
    location.href = 'dashboard.html';
  } catch (err) { showMsg(msg, err.message, true); }
});

$('#signupForm').addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, msg = $('.msg', f), v = formValues(f);
  clearErrors(f);
  if (showErrors(f, validateSignup(v))) return;
  const { confirm, ...data } = v;
  try {
    await api.signup(data);
    f.reset();
    showTab('login');
    $('#loginForm [name=email]').value = data.email;
    showMsg($('#loginForm .msg'), 'Account created. Log in with your new password.');
  } catch (err) { showMsg(msg, err.message, true); }
});
