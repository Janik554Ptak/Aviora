/* Obľúbené lety prehľadne: mestá, zoradenie, filtre, tabuľka a grafy. Karty kreslí favorites.js.
   Porovnáva sa cena na osobu, let pre jedného a let pre piatich by sa inak porovnať nedali. A vždy iba lety do toho istého mesta, Astana s Osakou nesúvisí. */
const eachPrice = v => mainPrice(v) ? mainPrice(v).value / persons(v.params) : null;
const eachMoney = euros => favorites.some(v => persons(v.params) > 1) ? t('each', money(euros)) : money(euros);
/* Mestá, kam obľúbené letia. Kde je najviac letov, to je prvé, a kam už všetko odletelo, to je posledné. */
function favPlaces(list = favorites) {
  const found = new Map(), ahead = p => p.list.filter(v => !v.past).length;
  for (const v of list) { if (!found.has(v.place.key)) found.set(v.place.key, { ...v.place, list: [] }); found.get(v.place.key).list.push(v); }
  return [...found.values()].sort((a, b) => ahead(b) - ahead(a) || a.label.localeCompare(b.label, LOCALE()));
}
/* Čo sa dá porovnať medzi sebou: rovnaké mesto, rovnaká trieda a zvlášť jednosmerné a spiatočné lety. */
const alikeKey = v => [v.place.key, !!v.params.oneway, v.params.cabin].join('|');
/* Pre každú takú skupinu niečo vypočíta. Lety, ktoré už odleteli, sa nepočítajú. */
function perAlike(list, value, count) {
  const groups = new Map();
  for (const v of list) if (!v.past && value(v) != null) { const key = alikeKey(v); groups.has(key) ? groups.get(key).push(value(v)) : groups.set(key, [value(v)]); }
  const done = new Map([...groups].map(([key, values]) => [key, count(values)]));
  return v => done.get(alikeKey(v));
}
/* Najpočetnejšia skupina porovnateľných letov s cenou, aby jeden jednosmerný let neurobil lacné celé mesto. */
function mostAlike(list) {
  const groups = new Map();
  for (const v of list) if (!v.past && eachPrice(v) != null) { const key = alikeKey(v); groups.has(key) ? groups.get(key).push(v) : groups.set(key, [v]); }
  return [...groups.values()].sort((a, b) => b.length - a.length || !!a[0].params.oneway - !!b[0].params.oneway)[0] || [];
}
const nightsOf = v => v.params.oneway ? null : daysBetween(v.dep, v.ret);
const airlinesOf = v => names({ airlines: oneName(v.flight.airlines) });
function fromName(v) {
  const code = v.flight.out_from, place = [v.params.origin, ...(v.params.nearby || [])].find(p => p.kiwi === v.flight.origin);
  return !place || place.label.includes(code) ? (place ? place.label : code) : `${place.label} (${code})`;
}
/* Batožina v cene: príručná so sebou a podaná do podpalubia. */
const BAG_KINDS = [['cabin', 'f_cabin'], ['checked', 'f_checked']];
const bagState = (v, kind) => { const n = v.bags[kind], all = v.bags.people; return n == null ? 'unknown' : !n ? 'out' : n < all ? 'some' : 'in'; };
const bagWords = (v, kind) => t('bag_' + bagState(v, kind), v.bags[kind], v.bags.people);
const bagMark = (v, kind) => ({ in: '✓', some: '✓', out: '✗', unknown: '?' })[bagState(v, kind)];
const bagGuess = v => !!v.sky && BAG_KINDS.some(([k]) => !v.params.bags.includes(k) && v.bags[k] != null);  // cena je zo Skyscannera, batožina podľa Kiwi
const bagLines = v => BAG_KINDS.map(([kind, name]) => el('span', { class: `bag ${bagState(v, kind)}`, title: `${t(name)}: ${bagWords(v, kind)}` }, el('i', { role: 'img', 'aria-label': bagWords(v, kind) }, bagMark(v, kind)), t(name), bagState(v, kind) === 'some' ? ` ${v.bags[kind]}/${v.bags.people}` : null));
/* Ako sa cena vyvíjala od uloženia. Overených cien býva málo, vtedy to ukáže Kiwi. */
function trackOf(v) {
  const own = source => v.prices.filter(p => p.source === source && p.value != null), sky = own('skyscanner');
  return sky.length > 1 ? sky : own('kiwi');
}
const movedShare = v => { const p = trackOf(v); return p.length < 2 ? null : p[p.length - 1].value / p[0].value - 1; };

