/* Výsledky hľadania: načítanie, výber letov a prepínanie medzi kartami (cards.js), tabuľkou (table.js) a grafmi (chart-view.js). */
const TOP = 10, ROWS = 100;
const state = { id: null, data: null, view: 'simple', order: 'cheapest', all: false, scope: 'dates', rows: ROWS, sort: 'price', dir: 1, open: null, manual: null, compare: [], splits: false, jaws: false, stays: {}, wide: null, liked: false, signature: '' };
const noFilters = () => ({ origin: null, stops: null, price: null, hours: null, times: new Set(), back: new Set(), airlines: new Set(), verified: false, jaw: false, bags: null });
let filter = noFilters();

/* Pri ceste iba tam údaje o návrate chýbajú, pri ručne zapísanej cene chýbajú všetky. */
const total = f => f.out_min == null ? null : f.out_min + (f.in_min || 0);
const maxStops = f => f.out_stops == null ? null : Math.max(f.out_stops, f.in_stops || 0);
const longest = f => f.out_min == null ? null : Math.max(f.out_min, f.in_min || 0);
const isPlaces = () => anywhere(state.data.params.dest), isOneway = () => state.data.params.oneway;
const isExact = () => state.data.params.exact && !isPlaces();
const withBags = () => state.data.params.bags.length > 0;
const placeOf = f => (state.data.places || {})[f.out_to] || { type: 'airport', kiwi: f.out_to, label: f.out_to, unknown: true };
const stayOf = f => daysBetween(f.dep, f.ret);
const names = f => (f.airlines || '').split(', ').filter(Boolean);
const TIMES = [['night', 0], ['morning', 6], ['afternoon', 12], ['evening', 18]];
const timeOf = at => at ? TIMES[Math.floor(+at.slice(11, 13) / 6)][0] : null;

const ofKind = (f, kind) => kind == null || (maxStops(f) != null && (kind === 'via' ? maxStops(f) > 0 : maxStops(f) <= kind));

const passes = f =>
    (filter.jaw || !f.open_jaw) &&
    (filter.origin == null || f.origin === filter.origin) &&
    (!filter.verified || f.source === 'skyscanner') &&
    (filter.price == null || f.price <= filter.price) &&
    ofKind(f, filter.stops) &&
    (!filter.bags || (filter.bags === 'checked' ? f.checked_bags : f.cabin_bags || f.checked_bags) > 0) &&
    (filter.hours == null || (longest(f) != null && longest(f) <= filter.hours * 60)) &&
    (!filter.times.size || filter.times.has(timeOf(f.out_dep))) &&
    (!filter.back.size || filter.back.has(timeOf(f.in_dep))) &&
    (!filter.airlines.size || names(f).some(n => filter.airlines.has(n)));
const filtered = () => state.data.flights.filter(passes);
const filterCount = () => (filter.origin != null) + (filter.stops != null) + (filter.price != null) + (filter.hours != null) + (filter.times.size > 0) + (filter.back.size > 0) + (filter.airlines.size > 0) + filter.verified + filter.jaw + !!filter.bags;

const groupBy = (list, key) => { const m = new Map(); for (const x of list) { const k = key(x); m.has(k) ? m.get(k).push(x) : m.set(k, [x]); } return m; };
/* Tie isté dni a to isté miesto odletu. Pre ne sa cena overuje. */
const stayKey = f => `${f.dep}|${f.ret}|${f.origin}`;

/* Rovnaká cena je tá, ktorá sa rovnako ukáže. */
const shownPrice = euros => Math.round(euros * Math.max(1, rate()));
/* Poradie letov: cena, pri rovnakej cene kratšia cesta tam aj späť spolu, potom skorší návrat. Let bez známej dĺžky ide za ostatné. */
const byPrice = (a, b) => shownPrice(a.price) - shownPrice(b.price) || (total(a) ?? 1e9) - (total(b) ?? 1e9) || a.price - b.price || (a.ret > b.ret) - (a.ret < b.ret) || a.id - b.id;
const lowest = flights => flights.reduce((a, b) => byPrice(a, b) <= 0 ? a : b);

