/* Cesta na letisko: zaškrtnutie a mesto, z ktorého človek vyráža (vo formulári aj pri výsledkoch), a spoje ku konkrétnemu letu. */
let homeTown = null;  // naposledy zvolené mesto, pamätá si ho iba tento počítač
try { homeTown = JSON.parse(localStorage.getItem('home')); } catch (e) { /* poškodený záznam sa ignoruje */ }

/* prefix: home- vo formulári, r-home- pri výsledkoch. change(zapnuté, mesto) sa zavolá po každej zmene. */
function setupHome(prefix, change) {
  const on = $(prefix + 'on'), input = $(prefix + 'town'), list = $(prefix + 'options');
  let items = [], active = -1, seq = 0, timer, wanted = false;  // wanted: Enter prišiel skôr než zoznam
  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; };
  const mark = () => [...list.children].forEach((li, i) => li.setAttribute('aria-selected', i === active));
  const choose = town => {
    homeTown = town; items = [];
    localStorage.setItem('home', JSON.stringify(town));
    input.value = town.label;
    seq++; clearTimeout(timer); close();
    change(true, town);
  };
  const load = async () => {
    const mine = ++seq, text = input.value.trim();
    const found = text.length < 2 ? [] : await api('/towns?q=' + encodeURIComponent(text)).catch(e => { toast(e.message); return []; });
    if (mine !== seq || document.activeElement !== input) return;
    items = found;
    if (wanted && items.length) { wanted = false; return choose(items[0]); }
    wanted = false;
    list.replaceChildren(...(items.length ? items.map(p => el('li', { role: 'option', onmousedown: e => { e.preventDefault(); choose(p); } }, el('span', {}, p.label), el('small', {}, p.country)))
      : [el('li', { class: 'nothing', 'aria-disabled': 'true' }, t('town_none'))]));
    active = items.length ? 0 : -1;
    mark();
    list.hidden = text.length < 2;
    input.setAttribute('aria-expanded', String(!list.hidden));
  };
  on.addEventListener('change', () => {
    showHome(prefix, on.checked, homeTown);
    if (on.checked && !homeTown) input.focus();
    change(on.checked, homeTown);
  });
  input.addEventListener('input', () => { items = []; active = -1; wanted = false; seq++; clearTimeout(timer); timer = setTimeout(load, 250); });  // píše sa rýchlejšie, než služby odpovedajú
  input.addEventListener('focus', () => { closePops(); input.select(); });
  keepFocus(list);
  input.addEventListener('blur', () => { wanted = false; seq++; clearTimeout(timer); close(); input.value = input.dataset.town || (homeTown ? homeTown.label : ''); });
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter') {
      e.preventDefault();
      if (items.length) choose(items[Math.max(active, 0)]);
      else if (input.value.trim().length > 1 && input.value !== (homeTown && homeTown.label)) { wanted = true; clearTimeout(timer); load(); }
    } else if (e.key === 'Escape') close();
    else if (items.length && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      active = (active + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      mark(); e.preventDefault();
    }
  });
}
function showHome(prefix, on, town, note) {
  const input = $(prefix + 'town');
  $(prefix + 'on').checked = on;
  $(prefix + 'on').parentElement.title = t('home_hint');
  $(prefix + 'box').hidden = !on;
  $(prefix + 'note').textContent = !on ? '' : note ?? (town ? '' : t('home_hint'));
  if (town && document.activeElement !== input) { input.value = town.label; input.dataset.town = town.label; }
}

/* ---------- pri výsledkoch ---------- */
function renderHomeLine() {
  const { params, rides, past, flights } = state.data;
  $('r-home-line').hidden = !!past;
  if (state.homeOpen && !params.home) return;  // zaškrtnuté, ale mesto sa ešte vyberá
  showHome('r-home-', !!params.home, params.home || homeTown, !rides ? '' : rides.left ? t('home_loading') : flights.length && !rides.found ? t('home_none') : '');
}
async function changeHome(on, town) {
  state.homeOpen = on && !town;
  if (state.homeOpen) return;
  try {
    await api(`/searches/${state.id}/home`, { method: 'POST', body: { home: on ? town : null } });
    form.homeOn = on;
    showHome('home-', on, town);
    filter.price = null;  // hranica bola nastavená pre iné sumy
    await refresh();
    watchSearches();
  } catch (e) { toast(e.message); }
}
/* K cene letu sa priráta cesta, celá appka potom porovnáva sumu. fare je cena samotného letu. */
function addRides(data) {
  for (const f of data.flights) {
    f.fare = f.price;
    f.ride = data.rides && data.rides.prices[f.id];
    if (f.ride) f.price += f.ride[0];
  }
  if (data.rides) data.flights.sort((a, b) => a.price - b.price || a.id - b.id);
}
const rideText = f => f.ride && f.ride[0] ? el('small', { class: 'ride' }, t(f.ride[1] ? 'home_sum' : 'home_about', money(f.fare), money(f.ride[0]))) : null;

/* ---------- spoje k jednému letu ---------- */
function rideDetails(f) {
  if (!f.ride) return null;
  const box = el('div', { class: 'rides' }, el('p', { class: 'hint' }, t('home_loading')));
  const offer = o => el('li', {}, el('a', { href: o.url, target: '_blank', rel: 'noopener' }, el('b', {}, `${o.by} ${money(o.price)}`)),
    el('span', {}, `${dayText(o.dep)} ${clock(o.dep)} ${o.from} → ${daysBetween(o.dep, o.arr) ? dayText(o.arr) + ' ' : ''}${clock(o.arr)} ${o.to}${o.changes ? ` · ${t('n_stops', o.changes)}` : ''}`),
    o.air ? null : el('small', {}, t('ride_city')), o.of ? el('small', {}, t('ride_other', dayFull(o.of))) : null);
  const way = (key, side, left) => !side ? null : el('div', {}, el('h4', {}, t(key)), side.offers.length ? el('ul', {}, side.offers.map(offer)) : el('p', { class: 'hint' }, t(left ? 'home_loading' : 'home_none')),
    side.km == null ? null : el('p', { class: 'hint' }, t('ride_car', side.km.toLocaleString(LOCALE()), money(side.fuel))));
  const load = async () => {
    const d = await api(`/flights/${f.id}/rides`).catch(e => ({ error: e.message }));
    if (!box.isConnected) return;  // podrobnosti sa medzitým zavreli
    if (d.error) return box.replaceChildren(el('p', { class: 'hint' }, d.error));
    box.replaceChildren(...[way('ride_there', d.there, d.left), way('ride_back', d.back, d.left)].filter(Boolean));
    if (d.left) setTimeout(load, 1200);
  };
  load();
  return box;
}
