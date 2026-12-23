/* Strážené trasy: tlačidlo pri výsledkoch, okienko s hranicou ceny a karty na stránke Obľúbené. */
let routes = [];

const watchedRoute = () => routes.find(r => r.id === state.data.watch);
function watchButton() {
  if (isPlaces() || state.data.past) return null;
  const route = watchedRoute();
  return el('button', { type: 'button', class: route ? 'on' : null, onclick: () => openWatch(state.data.params, route) }, route ? t('watch_on', money(route.target)) : t('watch'));
}

/* ---------- okienko ---------- */
function openWatch(params, route) {
  const own = route ? null : state.data.flights.filter(f => f.source === 'kiwi' && !f.open_jaw), low = route ? route.current && route.current.value : own.length ? Math.min(...own.map(f => f.fare)) : null;
  Object.assign(openWatch, { route, search: route ? null : state.id });
  $('watch-name').textContent = `${searchName(params)}, ${searchDates(params)}`;
  $('watch-label').textContent = t('target', currencySign());
  $('watch-now').textContent = low == null ? '' : t('watch_now', money(low));
  $('watch-target').value = openWatch.before = route ? Math.round(route.target * rate()) : low == null ? '' : Math.floor(low * rate() * .9);  // návrh: o desatinu menej než teraz
  $('watch-stop').hidden = !route;
  $('watch-bg').hidden = !SETTINGS.desktop || SETTINGS.background === 'on';
  $('watch-bg-on').checked = false;
  $('watch-error').hidden = true;
  $('watch').showModal();
  $('watch-target').select();
}
async function saveWatch(e) {
  e.preventDefault();
  const { route, search, before } = openWatch, text = $('watch-target').value;
  const target = text === '' ? null : route && text === String(before) ? route.target : +text / rate();  // nezmenená hranica sa nezaokrúhli
  try {
    await api('/routes' + (route ? '/' + route.id : ''), { method: 'POST', body: route ? { target } : { search, target } });
    if (!$('watch-bg').hidden && $('watch-bg-on').checked) change({ background: 'on' });
    $('watch').close();
    if (!route) toast(t('fav_added'));
    await afterWatch();
  } catch (err) { $('watch-error').textContent = err.message; $('watch-error').hidden = false; }
}
const stopWatch = route => askDelete(t('watch_stop'), `${searchName(route.params)}, ${searchDates(route.params)}`, t('watch_stop'), async () => {
  await api('/routes/' + route.id, { method: 'DELETE' }).catch(e => toast(e.message));
  $('watch').close();
  await afterWatch();
});
/* Tlačidlo pri výsledkoch potrebuje čerstvé trasy aj výsledky. */
async function afterWatch() { await loadFavorites(); state.signature = ''; await refresh(); }

/* ---------- karty ---------- */
const checkingSky = r => !!r.verify && ['queued', 'running'].includes(r.verify.state);
/* Cena zo Skyscannera pre tie isté dni, alebo ako dopadlo overenie. */
function skyLine(r) {
  const sky = r.sky;
  if (checkingSky(r)) return el('p', {}, el('span', { class: 'badge busy' }, t('v_' + r.verify.message)));
  if (sky) return el('p', { class: 'route-sky' }, 'Skyscanner ', el('b', { class: sky.value <= r.target ? 'good' : null }, money(sky.value)), el('small', {}, ' ' + ago(sky.at)));
  return r.verify && r.verify.state === 'failed' ? el('small', { class: 'bad' }, 'Skyscanner: ' + t('v_' + r.verify.message)) : null;
}
function routeCard(r) {
  const busy = ['queued', 'running'].includes(r.status), f = r.current && r.current.flight, hit = reached(r);
  const again = async () => { await api(`/routes/${r.id}/check`, { method: 'POST' }).catch(e => toast(e.message)); loadFavorites(); };
  const verifySky = async () => { await api(`/routes/${r.id}/verify`, { method: 'POST' }).catch(e => toast(e.message)); loadFavorites(); };
  const find = () => { fillForm(r.params); const today = iso(new Date()); if (form.from < today) form.from = today; submitForm(); };
  return el('article', { class: 'card fav-card' + (r.past ? ' past' : '') },
    el('header', {}, el('span', { class: 'route-icon' }, icon('bell')), el('div', {}, el('h3', {}, searchName(r.params)), el('small', {}, searchDates(r.params))),
      el('button', { type: 'button', class: 'heart', 'aria-label': t('watch_stop'), title: t('watch_stop'), onclick: () => stopWatch(r) }, icon('bin'))),
    el('div', { class: 'fav-price' }, el('strong', {}, r.current ? money(r.current.value) : '–'), el('div', {}, r.current ? trends(r) : null)),
    f ? el('p', { class: 'hint' }, [datesOf(f.out_dep, f.in_dep || f.out_dep, r.params.oneway), oneName(f.airlines)].filter(Boolean).join(' · ')) : null,
    skyLine(r),
    r.empty && !r.past ? el('p', { class: 'hint' }, t('none_found')) : null,
    el('p', { class: 'route-target' }, el('span', { class: 'badge' + (hit ? ' ok' : '') }, t(hit ? 'target_hit' : 'watch_on', money(r.target))), r.past ? null : el('button', { type: 'button', class: 'round', 'aria-label': t('target', currencySign()), title: t('target', currencySign()), onclick: () => openWatch(r.params, r) }, icon('pen'))),
    r.prices.length > 2 ? el('div', { class: 'plot small', 'data-route': r.id }) : null,
    el('small', { class: r.status === 'error' ? 'bad' : null }, r.past ? t('e_all_past') : r.status === 'error' ? errorText(r.error) : r.checked_at ? t('last_check', ago(r.checked_at)) : ''),
    r.past ? null : el('div', { class: 'links' },
      el('button', { type: 'button', class: 'primary', disabled: busy, onclick: again }, t(busy ? 'checking' : 'check_now')),
      SETTINGS.desktop && f && !r.params.bags.length ? el('button', { type: 'button', disabled: checkingSky(r), title: t('verify_tip'), onclick: verifySky }, t('verify_sky')) : null,
      el('button', { type: 'button', onclick: find }, t('search')),
      f && f.url ? el('a', { class: 'button', href: f.url, target: '_blank', rel: 'noopener' }, t('open_kiwi')) : null));
}
function renderRoutes() {
  $('route-section').hidden = !routes.length;
  $('route-list').replaceChildren(...[...routes].sort((a, b) => a.past - b.past).map(routeCard));
  document.querySelectorAll('#route-list .plot').forEach(box => { if (box.clientWidth) drawTrend(box, routes.find(r => r.id === +box.dataset.route).prices); });
}

/* Kontrola prebehla, kým je appka otvorená: cena je pod hranicou a nižšia než naposledy. */
function tellRoutes(before) {
  for (const r of routes) {
    const was = before.get(r.id);
    if (!was || ['queued', 'running'].includes(r.status) || was.checked_at === r.checked_at || !r.current || !r.previous || !reached(r) || r.current.value >= r.previous.value) continue;
    toast(t('watch_hit', searchName(r.params), money(r.current.value)));
    playSound();
  }
}
function setupRoutes() {
  $('watch-form').addEventListener('submit', saveWatch);
  $('watch-stop').addEventListener('click', () => stopWatch(openWatch.route));
}