/* Lety jedného termínu, medzi ktorými sa vyberá. Kde je cena overená, orientačné ceny tých istých dní sa už neberú. */
function poolOf(all, order) {
  const sky = all.filter(f => f.source === 'skyscanner');
  // Keď je overený iba priamy let, lety s prestupom ostávajú s cenou z Kiwi.
  const pool = !sky.length ? all : sky.every(f => maxStops(f) === 0) ? [...sky, ...all.filter(f => f.source === 'kiwi' && maxStops(f) > 0)] : sky;
  if (order === 'cheapest') return pool;
  const timed = pool.filter(f => total(f) != null);  // ručne zapísaná cena dĺžku letu nemá
  return timed.length ? timed : all.filter(f => total(f) != null);
}
/* Jeden let pre každý deň odletu, pri hľadaní „Kamkoľvek“ pre každé miesto. */
function pickPerDate(flights, order) {
  const pools = [...groupBy([...groupBy(flights, stayKey).values()].flatMap(all => poolOf(all, order)), f => isPlaces() ? placeOf(f).kiwi : f.dep).values()];
  if (!pools.length) return [];
  const compare = compareBy(pools.flat(), order);
  return pools.map(p => p.reduce((a, b) => compare(a, b) <= 0 ? a : b)).sort(compare);
}
function compareBy(every, order) {
  const minPrice = Math.min(...every.map(f => f.price)), minTime = Math.min(...every.map(f => total(f) ?? Infinity));
  const score = { cheapest: f => shownPrice(f.price), fastest: f => total(f), best: f => .6 * f.price / minPrice + .4 * total(f) / minTime }[order];
  return (a, b) => score(a) - score(b) || byPrice(a, b);
}
/* Pri presných dátumoch všetky lety. Ten istý let z Kiwi aj Skyscannera je v zozname raz, s overenou cenou. */
function everyFlight(flights, order) {
  const key = f => FLIGHT_KEY.map(k => f[k]).join(), checked = new Set(flights.filter(f => f.source === 'skyscanner').map(key));
  const list = flights.filter(f => (f.source === 'skyscanner' || !checked.has(key(f))) && (order === 'cheapest' || total(f) != null));
  return list.sort(compareBy(list, order));
}
const pick = (flights, order) => !flights.length ? [] : isExact() ? everyFlight(flights, order) : pickPerDate(flights, order);

async function refresh() {
  const id = state.id;
  if (id == null) return;
  clearTimeout(refresh.timer);
  const mine = refresh.seq = (refresh.seq || 0) + 1;
  let again = 1200;
  try {
    const data = await api('/searches/' + id);
    if (id !== state.id || mine !== refresh.seq) return;  // medzitým sa otvorilo iné alebo sa pýtalo znova
    for (const f of [...data.flights, ...data.splits.flatMap(s => s.parts.map(p => p.flight)), ...data.jaws.flatMap(j => [j.flight, ...(j.sky ? [j.sky.flight] : [])])]) for (const k of ['airlines', 'out_airlines', 'in_airlines']) f[k] = oneName(f[k]);
    data.gap.airlines = data.gap.airlines.map(([name, gap]) => [oneName(name), gap]);
    addRides(data);
    const isNew = !state.data;
    state.data = data;
    if (isNew) fillForm(data.params);
    const signature = JSON.stringify([data.status, data.status === 'queued' && (runningNow() || {}).id, data.done, data.verify, data.more, data.watch, data.params.home, data.rides, data.splits, data.jaws, data.jaw_left, data.flights.map(f => f.id).join()]);
    if (signature !== state.signature) { state.signature = signature; render(); } else if (data.status === 'running') renderProgress(data);
    const busy = ['queued', 'running'].includes(data.status) || data.rides && data.rides.left > 0 || Object.values(data.verify).some(v => v.state === 'queued' || v.state === 'running') || splitBusy(data) || data.jaws.some(jawBusy);
    again = busy ? 1200 : 0;
  } catch (err) {
    if (id !== state.id || mine !== refresh.seq) return;
    toast(err.message); again = 4000;
    if (!state.data) { location.hash = ''; return; }
  }
  if (again && id === state.id && mine === refresh.seq) refresh.timer = setTimeout(refresh, again);
}

const isBusy = d => d.status === 'running' || d.status === 'queued';
/* Prvé kolo zistí cenu každého dňa. V druhom sa pri každom dni ešte skúsi, či Kiwi nezamlčalo niečo lacnejšie, výsledky sa však už dajú používať. */
const firstLeft = d => d.total - d.done - d.check_left, settled = d => !isBusy(d) || d.status === 'running' && (d.check_total > 0 || d.splits.length > 0) && firstLeft(d) <= 0;
function progressText(d) {
  const p = d.params, total = d.total - d.check_total, good = total - firstLeft(d) - (d.failed - d.check_failed);
  if (d.status === 'queued') return t('waiting_other');
  if (d.trouble) return `${errorText(d.trouble)} ${t('trying_again')}`;
  if (!d.flights.length) return t('none_yet');
  if (isPlaces()) return t('progress_places', good, total, duration(d.left));
  if (settled(d) && d.splits.length) return t('progress_split', d.splits.filter(s => s.status !== 'pending').length, d.splits.length);
  if (settled(d) && d.jaw_left && d.check_left === d.jaw_left) return t('progress_jaw', d.jaw_total - d.jaw_left, d.jaw_total, duration(d.check_left_s));
  if (settled(d)) return t('progress_lower', d.check_total - d.jaw_total - (d.check_left - d.jaw_left), d.check_total - d.jaw_total, duration(d.check_left_s));
  const now = d.rough_left ? t('progress_rough', duration(d.rough_left_s), duration(d.left)) : t(p.jobs > d.days.length && !p.exact ? 'progress_exact' : 'progress', good, total, duration(d.left));
  return now + (d.check_left ? ' ' + t('then_lower', duration(d.left + d.check_left_s)) : '');
}
const peopleText = p => [t('n_adults', p.adults), p.children ? t('n_children', p.children) : null, p.infants ? t('n_infants', p.infants) : null].filter(Boolean).join(', ');

