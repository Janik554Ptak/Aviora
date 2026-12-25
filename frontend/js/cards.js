/* Jednoduché zobrazenie výsledkov: karty a podrobnosti letu. */
const origins = () => [[null, t('all_origins')], ...[state.data.params.origin, ...state.data.params.nearby].map(p => [p.kiwi, p.label])];
function renderSimple() {
  const flights = filtered(), n = persons(state.data.params);
  renderHoursFound(); renderJaws(); renderSplits();
  const picks = Object.fromEntries(['cheapest', 'best', 'fastest'].map(o => [o, pick(flights, o)]));
  $('sorts').replaceChildren(...Object.entries(picks).map(([order, rows]) => el('button', { type: 'button', 'aria-pressed': String(order === state.order), title: order === 'best' ? t('best_tip') : null, onclick: () => { state.order = order; state.open = null; renderSimple(); } },
    el('span', {}, t(order)), el('b', {}, rows.length ? money(rows[0].price) : '–'), el('small', {}, rows.length && total(rows[0]) != null ? isOneway() ? hours(total(rows[0])) : t('per_leg', hours(Math.round(total(rows[0]) / 2))) : ' '))));
  // Miesta odletu a druhy letov vedľa seba, každé s najnižšou cenou.
  const lowestWith = (key, value) => { const old = filter[key]; filter[key] = value; const list = filtered(); filter[key] = old; return list.length ? pickPerDate(list, 'cheapest')[0].price : null; };
  const from = price => el('small', {}, price == null ? t('no_flight') : `${t('from_price')} ${money(price)}`);
  $('origin-tabs').hidden = !state.data.params.nearby.length;
  choices($('origin-tabs'), origins().map(([k, name]) => [k, [name, from(lowestWith('origin', k))]]), filter.origin, k => { filter.origin = k; state.open = null; renderFilters(); renderView(); });
  $('kind-tabs').hidden = state.data.params.kinds !== 'both';
  const stops = filter.stops;
  choices($('kind-tabs'), [[null, 'kind_all'], [0, 'kind_direct'], ['via', 'kind_via']].map(([kind, key]) => [kind, [t(key), from(lowestWith('stops', kind))]]), stops,
    kind => { filter.stops = kind; state.open = null; renderFilters(); renderView(); });

  // Najbližšie na overenie: najlacnejšie ešte neoverené termíny.
  const dates = isExact() && flights.length ? pickPerDate(flights, 'cheapest') : picks.cheapest;  // overuje sa celý termín naraz
  const open = dates.filter(f => f.source === 'kiwi' && !f.open_jaw), next = open.slice(0, 3), checked = dates.find(f => f.source === 'skyscanner');
  const better = checked ? open.filter(f => f.price - f.fare * gapOf(f).typical < checked.price).length : 0;
  $('price-note').textContent = (n > 1 ? t('note_all') + ' ' : '') + (isPlaces() ? t('note_places') : withBags() ? t('note_bags') : better ? t('note_better', better) : t('note_kiwi'));
  $('verify-top').hidden = !SETTINGS.desktop || isPlaces() || !next.length || !settled(state.data);
  $('verify-top').textContent = t((checked ? 'verify_next' : 'verify_top') + (next.length === 1 ? '_one' : ''), next.length);
  $('verify-top').disabled = next.some(working);
  $('verify-top').onclick = async () => { for (const f of next) await verify(f); };

  const around = isExact() && state.data.around.length > 0;
  $('near-box').hidden = !around;
  if (around) {
    const low = Math.min(...nearPrices().values());
    $('near-title').textContent = t('near_dates') + (isFinite(low) ? ` · ${t('from_price')} ${money(low)}${state.data.rides ? ` (${t('near_fare')})` : ''}` : '');
    drawNear($('near-grid'), $('near-sub'));
  }

  const rows = picks[state.order], shown = state.all ? rows : rows.slice(0, TOP);
  $('cards').replaceChildren(...(shown.length ? shown.map(card) : !state.data.flights.length && isBusy(state.data) ? [0, 1, 2].map(skeleton) : [el('p', { class: 'none' }, flights.length ? t('no_times') : emptyText())]));
  $('more').hidden = rows.length <= TOP;
  $('more').textContent = state.all ? t('show_top') : t(isPlaces() ? 'rest_places' : isExact() ? 'show_more' : 'show_rest', rows.length - TOP);
}

