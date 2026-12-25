/* Výsledky v grafoch: pripraví údaje, kreslí ich charts.js. */
/* Každé miesto odletu má vlastnú farbu a vlastné ceny, nič sa nepriemeruje dokopy. Farba patrí miestu, filter ju nezmení. */
function chartSeries(flights) {
  const p = state.data.params, all = [p.origin, ...p.nearby];
  return all.map((place, i) => ({ key: place.kiwi, name: place.label, color: all.length > 1 ? `--o${i + 1}` : '--kiwi', skyColor: all.length > 1 ? `--o${i + 1}` : '--sky' }))
    .filter(s => filter.origin == null || s.key === filter.origin).map(s => {
      const own = all.length > 1 ? flights.filter(f => f.origin === s.key) : flights;
      const lowest = source => { const m = new Map(); for (const f of own) if (f.source === source && !(m.get(f.dep) <= f.price)) m.set(f.dep, f.price); return m; };
      return { ...s, flights: own, best: own.length ? pickPerDate(own, 'cheapest') : [], kiwi: lowest('kiwi'), sky: lowest('skyscanner') };
    });
}
const WEEK_DAYS = 21;  // z toľkých dní odletu sa dajú porovnať dni v týždni
/* Skrytá stránka nemá šírku a grafy by sa nakreslili zle. Nakreslia sa, až keď ju človek otvorí. */
new ResizeObserver(() => { if (renderCharts.later && state.data && state.view === 'charts') renderCharts(); }).observe($('view-charts'));
function renderCharts() {
  renderCharts.later = !$('view-charts').clientWidth;
  if (renderCharts.later) return;
  const d = state.data, flights = filtered(), best = flights.length ? pickPerDate(flights, 'cheapest') : [], series = chartSeries(flights), many = series.length > 1;
  const focus = many && series.some(s => s.key === state.focus) ? state.focus : null, mean = list => list.reduce((a, b) => a + b, 0) / list.length;

  // Presné dátumy majú jediný deň odletu, namiesto cien podľa dní je tam tabuľka okolitých dní.
  const exact = isExact();
  for (const id of ['f-line', 'f-cal']) $(id).hidden = exact;
  $('f-near').hidden = !exact || !d.around.length;
  $('kpis').hidden = exact && !many;
  if (!$('f-near').hidden) drawNear($('g-near'), $('g-near-sub'));

  // Obvyklá cena: stredná polovica dní odletu.
  const known = many ? [] : best.map(f => f.price).sort((a, b) => a - b), usual = known.length >= 8 ? [.25, .75].map(share => known[Math.round(share * (known.length - 1))]) : null;
  $('l-usual').hidden = !usual || isPlaces();
  $('g-cal-sub').textContent = t('g_cal_sub') + (many ? ' ' + t('g_cal_dot') : '');
  $('view-charts').classList.toggle('many', d.params.nearby.length > 0);
  $('kpis').classList.toggle('origins-bar', many);
  if (many) {
    $('kpis').replaceChildren(...series.map(s => el('button', { type: 'button', class: 'card kpi' + (dimmed(s, focus) ? ' off' : ''), 'aria-pressed': String(s.key === focus), onclick: () => { state.focus = s.key === focus ? null : s.key; renderCharts(); $('kpis').children[series.indexOf(s)].focus(); } },
      el('span', {}, el('i', { style: `background: var(${s.color})` }), s.name), el('b', {}, s.best.length ? money(s.best[0].price) : '–'), el('small', {}, s.best.length ? datesText(s.best[0]) : t('no_flight')))), el('p', { class: 'hint' }, focus == null ? t('focus_hint') : t('focus_off')));
  } else {
    const tile = (label, value, sub, tip) => el('div', { class: 'card kpi' }, el('span', {}, label), el('b', { title: tip }, value), el('small', {}, sub || ' '));
    const stays = [...groupBy(flights.filter(f => !f.open_jaw), stayKey).values()], pairs = [...groupBy(flights.filter(f => !f.open_jaw && maxStops(f) != null), f => stayKey(f) + (maxStops(f) > 0)).values()].map(list => ['skyscanner', 'kiwi'].map(src => Math.min(...list.filter(f => f.source === src).map(f => f.fare)))).filter(p => p.every(isFinite));
    const checked = stays.filter(list => list.some(f => f.source === 'skyscanner')).length, diff = pairs.length ? Math.round(100 * mean(pairs.map(([a, b]) => 1 - a / b))) : null;
    $('kpis').replaceChildren(
      tile(t('k_low'), best.length ? money(best[0].price) : '–', best.length ? datesText(best[0]) : '', best.length && persons(d.params) > 1 ? full(best[0].price) : null),
      tile(t('k_usual'), usual ? `${money(usual[0])} – ${money(usual[1])}` : '–', isPlaces() ? '' : t('k_usual_sub')),
      isPlaces() ? tile(t('k_places'), best.length.toLocaleString(LOCALE()), t('k_places_sub')) : tile(t('k_checked'), checked.toLocaleString(LOCALE()), diff == null ? t('k_nodiff') : diff >= 0 ? t('k_diff', diff) : t('k_diff_up', -diff)));
  }

  const chosen = new Map(best.map(f => [f.dep, f])), onlyDeparture = isPlaces() || isOneway() || many && isRange();
  const lastDay = daysBetween(d.params.date_from, d.params.date_to) - d.params.nights;
  const days = isPlaces() ? [...Array(Math.max(0, lastDay + 1))].map((_, i) => ({ dep: addDays(d.params.date_from, i) })).filter(x => !d.params.days.length || d.params.days.includes((parseDay(x.dep).getDay() + 6) % 7)) : d.days;
  const points = days.map(x => ({ dep: x.dep, label: onlyDeparture ? dayText(x.dep) : `${dayText(x.dep)} – ${dayText((chosen.get(x.dep) || x).ret)}`, short: dayShort(x.dep) }));
  const open = dep => openDate(dep, focus);
  if (!exact) {
    drawLine($('g-line'), points, series, focus, isPlaces() ? null : usual, open);
    drawHeat($('g-cal'), points, series, focus, open);
  }

  const seen = focus == null ? flights : flights.filter(f => f.origin === focus), originColor = f => (series.find(s => s.key === f.origin) || series[0]).color;
  const timed = exact ? everyFlight(seen, 'fastest') : ['cheapest', 'best', 'fastest'].flatMap(order => seen.length ? pickPerDate(seen, order) : []).filter(f => total(f) != null);
  drawScatter($('g-scatter'), [...new Map(timed.map(f => [f.id, f])).values()].map(f => ({ f, price: f.price, time: total(f), color: originColor(f), title: isPlaces() ? placeOf(f).label : datesText(f), rows: [[full(f.price), hours(total(f)), originColor(f)], ['', f.airlines || '']] })), t(isOneway() ? 'c_out' : 'c_total'), p => openFlight(p.f));
  $('f-grid').hidden = !isRange() || isPlaces();
  if (!$('f-grid').hidden) drawGrid($('g-grid'), pickPerStay(seen.filter(f => !f.open_jaw)), d.days.map(x => x.dep), many ? originColor : null, openFlight);

  // Stĺpce: pre každý riadok cena z každého miesta odletu. label -> { miesto: cena }
  const bars = (box, rows) => drawBars(box, rows.map(([label, prices]) => ({ label, values: series.filter(s => prices.has(s.key)).map(s => [s, prices.get(s.key)]) })), series, focus);
  const byOrigin = groups => { const rows = new Map(); for (const s of series) for (const [label, value] of groups(s)) { if (!rows.has(label)) rows.set(label, new Map()); const m = rows.get(label); if (!(m.get(s.key) <= value)) m.set(s.key, value); } return [...rows]; };
  bars($('g-air'), byOrigin(s => s.flights.flatMap(f => names(f).map(n => [n, f.price]))).sort((a, b) => Math.min(...a[1].values()) - Math.min(...b[1].values())).slice(0, many ? 7 : 10));
  $('f-length').hidden = !isRange();
  if (isRange()) bars($('g-length'), byOrigin(s => pickPerStay(s.flights).map(f => [stayOf(f), f.price])).sort((a, b) => a[0] - b[0]).map(([n, prices]) => [t('days', n), prices]));
  $('g-week-title').textContent = t(many ? 'g_week_low' : 'g_week');
  const weekdayOf = f => (parseDay(f.dep).getDay() + 6) % 7;
  const week = many ? byOrigin(s => s.best.map(f => [weekdayOf(f), f.price])) : [...groupBy(best, weekdayOf)].map(([i, list]) => [i, new Map([[series[0].key, mean(list.map(f => f.price))]])]);
  // Dni v týždni majú zmysel, až keď je z každého aspoň niekoľko a ceny sa naozaj líšia.
  const weekly = week.flatMap(([, prices]) => [...prices.values()]);
  const same = Math.max(...weekly) < 1.05 * Math.min(...weekly);
  $('f-week').hidden = best.length < WEEK_DAYS || isPlaces() || same;
  const missing = isPlaces() || !settled(d) ? [] : exact ? [t('why_exact')]
    : [isRange() || isOneway() ? null : t('why_length'), best.length < WEEK_DAYS ? t('why_week', WEEK_DAYS) : same ? t('why_same') : null].filter(Boolean);
  $('chart-note').hidden = !missing.length;
  $('chart-note').textContent = missing.join('\n');
  $('g-air').parentElement.classList.toggle('wide', $('f-week').hidden === $('f-length').hidden);
  bars($('g-week'), week.sort((a, b) => a[0] - b[0]).map(([i, prices]) => [new Date(2024, 0, i + 1).toLocaleDateString(LOCALE(), { weekday: 'long' }), prices]));
}

