/* Výsledky hľadania: jednoduché karty, podrobná tabuľka s filtrami a grafy. */
const TOP = 10, ROWS = 100;
const state = { id: null, data: null, view: 'simple', order: 'cheapest', all: false, scope: 'dates', rows: ROWS, sort: 'price', dir: 1, open: null, manual: null, signature: '' };
const noFilters = () => ({ origin: null, stops: null, price: null, hours: null, times: new Set(), airlines: new Set(), verified: false, jaw: false, bags: null });
let filter = noFilters();

/* Pri ceste iba tam údaje o návrate chýbajú, pri ručne zapísanej cene chýbajú všetky. */
const total = f => f.out_min == null ? null : f.out_min + (f.in_min || 0);
const maxStops = f => f.out_stops == null ? null : Math.max(f.out_stops, f.in_stops || 0);
const longest = f => f.out_min == null ? null : Math.max(f.out_min, f.in_min || 0);
const isPlaces = () => anywhere(state.data.params.dest), isOneway = () => state.data.params.oneway;
const placeOf = f => (state.data.places || {})[f.out_to] || { type: 'airport', kiwi: f.out_to, label: f.out_to, unknown: true };
const stayOf = f => daysBetween(f.dep, f.ret);
const names = f => (f.airlines || '').split(', ').filter(Boolean);
const TIMES = [['night', 0], ['morning', 6], ['afternoon', 12], ['evening', 18]];
const timeOf = f => f.out_dep ? TIMES[Math.floor(+f.out_dep.slice(11, 13) / 6)][0] : null;

const ofKind = (f, kind) => kind == null || (maxStops(f) != null && (kind === 'via' ? maxStops(f) > 0 : maxStops(f) <= kind));

function filtered() {
  return state.data.flights.filter(f =>
    (filter.jaw || !f.open_jaw) &&
    (filter.origin == null || f.origin === filter.origin) &&
    (!filter.verified || f.source === 'skyscanner') &&
    (filter.price == null || f.price <= filter.price) &&
    ofKind(f, filter.stops) &&
    (!filter.bags || (f.source === 'kiwi' && (filter.bags === 'checked' ? f.checked_bags : f.cabin_bags || f.checked_bags) > 0)) &&
    (filter.hours == null || (longest(f) != null && longest(f) <= filter.hours * 60)) &&
    (!filter.times.size || filter.times.has(timeOf(f))) &&
    (!filter.airlines.size || names(f).some(n => filter.airlines.has(n))));
}
const filterCount = () => (filter.origin != null) + (filter.stops != null) + (filter.price != null) + (filter.hours != null) + (filter.times.size > 0) + (filter.airlines.size > 0) + filter.verified + filter.jaw + !!filter.bags;

const groupBy = (list, key) => { const m = new Map(); for (const x of list) { const k = key(x); m.has(k) ? m.get(k).push(x) : m.set(k, [x]); } return m; };
/* Tie isté dni a to isté miesto odletu. Pre ne sa cena overuje. */
const stayKey = f => `${f.dep}|${f.ret}|${f.origin}`;

/* Jeden let pre každý deň odletu, pri hľadaní „Kamkoľvek“ pre každé miesto. Kde je cena overená, orientačné ceny tých istých dní sa už neberú. */
function pickPerDate(flights, order) {
  const pools = [...groupBy([...groupBy(flights, stayKey).values()].flatMap(all => {
    const sky = all.filter(f => f.source === 'skyscanner');
    // Keď je overený iba priamy let, lety s prestupom ostávajú s cenou z Kiwi.
    const pool = !sky.length ? all : sky.every(f => maxStops(f) === 0) ? [...sky, ...all.filter(f => f.source === 'kiwi' && maxStops(f) > 0)] : sky;
    if (order === 'cheapest') return pool;
    const timed = pool.filter(f => total(f) != null);  // ručne zapísaná cena dĺžku letu nemá
    return timed.length ? timed : all.filter(f => total(f) != null);
  }), f => isPlaces() ? placeOf(f).kiwi : f.dep).values()];
  if (!pools.length) return [];
  const every = pools.flat(), minPrice = Math.min(...every.map(f => f.price)), minTime = Math.min(...every.map(f => total(f) ?? Infinity));
  const score = { cheapest: f => f.price, fastest: f => total(f), best: f => .6 * f.price / minPrice + .4 * total(f) / minTime }[order];
  const compare = (a, b) => score(a) - score(b) || a.price - b.price || a.id - b.id;
  return pools.map(p => p.reduce((a, b) => compare(a, b) <= 0 ? a : b)).sort(compare);
}

