/* Obľúbené lety: srdiečko pri lete, karty so zmenou ceny a okienko s históriou. Zoradenie, filtre, tabuľku a grafy má favorites-view.js. */
let favorites = [], openFavorite = null;

const FLIGHT_KEY = ['out_dep', 'out_arr', 'in_dep', 'in_arr', 'out_from', 'out_to', 'in_from', 'in_to'];
const favoriteKey = (f, p) => [...FLIGHT_KEY.map(k => f[k]), p.adults, p.children, p.infants, p.cabin, p.bags].join('|');
const checking = v => v.status === 'queued' || v.status === 'running' || !!v.verify && (v.verify.state === 'queued' || v.verify.state === 'running');

/* ---------- srdiečko ---------- */
function heart(f, body = { flight: f.id }) {
  if (!f.out_dep) return null;  // ručne zapísaná cena nemá konkrétny let
  const saved = favorites.find(v => favoriteKey(v.flight, v.params) === favoriteKey(f, state.data.params));
  return el('button', { type: 'button', class: 'heart', 'aria-pressed': String(!!saved), 'aria-label': t(saved ? 'fav_remove' : 'fav_add'), title: t(saved ? 'fav_remove' : 'fav_add'), onclick: async e => {
    e.stopPropagation();
    try {
      if (saved) await api('/favorites/' + saved.id, { method: 'DELETE' });
      else { await api('/favorites', { method: 'POST', body }); toast(t('fav_added')); }
      await loadFavorites();
      if (state.data) renderView();
    } catch (err) { toast(err.message); }
  } }, icon('heart'));
}

/* ---------- načítanie a stráženie kontrol ---------- */
async function loadFavorites() {
  clearTimeout(loadFavorites.timer);
  const before = new Map(favorites.map(v => [v.id, v])), beforeRoutes = new Map(routes.map(r => [r.id, r])), mine = loadFavorites.seq = (loadFavorites.seq || 0) + 1;
  try {
    const found = await Promise.all([api('/favorites'), api('/routes')]);
    if (mine !== loadFavorites.seq) return;  // medzitým sa pýtalo znova
    [favorites, routes] = found;
  } catch (e) { loadFavorites.timer = setTimeout(loadFavorites, 4000); return; }
  const count = [...favorites, ...routes].filter(v => !v.past).length;
  $('fav-count').hidden = !count;
  $('fav-count').textContent = count;
  renderFavorites();
  tellRoutes(beforeRoutes);

  // Po automatickej kontrole jedna správa o všetkom, čo zlacnelo. Ručná kontrola má svoje okienko.
  const busy = favorites.some(checking);
  const watching = loadFavorites.watching = loadFavorites.watching || new Map();  // číslo -> ako vyzeral pred kontrolou
  for (const v of favorites) {
    const was = before.get(v.id);
    if (v.status === 'queued' || v.status === 'running' || was && was.checked_at !== v.checked_at) watching.set(v.id, watching.get(v.id) || was || v);  // krátka kontrola prebehne aj medzi dvoma otázkami
    if (openFavorite === v.id && was && checking(was) && !checking(v)) watching.delete(v.id);
  }
  if (!busy && watching.size) {
    const done = favorites.filter(v => watching.has(v.id)), old = v => watching.get(v.id), euros = p => Math.round(p.value);
    const lower = done.filter(v => v.current && old(v).current && euros(v.current) < euros(old(v).current)), hit = done.filter(v => reached(v) && Math.round(nowPrice(v)) < Math.round(nowPrice(old(v))));
    watching.clear();
    if (hit.length) toast(t('fav_hit', hit.length)); else if (lower.length) toast(t('fav_lower', lower.length));
    if (hit.length || lower.length) playSound({ news: true });
  }
  loadFavorites.timer = setTimeout(loadFavorites, busy || routes.some(checking) ? 1200 : SETTINGS.desktop && [...favorites, ...routes].some(v => v.hit) ? 4000 : 60e3);  // pomaly aj bez práce, ceny sa kontrolujú aj samy
}

