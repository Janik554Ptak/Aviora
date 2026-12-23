/* Vyhľadávací pás: miesta, kalendár obdobia, dĺžka pobytu, cestujúci. */
const form = { origin: null, dest: null, nearby: [], around: [], from: null, to: null, oneway: false, days: [], nights: 20, nights_to: null, adults: 1, children: 0, infants: 0, child_ages: [], cabin: 'economy', direct: true, via: true, max_stops: null, self_transfer: false, month: iso(new Date()).slice(0, 7) };
const CABINS = ['economy', 'premiumeconomy', 'business', 'first'];
const STOP_OPTIONS = () => [[null, t('stops_any')], [0, t('stops_0')], ['via', t('kind_via_only')], [1, t('stops_1')], [2, t('stops_2')]];
const kindsOf = f => f.direct && f.via ? 'both' : f.direct ? 'direct' : 'via';
const STAYS = [3, 7, 10, 14, 21];
const SPREAD = 30;

/* ---------- miesta ---------- */
const plainText = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const commits = {};  // potvrdenie rozpísaného miesta pred odoslaním

function setupPlace(key) {
  const input = $(key), list = $(key + '-options');
  let items = [], active = -1, seq = 0, typed = '', pending = Promise.resolve();
  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; };
  const pick = place => {
    if (key === 'extra') { items = []; typed = input.value = ''; close(); addOrigin(place); return; }
    form[key] = place; items = []; input.value = placeName(place); close(); if (key === 'origin') originChanged(); else renderEstimate(); };
  const mark = () => [...list.children].forEach((li, i) => {
    li.setAttribute('aria-selected', i === active);
    if (i === active) li.scrollIntoView({ block: 'nearest' });
  });
  const load = async complete => {
    const mine = ++seq;
    typed = input.value;
    const empty = !typed.trim();
    const found = empty && key !== 'dest' ? [] : await api(`/places?for=${key === 'dest' ? 'dest' : 'origin'}&q=${encodeURIComponent(typed)}`).catch(() => []);
    if (mine !== seq) return;
    items = key === 'extra' ? found.filter(p => p.type === 'airport' || p.type === 'city') : found;
    if (document.activeElement !== input) return;
    // Zvyšok názvu sa doplní rovno do poľa a ostane označený, takže ďalšie písmeno ho prepíše.
    const best = !empty && items[0] && placeName(items[0]);
    if (complete && best && !items[0].weak && input.selectionEnd === typed.length && plainText(best).startsWith(plainText(typed)) && best.length > typed.length) {
      input.value = typed + best.slice(typed.length);
      input.setSelectionRange(typed.length, best.length);
    }
    list.replaceChildren(...items.map(p => el('li', { role: 'option', class: p.child ? 'child' : null, onmousedown: e => { e.preventDefault(); pick(p); } },
      el('span', {}, placeName(p)), el('small', {}, placeDetail(p)))));
    if (!items.length && typed.trim()) list.replaceChildren(el('li', { class: 'nothing', 'aria-disabled': 'true' }, t('place_none')));
    active = items.length && !empty ? 0 : -1;
    mark();
    list.hidden = empty && !items.length;
    input.setAttribute('aria-expanded', String(!list.hidden));
  };
  commits[key] = async sure => {
    // Kto napíše miesto a neklikne naň, dostane prvú možnosť. Pri slabej zhode iba po stlačení Enter.
    await pending;
    if (!form[key] && items.length && (typed.trim() ? sure || !items[0].weak : sure && active >= 0)) pick(items[Math.max(active, 0)]);
  };
  input.addEventListener('input', e => { form[key] = null; items = []; active = -1;  // starý zoznam už neplatí
     if (key === 'origin') originChanged(); pending = load(!/^delete/.test(e.inputType || '')); });
  input.addEventListener('focus', () => { closePops(); input.select(); if (!input.value.trim()) pending = load(false); });
  input.addEventListener('blur', () => { if (key !== 'extra') commits[key](); close(); });
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && (!form[key] || key === 'extra')) { e.preventDefault(); commits[key](true); return; }
    if (list.hidden || !items.length) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      active = (active + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      mark(); e.preventDefault();
    } else if (e.key === 'Escape') close();
  });
}

