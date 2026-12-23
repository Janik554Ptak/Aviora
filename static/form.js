/* Vyhľadávací pás: miesta, kalendár obdobia, cestujúci. */
const form = { origin: null, dest: null, from: null, to: null, adults: 1, children: 0, infants: 0, cabin: 'economy', max_stops: null, self_transfer: false, month: iso(new Date()).slice(0, 7) };
const CABINS = ['economy', 'premiumeconomy', 'business', 'first'];
const STOP_OPTIONS = () => [[null, t('stops_any')], [0, t('stops_0')], [1, t('stops_1')], [2, t('stops_2')]];

function setupPlace(key) {
  const input = $(key), list = $(key + '-options');
  let items = [], active = -1, timer, seq = 0;
  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; };
  const pick = place => { form[key] = place; input.value = placeName(place); close(); };
  const mark = () => [...list.children].forEach((li, i) => {
    li.setAttribute('aria-selected', i === active);
    if (i === active) li.scrollIntoView({ block: 'nearest' });
  });
  const load = async () => {
    const mine = ++seq;
    const found = await api('/places?q=' + encodeURIComponent(input.value)).catch(() => []);
    if (mine !== seq || document.activeElement !== input) return;
    items = found;
    list.replaceChildren(...items.map(p => el('li', { role: 'option', onmousedown: e => { e.preventDefault(); pick(p); } }, placeName(p), el('small', {}, placeDetail(p)))));
    active = items.length ? 0 : -1;
    mark();
    list.hidden = !items.length;
    input.setAttribute('aria-expanded', String(!list.hidden));
  };
  input.addEventListener('input', () => { form[key] = null; clearTimeout(timer); timer = setTimeout(load, 130); });
  input.addEventListener('focus', () => { closePops(); input.select(); });
  input.addEventListener('blur', () => {
    // Kto napíše miesto a neklikne, dostane prvú možnosť.
    if (!form[key] && items.length && !list.hidden) pick(items[0]);
    close();
  });
  input.addEventListener('keydown', e => {
    if (list.hidden) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      active = (active + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      mark(); e.preventDefault();
    } else if (e.key === 'Enter' && active >= 0) { pick(items[active]); e.preventDefault(); }
    else if (e.key === 'Escape') close();
  });
}

/* ---------- vyskakovacie okienka pásu ---------- */
const POPS = [['when-btn', 'when-pop'], ['who-btn', 'who-pop']];
function closePops() { for (const [b, p] of POPS) { $(p).hidden = true; $(b).setAttribute('aria-expanded', 'false'); } }
function setupPops() {
  for (const [b, p] of POPS) {
    $(b).addEventListener('click', () => { const open = $(p).hidden; closePops(); $(p).hidden = !open; $(b).setAttribute('aria-expanded', String(open)); });
    $(p).addEventListener('keydown', e => { if (e.key === 'Escape') { closePops(); $(b).focus(); } });
    $(p).querySelector('[data-close]').addEventListener('click', () => { closePops(); $(b).focus(); });
  }
  document.addEventListener('pointerdown', e => { if (!e.target.closest('.seg')) closePops(); });
}

/* ---------- kalendár ---------- */
const monthEnd = m => iso(new Date(+m.slice(0, 4), +m.slice(5), 0, 12));
const shiftMonth = (m, n) => iso(new Date(+m.slice(0, 4), +m.slice(5) - 1 + n, 1, 12)).slice(0, 7);
const thisMonth = () => iso(new Date()).slice(0, 7);

function pickMonth(m) {
  // Ďalší mesiac obdobie predĺži, opätovné kliknutie ho začne odznova.
  let from = m, to = m;
  if (form.from && form.to) {
    const a = form.from.slice(0, 7), b = form.to.slice(0, 7);
    if (m < a) to = b; else if (m > b) from = a;
  }
  const tomorrow = addDays(iso(new Date()), 1);
  form.from = from + '-01' < tomorrow ? tomorrow : from + '-01';
  form.to = monthEnd(to);
  form.month = m > shiftMonth(thisMonth(), 11) ? shiftMonth(m, -1) : m;
  renderForm();
}
function pickDay(day) {
  if (!form.from || form.to) { form.from = day; form.to = null; }
  else if (day < form.from) form.from = day;
  else form.to = day;
  renderForm();
  const again = document.querySelector(`#cal [data-day="${day}"]`);
  if (again) again.focus();
}
function monthGrid(m) {
  const first = parseDay(m + '-01'), skip = (first.getDay() + 6) % 7, count = +monthEnd(m).slice(8), today = iso(new Date());
  const weekdays = [...Array(7)].map((_, i) => el('i', {}, new Date(2024, 0, i + 1).toLocaleDateString(LOCALE(), { weekday: 'short' }).slice(0, 2)));
  const cells = [...Array(count)].map((_, i) => {
    const day = `${m}-${pad(i + 1)}`, edge = day === form.from || day === form.to, inside = form.from && form.to && day > form.from && day < form.to;
    return el('button', { type: 'button', 'data-day': day, disabled: day <= today, class: edge ? 'edge' : inside ? 'inside' : null, 'aria-label': dateText(day, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }), 'aria-pressed': String(!!edge),
      style: i === 0 ? `grid-column: ${skip + 1}` : null, onclick: () => pickDay(day) }, String(i + 1));
  });
  return el('div', {}, el('h3', {}, `${monthName(m + '-01')} ${m.slice(0, 4)}`), el('div', { class: 'days' }, weekdays, cells));
}