async function refresh() {
  const id = state.id;
  if (id == null) return;
  clearTimeout(refresh.timer);
  let again = 1200;
  try {
    const data = await api('/searches/' + id);
    if (id !== state.id) return;
    for (const f of data.flights) for (const k of ['airlines', 'out_airlines', 'in_airlines']) f[k] = oneName(f[k]);
    const isNew = !state.data;
    state.data = data;
    if (isNew) fillForm(data.params);
    const signature = JSON.stringify([data.status, data.done, data.verify, data.flights.map(f => f.id).join()]);
    if (signature !== state.signature) { state.signature = signature; render(); }
    const busy = ['queued', 'running'].includes(data.status) || Object.values(data.verify).some(v => v.state === 'queued' || v.state === 'running');
    again = busy ? 1200 : 0;
  } catch (err) {
    toast(err.message); again = 4000;
    if (!state.data) { location.hash = ''; return; }
  }
  if (again && id === state.id) refresh.timer = setTimeout(refresh, again);
}

const isBusy = d => d.status === 'running' || d.status === 'queued';
const peopleText = p => [t('n_adults', p.adults), p.children ? t('n_children', p.children) : null, p.infants ? t('n_infants', p.infants) : null].filter(Boolean).join(', ');
const originText = p => [p.origin, ...p.nearby].map(placeName).join(', ');

function render() {
  const d = state.data, p = d.params, busy = isBusy(d), missing = d.total - d.done + d.failed;
  $('r-title').textContent = `${originText(p)} – ${placeName(p.dest)}`;
  $('r-sub').textContent = [tripText(p), `${dayFull(p.date_from)} – ${dayFull(p.date_to)}`, p.days.length ? t('only_days', daysList(p.days)) : null, peopleText(p), t(p.cabin), t('kinds_' + p.kinds), p.max_stops ? t('max_stops', p.max_stops) : null].filter(Boolean).join(' · ');

  const act = (path, text) => el('button', { type: 'button', onclick: async () => { await api(`/searches/${d.id}/${path}`, { method: 'POST' }).catch(e => toast(e.message)); await watchSearches(); refresh(); } }, text);
  $('r-actions').replaceChildren(...[
    el('button', { type: 'button', id: 'edit-search', 'aria-expanded': String(document.body.classList.contains('editing')), onclick: toggleEdit }, t('edit')),
    busy ? act('stop', t('stop_btn')) : null,
    !busy && !d.past && missing ? act('continue', t('resume', missing)) : null,
    !busy && !d.past && !missing ? act('refresh', t('refresh')) : null,
    el('button', { type: 'button', onclick: askDelete }, t('delete'))].filter(Boolean));

  $('r-progress').hidden = !busy;
  if (busy) {
    const share = d.done / d.total;
    if (!$('r-fly').children.length) $('r-fly').replaceChildren(...flyScene(placeCode(p.origin), placeCode(p.dest), share));
    $('r-fly').querySelector('i').style.width = $('r-fly').querySelector('.plane').style.left = 100 * share + '%';
    $('r-progress').querySelector('p').textContent = d.status === 'queued' ? t('waiting_other') : isPlaces() ? t('progress_places', d.done, d.total, duration(d.left)) : d.rough_left ? t('progress_rough', duration(d.rough_left_s), duration(d.left))
      : p.jobs > d.days.length ? t('progress_exact', d.done, d.total, duration(d.left)) : t('progress', d.done, d.total, duration(d.left));
  } else $('r-fly').replaceChildren();
  const notice = d.past ? t('past_trip') : d.status === 'error' ? `${errorText(d.error)} ${t('try_later')}` : !busy && d.failed ? t('failed_dates', d.failed) : '';
  $('r-notice').hidden = !notice;
  $('r-notice').textContent = notice;
  renderFilters();
  renderView();
}
function toggleEdit() {
  const on = document.body.classList.toggle('editing');
  $('edit-search').setAttribute('aria-expanded', String(on));
  if (on) { scrollTo({ top: 0, behavior: 'smooth' }); $('dest').focus({ preventScroll: true }); }
}

function renderView() {
  const count = filterCount();
  for (const v of ['simple', 'advanced', 'charts']) {
    $('view-' + v).hidden = v !== state.view;
    $('tab-' + v).setAttribute('aria-selected', String(v === state.view));
    $('tab-' + v).tabIndex = v === state.view ? 0 : -1;
  }
  $('filter-note').hidden = !count || state.view === 'advanced';
  $('filter-note').firstElementChild.textContent = t('filters_on', count);
  $('clear').hidden = !count;
  $('filter-toggle').lastElementChild.textContent = t('filters') + (count ? ` (${count})` : '');
  ({ simple: renderSimple, advanced: renderTable, charts: renderCharts })[state.view]();
}
function setView(view) { state.view = view; state.open = null; renderView(); }
function emptyText() {
  return state.data.flights.length ? t('none_filter') : isBusy(state.data) ? t('none_yet') : t('none_found');
}

