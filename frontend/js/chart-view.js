/* Výsledky v grafoch: pripraví údaje, kreslí ich charts.js. */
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