const FAV_SORTS = [['price', 'c_price', v => eachPrice(v) == null ? null : shownPrice(eachPrice(v))], ['time', 'c_total', v => total(v.flight)], ['dep', 'c_dep', v => v.flight.out_dep || v.dep], ['nights', 'stay_length', nightsOf], ['from', 'nearby_label', fromName], ['change', 'h_change', movedShare]];
/* Skupina filtrov: kľúč, názov a hodnoty letu ako [hodnota, popis]. Čo majú všetky lety rovnaké, to sa neponúka, okrem miesta odletu a počtu nocí. */
const FAV_GROUPS = [
  ['from', 'nearby_label', v => [[v.flight.out_from, fromName(v)]]],
  ['nights', 'stay_length', v => [v.params.oneway ? ['oneway', t('trip_oneway')] : [nightsOf(v), nightsOf(v).toLocaleString(LOCALE())]]],
  ['country', 'ac_country', v => v.place.country ? [[v.place.country, v.place.country]] : []],
  ['month', 'c_dep', v => [[v.dep.slice(0, 7), `${monthName(v.dep)} ${v.dep.slice(0, 4)}`]]],
  ['stops', 'stops', v => maxStops(v.flight) == null ? [] : [[maxStops(v.flight), stopsText(maxStops(v.flight))]]],
  ['who', 'travellers', v => [[`${persons(v.params)}|${v.params.cabin}`, t('n_people', persons(v.params)) + (v.params.cabin === 'economy' ? '' : `, ${lower(t(v.params.cabin))}`)]]],
  ['bags', 'bags', v => BAG_KINDS.every(([k]) => v.bags[k] == null) ? [] : BAG_KINDS.some(([k]) => v.bags[k] > 0) ? BAG_KINDS.filter(([k]) => v.bags[k] > 0).map(([k, name]) => [k, t(name)]) : [['none', t('bag_small')]]],
  ['airline', 'f_airlines', v => airlinesOf(v).map(n => [n, n])],
];
const noFavFilter = () => ({ ...Object.fromEntries(FAV_GROUPS.map(([key]) => [key, new Set()])), price: null, hours: null, verified: false });
const favView = { tab: 'simple', sort: 'price', dir: 1, place: null, filter: noFavFilter() }, FAV_TABS = ['simple', 'advanced', 'charts'];
try {  // zobrazenie a poradie si počítač pamätá, mesto a filtre nie, aby nabudúce žiadny let nechýbal
  const kept = JSON.parse(localStorage.getItem('fav-view'));
  if (FAV_TABS.includes(kept.tab)) favView.tab = kept.tab;
  if (kept.sort === null || FAV_SORTS.some(([key]) => key === kept.sort)) Object.assign(favView, { sort: kept.sort, dir: kept.dir === -1 ? -1 : 1 });
} catch (e) { /* prvé otvorenie alebo poškodený záznam */ }

const favPasses = (v, f = favView.filter) => FAV_GROUPS.every(([key, , read]) => !f[key].size || read(v).some(([value]) => f[key].has(value))) &&
  (f.price == null || eachPrice(v) != null && Math.round(eachPrice(v)) <= f.price) && (f.hours == null || longest(v.flight) != null && longest(v.flight) <= f.hours * 60) && (!f.verified || !!v.sky);
const favFilterCount = (f = favView.filter) => FAV_GROUPS.filter(([key]) => f[key].size).length + (f.price != null) + (f.hours != null) + f.verified;
/* Čo už odletelo, je vždy na konci, a čo hodnotu nemá, je za tým, čo ju má. Bez zoradenia idú lety tak, ako ich človek pridával. */
function sortFavorites(list) {
  const value = favView.sort ? FAV_SORTS.find(([key]) => key === favView.sort)[2] : v => `${v.created_at}|${String(v.id).padStart(10, '0')}`, price = v => eachPrice(v) == null ? 1e9 : shownPrice(eachPrice(v)), time = v => total(v.flight) ?? 1e9;
  return [...list].sort((a, b) => {
    const x = value(a), y = value(b), order = x == null || y == null ? (x == null) - (y == null) : (typeof x === 'string' ? x.localeCompare(y, LOCALE()) : x - y) * favView.dir;
    return a.past - b.past || order || price(a) - price(b) || time(a) - time(b) || a.dep.localeCompare(b.dep) || a.id - b.id;
  });
}

