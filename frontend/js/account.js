/* Účet: prihlásenie pri štarte, profil a synchronizácia. Samotné prihlasovanie robí server appky, stránka heslo iba odovzdá. */
let account = SETTINGS.account, gateView = '', gateTimer;
const GATE_POLL = 1500, ACCOUNT_POLL = 5000;
const accountCall = (action, body = {}) => api('/account/' + action, { method: 'POST', body });

/* Iný človek dostane novú stránku, aby na nej neostalo nič po predošlom. say: čo sa má ukázať po načítaní. */
const otherPerson = () => (account.user ? account.user.id : '') !== PERSON;
function freshPage(say = '') {
  sessionStorage.setItem('say', say);
  history.replaceState(null, '', location.pathname + location.search);
  location.reload();
}

/* Z adresy vidno iba posledné písmená, zvyšok nemá čo robiť na obrazovke, na ktorú sa pozerá aj niekto iný. */
function masked(email) {
  const at = email.lastIndexOf('@'), name = email.slice(0, at), seen = name.length > 5 ? 3 : name.length > 3 ? 2 : name.length > 1 ? 1 : 0;
  return '•••••' + (seen ? name.slice(-seen) : '') + email.slice(at);
}

/* ---------- polia ---------- */
function textField(name, label, props = {}, note) {
  const id = 'ac-' + name;
  return el('div', { class: 'field' }, el('label', { for: id }, t(label)), el('input', { id, name, type: 'text', ...props }), note ? el('small', {}, note) : null);
}
const emailField = () => textField('email', 'ac_email', { type: 'email', autocomplete: 'username', maxlength: 254, value: account.waiting ? account.waiting.email : null });
function passwordField(name, label, fresh) {
  const field = textField(name, label, { type: 'password', autocomplete: fresh ? 'new-password' : 'current-password', maxlength: 72 }, fresh ? t('ac_rule', account.shortest) : null);
  field.append(el('label', { class: 'tick' }, el('input', { type: 'checkbox', onchange: e => { field.querySelector('input').type = e.target.checked ? 'text' : 'password'; } }), el('span', {}, t('ac_show'))));
  return field;
}
function selectField(name, label, options, value) {
  const id = 'ac-' + name, select = el('select', { id, name }, options.map(([key, text]) => el('option', { value: key }, text)));
  select.value = value;
  return el('div', { class: 'field' }, el('label', { for: id }, t(label)), select);
}
/* Krajiny posiela server v jazyku appky. Kým prídu, drží sa aspoň kód uloženej. */
function countryField(name, label, value) {
  const none = ['', t('ac_unset')], field = selectField(name, label, value ? [none, [value, value]] : [none], value), select = field.querySelector('select');
  api('/countries').then(list => {
    const now = select.value;
    select.replaceChildren(...[none, ...list.sort((a, b) => a[1].localeCompare(b[1], LOCALE()))].map(([key, text]) => el('option', { value: key }, text)));
    select.value = select.wanted || now;
  }, () => {});
  return field;
}
function setCountry(input, code) {
  const select = input.closest('form').querySelector('#ac-country');
  select.value = select.wanted = code;
}
/* Mesto z rovnakého zoznamu ako pri ceste na letisko. Zapamätá sa v input.town a krajina sa doplní podľa neho. */
function townField(town) {
  const input = el('input', { id: 'ac-town', autocomplete: 'off', role: 'combobox', 'aria-expanded': 'false', 'aria-controls': 'ac-town-options', value: town ? town.label : null });
  const list = el('ul', { class: 'pop options', id: 'ac-town-options', role: 'listbox', hidden: true });
  let items = [], active = -1, seq = 0, timer;
  input.town = town || null;
  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); };
  const mark = () => [...list.children].forEach((li, i) => li.setAttribute('aria-selected', i === active));
  const pick = p => { input.town = { label: p.label, lat: p.lat, lon: p.lon }; input.value = p.label; setCountry(input, p.code); seq++; close(); };
  const load = async () => {
    const mine = ++seq, text = input.value.trim(), found = text.length < 2 ? [] : await api('/towns?q=' + encodeURIComponent(text)).catch(e => { toast(e.message); return []; });
    if (mine !== seq || document.activeElement !== input) return;
    items = found; active = items.length ? 0 : -1;
    list.replaceChildren(...(items.length ? items.map(p => el('li', { role: 'option', onmousedown: e => { e.preventDefault(); pick(p); } }, el('span', {}, p.label), el('small', {}, p.country))) : [el('li', { class: 'nothing', 'aria-disabled': 'true' }, t('town_none'))]));
    mark(); list.hidden = text.length < 2; input.setAttribute('aria-expanded', String(!list.hidden));
  };
  input.addEventListener('input', () => { input.town = null; items = []; seq++; clearTimeout(timer); timer = setTimeout(load, 250); });
  keepFocus(list);
  input.addEventListener('blur', () => { seq++; clearTimeout(timer); if (!input.town && items.length && input.value.trim()) pick(items[Math.max(active, 0)]); close(); });
  input.addEventListener('keydown', e => {
    if (list.hidden || !items.length) return;
    if (e.key === 'Enter') { e.preventDefault(); pick(items[Math.max(active, 0)]); } else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault(); active = (active + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length; mark();
    }
  });
  return el('div', { class: 'field' }, el('label', { for: 'ac-town' }, t('ac_town')), el('div', { class: 'add-place' }, input, list), el('small', {}, t('ac_town_hint')));
}
const pair = (...fields) => el('div', { class: 'field-pair' }, fields);
function profileFields(p) {
  const year = new Date().getFullYear(), years = Array.from({ length: 100 }, (_, i) => [String(year - 8 - i), String(year - 8 - i)]);
  return [el('p', { class: 'hint' }, t('ac_blank')),
    pair(textField('first_name', 'ac_first', { autocomplete: 'given-name', maxlength: 60, value: p.first_name || null }), textField('last_name', 'ac_last', { autocomplete: 'family-name', maxlength: 60, value: p.last_name || null })),
    pair(selectField('birth_year', 'ac_birth', [['', t('ac_unset')], ...years], p.birth_year ? String(p.birth_year) : ''),
      selectField('gender', 'ac_gender', [['', t('ac_unset')], ['woman', t('ac_woman')], ['man', t('ac_man')], ['other', t('ac_else')]], p.gender || '')),
    townField(p.town),
    pair(textField('postal_code', 'ac_post', { autocomplete: 'postal-code', maxlength: 12, value: p.postal_code || null }), countryField('country', 'ac_country', p.country || ''))];
}
/* Kto mesto napísal a hneď uložil, dostane prvé, ktoré sedí. Neznáme mesto sa neprehltne. */
async function profileValues(box) {
  const input = box.querySelector('#ac-town'), text = input.value.trim();
  if (!input.town && text) {
    const [p] = await api('/towns?q=' + encodeURIComponent(text));
    if (!p) throw new Error(t('town_none'));
    input.town = { label: p.label, lat: p.lat, lon: p.lon };
    input.value = p.label;
    setCountry(input, p.code);
  }
  const value = name => box.querySelector('#ac-' + name).value;
  return { ...Object.fromEntries(['first_name', 'last_name', 'gender', 'postal_code', 'country'].map(name => [name, value(name)])), birth_year: +value('birth_year') || null, town: input.town };
}

