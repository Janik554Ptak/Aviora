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

/* ---------- jednoduché zobrazenie ---------- */
const origins = () => [[null, t('all_origins')], ...[state.data.params.origin, ...state.data.params.nearby].map(p => [p.kiwi, placeName(p)])];
function renderSimple() {
  const flights = filtered(), n = persons(state.data.params);
  const picks = Object.fromEntries(['cheapest', 'best', 'fastest'].map(o => [o, flights.length ? pickPerDate(flights, o) : []]));
  $('sorts').replaceChildren(...Object.entries(picks).map(([order, rows]) => el('button', { type: 'button', 'aria-pressed': String(order === state.order), title: order === 'best' ? t('best_tip') : null, onclick: () => { state.order = order; state.open = null; renderSimple(); } },
    el('span', {}, t(order)), el('b', {}, rows.length ? euro(rows[0].price) : '–'), el('small', {}, rows.length && total(rows[0]) != null ? isOneway() ? hours(total(rows[0])) : t('per_leg', hours(Math.round(total(rows[0]) / 2))) : ' '))));
  // Miesta odletu a druhy letov vedľa seba, každé s najnižšou cenou.
  const lowestWith = (key, value) => { const old = filter[key]; filter[key] = value; const list = filtered(); filter[key] = old; return list.length ? pickPerDate(list, 'cheapest')[0].price : null; };
  const from = price => el('small', {}, price == null ? t('no_flight') : `${t('from_price')} ${euro(price)}`);
  $('origin-tabs').hidden = !state.data.params.nearby.length;
  choices($('origin-tabs'), origins().map(([k, name]) => [k, [name, from(lowestWith('origin', k))]]), filter.origin, k => { filter.origin = k; state.open = null; renderFilters(); renderView(); });
  $('kind-tabs').hidden = state.data.params.kinds !== 'both';
  const stops = filter.stops;
  choices($('kind-tabs'), [[null, 'kind_all'], [0, 'kind_direct'], ['via', 'kind_via']].map(([kind, key]) => [kind, [t(key), from(lowestWith('stops', kind))]]), stops,
    kind => { filter.stops = kind; state.open = null; renderFilters(); renderView(); });

  // Najbližšie na overenie: najlacnejšie ešte neoverené termíny.
  const open = picks.cheapest.filter(f => f.source === 'kiwi' && !f.open_jaw), next = open.slice(0, 3), checked = picks.cheapest.find(f => f.source === 'skyscanner');
  const better = checked ? open.filter(f => f.price * (1 - state.data.gap.typical) < checked.price).length : 0;
  $('price-note').textContent = (n > 1 ? t('note_all') + ' ' : '') + (isPlaces() ? t('note_places') : better ? t('note_better', better) : t('note_kiwi'));
  $('verify-top').hidden = !SETTINGS.desktop || isPlaces() || !next.length || isBusy(state.data);
  $('verify-top').textContent = t(checked ? 'verify_next' : 'verify_top', next.length);
  $('verify-top').disabled = next.some(working);
  $('verify-top').onclick = async () => { for (const f of next) await verify(f); };

  const rows = picks[state.order], shown = state.all ? rows : rows.slice(0, TOP);
  $('cards').replaceChildren(...(shown.length ? shown.map(card) : !state.data.flights.length && isBusy(state.data) ? [0, 1, 2].map(skeleton) : [el('p', { class: 'none' }, flights.length ? t('no_times') : emptyText())]));
  $('more').hidden = rows.length <= TOP;
  $('more').textContent = state.all ? t('show_top') : t(isPlaces() ? 'rest_places' : 'show_rest', rows.length - TOP);
}

const skeleton = () => el('div', { class: 'flight-card skeleton', 'aria-hidden': 'true' }, el('div', { class: 'card-main' }, el('i', { class: 'w40' }), el('i'), el('i')), el('div', { class: 'card-price' }, el('i', { class: 'w40' }), el('i')));
const bagText = f => f.source !== 'kiwi' ? null : [f.cabin_bags ? t('bag_cabin', f.cabin_bags) : null, f.checked_bags ? t('bag_checked', f.checked_bags) : null].filter(Boolean).join(', ') || t('bag_small');
const datesOf = (dep, ret, oneway) => oneway ? `${dayText(dep)} ${dep.slice(0, 4)}` : `${dayText(dep)} – ${dayText(ret)} ${ret.slice(0, 4)}`;
const datesText = f => datesOf(f.dep, f.ret, isOneway());
const isRange = () => state.data.params.nights_to > state.data.params.nights;
const country = p => (SETTINGS.lang === 'en' ? p.country_en : p.country) || '';
const thereButton = (f, main) => el('button', { type: 'button', class: main ? 'primary' : null, disabled: !!placeOf(f).unknown, title: t('search_there_tip'), onclick: e => { e.stopPropagation(); searchThere(placeOf(f)); } }, t('search_there'));