/* Zvolené mesto, alebo null, keď sú zobrazené všetky. Graf je vždy iba pre jedno, bez výberu pre prvé, v ktorom niečo prešlo filtrom. */
function favPlace(places) {
  if (!places.some(p => p.key === favView.place)) favView.place = null;  // posledný let tam už v obľúbených nie je
  if (places.length < 2) return null;
  return places.find(p => p.key === favView.place) || (favView.tab === 'charts' ? places.find(p => p.list.some(v => favPasses(v))) || places[0] : null);
}
/* Dlaždice miest: koľko letov tam je a od akej ceny na osobu. Kreslia sa, iba keď sa zmenili, inak by sa klik počas kontroly cien stratil. */
function renderFavPlaces(box, places, now, onPick, all) {
  const low = p => { const prices = mostAlike(p.list).map(eachPrice); return prices.length ? `${t('from_price')} ${eachMoney(Math.min(...prices))}` : null; };
  const tiles = places.length < 2 ? [] : [...(all ? [[null, t('kind_all'), '', [t('n_flights', favorites.length)]]] : []), ...places.map(p => [p.key, p.label, p.country, [t('n_flights', p.list.length), low(p)]])];
  const signature = JSON.stringify([tiles, now]);
  box.hidden = !tiles.length;
  if (signature === box.signature) return;
  box.signature = signature;
  swap(box, tiles.map(([key, name, country, about]) => el('button', { type: 'button', class: 'place-tile', 'aria-pressed': all || now ? String(key === now) : null, onclick: () => onPick(key) },
    el('b', {}, name), country ? el('span', {}, country) : null, el('small', {}, about.filter(Boolean).join(' · ')))));
}
/* Pri inom meste sú iné ceny aj dĺžky letu, posuvníky a krajina preto začnú znova. */
const pickFavPlace = key => changeFavView({ place: key, filter: { ...favView.filter, country: new Set(), price: null, hours: null } });

function renderFavView() {
  const many = favorites.length > 1, tab = many ? favView.tab : 'simple', places = favPlaces(), now = many ? favPlace(places) : null, scope = now ? now.list : favorites;
  $('fav-tools').hidden = !many;
  renderFavPlaces($('fav-places'), places, now && now.key, pickFavPlace, tab !== 'charts');
  if (many) renderFavTools(scope);
  const list = many ? sortFavorites(scope.filter(v => favPasses(v))) : favorites;
  // Keď sú zobrazené všetky mestá, každé má svoju časť s nadpisom.
  const parts = now || places.length < 2 ? [[null, list]] : places.map(p => [p, list.filter(v => v.place.key === p.key)]).filter(([, part]) => part.length);
  for (const name of FAV_TABS) $('fav-view-' + name).hidden = tab !== name;
  const nothing = () => el('p', { class: 'none' }, t('none_filter'));
  if (tab === 'simple') swap($('fav-list'), list.length ? parts.flatMap(([p, part]) => [p ? el('h3', { class: 'fav-place' }, placeHead(p)) : null, ...part.map(favoriteCard)]).filter(Boolean) : favorites.length ? [nothing()] : routes.length ? [] : [emptyFavorites()]);
  else if (tab === 'advanced') renderFavTable(list, parts);
  else renderFavCharts(list, scope);
}
const placeHead = p => [p.label, p.country && p.country !== p.label ? el('span', {}, p.country) : null, p.list.filter(v => !v.past).length === 1 ? el('small', {}, t('fav_only')) : null];
/* Po kliknutí ostane označené to isté tlačidlo, hoci sa medzitým nakreslilo znova. */
function changeFavView(values) {
  Object.assign(favView, values);
  localStorage.setItem('fav-view', JSON.stringify({ tab: favView.tab, sort: favView.sort, dir: favView.dir }));
  const buttons = () => [...$('favorites-view').querySelectorAll('button')], at = buttons().indexOf(document.activeElement), inside = at >= 0 && !!document.activeElement.closest('#fav-tools');
  renderFavView();
  if (inside && !document.activeElement.closest('#favorites-view')) { const again = buttons()[at]; if (again) again.focus({ preventScroll: true }); }
}
const sortFavBy = key => changeFavView(nextSort(key, favView));
const sortArrow = key => key !== favView.sort ? '' : favView.dir > 0 ? ' ↑' : ' ↓';