const skeleton = () => el('div', { class: 'flight-card skeleton', 'aria-hidden': 'true' }, el('div', { class: 'card-main' }, el('i', { class: 'w40' }), el('i'), el('i')), el('div', { class: 'card-price' }, el('i', { class: 'w40' }), el('i')));
const bagText = f => [f.cabin_bags ? t('bag_cabin', f.cabin_bags) : null, f.checked_bags ? t('bag_checked', f.checked_bags) : null].filter(Boolean).join(', ') || (f.source === 'kiwi' ? t('bag_small') : null);
const datesOf = (dep, ret, oneway) => oneway ? `${dayText(dep)} ${dep.slice(0, 4)}` : `${dayText(dep)} – ${dayText(ret)} ${ret.slice(0, 4)}`;
const datesText = f => datesOf(f.dep, f.ret, isOneway());
const isRange = () => state.data.params.nights_to > state.data.params.nights;
const country = p => p.country || '';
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
  const kiwiUrl = (verified ? cheapestKiwi(f) || {} : f).url, link = (href, name, text, main) => href ? el('a', { class: 'button' + (main ? ' primary' : ''), href, title: main ? null : text, target: '_blank', rel: 'noopener' }, main ? text : name) : null;
  const heading = isExact() ? el('h3', {}, f.airlines || '–') : isPlaces() ? el('h3', {}, placeOf(f).label, el('small', {}, ` ${country(placeOf(f))}`)) : el('h3', {}, datesText(f), isRange() ? el('small', {}, ` ${t('days', stayOf(f))}`) : null);
  return el('article', { class: 'flight-card' + (open ? ' open' : ''), 'data-dep': f.dep },
    el('div', { class: 'card-main' },
      el('header', {}, heading, el('span', {}, isPlaces() ? datesText(f) + (isRange() ? `, ${t('days', stayOf(f))}` : '') : isExact() ? datesText(f) : f.airlines || '')),
      f.out_dep ? [legRow(f, 'out_'), legRow(f, 'in_')] : el('p', { class: 'hint' }, t('no_leg')),
      bagText(f) ? el('p', { class: 'hint' }, `${t('bags')}: ${bagText(f)}`) : null),
    el('div', { class: 'card-price' },
      el('div', { class: 'state' }, badge(f), heart(f)),
      el('strong', {}, money(f.price), eachPart(f.price, state.data.params)), rideText(f), n > 1 ? el('small', {}, t('total_for', n)) : null, otherPrice(f), hoursLine(f), splitLine(f),
      isPlaces() ? thereButton(f, true) : verified ? link(skyUrl(f), '', t('open_sky'), true)
        : el('button', { type: 'button', class: 'primary', disabled: working(f), title: t('verify_tip'), onclick: () => verify(f) }, t('verify')),
      el('div', { class: 'buy' }, verified || f.open_jaw ? null : link(skyUrl(f), 'Skyscanner', t('open_sky')), link(kiwiUrl, 'Kiwi', t('open_kiwi'))),
      el('div', { class: 'card-links' }, el('button', { type: 'button', class: 'link', 'aria-expanded': String(open), onclick: () => { state.open = open ? null : f.id; renderSimple(); } }, t(open ? 'hide_details' : 'details')), compareButton(f))),
    open ? el('div', { class: 'card-details' }, details(f, true)) : null);
}

/* Pri orientačnej cene strop Skyscannera, pri overenej cena na Kiwi. */
function otherPrice(f) {
  if (f.source === 'kiwi') return f.open_jaw || ceiling(f) == null ? null : el('small', { title: t('ceiling_tip') }, t('ceiling', withEach(ceiling(f), state.data.params)));
  const kiwi = cheapestKiwi(f);
  return kiwi ? el('small', { class: kiwi.fare < f.fare ? 'good' : null }, t(kiwi.fare < f.fare ? 'kiwi_less' : 'kiwi_price', withEach(kiwi.fare, state.data.params))) : null;
}

/* ---------- podrobnosti letu, spoločné pre karty aj tabuľku ---------- */
/* onCard: odkazy na nákup má karta sama, tabuľka ich má tu. */
function details(f, onCard) {
  const leg = (title, prefix) => el('div', {}, el('h4', {}, title), f[prefix + 'dep']
    ? [el('p', {}, `${dayText(f[prefix + 'dep'])} ${clock(f[prefix + 'dep'])} ${f[prefix + 'from'] || ''} → ${dayText(f[prefix + 'arr'])} ${clock(f[prefix + 'arr'])} ${f[prefix + 'to'] || ''}`),
       el('p', { class: 'hint' }, `${f[prefix + 'airlines'] || f.airlines}, ${hours(f[prefix + 'min'])}, ${lower(stopsText(f[prefix + 'stops']))}${f[prefix + 'via'] ? ` ${t('via')} ${f[prefix + 'via']}` : ''}`)]
    : el('p', { class: 'hint' }, t('no_leg')));
  const history = el('ul', {}, el('li', { class: 'hint' }, t('loading')));
  if (!isPlaces()) api(`/flights/${f.id}/history`).then(rows => history.replaceChildren(...rows.slice(-8).reverse().map(h =>
    el('li', {}, money(h.price) + ' ', el('span', { class: 'hint' }, `${h.source === 'kiwi' ? 'Kiwi' : 'Skyscanner'}, ${new Date(h.at).toLocaleString(LOCALE(), { day: 'numeric', month: monthStyle(), hour: 'numeric', minute: '2-digit' })}`)))))
    .catch(() => history.replaceChildren(el('li', { class: 'hint' }, t('history_fail'))));
  const kiwiUrl = (f.source === 'kiwi' ? f : cheapestKiwi(f) || {}).url;
  const bags = bagText(f);
  return el('div', { class: 'detail-grid' }, ...[rideDetails(f), leg(t('c_out'), 'out_'), f.in_dep || !isOneway() ? leg(t('c_in'), 'in_') : null,
    isPlaces() ? null : el('div', {}, el('h4', {}, t('history')), history),
    el('div', {}, bags ? [el('h4', {}, t('bags')), el('p', {}, bags)] : null, el('div', { class: 'links' },
      f.source === 'skyscanner' ? el('button', { type: 'button', disabled: working(f), onclick: () => verify(f) }, t('verify_again')) : null,
      onCard || f.open_jaw ? null : el('a', { class: 'button', href: skyUrl(f), target: '_blank', rel: 'noopener' }, t('open_sky')),
      kiwiUrl && !onCard ? el('a', { class: 'button', href: kiwiUrl, target: '_blank', rel: 'noopener' }, t('open_kiwi')) : null))].filter(Boolean));
}