/* Najnižšie ceny o pár dní skôr alebo neskôr: 'odlet|návrat' -> cena. Pre zvolené dni platí cena z výsledkov. */
function nearPrices() {
  const { around, flights, params } = state.data, own = flights.filter(f => !f.open_jaw && f.source === 'kiwi').map(f => f.fare);
  const prices = new Map(around.filter(a => a.price != null).map(a => [`${a.dep}|${a.ret}`, a.price]));
  if (own.length) prices.set(`${params.date_from}|${params.date_to}`, Math.min(...own));
  return prices;
}
/* Stĺpec je deň odletu, riadok deň návratu. Kliknutím sa vyhľadajú všetky lety v tie dni. */
function drawNear(box, note) {
  const { around, params: p } = state.data, prices = nearPrices(), empty = new Set(around.filter(a => a.price == null).map(a => `${a.dep}|${a.ret}`));
  const near = day => [-3, -2, -1, 0, 1, 2, 3].map(i => addDays(day, i)), values = [...prices.values()], low = Math.min(...values), limits = values.length ? priceLimits(values) : [0, 0];
  const deps = near(p.date_from).filter(day => day > iso(new Date())), rets = p.oneway ? [null] : near(p.date_to).filter(day => day > deps[0]);
  const cell = (dep, ret) => {
    const key = `${dep}|${ret}`, price = prices.get(key), now = dep === p.date_from && ret === p.date_to, text = `${datesOf(dep, ret, p.oneway)}: ${price != null ? full(price) : '?'}`;
    if (dep > ret || dep === ret && !p.oneway || price == null && empty.has(key)) return el('span', { class: 'empty' }, dep < ret || p.oneway ? '–' : '');
    return el('button', { type: 'button', disabled: now || state.data.past, 'aria-current': now ? 'date' : null, class: [price == null ? 'unknown' : price <= limits[0] ? 'c1' : price <= limits[1] ? 'c2' : 'c3', price === low ? 'lowest' : '', now ? 'now' : ''].join(' '),
      title: text, 'aria-label': text, onclick: () => searchDays(dep, ret) }, price != null ? moneyShort(price) : '?');
  };
  note.textContent = p.oneway ? '' : t('near_dates_sub');
  const head = day => [dateText(day, { weekday: 'short' }), el('b', {}, dayShort(day))];
  box.replaceChildren(el('div', { class: 'price-grid near', style: `grid-template-columns: max-content repeat(${deps.length}, minmax(52px, 1fr))` },
    el('span'), deps.map(day => el('span', { class: 'day' + (day === p.date_from ? ' on' : '') }, head(day))),
    rets.map(ret => [ret ? el('span', { class: 'side' + (ret === p.date_to ? ' on' : '') }, el('span', {}, dayText(ret))) : el('span'), deps.map(dep => cell(dep, ret || dep))])));
}

/* Najlacnejší let každej dvojice odlet a návrat, overená cena má prednosť. */
const pickPerStay = flights => [...groupBy(flights, stayKey).values()].map(all => {
  const sky = all.filter(f => f.source === 'skyscanner');
  return (sky.length ? sky : all).reduce((a, b) => a.price <= b.price ? a : b);
});