/* ---------- lišta a filtre ---------- */
function renderFavTools(scope) {
  const f = favView.filter, offers = FAV_GROUPS.map(([key, , read]) => {
    const found = new Map();
    for (const v of scope) for (const [value, label] of read(v)) found.set(value, [label, (found.get(value) || [, 0])[1] + 1]);
    for (const value of f[key]) if (!found.has(value)) f[key].delete(value);  // posledný taký let už v obľúbených nie je
    return [...found].sort(([a], [b]) => typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b), LOCALE()));
  });
  const some = scope.some(v => v.sky), all = scope.every(v => v.sky);
  if (!some || all) f.verified = false;
  const count = favFilterCount();
  // Kým sa kontrolujú ceny, zoznam sa kreslí každú chvíľu. Tlačidlá sa menia iba vtedy, keď treba, inak by sa klik stratil.
  const signature = JSON.stringify([SETTINGS.lang, SETTINGS.currency, favView.tab, favView.sort, favView.dir, offers, FAV_GROUPS.map(([key]) => [...f[key]])]);
  if (signature !== renderFavTools.signature) {
    renderFavTools.signature = signature;
    for (const name of FAV_TABS) { $('fav-tab-' + name).setAttribute('aria-selected', String(name === favView.tab)); $('fav-tab-' + name).tabIndex = name === favView.tab ? 0 : -1; }
    choices($('fav-sorts'), FAV_SORTS.map(([key, text]) => [key, t(text) + sortArrow(key)]), favView.sort, sortFavBy);
    $('fav-groups').replaceChildren(...FAV_GROUPS.map(([key, title], i) => {
      if (offers[i].length < 2 && key !== 'from' && key !== 'nights') return null;
      const box = el('div', { class: 'choices slim' });
      choices(box, offers[i].map(([value, [label, n]]) => [value, [label, el('small', {}, n)]]), f[key], value => { const on = favView.filter[key]; on.has(value) ? on.delete(value) : on.add(value); changeFavView(); });
      return el('div', { class: 'filter', role: 'group', 'aria-label': t(title) }, el('h4', {}, t(title)), box);
    }).filter(Boolean));
  }
  $('fav-verified').checked = f.verified;
  $('fav-verified-box').hidden = !some || all;
  const notes = [scope.some(v => persons(v.params) > 1) ? t('fav_each') : null, favView.tab !== 'simple' && new Set(scope.map(alikeKey)).size > 1 ? t('fav_alike') : null].filter(Boolean);
  $('fav-each').hidden = !notes.length;
  $('fav-each').textContent = notes.join(' ');
  $('fav-filtered').hidden = !count;
  $('fav-filtered').firstElementChild.textContent = `${t('filters_on', count)} (${scope.filter(v => favPasses(v)).length}/${scope.length})`;
  $('fav-filter-toggle').lastElementChild.textContent = t('filters') + (count ? ` (${count})` : '');

  const prices = scope.map(eachPrice).filter(p => p != null).map(Math.round), times = scope.map(v => longest(v.flight)).filter(m => m != null);
  const slider = (id, values, step, value) => { const s = $(id), top = Math.ceil(Math.max(...values, 0) / step) * step, low = Math.min(top, Math.ceil(Math.min(...values, 1e9) / step) * step); s.step = step; s.min = low; s.max = top; s.value = value ?? top; s.disabled = low === top; };
  const wide = Math.max(...prices, 0) - Math.min(...prices, 1e9);
  slider('fav-price', prices, wide > 1000 ? 50 : wide > 200 ? 10 : wide > 60 ? 5 : 1, f.price);
  slider('fav-hours', times.map(m => m / 60), 1, f.hours);
  $('fav-price-text').textContent = f.price == null ? t('any_price') : eachMoney(f.price);
  $('fav-hours-text').textContent = f.hours == null ? t('any_length') : `${f.hours} h`;
}

