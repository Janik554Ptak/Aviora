/* Podrobná tabuľka výsledkov. */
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