/* ---------- zmena ceny ---------- */
const mainPrice = v => v.sky || v.current;  // overená cena zo Skyscannera má prednosť
const changeKiwi = v => v.current && v.previous ? Math.round(v.current.value - v.previous.value) : 0;   // od poslednej kontroly
const change1 = v => !v.sky ? changeKiwi(v) : v.sky_previous ? Math.round(v.sky.value - v.sky_previous.value) : 0;
const changeAll = v => v.current && v.first && v.current !== v.first ? Math.round(v.current.value - v.first.value) : 0;  // od uloženia
const nowPrice = v => Math.min(...[v.current, v.sky].filter(Boolean).map(p => p.value));
const reached = v => v.target != null && nowPrice(v) <= v.target;
const checkable = v => v.route ? !v.past : v.dep > iso(new Date());  // na let, ktorý letí dnes, sa Kiwi už opýtať nedá
function trend(diff, since) {  // since: last (od minula) alebo saved (od uloženia)
  if (!diff) return el('span', { class: 'trend' }, t('same_' + since));
  return el('span', { class: 'trend ' + (diff < 0 ? 'down' : 'up') }, `${diff < 0 ? '▼' : '▲'} ${t((diff < 0 ? 'down_' : 'up_') + since, money(Math.abs(diff)))}`);
}
function trends(v) {
  if (v.prices.filter(p => p.source === 'kiwi').length < 2) return el('span', { class: 'trend' }, t('no_compare'));
  const several = v.prices.filter(p => p.source === 'kiwi').length > 2;
  return [trend(change1(v), 'last'), several ? trend(changeAll(v), 'saved') : null];
}
/* Vedľa hlavnej ceny: odkiaľ je a ako sa zmenila. Pri overenej aj cena na Kiwi a o koľko sa od overenia pohla. */
function priceSide(v) {
  if (!v.sky) return trends(v);
  const kiwi = v.current && v.current.source === 'kiwi' ? v.current : null, moved = kiwi ? v.kiwi_change : 0;
  return [el('span', { class: 'from-sky' }, el('span', { class: 'badge ok' }, '✓ Skyscanner'), el('small', {}, ago(v.sky.at))),
    v.sky_previous ? trend(change1(v), 'last') : null,
    kiwi ? el('span', { class: 'trend' }, `Kiwi ${withEach(kiwi.value, v.params)}`, moved ? el('b', { class: moved < 0 ? 'good' : 'bad', title: t('sky_old') }, ` ${moved < 0 ? '▼' : '▲'} ${money(Math.abs(moved))}`) : null) : null];
}

/* ---------- karty ---------- */
const smallLeg = (f, prefix) => !f[prefix + 'dep'] ? null : el('p', {}, el('b', {}, `${clock(f[prefix + 'dep'])} ${f[prefix + 'from'] || ''} → ${clock(f[prefix + 'arr'])} ${f[prefix + 'to'] || ''}`),
  el('small', {}, `${hours(f[prefix + 'min'])}, ${lower(stopsText(f[prefix + 'stops']))}`));