/* ---------- tabuľka ---------- */
/* Najlepšia hodnota medzi porovnateľnými letmi je zelená, pri ostatných je rozdiel oproti nej. */
function besideBest(list, value, show) {
  const best = perAlike(list, value, all => ({ low: Math.min(...all), same: all.every(x => x === all[0]) }));
  return v => { const x = value(v), { low, same } = best(v) || { low: x, same: true }; return x == null ? '–' : [el('b', { class: x === low && !same ? 'good' : null }, show(x)), x > low ? el('small', {}, `+${show(x - low)}`) : null]; };
}
/* Farby podľa ceny na osobu medzi porovnateľnými letmi, tie isté hranice ako v kalendári. Jediný let farbu nemá, niet ho s čím porovnať. */
function favLevels(list) {
  const limits = perAlike(list, eachPrice, prices => prices.length > 1 ? priceLimits(prices) : null);
  return v => eachPrice(v) == null || v.past || !limits(v) ? '' : eachPrice(v) <= limits(v)[0] ? 'c1' : eachPrice(v) <= limits(v)[1] ? 'c2' : 'c3';
}
function renderFavTable(list, parts) {
  const level = favLevels(list), time = besideBest(list, v => total(v.flight), hours), low = perAlike(list, v => eachPrice(v) == null ? null : Math.round(eachPrice(v)), all => Math.min(...all));
  const price = v => {
    const n = persons(v.params), each = eachPrice(v), more = each == null || v.past ? 0 : Math.round(each) - low(v);
    if (each == null) return '–';
    return [el('span', { class: level(v) }, eachMoney(each)), more > 0 ? el('small', {}, `+${money(more)}`) : null, n > 1 ? el('small', {}, `${money(mainPrice(v).value)} ${t('total_for', n)}`) : null, el('small', {}, `${v.sky ? '✓ Skyscanner' : 'Kiwi'}, ${ago(mainPrice(v).at)}`)];
  };
  const leg = (v, prefix, day) => v.flight[prefix + 'dep'] ? legCell(v.flight, prefix, day) : el('td', {}, '–');
  const row = v => el('tr', { class: 'flight' + (v.past ? ' past' : ''), 'data-id': v.id, tabindex: 0, title: t('fav_open'), onclick: () => showFavorite(v.id), onkeydown: e => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); showFavorite(v.id); } } },
    el('td', { class: 'price' }, price(v)),
    el('td', { class: 'wrap' }, el('b', {}, favoriteName(v)), el('small', {}, peopleText(v.params) + (v.params.cabin === 'economy' ? '' : `, ${lower(t(v.params.cabin))}`)), v.note ? el('small', { class: 'fav-note' }, v.note) : null, v.past ? el('small', {}, t('departed')) : reached(v) ? el('span', { class: 'badge ok' }, t('target_hit', money(v.target))) : null),
    leg(v, 'out_', v.dep), leg(v, 'in_', v.ret), el('td', {}, el('b', {}, nightsOf(v) == null ? '–' : t('days', nightsOf(v)))), el('td', {}, time(v)), el('td', {}, bagLines(v)),
    el('td', { class: 'wrap' }, el('span', { class: 'with-logo' }, airlineLogo(airlinesOf(v).join(', ')), airlinesOf(v).join(', ') || '–')), el('td', {}, changeCell(v)));
  const head = [['price', 'c_price'], ['from', 'trip'], ['dep', 'c_dep'], [null, 'c_ret'], ['nights', 'stay_length'], ['time', 'c_total'], [null, 'bags'], [null, 'c_airline'], ['change', 'h_change']];
  const table = $('fav-table');
  if (!table.tHead) table.append(el('thead', {}, el('tr')), el('tbody'));
  swap(table.tHead.rows[0], head.map(([key, text]) => el('th', { 'aria-sort': key && key === favView.sort ? (favView.dir > 0 ? 'ascending' : 'descending') : null }, key ? el('button', { type: 'button', onclick: () => sortFavBy(key) }, t(text) + sortArrow(key)) : el('span', {}, t(text)))));
  swap(table.tBodies[0], list.length ? parts.flatMap(([p, part]) => [p ? el('tr', { class: 'fav-place' }, el('th', { colspan: head.length, scope: 'colgroup' }, el('div', {}, placeHead(p)))) : null, ...part.map(row)]).filter(Boolean) : [el('tr', {}, el('td', { colspan: head.length, class: 'none' }, t('none_filter')))]);
  fitFavTable();
}
/* Batožina je v jednom riadku, a iba keď by sa tabuľka nezmestila, zalomí sa. */
function fitFavTable() {
  const table = $('fav-table');
  table.classList.remove('tight');
  table.classList.toggle('tight', table.offsetWidth > table.parentElement.clientWidth);
}
/* Malá čiara vývoja ceny a o koľko percent sa zmenila od uloženia. Percentá sa dajú porovnať aj pri rôznom počte ľudí. */
function changeCell(v) {
  const points = trackOf(v), share = movedShare(v);
  if (share == null) return el('small', { title: t('no_compare') }, '–');
  const diff = Math.round(points[points.length - 1].value - points[0].value), text = Math.abs(share).toLocaleString(LOCALE(), { style: 'percent', maximumFractionDigits: 1 });
  return el('div', { class: 'fav-change', title: diff ? t(diff < 0 ? 'down_saved' : 'up_saved', money(Math.abs(diff))) : t('same_saved') }, sparkLine(points),
    el('span', { class: 'trend' + (diff < 0 ? ' down' : diff > 0 ? ' up' : '') }, diff ? `${diff < 0 ? '▼' : '▲'} ${text}` : t('h_same')));
}