function legRow(f, prefix) {
  const g = k => f[prefix + k];
  if (!g('dep')) return null;
  const plus = daysBetween(g('dep'), g('arr'));
  return el('div', { class: 'leg' }, airlineLogo(g('airlines') || f.airlines),
    el('div', { class: 'end' }, el('b', {}, clock(g('dep'))), el('small', {}, g('from') || '')),
    el('div', { class: 'path' }, el('small', {}, hours(g('min'))), el('div', { class: 'track' }, [...Array(g('stops') || 0)].map(() => el('i'))),
      el('small', { class: g('stops') === 0 ? 'good' : null }, stopsText(g('stops')) + (g('via') ? ` · ${g('via')}` : ''))),
    el('div', { class: 'end' }, el('b', {}, clock(g('arr')), plus ? el('sup', {}, `+${plus}`) : null), el('small', {}, g('to') || '')));
}

function card(f) {
  const n = persons(state.data.params), open = state.open === f.id, verified = f.source === 'skyscanner';
  const heading = isPlaces() ? el('h3', {}, placeName(placeOf(f)), el('small', {}, ` ${country(placeOf(f))}`)) : el('h3', {}, datesText(f), isRange() ? el('small', {}, ` ${t('days', stayOf(f))}`) : null);
  return el('article', { class: 'flight-card' + (open ? ' open' : ''), 'data-dep': f.dep },
    el('div', { class: 'card-main' },
      el('header', {}, heading, el('span', {}, isPlaces() ? datesText(f) + (isRange() ? `, ${t('days', stayOf(f))}` : '') : f.airlines || '')),
      f.out_dep ? [legRow(f, 'out_'), legRow(f, 'in_')] : el('p', { class: 'hint' }, t('no_leg')),
      bagText(f) ? el('p', { class: 'hint' }, `${t('bags')}: ${bagText(f)}`) : null),
    el('div', { class: 'card-price' },
      el('div', { class: 'state' }, badge(f), heart(f)),
      el('strong', {}, euro(f.price)), n > 1 ? el('small', {}, t('total_for', n)) : null, otherPrice(f),
      isPlaces() ? thereButton(f, true) : verified ? el('a', { class: 'button primary', href: skyUrl(f), target: '_blank', rel: 'noopener' }, t('open_sky'))
        : el('button', { type: 'button', class: 'primary', disabled: working(f), title: t('verify_tip'), onclick: () => verify(f) }, t('verify')),
      el('button', { type: 'button', class: 'link', 'aria-expanded': String(open), onclick: () => { state.open = open ? null : f.id; renderSimple(); } }, t(open ? 'hide_details' : 'details'))),
    open ? el('div', { class: 'card-details' }, details(f)) : null);
}

/* Pri orientačnej cene strop Skyscannera, pri overenej cena na Kiwi. */
function otherPrice(f) {
  if (f.source === 'kiwi') return f.open_jaw || ceiling(f) == null ? null : el('small', { title: t('ceiling_tip') }, t('ceiling', euro(ceiling(f))));
  const kiwi = cheapestKiwi(f);
  return kiwi ? el('small', { class: kiwi.price < f.price ? 'good' : null }, t(kiwi.price < f.price ? 'kiwi_less' : 'kiwi_price', euro(kiwi.price))) : null;
}