function favoriteCard(v) {
  const f = v.flight, busy = v.status === 'queued' || v.status === 'running';
  return el('article', { class: 'card fav-card' + (v.past ? ' past' : ''), 'data-id': v.id },
    el('header', {}, airlineLogo(oneName(f.airlines)), el('div', {}, el('h3', {}, favoriteName(v)), el('small', {}, datesOf(v.dep, v.ret, v.params.oneway))),
      el('button', { type: 'button', class: 'heart', 'aria-pressed': 'true', 'aria-label': t('fav_remove'), title: t('fav_remove'), onclick: () => removeFavorite(v) }, icon('heart'))),
    el('div', { class: 'fav-legs' }, smallLeg(f, 'out_'), smallLeg(f, 'in_')),
    el('div', { class: 'bags' }, bagLines(v)),
    v.note ? el('p', { class: 'fav-note' }, v.note) : null,
    el('div', { class: 'fav-price' }, el('strong', {}, mainPrice(v) ? [money(mainPrice(v).value), eachPart(mainPrice(v).value, v.params)] : '–'), el('div', {}, priceSide(v))),
    reached(v) ? el('p', { class: 'badge ok' }, t('target_hit', money(v.target))) : null,
    el('small', { class: v.status === 'error' ? 'bad' : null }, v.past ? t('departed') : v.status === 'error' ? errorText(v.error) : t('last_check', ago(v.checked_at))),
    el('div', { class: 'links' },
      checkable(v) ? el('button', { type: 'button', class: 'primary', disabled: busy, onclick: () => checkFavorite(v.id) }, t(busy ? 'checking' : 'check_now')) : null,
      el('button', { type: 'button', onclick: () => showFavorite(v.id) }, t('fav_open'))));
}
function renderFavorites() {
  renderFavView();
  renderRoutes();
  $('check-all').hidden = ![...favorites, ...routes].some(checkable);
  $('check-all').disabled = [...favorites, ...routes].some(v => v.status === 'queued' || v.status === 'running');
  const now = list => list.filter(v => !v.past).sort((a, b) => reached(b) - reached(a) || change1(a) - change1(b));
  const top = [...now(routes), ...now(favorites)].slice(0, 5);
  $('home-favorites').hidden = !top.length;
  renderFavPlaces($('home-places'), favPlaces(favorites.filter(v => !v.past)), null, key => openFavorites(key));
  swap($('home-fav-list'), top.map(v => v.route ? routeCard(v) : favoriteCard(v)));
  if (openFavorite != null) renderFavorite();
}
/* Obľúbené sa otvoria celé, alebo iba s jedným mestom. */
function openFavorites(place = null) {
  if (place !== favView.place) pickFavPlace(place);
  location.hash = 'oblubene';
}
const emptyFavorites = () => el('div', { class: 'card empty-page' }, icon('heart'), el('p', {}, t('fav_empty')), el('button', { type: 'button', class: 'primary', onclick: () => { location.hash = ''; setTimeout(() => $(form.origin ? 'dest' : 'origin').focus(), 60); } }, t('search')));
async function removeFavorite(v) {
  await api('/favorites/' + v.id, { method: 'DELETE' }).catch(e => toast(e.message));
  if (openFavorite === v.id) $('fav').close();
  await loadFavorites();
}