/* ---------- grafy ---------- */
/* list: čo prešlo filtrom, scope: všetky lety do toho istého mesta */
function renderFavCharts(list, scope) {
  Object.assign(renderFavCharts, { list, scope });
  const width = $('fav-view-charts').clientWidth, rows = list.filter(v => !v.past && eachPrice(v) != null);
  if (!width) return;  // skrytá stránka nemá šírku, nakreslí sa, až keď ju človek otvorí
  const signature = JSON.stringify([SETTINGS.lang, SETTINGS.currency, width, list.length, scope.length, rows.map(v => [v.id, eachPrice(v), v.dep, v.ret])]);
  if (signature === renderFavCharts.signature) return;  // bublina pod myšou nezmizne pri každej kontrole
  renderFavCharts.signature = signature;
  $('fav-no-chart').hidden = rows.length > 0;
  $('fav-no-chart').textContent = t(list.length ? 'no_prices' : 'none_filter');
  for (const node of $('fav-view-charts').querySelectorAll('.kpis, figure')) node.hidden = !rows.length;
  if (!rows.length) return;

  // Farba patrí miestu odletu, filter ju nezmení. Pri viac než troch miestach by sa farby plietli.
  const places = [...new Map(scope.filter(v => !v.past).map(v => [v.flight.out_from, fromName(v)]))].sort((a, b) => a[0].localeCompare(b[0]));
  const several = places.length > 1 && places.length < 4, colorOf = v => several ? `--o${places.findIndex(([code]) => code === v.flight.out_from) + 1}` : '--kiwi';
  // Časová os ukáže všetky lety, najlepšie lety a ďalšie grafy iba tie, ktoré sa dajú porovnať.
  const main = mostAlike(rows), dates = v => datesOf(v.dep, v.ret, v.params.oneway), points = main.map(v => ({ v, id: v.id, price: eachPrice(v), out_min: v.flight.out_min, in_min: v.flight.in_min }));
  const best = order => { const known = order === 'cheapest' ? points : points.filter(p => total(p) != null); return known.length ? [...known].sort(compareBy(known, order))[0] : null; };
  $('fav-kpis').replaceChildren(...['cheapest', 'best', 'fastest'].map(order => [order, best(order)]).filter(([, p]) => p).map(([order, { v, price }]) =>
    el('button', { type: 'button', class: 'card kpi', title: order === 'best' ? t('best_tip') : t('fav_open'), onclick: () => showFavorite(v.id) }, el('span', {}, t(order)), el('b', {}, order === 'fastest' ? hours(total(v.flight)) : eachMoney(price)),
      el('small', {}, [dates(v), order === 'fastest' ? eachMoney(price) : hours(total(v.flight))].join(' · ')))));

  const level = favLevels(rows), routesDiffer = new Set(rows.map(favoriteName)).size > 1, sizes = new Set(rows.map(v => persons(v.params))).size > 1;
  drawTrips($('fav-trips'), rows.map(v => ({ v, dep: v.dep, ret: v.params.oneway ? null : v.ret, level: level(v), label: dates(v), sub: [routesDiffer ? favoriteName(v) : null, sizes ? t('n_people', persons(v.params)) : null].filter(Boolean).join(' · '),
    side: nightsOf(v) == null ? lower(t('trip_oneway')) : t('days', nightsOf(v)), price: eachMoney(eachPrice(v)), title: `${favoriteName(v)}, ${dates(v)}: ${withEach(mainPrice(v).value, v.params)}` })), x => showFavorite(x.v.id));

  const timed = points.filter(p => total(p) != null);
  $('fav-scatter-box').hidden = timed.length < 2;
  if (timed.length > 1) drawScatter($('fav-scatter'), timed.map(p => ({ v: p.v, price: p.price, time: total(p), color: colorOf(p.v), title: routesDiffer ? `${favoriteName(p.v)}, ${dates(p.v)}` : dates(p.v), rows: [[eachMoney(p.price), hours(total(p)), colorOf(p.v)], ['', [airlinesOf(p.v).join(', '), sizes ? t('n_people', persons(p.v.params)) : null].filter(Boolean).join(' · ')]] })), t('c_total'), p => showFavorite(p.v.id));
  $('fav-legend').replaceChildren(...(several ? places.map(([, name], i) => el('span', {}, el('i', { class: 'dot', style: `background: var(--o${i + 1})` }), name)) : []));

  // Najnižšia cena podľa počtu nocí, miesta odletu a aerolinky. Pri jedinej možnosti niet čo porovnať.
  for (const [id, read, color] of [['fav-by-nights', v => nightsOf(v) == null ? [] : [[nightsOf(v), t('days', nightsOf(v))]]], ['fav-by-from', v => [[v.flight.out_from, fromName(v)]], colorOf], ['fav-by-air', v => airlinesOf(v).map(n => [n, n])]]) {
    const lowest = new Map();
    for (const v of main) for (const [key, label] of read(v)) if (!(lowest.has(key) && lowest.get(key).price <= eachPrice(v))) lowest.set(key, { key, label, price: eachPrice(v), color: color ? color(v) : '--kiwi' });
    $(id).parentElement.hidden = lowest.size < 2;
    if (lowest.size > 1) drawBars($(id), [...lowest.values()].sort((a, b) => id === 'fav-by-nights' ? a.key - b.key : a.price - b.price).map(x => ({ label: x.label, values: [[{ key: x.key, color: x.color }, x.price]] })), [], null, eachMoney);
  }
  const bars = [...$('fav-view-charts').querySelectorAll('figure:not(.wide-always):not([hidden])')];
  bars.forEach((figure, i) => figure.classList.toggle('wide', bars.length % 2 === 1 && i === bars.length - 1));  // posledný nepárny graf zaberie celý riadok
}

