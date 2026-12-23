/* Režim okna: veľkosť, ťahanie a tlačidlá okna bez lišty. */
const WINDOW_MODES = ['window', 'small', 'borderless', 'fullscreen'];
let beforeFull = SETTINGS.window === 'fullscreen' ? 'window' : SETTINGS.window;
const frameCall = (action, body) => api('/window/' + action, { method: 'POST', body: body || {} }).catch(() => {});
function setWindow(mode) {
  if (!SETTINGS.desktop) return;
  if (mode !== 'fullscreen') beforeFull = mode;
  document.documentElement.dataset.window = mode;
  frameCall('mode', { value: mode });
  change({ window: mode });
}
function setupWindow() {
  if (!SETTINGS.desktop) return;
  const actions = { minimize: () => frameCall('minimize'), maximize: () => frameCall('maximize'), leave: () => setWindow(beforeFull), close: () => frameCall('close') };
  document.querySelectorAll('[data-win]').forEach(b => b.addEventListener('click', actions[b.dataset.win]));
  addEventListener('keydown', e => {
    if (e.key === 'F11') { e.preventDefault(); setWindow(SETTINGS.window === 'fullscreen' ? beforeFull : 'fullscreen'); }
    else if (e.key === 'Escape' && SETTINGS.window === 'fullscreen' && !e.defaultPrevented && !document.querySelector('dialog[open], .pop:not([hidden])')) setWindow(beforeFull);
  });
  // Bez okrajov: okno sa ťahá za hornú lištu a za okraje.
  const bar = document.querySelector('.bar-top').parentElement;
  bar.addEventListener('pointerdown', e => { if (e.button === 0 && !e.target.closest('button, input, label, a, form, .pop')) dragWindow(e, ''); });
  bar.addEventListener('dblclick', e => { if (SETTINGS.window === 'borderless' && !e.target.closest('button, input, label, a, form, .pop')) frameCall('maximize'); });
  for (const edge of ['n', 's', 'w', 'e', 'nw', 'ne', 'sw', 'se']) document.body.append(el('div', { class: 'win-edge ' + edge, onpointerdown: e => dragWindow(e, edge) }));
}
function dragWindow(start, edge) {
  if (SETTINGS.window !== 'borderless') return;
  start.preventDefault();
  try { start.target.setPointerCapture(start.pointerId); } catch (e) { /* ukazovateľ už bol pustený */ }
  let next = null, sending = true;
  const send = async () => { while (next) { const [dx, dy] = next; next = null; await frameCall('drag', { edge, dx, dy }); } sending = false; };
  const move = e => {
    next = [Math.round((e.screenX - start.screenX) * devicePixelRatio), Math.round((e.screenY - start.screenY) * devicePixelRatio)];
    if (!sending) { sending = true; send(); }
  };
  const end = () => { removeEventListener('pointermove', move); removeEventListener('pointerup', end); removeEventListener('pointercancel', end); };
  addEventListener('pointermove', move); addEventListener('pointerup', end); addEventListener('pointercancel', end);
  frameCall('grab').then(send);
}