/* ---------- prihlasovacia obrazovka ---------- */
const link = (label, action) => el('button', { type: 'button', class: 'link', onclick: action }, t(label));
const GATE = {
  login: { title: 'ac_login', send: 'login', button: 'ac_login', fields: () => [emailField(), passwordField('password', 'ac_password')], more: () => [link('ac_forgot', () => showGate('forgot'))] },
  register: { title: 'ac_register', send: 'register', button: 'ac_register', fields: () => [emailField(), passwordField('password', 'ac_password', true), el('p', { class: 'hint' }, t('ac_agree')), el('p', { class: 'hint' }, t('ac_privacy'))], more: () => [link('terms', showTerms)] },
  forgot: { title: 'ac_forgot_title', text: 'ac_forgot_text', send: 'forgot', button: 'ac_send', fields: () => [emailField()], more: () => [link('back', () => showGate('login'))] },
  code: { title: 'ac_code_title', send: 'confirm', button: 'ac_confirm', fields: () => [el('p', {}, t('ac_code_text', masked(account.waiting.email))), textField('code', 'ac_code', { inputmode: 'numeric', autocomplete: 'one-time-code', maxlength: 12 })],
    more: () => [link('ac_resend', resendCode), link('back', leaveWaiting)] },
  browser: { title: 'ac_google', fields: () => [el('p', {}, t('ac_browser'))], more: () => [link('back', leaveWaiting)] },
  password: { title: 'ac_new_title', send: 'password', button: 'save', fields: () => [passwordField('password', 'ac_new', true)] },
  profile: { title: 'ac_profile', send: 'profile', button: 'save', fields: () => profileFields(account.profile || {}), more: () => [link('back', leaveProfile)] },
};
/* Ktorá obrazovka patrí k stavu účtu. Prázdna: prihlasovanie netreba. */
const neededGate = () => account.recovery ? 'password' : account.user ? (account.profile ? '' : 'profile') : account.waiting ? (account.waiting.kind === 'google' ? 'browser' : 'code') : '';