/* ---------- okienko jedného letu ---------- */
async function checkFavorite(id) {
  try {
    await api(`/favorites/${id}/check`, { method: 'POST' });
    showFavorite(id);
    const v = favorites.find(x => x.id === id);
    if (v && v.sky && SETTINGS.desktop) await api(`/favorites/${id}/verify`, { method: 'POST' });  // hlavná cena je zo Skyscannera, obnoví sa aj tá
    await loadFavorites();
  } catch (err) { toast(err.message); }
}
async function verifyFavorite(id) {
  try {
    const res = await api(`/favorites/${id}/verify`, { method: 'POST' });
    if (res.mode === 'manual') askManual(res.url, price => api(`/favorites/${id}/manual`, { method: 'POST', body: { price } }).then(loadFavorites));
    else await loadFavorites();
  } catch (err) { toast(err.message); }
}
/* ---------- prestupy ---------- */
const openStops = new Set(), askedStops = new Set();  // ktoré cesty otvoreného letu sú rozkliknuté; pri ktorých letoch sa na prestupy už pýtalo
const unknownStops = v => ['out', 'in'].some(side => v.way[side] && !v.way[side].path);
/* Riadok s mestom prestupu a dĺžkou čakania. Po rozkliknutí celá cesta po jednotlivých letoch. */
function stopsBox(v, side) {
  const way = v.way[side], days = at => { const n = daysBetween(way.path[0].dep, at); return n ? el('sup', {}, `+${n}`) : null; };
  if (!way) return null;
  const places = way.stops.map(s => s.wait == null ? s.city : `${s.city} ${hours(s.wait)}`).join(', ');
  const point = (at, end) => el('li', { class: 'point' }, el('b', {}, clock(at), days(at)), el('div', {}, end.city === end.code ? end.code : `${end.city} (${end.code})`, end.name ? el('small', {}, end.name) : null));
  const air = s => el('li', { class: 'air' }, airlineLogo(oneName(s.airline)), el('div', {}, [oneName(s.airline), s.number].filter(Boolean).join(' '), el('small', {}, hours(s.min))));
  const wait = s => el('li', { class: 'wait' }, el('span'), el('div', {}, el('b', {}, t('stop_wait', hours(s.wait))), s.night ? el('span', { class: 'badge' }, t('stop_night')) : null, s.move ? el('span', { class: 'badge warn' }, t('stop_move')) : null));
  return el('details', { class: 'stops', open: openStops.has(side), ontoggle: e => { if (e.target.isConnected) openStops[e.target.open ? 'add' : 'delete'](side); } },
    el('summary', {}, el('span', {}, stopsText(v.flight[side + '_stops']) + (places ? ': ' : ''), el('b', {}, places)), icon('down')),
    way.path ? [el('ol', { class: 'way' }, way.path.map((s, i) => [point(s.dep, s.from), air(s), point(s.arr, s.to), way.stops[i] ? wait(way.stops[i]) : null])), el('p', { class: 'hint' }, t('stop_times'))]
      : el('p', { class: 'hint' }, t(checking(v) ? 'loading' : 'stop_unknown')));
}

