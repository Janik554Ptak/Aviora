/* Nová verzia: okno po štarte appky a tlačidlo v nastaveniach. */
const ASK_AGAIN = 6 * 3600e3;
let installing = false;

/* Po štarte a každých šesť hodín. Bez internetu mlčí, otvorené okno neprekryje. */
async function watchUpdates() {
  if (!SETTINGS.updates) return;
  let wait = ASK_AGAIN;
  try {
    const { version, news } = await api('/update');
    if (version && document.querySelector('dialog[open]')) wait = 60e3;
    else if (version) showUpdate(version, news);
  } catch (e) { /* skúsi to nabudúce */ }
  setTimeout(watchUpdates, wait);
}

function showUpdate(version, news) {
  if (!$('update').open) $('update').showModal();
  if (installing) return;  // okno zavreté počas sťahovania ukáže ďalej jeho priebeh
  $('update-title').textContent = t('upd_title', version);
  $('update-text').textContent = t('upd_text', SETTINGS.version);
  $('update-news').hidden = !news.length;
  $('update-news').replaceChildren(...newsList(news));
  $('update-error').hidden = $('update-progress').hidden = true;
  $('update-yes').disabled = false;
}

async function checkNow() {
  $('check-update').disabled = true;
  $('update-state').textContent = '';
  try {
    const { version, news } = await api('/update?now=1');
    if (version) showUpdate(version, news);
    else $('update-state').textContent = t('upd_latest');
  } catch (e) { $('update-state').textContent = e.message; }
  $('check-update').disabled = false;
}

/* Priebeh sťahovania. Keď sa spustí inštalačka, appka sa zavrie a po výmene znova otvorí. */
async function installUpdate() {
  const bar = $('update-progress');
  installing = true;
  $('update-yes').disabled = true;
  $('update-error').hidden = true;
  bar.hidden = false;
  bar.value = 0;
  try {
    await api('/update', { method: 'POST' });
    for (;;) {
      const now = await api('/update');
      if (now.status === 'error') throw new Error(t('e_update'));
      bar.value = now.percent;
      $('update-text').textContent = now.status === 'installing' ? t('upd_installing') : t('upd_loading', now.percent);
      await new Promise(done => setTimeout(done, 400));
    }
  } catch (e) {
    installing = false;
    bar.hidden = true;
    $('update-yes').disabled = false;
    $('update-error').textContent = e.message;
    $('update-error').hidden = false;
  }
}

/* Čo je nové. Po aktualizácii sa ukáže raz samo, inak z nastavení. */
const newsList = versions => versions.flatMap(v => [el('h4', {}, `Aviora ${v.version}`), ...v.parts.flatMap(p => [el('b', {}, p.label), el('ul', {}, p.items.map(x => el('li', {}, x)))])]);
async function showNews(only) {
  try {
    const all = await api('/news');
    $('news-list').replaceChildren(...newsList(only ? all.filter(v => only.includes(v.version)) : all));
    if (!$('news').open) $('news').showModal();
  } catch (e) { toast(e.message); }
}

function setupUpdates() {
  $('show-news').addEventListener('click', () => showNews());
  if (SETTINGS.fresh.length) showNews(SETTINGS.fresh);
  $('set-update').hidden = !SETTINGS.updates;
  $('check-update').addEventListener('click', checkNow);
  $('update-yes').addEventListener('click', installUpdate);
  setTimeout(watchUpdates, 1500);
}
