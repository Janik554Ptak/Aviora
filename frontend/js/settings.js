/* Nastavenia appky. */
function renderSettings() {
  document.documentElement.dataset.theme = SETTINGS.theme;
  choices($('s-theme'), ['system', 'light', 'dark'].map(k => [k, t('theme_' + k)]), SETTINGS.theme, v => change({ theme: v }));
  choices($('s-window'), WINDOW_MODES.map(k => [k, t('w_' + k)]), SETTINGS.window, setWindow);
  $('s-window').hidden = !SETTINGS.desktop;
  $('s-window-hint').textContent = t(SETTINGS.desktop ? 'w_hint' : 'w_browser');
  const named = type => { const all = new Intl.DisplayNames([LOCALE()], { type }); return code => { const name = all.of(code); return name[0].toLocaleUpperCase(LOCALE()) + name.slice(1); }; };
  const language = named('language'), currency = named('currency');
  dropdown($('s-lang'), Object.entries(SETTINGS.languages).map(([key, label]) => ({ key, label, note: language(key) === label ? '' : language(key) })).sort((a, b) => a.label.localeCompare(b.label, LOCALE())), SETTINGS.lang, v => change({ lang: v }));
  dropdown($('s-currency'), SETTINGS.currencies.map(key => ({ key, label: key, note: currency(key) })), SETTINGS.currency, v => change({ currency: v }));
  $('s-rate').hidden = SETTINGS.currency === 'EUR';
  $('s-rate').textContent = SETTINGS.currency === 'EUR' ? '' : `1 € = ${rate().toLocaleString(LOCALE(), { maximumSignificantDigits: 5 })} ${SETTINGS.currency}. ${t('rate_note', dayFull(SETTINGS.rates.day))}`;
  dropdown($('s-sound'), SETTINGS.sounds.map(key => ({ key, label: t('snd_' + key) })), SETTINGS.sound, v => { change({ sound: v }); playSound({ sound: v }); });
  $('play-sound').disabled = SETTINGS.sound === 'none';
  $('set-tray').hidden = $('set-background').hidden = $('set-forget').hidden = !SETTINGS.desktop;
  choices($('s-tray'), ['on', 'off'].map(k => [k, t('bg_' + k)]), SETTINGS.tray, v => change({ tray: v }));
  choices($('s-background'), ['off', 'on'].map(k => [k, t('bg_' + k)]), SETTINGS.background, v => change({ background: v }));
  choices($('s-near'), ['on', 'off'].map(k => [k, t('bg_' + k)]), SETTINGS.near, v => change({ near: v }));
  renderAccount();
  $('version').textContent = t('version', SETTINGS.version);
  $('s-volume').value = SETTINGS.volume;
  $('s-volume-text').textContent = SETTINGS.volume + ' %';
}

const PARTS = ['general', 'account', 'alerts', 'privacy', 'about'];
function showPart(name) {
  for (const p of PARTS) {
    const tab = document.querySelector(`[data-part="${p}"]`);
    $('part-' + p).hidden = p !== name;
    tab.setAttribute('aria-selected', String(p === name));
    tab.tabIndex = p === name ? 0 : -1;
  }
}
function setupSettings() {
  $('open-settings').addEventListener('click', () => { showPart('general'); $('settings').showModal(); });
  for (const p of PARTS) document.querySelector(`[data-part="${p}"]`).addEventListener('click', () => showPart(p));
  $('settings-tabs').addEventListener('keydown', e => {
    const by = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!by) return;
    const next = PARTS[(PARTS.indexOf(document.activeElement.dataset.part) + by + PARTS.length) % PARTS.length];
    showPart(next);
    document.querySelector(`[data-part="${next}"]`).focus();
  });
  $('play-sound').addEventListener('click', () => playSound());
  document.querySelectorAll('[data-terms]').forEach(b => b.addEventListener('click', showTerms));
  $('forget').addEventListener('click', () => api('/window/forget', { method: 'POST' }).then(() => toast(t('forgotten')), e => toast(e.message)));
  $('s-volume').addEventListener('input', e => { $('s-volume-text').textContent = e.target.value + ' %'; });
  $('s-volume').addEventListener('change', e => { change({ volume: +e.target.value }); playSound({ volume: +e.target.value }); });
}

/* Podmienky a ochrana súkromia z docs/terms.*.md: dvojice značka a text, prvý je nadpis okna. */
async function showTerms() {
  try {
    const lines = await api('/terms');
    $('terms-text').replaceChildren(...lines.slice(1).map(([tag, text]) => el(tag, {}, text)));
    if (!$('terms').open) $('terms').showModal();
    $('terms-text').scrollTop = 0;
  } catch (e) { toast(e.message); }
}

/* Prekreslí celú stránku po zmene jazyka alebo meny. */
function renderAll() {
  translatePage(); renderHero(); renderSettings(); renderForm(); renderHome(); renderQueue(); renderFavorites();
  if (state.data) render();
}
async function change(values) {
  Object.assign(SETTINGS, values);
  if (values.theme && SETTINGS.desktop) frameCall('theme', { value: values.theme });
  if (!values.lang) renderSettings();
  try {
    await api('/settings', { method: 'POST', body: values });
    if (values.lang) {  // mená miest posiela v zvolenom jazyku server
      const texts = await api('/texts');
      if (SETTINGS.lang !== values.lang) return;
      useTexts(texts);
      await Promise.all(['origin', 'dest'].map(async key => { if (form[key]) form[key] = await freshPlace(form[key]); }));
      form.nearby = await Promise.all(form.nearby.map(freshPlace));
      renderAll();
      loadNear();
      originChanged(form.nearby);
      state.signature = '';
      watchSearches(); loadFavorites(); refresh();
    }
    if (values.near) loadNear().then(() => originChanged(form.nearby));
    if (values.currency) { renderAll(); await freshRates(); }
  } catch (e) { toast(e.message); }
}
const freshPlace = p => api(`/place?type=${p.type}&kiwi=${encodeURIComponent(p.kiwi)}`).then(found => found || p, () => p);

/* Pri inej mene než euro sa po štarte a po zmene meny načíta dnešný kurz. */
async function freshRates() {
  if (SETTINGS.currency === 'EUR') return;
  const day = SETTINGS.rates.day;
  try { SETTINGS.rates = await api('/rates'); } catch (e) { return; }  // ostanú posledné známe kurzy
  if (SETTINGS.rates.day !== day) renderAll();
}