function showGate(name) {
  gateView = name;
  clearTimeout(gateTimer);
  $('gate').hidden = !name;
  document.body.toggleAttribute('data-gate', !!name);
  if (!name) return $('gate-form').replaceChildren();  // rovnaké polia sú aj v nastaveniach
  const view = GATE[name], entry = name === 'login' || name === 'register', box = $('gate-form');
  box.replaceChildren(...[
    entry ? el('div', { class: 'choices', role: 'group' }, ['login', 'register'].map(k => el('button', { type: 'button', 'aria-pressed': String(k === name), onclick: () => showGate(k) }, t('ac_' + k)))) : el('h2', {}, t(view.title)),
    view.text ? el('p', {}, t(view.text)) : null,
    entry && account.google ? [el('button', { type: 'button', class: 'google', onclick: withGoogle }, t('ac_google')), el('p', { class: 'or' }, t('ac_or'))] : null,
    view.fields(), el('p', { class: 'form-error', id: 'gate-error', role: 'alert', hidden: true }),
    view.button ? el('button', { type: 'submit', class: 'primary', id: 'gate-send' }, t(view.button)) : null,
    el('div', { class: 'gate-more' }, view.more ? view.more() : null),
    account.user ? null : el('div', { class: 'gate-skip' }, link('ac_skip', skipAccount), el('small', {}, t('ac_skip_hint')))].flat(3).filter(Boolean));
  scrollTo(0, 0);
  const first = box.querySelector('input:not([type=checkbox])');
  if (first) first.focus();
  if (name === 'code' || name === 'browser') gateTimer = setTimeout(pollGate, GATE_POLL);
}
const gateError = text => { if (!$('gate-error')) return toast(text); $('gate-error').textContent = text; $('gate-error').hidden = !text; };
async function pollGate() {
  const mine = gateView;
  try { account = await api('/account'); } catch (e) { /* skúsi to znova */ }
  if (gateView !== mine) return;
  if (account.error) { const code = account.error; await leaveWaiting(); return gateError(errorText(code)); }
  if (neededGate() !== mine) return entered();
  gateTimer = setTimeout(pollGate, GATE_POLL);
}
async function sendGate(e) {
  e.preventDefault();
  const view = GATE[gateView], box = $('gate-form'), button = $('gate-send');
  if (!view.send || button.disabled) return;
  button.disabled = true;
  gateError('');
  try {
    account = await accountCall(view.send, gateView === 'profile' ? await profileValues(box) : Object.fromEntries([...box.querySelectorAll('input[name]')].map(i => [i.name, i.value])));
    entered();
  } catch (error) { gateError(error.message); } finally { button.disabled = false; }
}
/* Po každom kroku: ďalšia obrazovka, alebo appka s údajmi z účtu. */
function entered() {
  if (otherPerson()) return freshPage();
  const next = neededGate();
  if (next) return showGate(next);
  showGate('');
  renderSettings();
  useProfile();
  reloadData();
}
async function withGoogle() {
  try { account = await accountCall('google'); showGate('browser'); } catch (e) { gateError(e.message); }
}
async function resendCode() {
  try { account = await accountCall('resend'); toast(t('ac_sent')); } catch (e) { gateError(e.message); }
}
async function leaveWaiting() {
  try { account = await accountCall('cancel'); } catch (e) { account.waiting = null; }
  showGate('login');
}
/* Späť z profilu po registrácii: účet ostane, prihlásiť sa dá kedykoľvek. */
async function leaveProfile() {
  try { await accountCall('logout'); freshPage(); } catch (e) { gateError(e.message); }
}
async function skipAccount() {
  try { account = await accountCall('skip'); } catch (e) { /* appka sa dá používať aj tak */ }
  showGate('');
}
function openAccount() {
  if (account.user) { showPart('account'); $('settings').showModal(); return; }
  askGoogle();
  showGate(neededGate() || 'login');
}
/* Tlačidlo Google sa ukáže, iba keď je v Supabase zapnuté. */
async function askGoogle() {
  const before = account.google;
  try { account = await api('/account?google=1'); } catch (e) { return; }
  const field = $('gate-form').querySelector('input:not([type=checkbox])');
  if (account.google !== before && (gateView === 'login' || gateView === 'register') && field && !field.value) showGate(gateView);
}

