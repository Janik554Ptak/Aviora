/* Nastavenia appky. */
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
