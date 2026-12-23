/* Nová verzia: okno po štarte appky a tlačidlo v nastaveniach. */
const ASK_AGAIN = 6 * 3600e3;
let installing = false;

/* Po štarte a každých šesť hodín. Bez internetu mlčí, otvorené okno neprekryje. */
async function watchUpdates() {
  if (!SETTINGS.updates) return;
  let wait = ASK_AGAIN;
  try {
    const { version } = await api('/update');
    if (version && document.querySelector('dialog[open]')) wait = 60e3;
    else if (version) showUpdate(version);
  } catch (e) { /* skúsi to nabudúce */ }
  setTimeout(watchUpdates, wait);
}

function showUpdate(version) {
  if (!$('update').open) $('update').showModal();
  if (installing) return;  // okno zavreté počas sťahovania ukáže ďalej jeho priebeh
  $('update-title').textContent = t('upd_title', version);
  $('update-text').textContent = t('upd_text', SETTINGS.version);
  $('update-error').hidden = $('update-progress').hidden = true;
  $('update-yes').disabled = false;
}

async function checkNow() {
  $('check-update').disabled = true;
  $('update-state').textContent = '';
  try {
    const { version } = await api('/update?now=1');
    if (version) showUpdate(version);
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

function setupUpdates() {
  $('set-update').hidden = !SETTINGS.updates;
  $('check-update').addEventListener('click', checkNow);
  $('update-yes').addEventListener('click', installUpdate);
  setTimeout(watchUpdates, 1500);
}
