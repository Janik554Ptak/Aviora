/* Štart appky: prepínanie domov / výsledky a uložené hľadania. Adresa #5 znamená hľadanie číslo 5, #oblubene obľúbené. */
let searches = [], shown = '', behind = { hash: '', scroll: 0 };  // shown: zobrazená adresa, behind: kam sa z obľúbených vráti šípka späť
const HOME_SEARCHES = 8;
let allSearches = false, last = null;  // last: naposledy otvorené hľadanie a ako vyzeralo, ponúka ho pásik dole
const lastStatus = new Map();

/* Stráži všetky hľadania. Keď niektoré dobehne, zahrá zvuk, nech je otvorené čokoľvek. */
async function watchSearches() {
  clearTimeout(watchSearches.timer);
  const mine = watchSearches.seq = (watchSearches.seq || 0) + 1;
  let wait = 0;
  try {
    const found = await api('/searches');
    if (mine !== watchSearches.seq) return;  // medzitým sa pýtalo znova
    searches = found;
    for (const s of searches) {
      const before = lastStatus.get(s.id);
      if ((before === 'running' || before === 'queued') && (s.status === 'done' || s.status === 'error')) {
        playSound();
        const name = searchName(s.params);
        if (document.body.dataset.page === 'results' || !lastShown(s.id)) toast(s.status === 'error' ? t('finished_error', name) : s.best == null ? t('finished_none', name) : t('finished', name, money(s.best)));
      }
      lastStatus.set(s.id, s.status);
    }
    if (searches.some(s => s.status === 'running' || s.status === 'queued')) wait = 1500;
    if (state.id == null) renderHome();
  } catch (e) { wait = 4000; }
  if (mine !== watchSearches.seq) return;
  if (wait) watchSearches.timer = setTimeout(watchSearches, wait);
}

function renderHome() {
  renderLast();
  $('all-searches').hidden = searches.length <= HOME_SEARCHES || allSearches;
  updateList($('search-list'), (searches.length ? searches.slice(0, allSearches ? undefined : HOME_SEARCHES).map(s => {
    const p = s.params, busy = s.status === 'running' || s.status === 'queued';
    return el('button', { type: 'button', 'data-id': s.id, class: 'card saved', onclick: () => { location.hash = s.id; } },
      el('strong', {}, searchName(p)),
      el('span', {}, `${tripText(p)}, ${p.date_from === p.date_to ? '' : dayShort(p.date_from) + ' – '}${dayFull(p.date_to)}`),
      el('span', {}, `${t('n_people', persons(p))}, ${lower(t(p.cabin))}`),
      s.status === 'running' ? el('span', { class: 'fly slim' }, flyScene('', '', s.done / s.total)) : null,
      el('em', {}, s.status === 'running' ? t('s_running', Math.round(100 * s.done / s.total)) : busy ? t('s_queued') : s.best != null ? [`${t('from_price')} `, el('b', {}, money(s.best))] : t('s_none')));
  }) : [el('p', { class: 'hint' }, t('no_searches'))]));
}

/* Počas hľadania sa zoznam mení každú chvíľu. Tlačidlá ostávajú, mení sa iba ich obsah, inak by sa klik stratil. */
function updateList(box, items) {
  items.forEach((item, i) => {
    const old = box.children[i];
    if (!old) box.append(item);
    else if (!item.dataset.id || old.dataset.id !== item.dataset.id) old.replaceWith(item);
    else if (old.innerHTML !== item.innerHTML) old.replaceChildren(...item.childNodes);
  });
  while (box.children.length > items.length) box.lastChild.remove();
}

/* Pásik dole: kým je otvorená iná stránka, vedie späť k poslednému hľadaniu. */
const lastShown = id => !!last && last.id === id && !last.closed;
function renderLast() {
  const s = document.body.dataset.page !== 'results' && last && !last.closed && searches.find(x => x.id === last.id), busy = s && isBusy(s);
  $('last').hidden = !s;
  document.body.classList.toggle('has-last', !!s);
  if (!s) return;
  $('last-name').textContent = searchName(s.params);
  $('last-state').textContent = s.status === 'running' ? t('s_running', Math.round(100 * s.done / s.total)) : busy ? t('s_queued') : s.best != null ? `${t('from_price')} ${money(s.best)}` : t('s_none');
  $('last-open').textContent = t(busy ? 'back_search' : 'show_results');
  $('last-bar').style.width = (busy ? 100 * s.done / s.total : 100) + '%';
}