/* Ďalšie miesta odletu: ponúkne letiská v okolí (pri Viedni Bratislavu), pridať sa dá hociktoré. */
async function originChanged(keep) {
  const place = form.origin, mine = originChanged.seq = (originChanged.seq || 0) + 1;
  if (!keep) form.nearby = [];
  form.around = keep || [];
  renderNearby(); renderEstimate();
  if (!place) return;
  const found = await api(`/nearby?type=${place.type}&kiwi=${encodeURIComponent(place.kiwi)}`).catch(() => []);
  if (mine !== originChanged.seq) return;
  form.around = [...form.nearby.filter(p => !found.some(x => x.kiwi === p.kiwi)), ...found];
  renderNearby();
}
function renderNearby() {
  const on = new Set(form.nearby.map(p => p.kiwi)), full = 1 + on.size >= SETTINGS.max_origins;
  $('nearby').hidden = !form.origin;
  $('add-place').hidden = full;
  $('origins-note').textContent = full ? t('origins_max', SETTINGS.max_origins) : '';
  choices($('nearby-list'), form.around.map(p => [p.kiwi, [placeName(p), p.km ? el('small', {}, `${p.km} km`) : null].filter(Boolean)]), on, code => {
    form.nearby = on.has(code) ? form.nearby.filter(p => p.kiwi !== code) : [...form.nearby, form.around.find(p => p.kiwi === code)];
    renderNearby(); renderEstimate();
  });
  if (full) for (const b of $('nearby-list').children) b.disabled = b.getAttribute('aria-pressed') !== 'true';
}
function addOrigin(place) {
  if (place.kiwi === form.origin.kiwi) return;
  if (!form.around.some(p => p.kiwi === place.kiwi)) form.around = [place, ...form.around];
  if (!form.nearby.some(p => p.kiwi === place.kiwi)) form.nearby = [...form.nearby, place];
  renderNearby(); renderEstimate();
}
const anywhere = p => !!p && p.type === 'anywhere';
const flyDay = day => !form.days.length || form.days.includes((parseDay(day).getDay() + 6) % 7);

/* ---------- vyskakovacie okienka pásu ---------- */
const POPS = [['when-btn', 'when-pop'], ['stay-btn', 'stay-pop'], ['who-btn', 'who-pop']];
function closePops() { for (const [b, p] of POPS) { $(p).hidden = true; $(b).setAttribute('aria-expanded', 'false'); } }
function setupPops() {
  for (const [b, p] of POPS) {
    $(b).addEventListener('click', () => { const open = $(p).hidden; closePops(); $(p).hidden = !open; $(b).setAttribute('aria-expanded', String(open)); if (open && p === 'when-pop') askPrices(); });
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
    return el('button', { type: 'button', 'data-day': day, disabled: day <= today, class: (edge ? 'edge' : inside ? 'inside' : '') + (flyDay(day) ? '' : ' skip'), 'aria-label': dateText(day, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }), 'aria-pressed': String(!!edge),
      style: i === 0 ? `grid-column: ${skip + 1}` : null, onclick: () => pickDay(day) }, el('span', {}, String(i + 1)), el('small'));
  });
  return el('div', {}, el('h3', {}, `${monthName(m + '-01')} ${m.slice(0, 4)}`), el('div', { class: 'days' }, weekdays, cells));
}

/* ---------- farby dní podľa ceny ---------- */
const dayPrices = { key: '', days: {}, left: 0, error: null };
const tripBody = () => ({ origin: form.origin, dest: form.dest, nearby: form.nearby, oneway: form.oneway, days: form.days, nights: form.nights || null, nights_to: form.nights_to, adults: form.adults, children: form.children,
  infants: form.infants, child_ages: form.child_ages, cabin: form.cabin, kinds: kindsOf(form), max_stops: form.via ? form.max_stops : 0, self_transfer: form.self_transfer });

