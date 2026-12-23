/* Filtre výsledkov. */
function renderFilters() {
  const flights = state.data.flights.filter(f => filter.jaw || !f.open_jaw);
  const change = () => { state.rows = ROWS; renderFilters(); renderView(); };
  $('f-origin-box').hidden = !state.data.params.nearby.length;
  choices($('f-origin'), origins(), filter.origin, o => { filter.origin = o; change(); });
  choices($('f-stops'), STOP_OPTIONS(), filter.stops, s => { filter.stops = s; change(); });
  choices($('f-times'), TIMES.map(([k, h]) => [k, [t('t_' + k), el('small', {}, `${h} – ${h + 6} h`)]]), filter.times, k => { filter.times.has(k) ? filter.times.delete(k) : filter.times.add(k); change(); });
  $('f-back-box').hidden = isOneway();
  choices($('f-back'), TIMES.map(([k, h]) => [k, [t('t_' + k), el('small', {}, `${h} – ${h + 6} h`)]]), filter.back, k => { filter.back.has(k) ? filter.back.delete(k) : filter.back.add(k); change(); });
  choices($('f-bags'), [[null, t('stops_any')], ['cabin', t('f_cabin')], ['checked', t('f_checked')]], filter.bags, b => { filter.bags = b; change(); });
  $('f-verified').checked = filter.verified;
  $('f-jaw').checked = filter.jaw;
  $('jaw-label').hidden = !state.data.flights.some(f => f.open_jaw);

  const lowest = new Map();
  for (const f of flights) for (const n of names(f)) if (!(lowest.get(n) <= f.price)) lowest.set(n, f.price);
  const list = [...lowest].sort((a, b) => a[1] - b[1]);
  $('f-airlines').replaceChildren(...list.map(([name, price]) => el('label', { class: 'tick' }, el('input', { type: 'checkbox', checked: filter.airlines.has(name), onchange: e => { e.target.checked ? filter.airlines.add(name) : filter.airlines.delete(name); state.rows = ROWS; renderView(); } }), el('span', {}, name), el('small', {}, money(price)))));

  const prices = flights.map(f => f.price), times = flights.map(longest).filter(v => v != null);
  const slider = (id, low, high, step, value) => { const s = $(id); s.min = low; s.max = high; s.step = step; s.value = value ?? high; s.disabled = !flights.length; };
  slider('f-price', Math.ceil(Math.min(...prices, 1e6) / 10) * 10, Math.ceil(Math.max(...prices, 0) / 10) * 10, 10, filter.price);
  slider('f-hours', Math.ceil(Math.min(...times, 6e3) / 60), Math.ceil(Math.max(...times, 0) / 60), 1, filter.hours);
  sliderTexts();
}
function sliderTexts() {
  $('f-price-text').textContent = filter.price == null ? t('any_price') : money(filter.price);
  $('f-hours-text').textContent = filter.hours == null ? t('any_length') : `${filter.hours} h`;
}
function clearFilters() { filter = noFilters(); state.rows = ROWS; renderFilters(); renderView(); }