function route() {
  const id = +location.hash.slice(1) || null, page = id != null ? 'results' : location.hash === '#oblubene' ? 'favorites' : 'home';
  if (id === state.id && page === document.body.dataset.page && (id == null || state.data)) return;
  clearTimeout(refresh.timer);
  const from = document.body.dataset.page;
  if (from === 'results') last = { id: state.id, data: state.data, state: { ...state }, filter, scroll: scrollY };
  const back = id != null && last && last.id === id && last.data ? last : null;
  const homeAgain = page === 'home' && from === 'favorites' && behind.hash === location.hash;
  if (id != null) localStorage.setItem('last', id);
  if (page !== 'home') allSearches = false;
  if (page === 'favorites') behind = { hash: shown, scroll: scrollY };
  shown = location.hash;
  Object.assign(state, { id, data: null, view: 'simple', order: 'cheapest', all: false, scope: 'dates', rows: ROWS, sort: 'price', dir: 1, open: null, signature: '' });
  filter = noFilters();
  if (back) { Object.assign(state, back.state, { signature: '' }); filter = back.filter; fillForm(state.data.params); }  // výsledky ostanú tak, ako boli
  document.body.dataset.page = page;
  if (page === 'home') { heroIndex = null; renderHero(); }
  $('r-fly').replaceChildren();
  $('view-advanced').classList.remove('show-filters');
  document.body.classList.remove('editing');
  $('home-view').hidden = page !== 'home';
  $('favorites-view').hidden = page !== 'favorites';
  $('result-view').hidden = !state.data;
  $('form-error').hidden = true;
  if (state.data) render();
  scrollTo(0, back ? back.scroll : homeAgain ? behind.scroll : 0);
  renderLast();
  if (id == null) watchSearches();
  else refresh().then(() => { $('result-view').hidden = !state.data; if (state.data) renderView(); });
}

/* ---------- úvodný text ---------- */
let heroIndex = null;
function renderHero() {
  const list = TEXT.hero, last = +localStorage.getItem('hero');
  if (heroIndex == null) {  // pri každom otvorení iná veta než naposledy
    heroIndex = Math.floor(Math.random() * (list.length - 1));
    if (heroIndex >= last) heroIndex++;
    localStorage.setItem('hero', heroIndex);
  }
  [$('hero-title').textContent, $('hero-sub').textContent] = list[heroIndex % list.length];  // jazyky nemajú rovnako veľa viet
}

translatePage(); setupWindow(); setupForm(); setupResults(); setupFavorites(); setupUpdates(); renderSettings();
$('logo').addEventListener('click', () => { location.hash = ''; });
document.querySelectorAll('[data-back]').forEach(b => b.addEventListener('click', () => { location.hash = state.id == null ? behind.hash : ''; }));
$('last-open').addEventListener('click', () => { location.hash = last.id; });
$('last-close').addEventListener('click', () => { last.closed = true; localStorage.removeItem('last'); renderLast(); });
$('all-searches').addEventListener('click', () => { allSearches = true; renderHome(); });
$('open-settings').addEventListener('click', () => $('settings').showModal());
document.querySelectorAll('[data-dismiss]').forEach(b => b.addEventListener('click', () => b.closest('dialog').close()));
document.querySelectorAll('dialog').forEach(d => d.addEventListener('click', e => { if (e.target === d) d.close(); }));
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
if (+localStorage.getItem('last')) last = { id: +localStorage.getItem('last') };
state.id = undefined;
route();
loadFavorites().then(() => { if (state.data) renderView(); });
if (state.id != null) watchSearches();
freshRates();
loadNear().then(() => { if (form.origin) originChanged(form.nearby); });