/* ---------- podrobnosti letu, spoločné pre karty aj tabuľku ---------- */
function details(f) {
  const leg = (title, prefix) => el('div', {}, el('h4', {}, title), f[prefix + 'dep']
    ? [el('p', {}, `${dayText(f[prefix + 'dep'])} ${clock(f[prefix + 'dep'])} ${f[prefix + 'from'] || ''} → ${dayText(f[prefix + 'arr'])} ${clock(f[prefix + 'arr'])} ${f[prefix + 'to'] || ''}`),
       el('p', { class: 'hint' }, `${f[prefix + 'airlines'] || f.airlines}, ${hours(f[prefix + 'min'])}, ${stopsText(f[prefix + 'stops']).toLowerCase()}${f[prefix + 'via'] ? ` ${t('via')} ${f[prefix + 'via']}` : ''}`)]
    : el('p', { class: 'hint' }, t('no_leg')));
  const history = el('ul', {}, el('li', { class: 'hint' }, t('loading')));
  if (!isPlaces()) api(`/flights/${f.id}/history`).then(rows => history.replaceChildren(...rows.slice(-8).reverse().map(h =>
    el('li', {}, euro(h.price) + ' ', el('span', { class: 'hint' }, `${h.source === 'kiwi' ? 'Kiwi' : 'Skyscanner'}, ${new Date(h.at).toLocaleString(LOCALE(), { day: 'numeric', month: monthStyle(), hour: 'numeric', minute: '2-digit' })}`)))))
    .catch(() => history.replaceChildren(el('li', { class: 'hint' }, t('history_fail'))));
  const kiwiUrl = (f.source === 'kiwi' ? f : cheapestKiwi(f) || {}).url;
  const bags = bagText(f);
  return el('div', { class: 'detail-grid' }, ...[leg(t('c_out'), 'out_'), f.in_dep || !isOneway() ? leg(t('c_in'), 'in_') : null,
    isPlaces() ? null : el('div', {}, el('h4', {}, t('history')), history),
    el('div', {}, bags ? [el('h4', {}, t('bags')), el('p', {}, bags)] : null, el('div', { class: 'links' },
      f.source === 'skyscanner' ? el('button', { type: 'button', disabled: working(f), onclick: () => verify(f) }, t('verify_again')) : null,
      f.open_jaw ? null : el('a', { class: 'button', href: skyUrl(f), target: '_blank', rel: 'noopener' }, t('open_sky')),
      kiwiUrl ? el('a', { class: 'button', href: kiwiUrl, target: '_blank', rel: 'noopener' }, t('open_kiwi')) : null))].filter(Boolean));
}

/* ---------- filtre ---------- */
function renderFilters() {
  const flights = state.data.flights.filter(f => filter.jaw || !f.open_jaw);
  const change = () => { state.rows = ROWS; renderFilters(); renderView(); };
  $('f-origin-box').hidden = !state.data.params.nearby.length;
  choices($('f-origin'), origins(), filter.origin, o => { filter.origin = o; change(); });
  choices($('f-stops'), STOP_OPTIONS(), filter.stops, s => { filter.stops = s; change(); });
  choices($('f-times'), TIMES.map(([k, h]) => [k, [t('t_' + k), el('small', {}, `${h} – ${h + 6} h`)]]), filter.times, k => { filter.times.has(k) ? filter.times.delete(k) : filter.times.add(k); change(); });
  choices($('f-bags'), [[null, t('stops_any')], ['cabin', t('f_cabin')], ['checked', t('f_checked')]], filter.bags, b => { filter.bags = b; change(); });
  $('f-verified').checked = filter.verified;
  $('f-jaw').checked = filter.jaw;
  $('jaw-label').hidden = !state.data.flights.some(f => f.open_jaw);

  const lowest = new Map();
  for (const f of flights) for (const n of names(f)) if (!(lowest.get(n) <= f.price)) lowest.set(n, f.price);
  const list = [...lowest].sort((a, b) => a[1] - b[1]);
  $('f-airlines').replaceChildren(...list.map(([name, price]) => el('label', { class: 'tick' }, el('input', { type: 'checkbox', checked: filter.airlines.has(name), onchange: e => { e.target.checked ? filter.airlines.add(name) : filter.airlines.delete(name); state.rows = ROWS; renderView(); } }), el('span', {}, name), el('small', {}, euro(price)))));

  const prices = flights.map(f => f.price), times = flights.map(longest).filter(v => v != null);
  const slider = (id, low, high, step, value) => { const s = $(id); s.min = low; s.max = high; s.step = step; s.value = value ?? high; s.disabled = !flights.length; };
  slider('f-price', Math.ceil(Math.min(...prices, 1e6) / 10) * 10, Math.ceil(Math.max(...prices, 0) / 10) * 10, 10, filter.price);
  slider('f-hours', Math.ceil(Math.min(...times, 6e3) / 60), Math.ceil(Math.max(...times, 0) / 60), 1, filter.hours);
  sliderTexts();
}
function sliderTexts() {
  $('f-price-text').textContent = filter.price == null ? t('any_price') : euro(filter.price);
  $('f-hours-text').textContent = filter.hours == null ? t('any_length') : `${filter.hours} h`;
}
function clearFilters() { filter = noFilters(); state.rows = ROWS; renderFilters(); renderView(); }