/* Kým je kalendár otvorený, pýta sa na ceny dvoch zobrazených mesiacov. */
async function askPrices() {
  clearTimeout(askPrices.timer);
  const mine = askPrices.seq = (askPrices.seq || 0) + 1;
  if ($('when-pop').hidden) return;
  const body = tripBody(), key = JSON.stringify({ ...body, origin: form.origin && form.origin.kiwi, dest: form.dest && form.dest.kiwi });
  if (key !== dayPrices.key) Object.assign(dayPrices, { key, days: {}, left: 0, error: null });
  if (form.origin && form.dest && (form.nights || form.oneway)) {
    try {
      const got = await api('/calendar', { method: 'POST', body: { ...body, from: form.month + '-01', to: monthEnd(shiftMonth(form.month, 1)) } });
      if (mine !== askPrices.seq) return;
      Object.assign(dayPrices.days, got.days);
      dayPrices.left = got.left; dayPrices.error = got.error ? errorText(got.error) : null;
    } catch (e) {
      if (mine !== askPrices.seq) return;
      dayPrices.left = 0; dayPrices.error = e.message;
    }
    if (dayPrices.left || dayPrices.error) askPrices.timer = setTimeout(askPrices, dayPrices.left ? 700 : 10000);  // po chybe to skúša ďalej
  }
  paintPrices();
}

/* Tretina najlacnejších dní je zelená, tretina najdrahších červená. Pri malých rozdieloch rozhoduje vzdialenosť od najnižšej ceny. */
function priceLimits(prices) {
  const list = [...prices].sort((a, b) => a - b), at = share => list[Math.floor(share * (list.length - 1))];
  return [Math.max(at(1 / 3), list[0] * 1.08), Math.max(at(2 / 3), list[0] * 1.25)];
}
function paintPrices() {
  const known = Object.values(dayPrices.days).map(d => d.price).filter(p => p != null), limits = known.length >= 4 ? priceLimits(known) : null;
  for (const button of $('cal').querySelectorAll('[data-day]')) {
    const day = dayPrices.days[button.dataset.day], price = day && !button.disabled ? day.price : undefined, note = button.lastElementChild;
    const level = price != null && limits && flyDay(button.dataset.day) ? (price <= limits[0] ? 'c1' : price <= limits[1] ? 'c2' : 'c3') : null;
    button.classList.remove('c1', 'c2', 'c3', 'rough');
    if (level) button.classList.add(level);
    if (price != null && !day.exact) button.classList.add('rough');
    note.textContent = price != null ? Math.round(price).toLocaleString(LOCALE()) : day && day.exact && !button.disabled ? '–' : '';
    button.title = price != null ? `${day.exact ? '' : t('about') + ' '}${euro(price)}` : day && day.exact ? t('no_flight') : '';
  }
  $('cal-status').textContent = !form.origin || !form.dest ? t('cal_need') : !form.nights && !form.oneway ? t('stay_empty') : dayPrices.error && !dayPrices.left ? dayPrices.error
    : [t('cal_what', tripText(form).toLowerCase()), persons(form) > 1 ? t('note_all') : null, dayPrices.left ? t('cal_left', dayPrices.left) : null].filter(Boolean).join(' ');
}

/* ---------- dĺžka pobytu ---------- */
const stayText = (a, b) => b == null || b === a ? t('days', a) : t('days_range', a, b);
const tripText = p => p.oneway ? t('trip_oneway') : stayText(p.nights, p.nights_to);
function renderStay() {
  const range = form.nights_to != null;
  $('stay-text').textContent = form.oneway ? t('no_return') : form.nights ? stayText(form.nights, form.nights_to) : t('stay_empty');
  $('stay-text').classList.toggle('empty', form.oneway);
  $('stay-btn').disabled = form.oneway;
  choices($('stay-mode'), [[false, t('stay_exact')], [true, t('stay_range')]], range, on => {
    form.nights_to = on ? Math.min(180, (form.nights || 14) + 4) : null;
    renderStay(); renderEstimate();
    $('nights').value = form.nights || ''; $('nights-to').value = form.nights_to ?? '';
    $('nights').focus();
  });
  $('stay-to').hidden = !range;
  $('stay-from-label').textContent = range ? t('stay_from') : t('stay_length');
  $('stay-presets').hidden = range;
  choices($('stay-presets'), STAYS.map(n => [n, t('days', n)]), form.nights, n => { form.nights = n; $('nights').value = n; renderStay(); renderEstimate(); });
}