/* ---------- stav ceny a overenie ---------- */
const jobOf = f => state.data.verify[stayKey(f)];
const working = f => { const j = jobOf(f); return !!j && (j.state === 'queued' || j.state === 'running'); };
function badge(f) {
  const job = jobOf(f);
  if (working(f)) return el('span', { class: 'badge busy' }, t('v_' + job.message));
  if (f.source === 'skyscanner') return [el('span', { class: 'badge ok' }, '✓ ' + t(f.manual ? 'verified_hand' : f.partial ? 'verified_part' : 'verified')), el('small', {}, ago(f.fetched_at))];
  return [el('span', { class: 'badge' }, t('estimated')), el('small', { class: job && job.state === 'failed' ? 'bad' : null }, job && job.state === 'failed' ? t('v_' + job.message) : ago(f.fetched_at))];
}
const skyUrl = f => f.source === 'skyscanner' && f.url || `/api/flights/${f.id}/skyscanner`;
const cheapestKiwi = f => state.data.flights.find(x => x.source === 'kiwi' && !x.open_jaw && stayKey(x) === stayKey(f) && ofKind(x, filter.stops));
/* Opatrný strop: koľko by tie isté dni mali na Skyscanneri stáť najviac. */
const ceiling = f => state.data.gap.safe >= .02 ? Math.ceil(f.price * (1 - state.data.gap.safe)) : null;

async function verify(f) {
  try {
    const res = await api(`/flights/${f.id}/verify`, { method: 'POST', body: { direct: filter.stops === 0 && state.data.params.kinds !== 'direct' } });
    if (res.mode === 'window') refresh();
    else askManual(res.url, price => api(`/flights/${f.id}/manual`, { method: 'POST', body: { price } }).then(refresh));
  } catch (err) { toast(err.message); }
}
function askManual(url, save) {
  state.manual = save;
  $('manual-link').href = url;
  $('manual-price').value = '';
  $('manual-error').hidden = true;
  $('manual').showModal();
}
async function saveManual() {
  try {
    await state.manual($('manual-price').value === '' ? null : +$('manual-price').value);
    $('manual').close();
  } catch (err) { $('manual-error').textContent = err.message; $('manual-error').hidden = false; }
}

function askDelete() {
  $('delete-text').textContent = t('d_text', searchName(state.data.params));
  $('confirm-delete').showModal();
}

function setupResults() {
  for (const v of ['simple', 'advanced', 'charts']) $('tab-' + v).addEventListener('click', () => setView(v));
  document.querySelector('.view-tabs').addEventListener('keydown', e => {
    const list = ['simple', 'advanced', 'charts'], by = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (by) { setView(list[(list.indexOf(state.view) + by + 3) % 3]); $('tab-' + state.view).focus(); }
  });
  $('more').addEventListener('click', () => { state.all = !state.all; renderSimple(); });
  $('more-rows').addEventListener('click', () => { state.rows += ROWS; renderTable(); });
  document.querySelectorAll('[data-clear]').forEach(b => b.addEventListener('click', clearFilters));
  $('f-verified').addEventListener('change', e => { filter.verified = e.target.checked; renderView(); });
  $('f-jaw').addEventListener('change', e => { filter.jaw = e.target.checked; renderFilters(); renderView(); });
  for (const [id, key] of [['f-price', 'price'], ['f-hours', 'hours']]) $(id).addEventListener('input', e => {
    filter[key] = +e.target.value >= +e.target.max ? null : +e.target.value;
    sliderTexts();
    clearTimeout(setupResults.timer);
    setupResults.timer = setTimeout(renderView, 80);
  });
  $('filter-toggle').addEventListener('click', () => { const on = $('view-advanced').classList.toggle('show-filters'); $('filter-toggle').setAttribute('aria-expanded', String(on)); });
  $('manual-save').addEventListener('click', saveManual);
  $('manual-price').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); saveManual(); } });
  $('delete-yes').addEventListener('click', async () => {
    await api('/searches/' + state.id, { method: 'DELETE' }).catch(e => toast(e.message));
    $('confirm-delete').close();
    location.hash = '';
  });
}
