/* Vyhľadávací pás: dĺžka pobytu, cestujúci a odoslanie. Miesta sú v places.js, kalendár v calendar.js. */
const form = { origin: null, dest: null, nearby: [], around: [], from: null, to: null, exact: false, other: [null, null], oneway: false, days: [], nights: 0, nights_to: null, flex: 0, bags: [], adults: 1, children: 0, infants: 0, child_ages: [], cabin: 'economy', direct: true, via: true, max_stops: null, self_transfer: false, homeOn: false, home: null, hours: false, split: 0, jaw: '', back_from: [], month: iso(new Date()).slice(0, 7) };
const CABINS = ['economy', 'premiumeconomy', 'business', 'first'];
const STOP_OPTIONS = () => [[null, t('stops_any')], [0, t('stops_0')], ['via', t('kind_via_only')], [1, t('stops_1')], [2, t('stops_2')]];
const kindsOf = f => f.direct && f.via ? 'both' : f.direct ? 'direct' : 'via';
const STAYS = [3, 7, 10, 14, 21];
const SPREAD = 30;
const FLEX = [1, 3];
const BAGS = () => [['cabin', t('f_cabin')], ['checked', t('f_checked')]];

/* ---------- vyskakovacie okienka pásu ---------- */
const POPS = [['when-btn', 'when-pop'], ['stay-btn', 'stay-pop'], ['who-btn', 'who-pop']];
function closePops() {
  if (!$('stay-pop').hidden || !$('who-pop').hidden) loadAhead();  // dĺžka pobytu alebo cestujúci sa mohli zmeniť
  for (const [b, p] of POPS) { $(p).hidden = true; $(b).setAttribute('aria-expanded', 'false'); }
}
function setupPops() {
  for (const [b, p] of POPS) {
    $(b).addEventListener('click', () => { const open = $(p).hidden; closePops(); $(p).hidden = !open; $(b).setAttribute('aria-expanded', String(open)); if (open && p === 'when-pop') askPrices(); });
    $(p).addEventListener('keydown', e => { if (e.key === 'Escape') { closePops(); $(b).focus(); } });
    $(p).querySelector('[data-close]').addEventListener('click', () => { closePops(); $(b).focus(); });
  }
  document.addEventListener('pointerdown', e => { if (!e.target.closest('.seg')) closePops(); });
}

/* ---------- dĺžka pobytu ---------- */
/* Prvý deň je odlet a druhý návrat: presné dátumy, alebo keď dĺžku pobytu nikto nezadal. */
const byDates = () => form.exact || !form.oneway && !form.nights;
const stayText = (a, b) => b == null || b === a ? t('days', a) : t('days_range', a, b);
const flexText = (nights, flex) => `${t('days', nights)} ±${flex}`;
const tripText = p => p.oneway ? t('trip_oneway') : p.flex ? flexText(p.stay ?? p.nights, p.flex) : stayText(p.nights, p.nights_to);
const periodText = p => p.date_from === p.date_to ? dayFull(p.date_from) : `${dayFull(p.date_from)} – ${dayFull(p.date_to)}`;
function renderStay() {
  const range = form.nights_to != null, both = byDates() && form.from && form.to;  // pri presných dátumoch noci vyplynú z kalendára
  $('stay-text').textContent = form.oneway ? t('no_return') : both ? t('days', daysBetween(form.from, form.to)) : form.exact ? '–' : form.nights ? tripText(form) : t('stay_empty');
  $('stay-text').classList.toggle('empty', form.oneway || byDates() && !both);
  $('stay-btn').disabled = form.oneway || form.exact;
  choices($('stay-mode'), [[false, t('stay_exact')], [true, t('stay_range')]], range, on => {
    if (on) form.nights = form.nights || 14;
    form.nights_to = on ? Math.min(180, form.nights + 4) : null;
    form.flex = 0;
    renderForm();
    $('nights').value = form.nights || ''; $('nights-to').value = form.nights_to ?? '';
    $('nights').focus();
  });
  $('stay-to').hidden = !range;
  $('stay-from-label').textContent = range ? t('stay_from') : t('stay_length');
  $('stay-presets').hidden = range;
  choices($('stay-presets'), STAYS.map(n => [n, t('days', n)]), form.nights, n => {  // druhé kliknutie výber zruší a platia dátumy
    form.nights = form.nights === n ? 0 : n;
    if (!form.nights) form.flex = 0;
    $('nights').value = form.nights || '';
    renderForm();
  });
  $('stay-flex').hidden = range || !form.nights;
  choices($('stay-flex'), FLEX.map(n => [n, `±${t('days', n)}`]), form.flex, n => { form.flex = form.flex === n ? 0 : n; renderStay(); renderEstimate(); });
}