/* ---------- cestujúci ---------- */
function stepper(key, label, hint, min, max) {
  const change = by => {
    form[key] = Math.min(max, Math.max(min, form[key] + by));
    if (key === 'children') form.child_ages = [...Array(form.children)].map((_, i) => form.child_ages[i] ?? 8);
    renderForm(); $('steppers').querySelector(`[data-step="${key}${by}"]`).focus();
  };
  const button = (by, sign, name) => el('button', { type: 'button', class: 'round', 'data-step': key + by, 'aria-disabled': String(by < 0 ? form[key] <= min : form[key] >= max), 'aria-label': `${label}: ${name}`, onclick: () => change(by) }, sign);
  return el('div', { class: 'stepper' }, el('span', {}, label, hint ? el('small', {}, hint) : null), button(-1, '−', t('less')), el('b', { 'aria-live': 'polite' }, String(form[key])), button(1, '+', t('more_n')));
}
function ageSelects() {
  if (!form.children) return null;
  return el('div', { class: 'ages' }, form.child_ages.map((age, i) => el('label', {}, el('small', {}, t('child_age', i + 1)),
    el('select', { onchange: e => { form.child_ages[i] = +e.target.value; } }, [...Array(10)].map((_, n) => el('option', { value: n + 2, selected: n + 2 === age }, t('years', n + 2)))))));
}

/* Rovnaký výpočet ako plan_jobs na serveri: koľko požiadaviek hľadanie potrebuje. */
function plannedJobs() {
  const low = form.oneway ? 0 : form.nights, top = form.oneway ? 0 : Math.max(low, form.nights_to ?? low);
  if (!form.from || !form.to || !low && !form.oneway) return null;
  const last = daysBetween(form.from, form.to), airports = 1 + form.nearby.length;
  let departures = 0, exact = 0;
  for (let i = 0; i + low <= last; i++) if (flyDay(addDays(form.from, i))) { departures++; exact += Math.min(top, last - i) - low + 1; }
  if (anywhere(form.dest)) return { departures, places: true, all: SETTINGS.countries[form.dest.kiwi] };
  const several = top > low || airports > 1;
  return { departures, several, all: exact * airports + (several ? departures : 0) };
}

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
  $('when-label').textContent = form.days.length ? t('when_days', daysList(form.days)) : t('when');
  choices($('fly-days'), [...Array(7)].map((_, i) => [i, weekday(i)]), new Set(form.days), d => {
    form.days = form.days.includes(d) ? form.days.filter(x => x !== d) : [...form.days, d].sort();
    if (form.days.length === 7) form.days = [];
    renderForm();
  });
  choices($('trip'), [[false, t('trip_return')], [true, t('trip_oneway')]], form.oneway, v => { form.oneway = v; renderForm(); });
  $('cal-text').textContent = form.from && !form.to ? `${dayFull(form.from)}, ${t('pick_end')}` : period;

  $('steppers').replaceChildren(...[stepper('adults', t('adults'), '', 1, 9), stepper('children', t('children'), t('children_age'), 0, 8), ageSelects(), stepper('infants', t('infants'), t('infants_age'), 0, 4)].filter(Boolean));
  choices($('cabins'), CABINS.map(c => [c, t(c)]), form.cabin, c => { form.cabin = c; renderForm(); });
  $('who-text').textContent = `${t('n_people', persons(form))}, ${t(form.cabin).toLowerCase()}`;
  // Priame, s prestupom alebo oboje. Aspoň jedno musí byť zapnuté.
  choices($('kinds'), [['direct', t('kind_direct')], ['via', t('kind_via')]], new Set(['direct', 'via'].filter(k => form[k])), k => {
    form[k] = !form[k];
    if (!form.direct && !form.via) form[k === 'direct' ? 'via' : 'direct'] = true;
    renderForm();
  });
  $('stops-box').hidden = !form.via;
  choices($('stops'), [[null, t('stops_any')], [1, t('stops_1')], [2, t('stops_2')]], form.max_stops, s => { form.max_stops = s; renderForm(); });
  $('self-transfer').checked = form.self_transfer;
  $('self-transfer').parentElement.title = t('self_transfer_hint');
  for (const key of ['origin', 'dest']) if (form[key]) $(key).value = placeName(form[key]);
  renderStay(); renderNearby(); renderEstimate(); paintPrices(); askPrices();
}
function renderEstimate() {
  const n = plannedJobs(), speed = SETTINGS.speed[form.cabin], box = $('estimate');
  const tooMany = n && n.all > SETTINGS.max_jobs;
  box.classList.toggle('warn', !!tooMany);
  box.textContent = !n ? '' : n.departures < 1 ? t('no_fit') : n.places ? t('estimate_places', n.all, duration(n.all * speed)) : tooMany ? errorText('too_long', [n.all, SETTINGS.max_jobs])
    : n.several ? t('estimate_two', n.departures, duration(n.departures * speed), duration(n.all * speed)) : t('estimate', n.departures, duration(n.all * speed));
}