/* ---------- podrobná tabuľka ---------- */
const COLUMNS = [
  ['price', 'c_price', f => f.price], ['place', 'c_place', f => placeName(placeOf(f))], ['source', 'c_state', f => f.source === 'skyscanner' ? 0 : 1], [null], ['dep', 'c_dep', f => f.out_dep || f.dep],
  ['ret', 'c_ret', f => f.in_dep || f.ret], ['airlines', 'c_airline', f => f.airlines || 'žž'], ['out', 'c_out', f => f.out_min ?? 1e9],
  ['in', 'c_in', f => f.in_min ?? 1e9], ['total', 'c_total', f => total(f) ?? 1e9],
];
/* Miesto má zmysel iba pri „Kamkoľvek“, návrat iba pri ceste tam a späť. */
const columns = () => COLUMNS.filter(([key]) => key === 'place' ? isPlaces() : !isOneway() || !['ret', 'in', 'total'].includes(key));
function sorted(rows) {
  const value = COLUMNS.find(c => c[0] === state.sort)[2];
  return [...rows].sort((a, b) => {
    const x = value(a), y = value(b);
    return (typeof x === 'string' ? x.localeCompare(y, 'sk') : x - y) * state.dir || a.price - b.price || a.id - b.id;
  });
}
function renderTable() {
  const flights = filtered(), best = flights.length ? pickPerDate(flights, 'cheapest') : [];
  choices($('scope'), [['dates', t(isPlaces() ? 'scope_places' : 'scope_dates', best.length)], ['all', t('scope_all', flights.length)]], state.scope, s => { state.scope = s; state.rows = ROWS; renderTable(); });
  const rows = sorted(state.scope === 'all' ? flights : best), shown = rows.slice(0, state.rows);
  $('thead').replaceChildren(...columns().map(([key, text]) => key
    ? el('th', { 'aria-sort': key === state.sort ? (state.dir > 0 ? 'ascending' : 'descending') : null },
        el('button', { type: 'button', onclick: () => { state.dir = state.sort === key ? -state.dir : 1; state.sort = key; renderTable(); } }, t(text) + (key === state.sort ? (state.dir > 0 ? ' ↑' : ' ↓') : '')))
    : el('th')));
  const body = shown.flatMap(f => state.open === f.id ? [flightRow(f), el('tr', { class: 'detail' }, el('td', { colspan: columns().length }, details(f)))] : [flightRow(f)]);
  $('tbody').replaceChildren(...(body.length ? body : [el('tr', {}, el('td', { colspan: columns().length, class: 'none' }, emptyText()))]));
  const rest = rows.length - shown.length;
  $('more-rows').hidden = rest <= 0;
  $('more-rows').textContent = t('show_more', Math.min(rest, ROWS));
  const without = isPlaces() ? [] : state.data.days.filter(d => d.status === 'empty').map(d => dayText(d.dep));
  $('no-flight-days').hidden = !without.length;
  $('no-flight-days').textContent = t('no_flight_days', without.length) + ' ' + without.slice(0, 20).join('; ') + (without.length > 20 ? '…' : '');
}
function flightRow(f) {
  const leg = (min, n, via) => el('td', {}, hours(min), el('small', {}, stopsText(n) + (via ? ` (${via})` : '')));
  const toggle = () => { state.open = state.open === f.id ? null : f.id; renderTable(); };
  return el('tr', { class: 'flight' + (state.open === f.id ? ' open' : ''), 'data-dep': f.dep, tabindex: 0, 'aria-expanded': String(state.open === f.id), onclick: toggle,
    onkeydown: e => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); toggle(); } } },
    ...[el('td', { class: 'price' }, euro(f.price)), isPlaces() ? el('td', { class: 'wrap' }, placeName(placeOf(f)), el('small', {}, country(placeOf(f)))) : null, el('td', {}, badge(f)),
    el('td', { class: 'go' }, isPlaces() ? thereButton(f) : el('button', { type: 'button', disabled: working(f), title: t('verify_tip'), onclick: e => { e.stopPropagation(); verify(f); } }, t(f.source === 'skyscanner' ? 'again' : 'verify_short')), heart(f)),
    el('td', {}, dayText(f.dep), el('small', {}, f.out_dep ? `${clock(f.out_dep)} ${f.out_from || ''}${f.out_to ? ' → ' + f.out_to : ''}` : '')),
    isOneway() ? null : el('td', {}, dayText(f.ret), el('small', {}, [f.in_dep ? `${clock(f.in_dep)} ${f.in_from || ''}${f.in_to ? ' → ' + f.in_to : ''}` : '', isRange() ? t('days', stayOf(f)) : ''].filter(Boolean).join(' · '))),
    el('td', { class: 'wrap' }, el('span', { class: 'with-logo' }, airlineLogo(f.airlines), f.airlines || '–')), leg(f.out_min, f.out_stops, f.out_via), ...(isOneway() ? [] : [leg(f.in_min, f.in_stops, f.in_via), el('td', {}, hours(total(f)))])].filter(Boolean));
}

