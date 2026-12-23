/* Štart appky: prepínanie domov / výsledky, uložené hľadania, nastavenia. Adresa #5 znamená hľadanie číslo 5, #oblubene obľúbené. */
let searches = [];
const lastStatus = new Map();

/* Stráži všetky hľadania. Keď niektoré dobehne, zahrá zvuk, nech je otvorené čokoľvek. */
async function watchSearches() {
  clearTimeout(watchSearches.timer);
  let wait = 0;
  try {
    searches = await api('/searches');
    for (const s of searches) {
      const before = lastStatus.get(s.id);
      if ((before === 'running' || before === 'queued') && (s.status === 'done' || s.status === 'error')) {
        playSound();
        const name = searchName(s.params);
        toast(s.status === 'error' ? t('finished_error', name) : s.best == null ? t('finished_none', name) : t('finished', name, euro(s.best)));
      }
      lastStatus.set(s.id, s.status);
    }
    if (searches.some(s => s.status === 'running' || s.status === 'queued')) wait = 1500;
    if (state.id == null) renderHome();
  } catch (e) { wait = 4000; }
  if (wait) watchSearches.timer = setTimeout(watchSearches, wait);
}

function renderHome() {
  $('search-list').replaceChildren(...(searches.length ? searches.map(s => {
    const p = s.params, busy = s.status === 'running' || s.status === 'queued';
    return el('button', { type: 'button', class: 'card saved', onclick: () => { location.hash = s.id; } },
      el('strong', {}, searchName(p)),
      el('span', {}, `${tripText(p)}, ${dayShort(p.date_from)} – ${dayFull(p.date_to)}`),
      el('span', {}, `${t('n_people', persons(p))}, ${t(p.cabin).toLowerCase()}`),
      s.status === 'running' ? el('span', { class: 'fly slim' }, flyScene('', '', s.done / s.total)) : null,
      el('em', {}, s.status === 'running' ? t('s_running', Math.round(100 * s.done / s.total)) : busy ? t('s_queued') : s.best != null ? [`${t('from_price')} `, el('b', {}, euro(s.best))] : t('s_none')));
  }) : [el('p', { class: 'hint' }, t('no_searches'))]));
}

function route() {
  const id = +location.hash.slice(1) || null, page = id != null ? 'results' : location.hash === '#oblubene' ? 'favorites' : 'home';
  if (id === state.id && page === document.body.dataset.page && (id == null || state.data)) return;
  clearTimeout(refresh.timer);
  Object.assign(state, { id, data: null, view: 'simple', order: 'cheapest', all: false, scope: 'dates', rows: ROWS, sort: 'price', dir: 1, open: null, signature: '' });
  filter = noFilters();
  document.body.dataset.page = page;
  if (page === 'home') { heroIndex = null; renderHero(); }
  $('r-fly').replaceChildren();
  $('view-advanced').classList.remove('show-filters');
  document.body.classList.remove('editing');
  $('home-view').hidden = page !== 'home';
  $('favorites-view').hidden = page !== 'favorites';
  $('result-view').hidden = true;
  $('form-error').hidden = true;
  scrollTo(0, 0);
  if (id == null) watchSearches();
  else refresh().then(() => { $('result-view').hidden = !state.data; if (state.data) renderView(); });
}

/* ---------- nastavenia ---------- */
function renderSettings() {
  document.documentElement.dataset.theme = SETTINGS.theme;
  document.querySelectorAll('[data-lang]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.lang === SETTINGS.lang)));
  choices($('s-theme'), ['system', 'light', 'dark'].map(k => [k, t('theme_' + k)]), SETTINGS.theme, v => change({ theme: v }));
  choices($('s-window'), WINDOW_MODES.map(k => [k, t('w_' + k)]), SETTINGS.window, setWindow);
  $('s-window').hidden = !SETTINGS.desktop;
  $('s-window-hint').textContent = t(SETTINGS.desktop ? 'w_hint' : 'w_browser');
  choices($('s-sound'), [...Object.keys(SOUNDS), 'none'].map(k => [k, t('snd_' + k)]), SETTINGS.sound, v => { change({ sound: v }); playSound(v); });
  $('set-background').hidden = $('set-forget').hidden = !SETTINGS.desktop;
  choices($('s-background'), ['off', 'on'].map(k => [k, t('bg_' + k)]), SETTINGS.background, v => change({ background: v }));
  $('version').textContent = t('version', SETTINGS.version);
  $('s-volume').value = SETTINGS.volume;
  $('s-volume-text').textContent = SETTINGS.volume + ' %';
}
function change(values) {
  Object.assign(SETTINGS, values);
  if (values.theme && SETTINGS.desktop) frameCall('theme', { value: values.theme });
  renderSettings();
  if (values.lang) {
    translatePage(); renderHero(); renderSettings(); renderForm(); renderHome(); renderFavorites();
    if (state.data) render();
  }
  api('/settings', { method: 'POST', body: values }).catch(e => toast(e.message));
}

/* ---------- úvodný text ---------- */
let heroIndex = null;
function renderHero() {
  const list = TEXT[SETTINGS.lang].hero, last = +localStorage.getItem('hero');
  if (heroIndex == null) {  // pri každom otvorení iná veta než naposledy
    heroIndex = Math.floor(Math.random() * (list.length - 1));
    if (heroIndex >= last) heroIndex++;
    localStorage.setItem('hero', heroIndex);
  }
  [$('hero-title').textContent, $('hero-sub').textContent] = list[heroIndex];
}

translatePage(); setupWindow(); setupForm(); setupResults(); setupFavorites(); renderSettings();
$('logo').addEventListener('click', () => { location.hash = ''; });
$('open-settings').addEventListener('click', () => $('settings').showModal());
document.querySelectorAll('[data-dismiss]').forEach(b => b.addEventListener('click', () => b.closest('dialog').close()));
document.querySelectorAll('dialog').forEach(d => d.addEventListener('click', e => { if (e.target === d) d.close(); }));
document.querySelectorAll('[data-lang]').forEach(b => b.addEventListener('click', () => change({ lang: b.dataset.lang })));
if (SETTINGS.desktop) {  // pri ukázaní okna dostane označenie prvé tlačidlo, hoci naň nikto neklikol
  const drop = e => e.target.blur();
  document.addEventListener('focusin', drop);
  for (const name of ['keydown', 'pointerdown']) window.addEventListener(name, () => document.removeEventListener('focusin', drop), { capture: true, once: true });
}
$('forget').addEventListener('click', () => api('/window/forget', { method: 'POST' }).then(() => toast(t('forgotten')), e => toast(e.message)));
$('s-volume').addEventListener('input', e => { $('s-volume-text').textContent = e.target.value + ' %'; });
$('s-volume').addEventListener('change', e => { change({ volume: +e.target.value }); playSound(); });
addEventListener('hashchange', route);
let resizeTimer;
addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => state.data && state.view === 'charts' && renderCharts(), 150); });
state.id = undefined;
route();
loadFavorites().then(() => { if (state.data) renderView(); });
if (state.id != null) watchSearches();