function showFavorite(id) {
  if (openFavorite !== id) openStops.clear();
  openFavorite = id;
  $('fav-body').replaceChildren();
  if (!$('fav').open) $('fav').showModal();
  renderFavorite();
  const v = favorites.find(x => x.id === id);
  if (v && unknownStops(v) && checkable(v) && !checking(v) && !askedStops.has(id)) {  // let uložený bez prestupov si ich hneď dopýta
    askedStops.add(id);
    api(`/favorites/${id}/check`, { method: 'POST' }).then(loadFavorites).catch(() => {});
  }
}
function renderFavorite() {
  const v = favorites.find(x => x.id === openFavorite);
  if (!v) return;
  const f = v.flight, p = v.params, busy = checking(v), at = d => new Date(d).toLocaleString(LOCALE(), { day: 'numeric', month: monthStyle(), year: 'numeric', hour: 'numeric', minute: '2-digit' });
  $('fav-title').textContent = favoriteName(v);
  const typing = $('fav-body').contains(document.activeElement) && ['INPUT'].includes(document.activeElement.tagName);
  if (typing) return;  // rozpísaná poznámka sa neprepíše

  const main = mainPrice(v), cheaper = main && main.lowest != null && main.price != null && Math.round(main.lowest) < Math.round(main.price) ? main : null;
  const rows = [...v.prices].reverse(), previous = i => rows.slice(i + 1).find(x => x.source === rows[i].source && x.value != null);
  const table = el('table', { class: 'fav-history' }, el('thead', {}, el('tr', {}, [t('h_when'), t('c_price'), t('h_change'), t('h_lowest')].map(x => el('th', {}, x)))),
    el('tbody', {}, rows.map((x, i) => {
      const old = previous(i), diff = old && x.value != null ? Math.round(x.value - old.value) : null;
      return el('tr', {}, el('td', {}, at(x.at), el('small', {}, x.source === 'kiwi' ? 'Kiwi' : 'Skyscanner')), el('td', {}, x.price != null ? money(x.price) : '–'),
        el('td', { class: diff < 0 ? 'good' : diff > 0 ? 'bad' : null }, diff == null ? '' : diff === 0 ? t('h_same') : `${diff < 0 ? '−' : '+'}${money(Math.abs(diff))}`), el('td', {}, x.lowest != null ? money(x.lowest) : '–'));
    })));
  const chart = el('div', { class: 'plot small' }), [kiwi, sky] = ['kiwi', 'skyscanner'].map(s => v.prices.filter(x => x.source === s && x.value != null)), drawn = kiwi.length > 2 || sky.length > 1;
  const note = el('input', { id: 'fav-note', maxlength: 200, value: v.note, placeholder: t('note_ph') }), target = el('input', { id: 'fav-target', type: 'number', min: 1, value: v.target == null ? '' : Math.round(v.target * rate()) }), before = target.value;
  const save = async () => {
    try { await api('/favorites/' + v.id, { method: 'POST', body: { note: note.value, target: target.value === '' ? null : target.value === before ? v.target : +target.value / rate() } }); note.blur(); target.blur(); await loadFavorites(); } catch (err) { toast(err.message); }
  };
  for (const input of [note, target]) { input.addEventListener('change', save); input.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); input.blur(); } }); }
  const kiwiUrl = (v.current && v.current.lowest_flight || f).url;

  $('fav-body').replaceChildren(...[
    el('p', { class: 'hint' }, `${datesOf(v.dep, v.ret, v.params.oneway)}, ${v.params.oneway ? lower(t('trip_oneway')) : t('days', daysBetween(v.dep, v.ret))} · ${peopleText(p)} · ${t(p.cabin)}`),
    busy ? el('div', { class: 'fly busy' }, flyScene(f.out_from, f.out_to || placeCode(p.dest), .5)) : null,
    el('div', { class: 'fav-now' + (busy ? ' wait' : '') }, el('strong', {}, main ? [money(main.value), eachPart(main.value, p)] : '–'), el('div', {}, busy ? el('span', { class: 'trend' }, v.verify && v.verify.state !== 'done' && v.status === 'idle' ? t('v_' + v.verify.message) : t('checking')) : priceSide(v),
      el('small', {}, t('last_check', ago(v.checked_at))))),
    v.status === 'error' ? el('p', { class: 'notice' }, `${errorText(v.error)} ${t('try_later')}`) : null,
    v.verify && v.verify.state === 'failed' ? el('p', { class: 'notice' }, t('v_' + v.verify.message)) : null,
    v.gone && !v.sky ? el('p', { class: 'notice' }, t('fav_gone')) : null,
    v.sky && v.sky.price == null ? el('p', { class: 'hint' }, t('sky_other')) : null,
    v.sky && v.kiwi_change && !v.past && !busy ? el('p', { class: 'hint' }, t('sky_old')) : null,
    cheaper ? el('p', { class: 'hint' }, t('fav_cheaper', withEach(cheaper.lowest, p), oneName((cheaper.lowest_flight || {}).airlines) || '', clock((cheaper.lowest_flight || {}).out_dep))) : null,
    el('div', { class: 'fav-flight' }, legRow(Object.assign({}, f, { airlines: oneName(f.airlines), out_airlines: oneName(f.out_airlines) }), 'out_'), stopsBox(v, 'out'), legRow(Object.assign({}, f, { airlines: oneName(f.airlines), in_airlines: oneName(f.in_airlines) }), 'in_'), stopsBox(v, 'in'),
      el('p', { class: 'hint' }, oneName(f.airlines))),
    el('section', { class: 'bag-box' }, el('h4', {}, t('bags')), BAG_KINDS.map(([kind, name]) => el('p', { class: `bag ${bagState(v, kind)}` }, el('i', { 'aria-hidden': 'true' }, bagMark(v, kind)), el('b', {}, t(name)), el('span', {}, bagWords(v, kind)))),
      el('small', {}, [bagGuess(v) ? t('bag_guess') : null, t('bag_weight')].filter(Boolean).join(' '))),
    el('div', { class: 'links' },
      checkable(v) ? el('button', { type: 'button', class: 'primary', disabled: busy, onclick: () => checkFavorite(v.id) }, t('check_now')) : null,
      v.past ? null : el('button', { type: 'button', disabled: busy, onclick: () => verifyFavorite(v.id) }, t('verify_sky')),
      el('a', { class: 'button', href: `/api/favorites/${v.id}/skyscanner`, target: '_blank', rel: 'noopener' }, t('open_sky')),
      kiwiUrl ? el('a', { class: 'button', href: kiwiUrl, target: '_blank', rel: 'noopener' }, t('open_kiwi')) : null),
    el('h4', { class: 'chart-title' }, t('past_prices'), drawn && sky.length ? el('span', { class: 'legend' }, el('span', {}, el('i', { class: 'dot sky' }), 'Skyscanner'), kiwi.length ? el('span', {}, el('i', { class: 'line' }), 'Kiwi') : null) : null), drawn ? chart : null, el('div', { class: 'fav-scroll' }, table),
    el('div', { class: 'fav-fields' }, el('div', { class: 'field' }, el('label', { for: 'fav-target' }, t('target', currencySign())), target), el('div', { class: 'field' }, el('label', { for: 'fav-note' }, t('note')), note))].filter(Boolean));
  if (chart.isConnected) drawTrend(chart, p, kiwi, sky);
}

