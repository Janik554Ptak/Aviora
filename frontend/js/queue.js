/* Prehľad hľadaní v hlavičke: čo beží, čo čaká a čo je hotové. Dostupný je z každej stránky, takže sa žiadne hľadanie nestratí. */
const QUEUE_ROWS = 8;
const searchDates = p => `${tripText(p)}, ${p.date_from === p.date_to ? '' : dayShort(p.date_from) + ' – '}${dayFull(p.date_to)}`;
const fullName = p => `${originText(p)} – ${p.dest.label}`;
const doneShare = s => s.total ? s.done / s.total : 0;
const stateText = s => s.status === 'running' ? t('s_running', Math.round(100 * doneShare(s))) : s.status === 'queued' ? t('s_queued')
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
      el('strong', {}, fullName(s.params)), el('span', {}, searchDates(s.params)), el('em', {}, stateText(s)), isBusy(s) ? el('i', { class: 'queue-bar' }, el('i')) : null),
    isBusy(s) || (missing && !over) ? el('div', { class: 'queue-tools' },
      s.status === 'queued' ? act('first', t('q_first'), true) : null,
      isBusy(s) ? act('stop', t('stop_btn')) : act('continue', t('resume', missing))) : null);
}

function renderQueue() {
  const busy = searches.filter(isBusy).length, box = $('queue-list');
  $('queue-count').hidden = !busy;
  $('queue-count').textContent = busy;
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
function closeQueue() { $('queue-pop').hidden = true; $('open-queue').setAttribute('aria-expanded', 'false'); }

function setupQueue() {
  $('open-queue').addEventListener('click', () => {
    const open = $('queue-pop').hidden;
    $('queue-pop').hidden = !open;
    $('open-queue').setAttribute('aria-expanded', String(open));
    if (open) { renderQueue(); watchSearches(); }
  });
  document.addEventListener('pointerdown', e => { if (!e.target.closest('.queue')) closeQueue(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('queue-pop').hidden) { e.preventDefault(); closeQueue(); $('open-queue').focus(); } }, true);
  $('go-first').addEventListener('click', () => searchAction(state.id, 'first'));
}
