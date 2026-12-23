/* Stav ceny a jej overenie na Skyscanneri. */
const jobOf = f => state.data.verify[stayKey(f)];
const working = f => { const j = jobOf(f); return !!j && (j.state === 'queued' || j.state === 'running'); };
function badge(f) {
  const job = jobOf(f);
  if (working(f)) return el('span', { class: 'badge busy' }, t('v_' + job.message));
  if (f.source === 'skyscanner') return [el('span', { class: 'badge ok' }, '✓ ' + t(f.manual ? 'verified_hand' : f.partial ? 'verified_part' : 'verified')), el('small', {}, ago(f.fetched_at))];
  return [el('span', { class: 'badge' }, t('estimated')), el('small', { class: job && job.state === 'failed' ? 'bad' : null }, job && job.state === 'failed' ? t('v_' + job.message) : ago(f.fetched_at))];
}
const skyUrl = f => f.source === 'skyscanner' && f.url || `/api/flights/${f.id}/skyscanner`;
const cheapestKiwi = f => state.data.flights.find(x => x.source === 'kiwi' && !x.open_jaw && stayKey(x) === stayKey(f) && ofKind(x, filter.stops));
/* Opatrný strop: koľko by tie isté dni mali na Skyscanneri stáť najviac. */
const ceiling = f => state.data.gap.safe >= .02 ? Math.ceil(f.price * (1 - state.data.gap.safe)) : null;

async function verify(f) {
  try {
    const res = await api(`/flights/${f.id}/verify`, { method: 'POST', body: { direct: filter.stops === 0 && state.data.params.kinds !== 'direct' } });
    if (res.mode === 'window') refresh();
    else askManual(res.url, price => api(`/flights/${f.id}/manual`, { method: 'POST', body: { price } }).then(refresh));
  } catch (err) { toast(err.message); }
}
function askManual(url, save) {
  state.manual = save;
  $('manual-link').href = url;
  $('manual-price').value = '';
  $('manual-error').hidden = true;
  $('manual').showModal();
}
async function saveManual() {
  try {
    await state.manual($('manual-price').value === '' ? null : +$('manual-price').value);
    $('manual').close();
  } catch (err) { $('manual-error').textContent = err.message; $('manual-error').hidden = false; }
}