function setupFavView() {
  for (const name of FAV_TABS) $('fav-tab-' + name).addEventListener('click', () => changeFavView({ tab: name }));
  $('fav-tabs').addEventListener('keydown', e => {
    const by = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (by) { changeFavView({ tab: FAV_TABS[(FAV_TABS.indexOf(favView.tab) + by + 3) % 3] }); $('fav-tab-' + favView.tab).focus(); }
  });
  $('fav-filter-toggle').addEventListener('click', () => { $('fav-filters').hidden = !$('fav-filters').hidden; $('fav-filter-toggle').setAttribute('aria-expanded', String(!$('fav-filters').hidden)); });
  $('fav-clear').addEventListener('click', () => changeFavView({ filter: noFavFilter() }));
  $('fav-verified').addEventListener('change', e => { favView.filter.verified = e.target.checked; renderFavView(); });
  for (const key of ['price', 'hours']) $('fav-' + key).addEventListener('input', e => {
    favView.filter[key] = +e.target.value >= +e.target.max ? null : +e.target.value;
    clearTimeout(setupFavView.timer);
    setupFavView.timer = setTimeout(renderFavView, 80);
    $(`fav-${key}-text`).textContent = favView.filter[key] == null ? t(key === 'price' ? 'any_price' : 'any_length') : key === 'price' ? eachMoney(favView.filter.price) : `${favView.filter.hours} h`;
  });
  new ResizeObserver(() => requestAnimationFrame(fitFavTable)).observe($('fav-table').parentElement);
  new ResizeObserver(() => { if (renderFavCharts.list && favView.tab === 'charts') renderFavCharts(renderFavCharts.list, renderFavCharts.scope); }).observe($('fav-view-charts'));
}
