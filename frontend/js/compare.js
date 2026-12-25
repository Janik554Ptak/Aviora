/* Porovnanie dvoch alebo troch letov vedľa seba. Vybrané lety si pamätá podľa časov a letísk, čísla letov sa po obnovení cien menia. */
const MAX_COMPARE = 3;
const flightKey = f => FLIGHT_KEY.map(k => f[k]).join();
const compared = () => state.compare.map(key => {
  const same = state.data.flights.filter(f => flightKey(f) === key);  // od najlacnejšieho
  return same.find(f => f.source === 'skyscanner') || same[0];
}).filter(Boolean);

function compareButton(f, small) {
  if (!f.out_dep) return null;  // ručne zapísaná cena nemá konkrétny let
  const key = flightKey(f), on = () => state.compare.includes(key);
  return el('button', { type: 'button', class: small ? 'heart compare' : 'link compare', 'aria-pressed': String(on()), 'aria-label': small ? t('compare') : null, title: small ? t('compare') : null, onclick: e => {
    e.stopPropagation();
    state.compare = compared().map(flightKey);  // let, ktorý po obnovení cien zmizol, miesto nezaberá
    if (!on() && state.compare.length >= MAX_COMPARE) return toast(t('compare_pick'));
    state.compare = on() ? state.compare.filter(k => k !== key) : [...state.compare, key];
    e.currentTarget.setAttribute('aria-pressed', String(on()));
    renderCompareBar();
  } }, icon('compare'), small ? null : t('compare'));
}

function renderCompareBar() {
  const flights = state.data && document.body.dataset.page === 'results' ? compared() : [];
  $('compare-bar').hidden = !flights.length;
  document.body.classList.toggle('has-compare', !!flights.length);
  if (!flights.length) return;
  $('compare-picks').replaceChildren(...flights.map(f => el('button', { type: 'button', title: t('delete'), onclick: () => { state.compare = state.compare.filter(k => k !== flightKey(f)); renderView(); } },
    el('span', {}, isPlaces() ? placeOf(f).label : isExact() ? `${clock(f.out_dep)} ${oneName(f.airlines)}` : dayShort(f.dep)), el('b', {}, money(f.price)), icon('close'))), flights.length < 2 ? el('small', {}, t('compare_pick')) : '');
  $('compare-open').disabled = flights.length < 2;
}

/* Najlepšia hodnota v riadku je zelená, pri ostatných je rozdiel. */
function openCompare() {
  const flights = compared(), n = persons(state.data.params);
  if (flights.length < 2) return;
  const best = (value, show) => {
    const values = flights.map(value), low = Math.min(...values.filter(v => v != null)), same = values.every(v => v === values[0]);
    return f => { const v = value(f); return v == null ? '–' : [el('b', { class: v === low && !same ? 'good' : null }, show(v)), v > low ? el('small', {}, `+${show(v - low)}`) : null]; };
  };
  const leg = prefix => f => !f[prefix + 'dep'] ? '–' : [el('b', {}, `${clock(f[prefix + 'dep'])} → ${clock(f[prefix + 'arr'])}`, daysBetween(f[prefix + 'dep'], f[prefix + 'arr']) ? el('sup', {}, `+${daysBetween(f[prefix + 'dep'], f[prefix + 'arr'])}`) : null),
    el('small', {}, `${f[prefix + 'from']} → ${f[prefix + 'to']}`), el('small', {}, hours(f[prefix + 'min'])), el('small', { class: f[prefix + 'stops'] ? null : 'good' }, stopsText(f[prefix + 'stops']) + (f[prefix + 'via'] ? ` (${f[prefix + 'via']})` : ''))];
  const kiwi = f => (f.source === 'kiwi' ? f : cheapestKiwi(f) || {}).url;
  const price = best(f => Math.round(f.price), money);
  const rows = [
    isPlaces() ? ['c_place', f => el('b', {}, placeOf(f).label)] : null,
    ['c_price', f => [price(f)[0], eachPart(f.price, state.data.params), price(f)[1], rideText(f), n > 1 ? el('small', {}, t('total_for', n)) : null, el('div', {}, badge(f))]],
    ['when', f => [datesText(f), isOneway() ? null : el('small', {}, t('days', stayOf(f)))]],
    ['c_out', leg('out_')], isOneway() ? null : ['c_in', leg('in_')],
    ['c_total', best(total, hours)],
    ['c_airline', f => el('span', { class: 'with-logo' }, airlineLogo(f.airlines), f.airlines || '–')],
    flights.some(bagText) ? ['bags', f => bagText(f) || '–'] : null,
    ['', f => el('div', { class: 'links' }, f.open_jaw || isPlaces() ? null : el('a', { class: 'button', href: skyUrl(f), target: '_blank', rel: 'noopener', title: t('open_sky') }, 'Skyscanner'), kiwi(f) ? el('a', { class: 'button', href: kiwi(f), target: '_blank', rel: 'noopener', title: t('open_kiwi') }, 'Kiwi') : null)],
  ].filter(Boolean);
  $('compare-table').className = 'compare-table n' + flights.length;
  $('compare-table').replaceChildren(el('tbody', {}, rows.map(([key, cell]) => el('tr', {}, el('th', { scope: 'row' }, key === 'when' ? `${t('c_dep')}${isOneway() ? '' : ` – ${t('c_ret')}`}` : key ? t(key) : ''), flights.map(f => el('td', {}, cell(f)))))));
  $('compare').showModal();
}
function setupCompare() {
  $('compare-open').addEventListener('click', openCompare);
  $('compare-clear').addEventListener('click', () => { state.compare = []; renderView(); });
}