/* ---------- po prihlásení ---------- */
function useProfile() {
  const town = account.profile && account.profile.town;
  if (town && !homeTown) { homeTown = town; localStorage.setItem('home', JSON.stringify(town)); renderForm(); }
}
function reloadData() {
  watchSearches(); loadFavorites();
  loadNear().then(() => { if (form.origin) originChanged(form.nearby); });
}
async function checkAccount() {
  const before = account;
  account = await api('/account');
  if (otherPerson()) return freshPage(account.user ? '' : t('e_ac_out'));
  if (account.sync.prefs !== before.sync.prefs && !document.querySelector('dialog[open]')) return location.reload();  // iný jazyk alebo vzhľad z ďalšieho počítača
  if (account.sync.prefs !== before.sync.prefs) account.sync.prefs = before.sync.prefs;  // počká, kým sa okienko zavrie
  if (account.sync.changes !== before.sync.changes) reloadData();
  if (account.sync.state !== before.sync.state || account.sync.at !== before.sync.at) renderSync();
}
async function watchAccount() {
  clearTimeout(watchAccount.timer);
  if (account.user && !gateView) await checkAccount().catch(() => { /* skúsi to znova */ });
  watchAccount.timer = setTimeout(watchAccount, ACCOUNT_POLL);
}

/* ---------- nastavenia, časť Účet ---------- */
function renderSync() {
  const { state, at } = account.sync, line = $('ac-sync');
  if (line) line.textContent = state === 'error' ? t('ac_sync_fail') : state === 'ok' && at ? `${t('ac_sync_ok')} ${ago(at)}` : t('ac_sync_busy');
}
/* Tlačidlo, na ktorom vidno, čo sa práve deje. work vráti text, ktorý na ňom po skončení chvíľu ostane. */
function workButton(label, during, work) {
  return el('button', { type: 'button', onclick: async e => {
    const button = e.currentTarget, busy = () => button.getAttribute('aria-busy') === 'true';
    if (busy()) return;
    let after = '';
    button.style.minWidth = button.offsetWidth + 'px';  // kratší text ním nepohne
    button.setAttribute('aria-busy', 'true');
    button.textContent = t(during);
    try { after = await work(); } catch (error) { toast(error.message); }
    button.removeAttribute('aria-busy');
    button.textContent = t(after || label);
    if (after) setTimeout(() => { if (!busy()) button.textContent = t(label); }, 3000);
  } }, t(label));
}
async function syncNow() {
  await accountCall('sync');
  do { await new Promise(ready => setTimeout(ready, 300)); await checkAccount(); } while (account.user && account.sync.waiting);
  renderSync();
  return account.sync.state === 'ok' ? 'done' : '';  // prečo to nejde, hovorí riadok nad tlačidlom
}
async function saveData() {
  const { path } = await accountCall('export');
  toast(t('ac_exported', path), 20e3, t('open_folder'), () => accountCall('folder').catch(e => toast(e.message)));
  return 'done';
}
function renderAccount() {
  const p = account.profile || {}, box = $('part-account');
  $('account-name').textContent = account.user && p.first_name || t('menu');
  $('menu-account').textContent = t(account.user ? 'my_profile' : 'ac_login');
  $('menu-logout').hidden = !account.user;
  if (!account.user) {
    box.replaceChildren(el('div', { class: 'setting' }, el('p', {}, t('ac_why')), el('div', {}, el('button', { type: 'button', class: 'primary', onclick: () => { $('settings').close(); openAccount(); } }, t('ac_login')))));
    return;
  }
  const saved = el('span', { class: 'hint', role: 'status' });
  const profile = el('form', { class: 'setting', novalidate: true, onsubmit: async e => {
    e.preventDefault();
    try { account = await accountCall('profile', await profileValues(profile)); $('account-name').textContent = account.profile.first_name || t('menu'); saved.textContent = t('ac_saved'); reloadData(); } catch (error) { saved.textContent = error.message; }
  } }, el('h4', {}, t('ac_profile')), profileFields(p), el('div', { class: 'update-line' }, el('button', { type: 'submit' }, t('save')), saved));
  const state = el('span', { class: 'hint', role: 'status' });
  const change = account.user.google ? null : el('form', { class: 'setting', novalidate: true, onsubmit: async e => {
    e.preventDefault();
    const [current, password] = ['current', 'password'].map(k => change.querySelector('#ac-' + k).value);
    try { account = await accountCall('password', { current, password }); change.reset(); change.querySelectorAll('input[name]').forEach(i => { i.type = 'password'; }); state.textContent = t('ac_changed'); } catch (error) { state.textContent = error.message; }
  } }, el('h4', {}, t('ac_change')), passwordField('current', 'ac_current'), passwordField('password', 'ac_new', true), el('div', { class: 'update-line' }, el('button', { type: 'submit' }, t('ac_change')), state));
  box.replaceChildren(...[
    el('div', { class: 'setting' }, el('p', {}, t('ac_signed', masked(account.user.email))), el('p', { class: 'hint', id: 'ac-sync', role: 'status' }), el('div', { class: 'update-line' },
      workButton('ac_sync_now', 'ac_syncing', syncNow), workButton('ac_export', 'loading', saveData))),
    profile, change,
    el('div', { class: 'setting' }, el('h4', {}, t('forget')), el('p', { class: 'hint' }, t('ac_privacy')), el('div', { class: 'update-line' },
      el('button', { type: 'button', onclick: logout }, t('ac_logout')),
      el('button', { type: 'button', onclick: () => sure('ac_logout_all', '', d => ({ wipe: d, everywhere: true })) }, t('ac_logout_all')),
      el('button', { type: 'button', class: 'danger', onclick: () => sure('ac_delete', 'ac_delete_text', null) }, t('ac_delete'))))].filter(Boolean));
  renderSync();
}
const logout = () => sure('ac_logout', '', d => ({ wipe: d }));
/* Potvrdenie odhlásenia alebo zmazania účtu. options: z odškrtnutia spraví údaje, null pri zmazaní. */
function sure(title, text, options) {
  $('account-sure-title').textContent = $('account-sure-yes').textContent = t(title);
  $('account-sure-text').textContent = text ? t(text) : '';
  $('account-sure-text').hidden = !text;
  $('account-sure-box').hidden = !options;
  $('account-sure-tick').checked = false;
  $('account-sure-error').hidden = true;
  $('account-sure-yes').className = options ? 'primary' : 'danger';
  $('account-sure-yes').onclick = async () => {
    $('account-sure-yes').disabled = true;
    try {
      account = await accountCall(options ? 'logout' : 'delete', options ? options($('account-sure-tick').checked) : {});
      freshPage(options ? '' : t('ac_deleted'));
    } catch (e) { $('account-sure-error').textContent = e.message; $('account-sure-error').hidden = false; } finally { $('account-sure-yes').disabled = false; }
  };
  $('account-sure').showModal();
}

function setupAccount() {
  $('gate-form').addEventListener('submit', sendGate);
  $('open-account').addEventListener('click', openAccount);
  $('menu-logout').addEventListener('click', logout);
  const needed = neededGate(), say = sessionStorage.getItem('say');
  if (say) { toast(say, 8e3); sessionStorage.removeItem('say'); }
  if (needed || !account.user && !account.skipped) { showGate(needed || 'login'); askGoogle(); }
  watchAccount.timer = setTimeout(watchAccount, ACCOUNT_POLL);
}