/* Vývoj ceny v čase kontrol. Presné čísla sú v tabuľke pod ním. */
function drawTrend(box, who, kiwi, sky = []) {
  const W = box.clientWidth, H = box.clientHeight, T = 12, B = 22, all = [...kiwi, ...sky].sort((a, b) => new Date(a.at) - new Date(b.at)), values = all.map(p => p.value), times = all.map(p => +new Date(p.at));
  const end = (sky.length ? sky : kiwi).slice(-1)[0], scale = moneyTicks(values, 2), L = axisWidth(scale), last = moneyShort(end.value), R = 16 + 8 * last.length, lo = scale[0], hi = scale[scale.length - 1];
  const x = v => L + (v - times[0]) / (times[times.length - 1] - times[0] || 1) * (W - L - R), y = v => H - B - (v - lo) / (hi - lo || 1) * (H - T - B);
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': t('past_prices') });
  for (const v of scale) svg.append(svgEl('line', { x1: L, x2: W - R, y1: y(v), y2: y(v), class: v === lo ? 'axis' : 'grid' }), svgEl('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, moneyShort(v)));
  for (const [points, name, color, r] of [[kiwi, 'Kiwi', '--kiwi', 4], [sky, 'Skyscanner', '--sky', 5]]) {
    const group = svgEl('g', { style: `--c: var(${color})` });
    group.append(svgEl('path', { class: 'line', d: points.map((p, i) => `${i ? 'L' : 'M'}${x(+new Date(p.at))},${y(p.value)}`).join('') }));
    for (const p of points) { const dot = svgEl('circle', { cx: x(+new Date(p.at)), cy: y(p.value), r, class: 'kiwi ring' }); dot.append(svgEl('title', {}, `${name}, ${dayFull(p.at)}: ${withEach(p.value, who)}`)); group.append(dot); }
    svg.append(group);
  }
  svg.append(svgEl('text', { x: L, y: H - 5 }, dayShort(all[0].at)), svgEl('text', { x: W - R, y: H - 5, 'text-anchor': 'end' }, dayShort(all[all.length - 1].at)));
  svg.append(svgEl('text', { x: Math.min(x(+new Date(end.at)), W - R) + 8, y: y(end.value) + 4, class: 'strong' }, last));
  box.replaceChildren(svg);
}

function setupFavorites() {
  setupFavView();
  for (const id of ['open-favorites', 'all-favorites']) $(id).addEventListener('click', () => openFavorites());
  $('check-all').addEventListener('click', async () => { await api('/favorites/check', { method: 'POST' }).catch(e => toast(e.message)); loadFavorites(); });
  $('fav').addEventListener('close', () => { openFavorite = null; });
}