/* Vyplní pás údajmi uloženého hľadania, aby sa dalo upraviť. */
function fillForm(p) {
  Object.assign(form, { origin: p.origin, dest: p.dest, nearby: p.nearby.slice(0, SETTINGS.max_origins - 1), from: p.date_from, to: p.date_to, oneway: p.oneway, days: [...p.days], nights: p.nights || form.nights, nights_to: p.nights_to > p.nights ? p.nights_to : null,
    adults: p.adults, children: p.children, infants: p.infants, child_ages: [...p.child_ages], cabin: p.cabin, direct: p.kinds !== 'via', via: p.kinds !== 'direct', max_stops: p.max_stops || null, self_transfer: p.self_transfer });
  const m = p.date_from.slice(0, 7);
  form.month = m < thisMonth() ? thisMonth() : m;
  $('nights').value = form.nights;
  $('nights-to').value = form.nights_to ?? '';
  renderForm();
  originChanged(form.nearby);
}

/* Z výsledkov „Kamkoľvek“: to isté zadanie, ale pre jedno miesto a každý deň. */
function searchThere(place) {
  fillForm(state.data.params);
  form.dest = place;
  renderForm();
  return submitForm();
}
async function submitForm(e) {
  if (e) e.preventDefault();
  closePops();
  $('form-error').hidden = true;
  $('submit').disabled = true;
  try {
    await Promise.all([commits.origin(), commits.dest()]);
    const body = { ...tripBody(), date_from: form.from, date_to: form.to };
    const { id } = await api('/searches', { method: 'POST', body });
    localStorage.setItem('origin', JSON.stringify(form.origin));
    await watchSearches();
    location.hash = id;
  } catch (err) {
    $('form-error').textContent = err.message;
    $('form-error').hidden = false;
    if (!e) toast(err.message);
  } finally { $('submit').disabled = false; }
}

function setupForm() {
  setupPlace('origin'); setupPlace('dest'); setupPlace('extra'); setupPops();
  try { form.origin = JSON.parse(localStorage.getItem('origin')); } catch (e) { /* poškodený záznam sa ignoruje */ }
  if (form.origin) api(`/place?type=${form.origin.type}&kiwi=${encodeURIComponent(form.origin.kiwi)}`).then(p => {  // názov z minula nemusí mať oba jazyky
    if (p && form.origin && p.kiwi === form.origin.kiwi) { form.origin = p; $('origin').value = placeName(p); }
  }).catch(() => {});
  $('form').addEventListener('submit', submitForm);
  for (const [id, key] of [['nights', 'nights'], ['nights-to', 'nights_to']]) {
    $(id).addEventListener('input', e => { form[key] = /^\d+$/.test(e.target.value) ? +e.target.value : key === 'nights' ? 0 : form.nights; renderStay(); renderEstimate(); });
    $(id).addEventListener('change', () => {  // rozsah napísaný naopak sa otočí
      if (form.nights_to != null && form.nights_to < form.nights) [form.nights, form.nights_to] = [form.nights_to, form.nights];
      if (form.nights_to != null) form.nights_to = Math.min(form.nights_to, form.nights + SPREAD);
      $('nights').value = form.nights || ''; $('nights-to').value = form.nights_to ?? '';
      renderStay(); renderEstimate();
    });
  }
  $('nights').value = form.nights;
  $('self-transfer').addEventListener('change', e => { form.self_transfer = e.target.checked; });
  $('cal-prev').addEventListener('click', () => { form.month = shiftMonth(form.month, -1); renderForm(); });
  $('cal-next').addEventListener('click', () => { form.month = shiftMonth(form.month, 1); renderForm(); });
  $('swap').addEventListener('click', () => {
    if (anywhere(form.dest)) return toast(t('e_pick_origin'));  // odkiaľkoľvek sa hľadať nedá
    [form.origin, form.dest] = [form.dest, form.origin];
    for (const key of ['origin', 'dest']) $(key).value = form[key] ? placeName(form[key]) : '';
    originChanged();
  });
  renderForm();
  originChanged();
}