/* ---------- cestujúci ---------- */
function stepper(key, label, hint, min, max) {
  const change = by => {
    form[key] = Math.min(max, Math.max(min, form[key] + by));
    form.infants = Math.min(form.infants, form.adults);  // každé dieťa do 2 rokov sedí niekomu na kolenách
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

/* Rovnaký výpočet ako plan_jobs na serveri: koľko požiadaviek hľadanie potrebuje. quick: prvé ceny, all: presné ceny, lower: druhá kontrola, hours: presné hodiny, jaw: rozbité lety. */
function plannedJobs() {
  if (byDates()) return form.from && form.to && anywhere(form.dest) ? { departures: 1, places: true, all: SETTINGS.countries[form.dest.kiwi] } : null;  // pár sekúnd
  const low = form.oneway ? 0 : form.flex ? Math.max(1, form.nights - form.flex) : form.nights, top = form.oneway ? 0 : form.flex ? form.nights + form.flex : Math.max(low, form.nights_to ?? low);
  if (!form.from || !form.to || !low && !form.oneway) return null;
  const last = daysBetween(form.from, form.to), airports = 1 + form.nearby.length;
  let departures = 0, exact = 0;
  for (let i = 0; i + low <= last; i++) if (flyDay(addDays(form.from, i))) { departures++; exact += Math.min(top, last - i) - low + 1; }
  if (anywhere(form.dest)) return { departures, places: true, all: SETTINGS.countries[form.dest.kiwi] };
  const several = !form.flex && (top > low || airports > 1);
  return { departures, quick: several ? departures : Math.ceil(departures / 7), all: exact * airports + (several ? departures : 0), lower: Math.ceil(departures * airports * SETTINGS.speed.check),
    hours: form.hours && canAskHours() ? Math.ceil(departures * airports * SETTINGS.hours_each[+(seats(form) > 2)]) : 0,
    split: form.split && form.adults > 1 ? SETTINGS.split_each * Math.min(SETTINGS.split_days, departures) + 2 * Math.ceil(departures / 7) : 0,
    jaw: form.jaw && canJaw() && jawPossible() ? Math.ceil(departures * SETTINGS.jaw_each[form.jaw]) : 0 };
}

function renderForm() {
  choices($('when-mode'), [[false, t('when_flex')], [true, t('when_exact')]], form.exact, exactMode);
  $('cal-hint').textContent = t(byDates() ? 'exact_hint' : 'cal_hint');
  $('cal-hint').hidden = form.exact && form.oneway;
  $('fly-days-box').hidden = byDates();
  $('months').replaceChildren(...[...Array(12)].map((_, i) => {
    const m = shiftMonth(thisMonth(), i), on = form.exact ? m === form.month : form.from && form.to && m >= form.from.slice(0, 7) && m <= form.to.slice(0, 7);
    return el('button', { type: 'button', 'aria-pressed': String(!!on), onclick: () => pickMonth(m) }, dateText(m + '-01', { month: 'short' }) + (m.slice(0, 4) !== thisMonth().slice(0, 4) ? ` ${m.slice(0, 4)}` : ''));
  }));
  $('cal').replaceChildren(monthGrid(form.month), monthGrid(shiftMonth(form.month, 1)));
  $('cal-prev').disabled = form.month <= thisMonth();
  $('cal-next').disabled = form.month >= shiftMonth(thisMonth(), 11);
  const single = form.exact && form.oneway, period = !form.from ? '' : single ? dayFull(form.from) : `${dayFull(form.from)} – ${form.to ? dayFull(form.to) : '…'}`;
  $('when-text').textContent = period || (single ? t('c_dep') : byDates() ? `${t('c_dep')} – ${t('c_ret')}` : t('when_empty'));
  $('when-text').classList.toggle('empty', !period);
  $('when-label').textContent = form.exact ? t('when_exact') : form.days.length && !byDates() ? t('when_days', daysList(form.days)) : t('when');
  choices($('fly-days'), [...weekdays(3).entries()], new Set(form.days), d => {
    form.days = form.days.includes(d) ? form.days.filter(x => x !== d) : [...form.days, d].sort();
    if (form.days.length === 7) form.days = [];
    renderForm();
  });
  choices($('trip'), [[false, t('trip_return')], [true, t('trip_oneway')]], form.oneway, v => { form.oneway = v; if (form.exact) form.to = v ? form.from : null; renderForm(); });
  $('cal-text').textContent = form.from && !form.to && !byDates() ? `${dayFull(form.from)}, ${t('pick_end')}` : period + (byDates() && !single && form.to ? `, ${t('days', daysBetween(form.from, form.to))}` : '');

  $('steppers').replaceChildren(...[stepper('adults', t('adults'), '', 1, 9 - form.children), stepper('children', t('children'), t('children_age'), 0, 9 - form.adults), ageSelects(), stepper('infants', t('infants'), t('infants_age'), 0, Math.min(4, form.adults))].filter(Boolean));
  choices($('cabins'), CABINS.map(c => [c, t(c)]), form.cabin, c => { form.cabin = c; renderForm(); });
  $('who-text').textContent = `${t('n_people', persons(form))}, ${lower(t(form.cabin))}`;
  // Priame, s prestupom alebo oboje. Aspoň jedno musí byť zapnuté.
  choices($('kinds'), [['direct', t('kind_direct')], ['via', t('kind_via')]], new Set(['direct', 'via'].filter(k => form[k])), k => {
    form[k] = !form[k];
    if (!form.direct && !form.via) form[k === 'direct' ? 'via' : 'direct'] = true;
    renderForm();
  });
  $('stops-box').hidden = !form.via;
  choices($('stops'), [[null, t('stops_any')], [1, t('stops_1')], [2, t('stops_2')]], form.max_stops, s => { form.max_stops = s; renderForm(); });
  choices($('bags'), BAGS(), new Set(form.bags), b => { form.bags = form.bags.includes(b) ? form.bags.filter(x => x !== b) : [...form.bags, b].sort(); renderForm(); });
  $('self-transfer').checked = form.self_transfer;
  $('self-transfer').parentElement.title = t('self_transfer_hint');
  showHome('home-', form.homeOn, form.home || homeTown);
  for (const key of ['origin', 'dest']) if (form[key]) $(key).value = form[key].label;
  renderStay(); renderNearby(); renderEstimate(); paintPrices();
  if (calendarOpen()) askPrices();
}
function renderEstimate() {
  renderHours(); renderSplit(); renderJaw();
  const n = plannedJobs(), all = n && !n.places ? n.all + n.lower + n.hours + n.split + n.jaw : 0, box = $('estimate'), { burst, fast } = SETTINGS.speed;
  const seconds = jobs => Math.min(jobs, burst) * fast + Math.max(0, jobs - burst) * SETTINGS.speed[form.cabin], time = jobs => duration(seconds(jobs));
  const tooMany = n && n.all > SETTINGS.max_jobs;
  box.classList.toggle('warn', !!tooMany);
  box.textContent = !n ? '' : n.departures < 1 ? t('no_fit') : n.places ? t('estimate_places', n.all, time(n.all)) : tooMany ? errorText('too_long', [n.all, SETTINGS.max_jobs])
    : seconds(all) < 60 ? t('estimate', n.departures, time(all)) : t('estimate_two', n.departures, time(n.quick), time(all));
}

/* Presné dátumy alebo obdobie. Každý spôsob si pamätá svoje dni. */
function exactMode(on) {
  if (on === form.exact) return;
  [form.exact, form.other, form.from, form.to] = [on, [form.from, form.to], ...form.other];
  if (on && form.oneway) form.to = form.from; else if (on && form.from === form.to) form.to = null;
  renderForm();
  $('when-mode').querySelector('[aria-pressed="true"]').focus();
}

/* Vyplní pás údajmi uloženého hľadania, aby sa dalo upraviť. */
function fillForm(p) {
  Object.assign(form, { origin: p.origin, dest: p.dest, nearby: p.nearby.slice(0, SETTINGS.max_origins - 1), from: p.date_from, to: p.date_to, exact: p.exact, other: p.exact === form.exact ? form.other : [null, null], oneway: p.oneway, days: [...p.days],
    nights: p.exact ? form.nights : (p.flex ? p.stay : p.nights) || form.nights, nights_to: !p.flex && p.nights_to > p.nights ? p.nights_to : null, flex: p.flex, bags: [...p.bags],
    adults: p.adults, children: p.children, infants: p.infants, child_ages: [...p.child_ages], cabin: p.cabin, direct: p.kinds !== 'via', via: p.kinds !== 'direct', max_stops: p.max_stops || null, self_transfer: p.self_transfer, homeOn: p.home === undefined ? form.homeOn : !!p.home, home: p.home || null, hours: p.hours, split: p.split, jaw: p.jaw, back_from: [...p.back_from] });
  backOf = p.dest.kiwi;
  const m = p.date_from.slice(0, 7);
  form.month = m < thisMonth() ? thisMonth() : m;
  $('nights').value = form.nights || '';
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
/* Z tabuľky okolitých dní: to isté zadanie v iné dni. */
function searchDays(dep, ret) {
  fillForm(state.data.params);
  [form.from, form.to] = [dep, ret];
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
    stopPrices();  // zásoba otázok ostane hľadaniu
    const body = { ...tripBody(), date_from: form.from, date_to: form.to, home: form.homeOn ? form.home || homeTown || {} : null, hours: form.hours && canAskHours(), split: form.adults > 1 ? form.split : 0, ...await jawBody() };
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
  setupPlace('origin'); setupPlace('dest'); setupPlace('extra'); setupPlace('back'); setupPops();
  try { form.origin = JSON.parse(localStorage.getItem('origin')); } catch (e) { /* poškodený záznam sa ignoruje */ }
  if (form.origin) api(`/place?type=${form.origin.type}&kiwi=${encodeURIComponent(form.origin.kiwi)}`).then(p => {  // názov z minula môže byť v inom jazyku
    if (p && form.origin && p.kiwi === form.origin.kiwi) { form.origin = p; $('origin').value = p.label; }
  }).catch(() => {});
  $('form').addEventListener('submit', submitForm);
  for (const [id, key] of [['nights', 'nights'], ['nights-to', 'nights_to']]) {
    $(id).addEventListener('input', e => { form[key] = /^\d+$/.test(e.target.value) ? +e.target.value : key === 'nights' ? 0 : form.nights; if (!form.nights) form.flex = 0; renderForm(); });
    $(id).addEventListener('change', () => {  // rozsah napísaný naopak sa otočí
      if (form.nights_to != null && form.nights_to < form.nights) [form.nights, form.nights_to] = [form.nights_to, form.nights];
      if (form.nights_to != null) form.nights_to = Math.min(form.nights_to, form.nights + SPREAD);
      $('nights').value = form.nights || ''; $('nights-to').value = form.nights_to ?? '';
      renderForm();
    });
  }
  $('nights').value = form.nights || '';
  setupHome('home-', (on, town) => { form.homeOn = on; form.home = town; showHome('home-', on, town); });
  $('self-transfer').addEventListener('change', e => { form.self_transfer = e.target.checked; });
  $('hours-on').addEventListener('change', e => { form.hours = e.target.checked; renderEstimate(); });
  $('split-on').addEventListener('change', e => { form.split = e.target.checked ? 3 : 0; renderEstimate(); });
  $('jaw-on').addEventListener('change', e => { form.jaw = e.target.checked ? 'save' : ''; renderEstimate(); });
  $('cal-prev').addEventListener('click', () => { form.month = shiftMonth(form.month, -1); renderForm(); });
  $('cal-next').addEventListener('click', () => { form.month = shiftMonth(form.month, 1); renderForm(); });
  $('swap').addEventListener('click', () => {
    if (anywhere(form.dest)) return toast(t('e_pick_origin'));  // odkiaľkoľvek sa hľadať nedá
    [form.origin, form.dest] = [form.dest, form.origin];
    for (const key of ['origin', 'dest']) $(key).value = form[key] ? form[key].label : '';
    originChanged();
  });
  renderForm();
  originChanged();
}
