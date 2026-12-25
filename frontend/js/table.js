/* Podrobná tabuľka výsledkov. */
const COLUMNS = [
  ['price', 'c_price', f => f.price], ['place', 'c_place', f => placeOf(f).label], ['source', 'c_state', f => f.source === 'skyscanner' ? 0 : 1], ['dep', 'c_dep', f => f.out_dep || f.dep],
  ['ret', 'c_ret', f => f.in_dep || f.ret], ['total', 'c_total', f => total(f) ?? 1e9], ['airlines', 'c_airline', f => f.airlines || 'žž'],
];
/* Miesto má zmysel iba pri „Kamkoľvek“, návrat iba pri ceste tam a späť. */
const columns = () => COLUMNS.filter(([key]) => key === 'place' ? isPlaces() : key !== 'ret' || !isOneway());
/* Prvý klik zoradí od najmenšieho, druhý od najväčšieho a tretí zoradenie vypne. Platí aj pre obľúbené. */
const nextSort = (key, { sort, dir }) => sort !== key ? { sort: key, dir: 1 } : dir > 0 ? { sort: key, dir: -1 } : { sort: null, dir: 1 };
/* Bez zoradenia idú lety za sebou podľa dňa odletu. */
function sorted(rows) {
  const value = state.sort ? COLUMNS.find(c => c[0] === state.sort)[2] : f => f.dep;
  return [...rows].sort((a, b) => {
    const x = value(a), y = value(b);
    return (typeof x === 'string' ? x.localeCompare(y, LOCALE()) : x - y) * state.dir || a.price - b.price || a.id - b.id;
  });
}
function renderTable() {
  const flights = filtered(), best = pick(flights, 'cheapest');
  $('scope').hidden = isExact();
  choices($('scope'), [['dates', t(isPlaces() ? 'scope_places' : 'scope_dates', best.length)], ['all', t('scope_all', flights.length)]], state.scope, s => { state.scope = s; state.rows = ROWS; renderTable(); });
  const rows = sorted(state.scope === 'all' && !isExact() ? flights : best), shown = rows.slice(0, state.rows);
  swap($('thead'), columns().map(([key, text]) => el('th', { 'aria-sort': key === state.sort ? (state.dir > 0 ? 'ascending' : 'descending') : null },
        el('button', { type: 'button', onclick: () => { Object.assign(state, nextSort(key, state)); renderTable(); } }, t(text) + (key === state.sort ? (state.dir > 0 ? ' ↑' : ' ↓') : '')))));
  const prices = best.map(f => f.price), scale = prices.length ? { low: Math.min(...rows.map(f => f.price)), limits: priceLimits(prices) } : null;
  const body = shown.flatMap(f => state.open === f.id ? [flightRow(f, scale), el('tr', { class: 'detail', 'data-id': f.id + '+' }, el('td', { colspan: columns().length }, details(f)))] : [flightRow(f, scale)]);
  swap($('tbody'), body.length ? body : [el('tr', {}, el('td', { colspan: columns().length, class: 'none' }, emptyText()))]);
  const rest = rows.length - shown.length;
  $('more-rows').hidden = rest <= 0;
  $('more-rows').textContent = t('show_more', Math.min(rest, ROWS));
  const without = isPlaces() ? [] : state.data.days.filter(d => d.status === 'empty').map(d => dayText(d.dep));
  $('no-flight-days').hidden = !without.length;
  $('no-flight-days').textContent = t('no_flight_days', without.length) + ' ' + without.slice(0, 20).join('; ') + (without.length > 20 ? '…' : '');
}
/* Keď sa tabuľka nezmestí, posúva sa ona a nie celá stránka. Platí aj pre tabuľku obľúbených. */
for (const wrap of document.querySelectorAll('.table-wrap')) {
  const table = wrap.querySelector('table');
  const width = new ResizeObserver(() => wrap.classList.toggle('narrow', table.offsetWidth > wrap.offsetWidth - 2 * wrap.clientLeft));
  width.observe(table);
  width.observe(wrap);  // najužšia tabuľka sa so zužovaním okna už nemení, mení sa iba jej rám
}
/* Bunka jedného smeru, tabuľka obľúbených ju má tiež. */
const legCell = (f, prefix, day, nights) => el('td', {}, el('b', {}, dayText(day)), nights ? ` · ${nights}` : null,
  f[prefix + 'dep'] ? [el('small', { class: 'times' }, `${clock(f[prefix + 'dep'])} ${f[prefix + 'from'] || ''} → ${clock(f[prefix + 'arr'])} ${f[prefix + 'to'] || ''}`),
    el('small', {}, `${hours(f[prefix + 'min'])}, ${lower(stopsText(f[prefix + 'stops']))}${f[prefix + 'via'] ? ` (${f[prefix + 'via']})` : ''}`)] : null);
/* scale: najnižšia cena a hranice farieb, rovnaké ako v kalendári. */
function flightRow(f, scale) {
  const toggle = () => { state.open = state.open === f.id ? null : f.id; renderTable(); };
  const more = Math.round(f.price) - Math.round(scale.low), level = f.price <= scale.limits[0] ? 'c1' : f.price <= scale.limits[1] ? 'c2' : 'c3';
  return el('tr', { class: 'flight' + (state.open === f.id ? ' open' : ''), 'data-id': f.id, 'data-dep': f.dep, tabindex: 0, 'aria-expanded': String(state.open === f.id), onclick: toggle,
    onkeydown: e => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); toggle(); } } },
    ...[el('td', { class: 'price' }, el('span', { class: level }, money(f.price)), eachPart(f.price, state.data.params), el('small', {}, more > 0 ? `+${money(more)}` : t('cheapest')), rideText(f)),
    isPlaces() ? el('td', { class: 'wrap' }, placeOf(f).label, el('small', {}, country(placeOf(f)))) : null,
    el('td', { class: 'go' }, el('div', {}, badge(f)), el('div', {}, isPlaces() ? thereButton(f) : el('button', { type: 'button', disabled: working(f), title: t('verify_tip'), onclick: e => { e.stopPropagation(); verify(f); } }, t(f.source === 'skyscanner' ? 'again' : 'verify_short')), heart(f), compareButton(f, true))),
    legCell(f, 'out_', f.dep), isOneway() ? null : legCell(f, 'in_', f.ret, isRange() ? t('days', stayOf(f)) : ''), el('td', {}, hours(total(f))),
    el('td', { class: 'wrap' }, el('span', { class: 'with-logo' }, airlineLogo(f.airlines), f.airlines || '–'))].filter(Boolean));
}

/* Kliknutie v grafe otvorí termín v podrobnej tabuľke. */
function openDate(dep, origin) {
  const own = filtered().filter(f => f.dep === dep && (origin == null || f.origin === origin));  // lety sú zoradené od najlacnejšieho
  const flight = isPlaces() ? own[0] : origin != null && own.length ? pickPerDate(own, 'cheapest')[0] : null;
  const f = flight || pickPerDate(filtered(), 'cheapest').find(x => x.dep === dep);
  if (f) openFlight(f);
}
function openFlight(f) {
  const best = pick(filtered(), 'cheapest'), scope = best.some(x => x.id === f.id) ? 'dates' : 'all';
  Object.assign(state, { view: 'advanced', scope, open: f.id });
  state.rows = Math.max(ROWS, sorted(scope === 'all' ? filtered() : best).findIndex(x => x.id === f.id) + 1);
  renderView();
  const row = document.querySelector('#tbody tr.open');
  if (row) row.scrollIntoView({ block: 'center' });
}