/* ---------- cestujúci ---------- */
function stepper(key, label, hint, min, max) {
  const change = by => { form[key] = Math.min(max, Math.max(min, form[key] + by)); renderForm(); $('steppers').querySelector(`[data-step="${key}${by}"]`).focus(); };
  const button = (by, sign, name) => el('button', { type: 'button', class: 'round', 'data-step': key + by, 'aria-disabled': String(by < 0 ? form[key] <= min : form[key] >= max), 'aria-label': `${label}: ${name}`, onclick: () => change(by) }, sign);
  return el('div', { class: 'stepper' }, el('span', {}, label, hint ? el('small', {}, hint) : null), button(-1, '−', t('less')), el('b', { 'aria-live': 'polite' }, String(form[key])), button(1, '+', t('more_n')));
}

const dateCount = () => { const n = +$('nights').value; return form.from && form.to && n ? daysBetween(form.from, form.to) - n + 1 : null; };

function renderForm() {
  $('months').replaceChildren(...[...Array(12)].map((_, i) => {
    const m = shiftMonth(thisMonth(), i), on = form.from && form.to && m >= form.from.slice(0, 7) && m <= form.to.slice(0, 7);
    return el('button', { type: 'button', 'aria-pressed': String(!!on), onclick: () => pickMonth(m) }, dateText(m + '-01', { month: 'short' }) + (m.slice(0, 4) !== thisMonth().slice(0, 4) ? ` ${m.slice(0, 4)}` : ''));
  }));
  $('cal').replaceChildren(monthGrid(form.month), monthGrid(shiftMonth(form.month, 1)));
  $('cal-prev').disabled = form.month <= thisMonth();
  $('cal-next').disabled = form.month >= shiftMonth(thisMonth(), 11);
  const period = form.from ? `${dayFull(form.from)} – ${form.to ? dayFull(form.to) : '…'}` : '';
  $('when-text').textContent = period || t('when_empty');
  $('when-text').classList.toggle('empty', !period);
  $('cal-text').textContent = form.from && !form.to ? `${dayFull(form.from)}, ${t('pick_end')}` : period;

  $('steppers').replaceChildren(stepper('adults', t('adults'), '', 1, 9), stepper('children', t('children'), t('children_age'), 0, 8), stepper('infants', t('infants'), t('infants_age'), 0, 4));
  choices($('cabins'), CABINS.map(c => [c, t(c)]), form.cabin, c => { form.cabin = c; renderForm(); });
  $('who-text').textContent = `${t('n_people', persons(form))}, ${t(form.cabin).toLowerCase()}`;
  choices($('stops'), STOP_OPTIONS(), form.max_stops, s => { form.max_stops = s; renderForm(); });
  $('self-transfer').checked = form.self_transfer;
  $('self-transfer').parentElement.title = t('self_transfer_hint');
  for (const key of ['origin', 'dest']) if (form[key]) $(key).value = placeName(form[key]);
  renderEstimate();
}
function renderEstimate() {
  const n = dateCount();
  $('estimate').textContent = n == null ? '' : n < 1 ? t('no_fit') : t('estimate', n, duration(n * SECONDS_PER_DATE));
}

/* Vyplní pás údajmi uloženého hľadania, aby sa dalo upraviť. */
function fillForm(p) {
  Object.assign(form, { origin: p.origin, dest: p.dest, from: p.date_from, to: p.date_to, adults: p.adults, children: p.children, infants: p.infants, cabin: p.cabin, max_stops: p.max_stops, self_transfer: p.self_transfer });
  const m = p.date_from.slice(0, 7);
  form.month = m < thisMonth() ? thisMonth() : m;
  $('nights').value = p.nights;
  renderForm();
}

async function submitForm(e) {
  e.preventDefault();
  closePops();
  $('form-error').hidden = true;
  $('submit').disabled = true;
  const body = { origin: form.origin, dest: form.dest, nights: $('nights').value === '' ? null : +$('nights').value, date_from: form.from, date_to: form.to,
    adults: form.adults, children: form.children, infants: form.infants, cabin: form.cabin, max_stops: form.max_stops, self_transfer: form.self_transfer };
  try {
    const { id } = await api('/searches', { method: 'POST', body });
    localStorage.setItem('origin', JSON.stringify(form.origin));
    await watchSearches();
    location.hash = id;
  } catch (err) {
    $('form-error').textContent = err.message;
    $('form-error').hidden = false;
  } finally { $('submit').disabled = false; }
}

function setupForm() {
  setupPlace('origin'); setupPlace('dest'); setupPops();
  try { form.origin = JSON.parse(localStorage.getItem('origin')); } catch (e) { /* poškodený záznam sa ignoruje */ }
  $('form').addEventListener('submit', submitForm);
  $('nights').addEventListener('input', renderEstimate);
  $('self-transfer').addEventListener('change', e => { form.self_transfer = e.target.checked; });
  $('cal-prev').addEventListener('click', () => { form.month = shiftMonth(form.month, -1); renderForm(); });
  $('cal-next').addEventListener('click', () => { form.month = shiftMonth(form.month, 1); renderForm(); });
  $('swap').addEventListener('click', () => {
    [form.origin, form.dest] = [form.dest, form.origin];
    for (const key of ['origin', 'dest']) $(key).value = form[key] ? placeName(form[key]) : '';
  });
  renderForm();
}