function render() {
  const d = state.data, p = d.params, busy = isBusy(d), missing = d.total - d.done + d.failed;
  $('r-title').textContent = searchName(p);
  $('r-sub').textContent = [tripText(p), periodText(p), p.days.length ? t('only_days', daysList(p.days)) : null, peopleText(p), t(p.cabin), t('kinds_' + p.kinds), p.max_stops ? t('max_stops', p.max_stops) : null, p.bags.length ? `${t('bags')}: ${lower(BAGS().filter(([k]) => p.bags.includes(k)).map(b => b[1]).join(', '))}` : null, p.jaw ? t('jaw') + (p.back_from.length ? ` (${lower(t('jaw_back'))}: ${p.back_from.map(x => x.label).join(', ')})` : '') : null].filter(Boolean).join(' · ');

  const act = (path, text) => el('button', { type: 'button', onclick: () => searchAction(d.id, path) }, text);
  $('r-actions').replaceChildren(...[
    el('button', { type: 'button', id: 'edit-search', 'aria-expanded': String(document.body.classList.contains('editing')), onclick: toggleEdit }, t('edit')),
    busy ? act('stop', t('stop_btn')) : null,
    !busy && !d.past && missing ? act('continue', t('resume', missing)) : null,
    !busy && !d.past && !missing ? act('refresh', t('refresh')) : null,
    watchButton(),
    el('button', { type: 'button', onclick: () => deleteSearch(d) }, t('delete'))].filter(Boolean));

  renderProgress(d);
  const notice = d.past ? t('past_trip') : d.status === 'error' ? `${errorText(d.error)} ${t('try_later')}` : !busy && d.failed > d.check_failed ? t('failed_dates', d.failed - d.check_failed) : '';
  $('r-notice').hidden = !notice;
  $('r-notice').textContent = notice;
  renderHomeLine();
  renderFilters();
  renderView();
}
/* Lietadlo a veta pod ním. Mení sa aj medzi dvoma cenami: zostávajúci čas a či Kiwi odpovedá. */
function renderProgress(d) {
  const p = d.params, busy = isBusy(d), line = $('r-progress').querySelector('p');
  $('r-progress').hidden = !busy;
  if (!busy) return $('r-fly').replaceChildren();
  const share = doneShare(d), other = d.status === 'queued' && runningNow(), text = progressText(d);
  if (!$('r-fly').children.length) $('r-fly').replaceChildren(...flyScene(placeCode(p.origin), placeCode(p.dest), share));
  $('r-fly').querySelector('i').style.width = $('r-fly').querySelector('.plane').style.left = 100 * share + '%';
  $('go-first').hidden = d.status !== 'queued';
  if (other) line.replaceChildren(t('s_queued') + ' · ', el('button', { type: 'button', class: 'link', onclick: () => { location.hash = other.id; } }, t('q_now', `${searchName(other.params)} (${searchDates(other.params)})`)));
  else if (line.textContent !== text) line.textContent = text;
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
  $('load-more').hidden = !state.data.more || isBusy(state.data) || state.data.past || state.view === 'charts';
  ({ simple: renderSimple, advanced: renderTable, charts: renderCharts })[state.view]();
  renderCompareBar();
}
function setView(view) { state.view = view; state.open = null; renderView(); }
function emptyText() {
  return state.data.flights.length ? t('none_filter') : isBusy(state.data) ? t('none_yet') : t('none_found');
}

/* Otázka pred vymazaním. run sa vykoná až po potvrdení. */
function askDelete(title, text, yes, run) {
  askDelete.run = run;
  $('delete-title').textContent = title;
  $('delete-text').textContent = text;
  $('delete-yes').textContent = yes;
  $('confirm-delete').showModal();
}
const deleteSearch = ({ id, params }) => askDelete(t('d_title'), t('d_text', searchName(params)), t('delete'), async () => {
  await api('/searches/' + id, { method: 'DELETE' }).catch(e => toast(e.message));
  searches = searches.filter(s => s.id !== id);
  if (state.id === id) location.hash = '';
  else watchSearches();
});

function setupResults() {
  for (const v of ['simple', 'advanced', 'charts']) $('tab-' + v).addEventListener('click', () => setView(v));
  document.querySelector('#result-view .view-tabs').addEventListener('keydown', e => {
    const list = ['simple', 'advanced', 'charts'], by = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (by) { setView(list[(list.indexOf(state.view) + by + 3) % 3]); $('tab-' + state.view).focus(); }
  });
  $('more').addEventListener('click', () => { state.all = !state.all; renderSimple(); });
  $('load-more').addEventListener('click', async () => {
    const id = state.id;
    $('load-more').disabled = true;
    try { await api(`/searches/${id}/more`, { method: 'POST' }); if (id === state.id) { state.all = true; state.rows += ROWS; await refresh(); } } catch (e) { toast(e.message); }
    $('load-more').disabled = false;
  });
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
  $('delete-yes').addEventListener('click', () => { $('confirm-delete').close(); askDelete.run(); });
  setupHome('r-home-', changeHome);
}