/* Kliknutie v grafe otvorí termín v podrobnej tabuľke. */
function openDate(dep, origin) {
  const own = filtered().filter(f => f.dep === dep && (origin == null || f.origin === origin));  // lety sú zoradené od najlacnejšieho
  const flight = isPlaces() ? own[0] : origin != null && own.length ? pickPerDate(own, 'cheapest')[0] : null;
  const f = flight || pickPerDate(filtered(), 'cheapest').find(x => x.dep === dep);
  if (!f) return;
  Object.assign(state, { view: 'advanced', scope: flight ? 'all' : 'dates', open: f.id });
  const pool = flight ? filtered() : pickPerDate(filtered(), 'cheapest');
  state.rows = Math.max(ROWS, sorted(pool).findIndex(x => x.id === f.id) + 1);
  renderView();
  const row = document.querySelector('#tbody tr.open');
  if (row) row.scrollIntoView({ block: 'center' });
}

/* ---------- grafy ---------- */
/* Každé miesto odletu má vlastnú farbu a vlastné ceny, nič sa nepriemeruje dokopy. Farba patrí miestu, filter ju nezmení. */
function chartSeries(flights) {
  const p = state.data.params, all = [p.origin, ...p.nearby];
  return all.map((place, i) => ({ key: place.kiwi, name: placeName(place), color: all.length > 1 ? `--o${i + 1}` : '--kiwi', skyColor: all.length > 1 ? `--o${i + 1}` : '--sky' }))
    .filter(s => filter.origin == null || s.key === filter.origin).map(s => {
      const own = all.length > 1 ? flights.filter(f => f.origin === s.key) : flights;
      const lowest = source => { const m = new Map(); for (const f of own) if (f.source === source && !(m.get(f.dep) <= f.price)) m.set(f.dep, f.price); return m; };
      return { ...s, flights: own, best: own.length ? pickPerDate(own, 'cheapest') : [], kiwi: lowest('kiwi'), sky: lowest('skyscanner') };
    });
}
function renderCharts() {
  const d = state.data, flights = filtered(), best = flights.length ? pickPerDate(flights, 'cheapest') : [], series = chartSeries(flights), many = series.length > 1;
  const focus = many && series.some(s => s.key === state.focus) ? state.focus : null, mean = list => list.reduce((a, b) => a + b, 0) / list.length;

  $('g-cal-sub').textContent = t('g_cal_sub') + (many ? ' ' + t('g_cal_dot') : '');
  $('view-charts').classList.toggle('many', d.params.nearby.length > 0);
  $('kpis').classList.toggle('origins-bar', many);
  if (many) {
    $('kpis').replaceChildren(...series.map(s => el('button', { type: 'button', class: 'card kpi' + (dimmed(s, focus) ? ' off' : ''), 'aria-pressed': String(s.key === focus), onclick: () => { state.focus = s.key === focus ? null : s.key; renderCharts(); $('kpis').children[series.indexOf(s)].focus(); } },
      el('span', {}, el('i', { style: `background: var(${s.color})` }), s.name), el('b', {}, s.best.length ? euro(s.best[0].price) : '–'), el('small', {}, s.best.length ? datesText(s.best[0]) : t('no_flight')))), el('p', { class: 'hint' }, focus == null ? t('focus_hint') : t('focus_off')));
  } else {
    const tile = (label, value, sub) => el('div', { class: 'card kpi' }, el('span', {}, label), el('b', {}, value), el('small', {}, sub || ' '));
    const average = series[0].kiwi.size ? mean([...series[0].kiwi.values()]) : null;
    const stays = [...groupBy(flights.filter(f => !f.open_jaw), stayKey).values()], pairs = [...groupBy(flights.filter(f => !f.open_jaw && maxStops(f) != null), f => stayKey(f) + (maxStops(f) > 0)).values()].map(list => ['skyscanner', 'kiwi'].map(src => Math.min(...list.filter(f => f.source === src).map(f => f.price)))).filter(p => p.every(isFinite));
    const checked = stays.filter(list => list.some(f => f.source === 'skyscanner')).length, diff = pairs.length ? Math.round(100 * mean(pairs.map(([a, b]) => 1 - a / b))) : null;
    $('kpis').replaceChildren(
      tile(t('k_low'), best.length ? euro(best[0].price) : '–', best.length ? datesText(best[0]) : ''),
      tile(t('k_avg'), average == null ? '–' : euro(average), t('k_avg_sub')),
      isPlaces() ? tile(t('k_places'), best.length.toLocaleString(LOCALE()), t('k_places_sub')) : tile(t('k_checked'), checked.toLocaleString(LOCALE()), diff == null ? t('k_nodiff') : diff >= 0 ? t('k_diff', diff) : t('k_diff_up', -diff)));
  }

  const chosen = new Map(best.map(f => [f.dep, f])), onlyDeparture = isPlaces() || isOneway() || many && isRange();
  const lastDay = daysBetween(d.params.date_from, d.params.date_to) - d.params.nights;
  const days = isPlaces() ? [...Array(Math.max(0, lastDay + 1))].map((_, i) => ({ dep: addDays(d.params.date_from, i) })).filter(x => !d.params.days.length || d.params.days.includes((parseDay(x.dep).getDay() + 6) % 7)) : d.days;
  const points = days.map(x => ({ dep: x.dep, label: onlyDeparture ? dayText(x.dep) : `${dayText(x.dep)} – ${dayText((chosen.get(x.dep) || x).ret)}`, short: dayShort(x.dep) }));
  const open = dep => openDate(dep, focus);
  drawLine($('g-line'), points, series, focus, open);
  drawHeat($('g-cal'), points, series, focus, open);

  // Stĺpce: pre každý riadok cena z každého miesta odletu. label -> { miesto: cena }
  const bars = (box, rows) => drawBars(box, rows.map(([label, prices]) => ({ label, values: series.filter(s => prices.has(s.key)).map(s => [s, prices.get(s.key)]) })), series, focus);
  const byOrigin = groups => { const rows = new Map(); for (const s of series) for (const [label, value] of groups(s)) { if (!rows.has(label)) rows.set(label, new Map()); const m = rows.get(label); if (!(m.get(s.key) <= value)) m.set(s.key, value); } return [...rows]; };
  bars($('g-air'), byOrigin(s => s.flights.flatMap(f => names(f).map(n => [n, f.price]))).sort((a, b) => Math.min(...a[1].values()) - Math.min(...b[1].values())).slice(0, many ? 7 : 10));
  // Dni v týždni majú zmysel, až keď je z každého aspoň niekoľko.
  $('f-week').hidden = best.length < 21 || isPlaces();
  $('f-length').hidden = !isRange();
  if (isRange()) bars($('g-length'), byOrigin(s => pickPerStay(s.flights).map(f => [stayOf(f), f.price])).sort((a, b) => a[0] - b[0]).map(([n, prices]) => [t('days', n), prices]));
  $('g-air').parentElement.classList.toggle('wide', $('f-week').hidden && $('f-length').hidden);
  $('g-week-title').textContent = t(many ? 'g_week_low' : 'g_week');
  const weekdayOf = f => (parseDay(f.dep).getDay() + 6) % 7;
  const week = many ? byOrigin(s => s.best.map(f => [weekdayOf(f), f.price])) : [...groupBy(best, weekdayOf)].map(([i, list]) => [i, new Map([[series[0].key, mean(list.map(f => f.price))]])]);
  bars($('g-week'), week.sort((a, b) => a[0] - b[0]).map(([i, prices]) => [new Date(2024, 0, i + 1).toLocaleDateString(LOCALE(), { weekday: 'long' }), prices]));
}

/* Najlacnejší let každej dvojice odlet a návrat, overená cena má prednosť. */
const pickPerStay = flights => [...groupBy(flights, stayKey).values()].map(all => {
  const sky = all.filter(f => f.source === 'skyscanner');
  return (sky.length ? sky : all).reduce((a, b) => a.price <= b.price ? a : b);
});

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
