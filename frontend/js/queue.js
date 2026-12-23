/* Menu v hlavičke a v ňom prehľad hľadaní: čo beží, čo čaká a čo je hotové. Dostupný je z každej stránky, takže sa žiadne hľadanie nestratí. */
const QUEUE_ROWS = 8;
const searchDates = p => `${tripText(p)}, ${p.date_from === p.date_to ? '' : dayShort(p.date_from) + ' – '}${dayFull(p.date_to)}`;
const doneShare = s => s.total ? (s.done - s.failed) / s.total : 0;  // čo zlyhalo, hotové nie je
const stateText = s => s.status === 'running' ? t('s_running', Math.round(100 * doneShare(s))) : s.status === 'queued' ? t('s_queued')
  : s.status === 'error' && s.best == null ? errorText(s.error)
  : [s.status === 'stopped' ? t('s_stopped') : null, s.best != null ? `${t('from_price')} ${money(s.best)}` : s.status === 'stopped' ? null : t('s_none')].filter(Boolean).join(' · ');
const runningNow = () => searches.find(s => s.status === 'running');

async function searchAction(id, path) {
  await api(`/searches/${id}/${path}`, { method: 'POST' }).catch(e => toast(e.message));
  await watchSearches();
  refresh();
}

/* Bežiace, potom čakajúce v poradí, v akom prídu na rad, a nakoniec posledné dokončené. */
function queueOrder() {
  const busy = searches.filter(isBusy).sort((a, b) => (b.status === 'running') - (a.status === 'running') || b.turn - a.turn || b.id - a.id);
  return [...busy, ...searches.filter(s => !isBusy(s)).slice(0, Math.max(0, QUEUE_ROWS - busy.length))];
}

function queueRow(s) {
  const missing = s.total - s.done + s.failed, over = s.params.date_to <= iso(new Date());
  const act = (path, text, main) => el('button', { type: 'button', class: main ? 'primary' : null, onclick: () => searchAction(s.id, path) }, text);
  return el('div', { class: 'queue-row' },
    el('button', { type: 'button', class: 'queue-open', 'aria-current': s.id === state.id ? 'true' : null, onclick: () => { closeQueue(); location.hash = s.id; } },
      el('strong', {}, searchName(s.params)), el('span', {}, searchDates(s.params)), el('em', {}, stateText(s)), isBusy(s) ? el('i', { class: 'queue-bar' }, el('i')) : null),
    isBusy(s) || (missing && !over) ? el('div', { class: 'queue-tools' },
      s.status === 'queued' ? act('first', t('q_first'), true) : null,
      isBusy(s) ? act('stop', t('stop_btn')) : act('continue', t('resume', missing))) : null);
}

function renderQueue() {
  const busy = searches.filter(isBusy).length, box = $('queue-list');
  document.querySelectorAll('.queue-count').forEach(b => { b.hidden = !busy; b.textContent = busy; });
  if ($('queue-pop').hidden) return;
  const rows = queueOrder(), key = JSON.stringify([SETTINGS.lang, state.id, rows.map(s => [s.id, s.status, isBusy(s) || s.total - s.done + s.failed])]);
  if (key !== renderQueue.key || !box.children.length) {  // tlačidlá sa menia, iba keď treba, inak by sa klik stratil
    renderQueue.key = key;
    box.replaceChildren(...(rows.length ? rows.map(queueRow) : [el('p', { class: 'hint' }, t('no_searches'))]));
  }
  rows.forEach((s, i) => {
    const row = box.children[i], bar = row.querySelector('.queue-bar > i');
    row.querySelector('em').textContent = stateText(s);
    if (bar) bar.style.width = 100 * doneShare(s) + '%';
  });
}
function closeQueue() { $('menu-pop').hidden = $('queue-pop').hidden = true; $('open-menu').setAttribute('aria-expanded', 'false'); }

function setupQueue() {
  const button = $('open-menu'), menu = $('menu-pop');
  button.addEventListener('click', () => {
    const open = menu.hidden && $('queue-pop').hidden;
    closeQueue();
    if (!open) return;
    menu.hidden = false;
    button.setAttribute('aria-expanded', 'true');
    menu.querySelector('button').focus();
  });
  menu.addEventListener('click', e => {  // položka spraví svoje a menu sa zavrie, prehľad hľadaní sa otvorí na jeho mieste
    const item = e.target.closest('button');
    if (!item) return;
    closeQueue();
    if (item.id !== 'open-queue') return;
    $('queue-pop').hidden = false;
    button.setAttribute('aria-expanded', 'true');
    button.focus();
    renderQueue(); watchSearches();
  });
  menu.addEventListener('keydown', e => {
    const items = [...menu.querySelectorAll('button:not([hidden])')], now = items.indexOf(document.activeElement);
    const next = { ArrowDown: now + 1, ArrowUp: now - 1, Home: 0, End: -1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    items[(next + items.length) % items.length].focus();
  });
  document.addEventListener('pointerdown', e => { if (!e.target.closest('.menu')) closeQueue(); });
  document.addEventListener('focusin', e => { if (!menu.hidden && !e.target.closest('.menu')) closeQueue(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !(menu.hidden && $('queue-pop').hidden)) { e.preventDefault(); closeQueue(); button.focus(); } }, true);
  $('go-first').addEventListener('click', () => searchAction(state.id, 'first'));
}
