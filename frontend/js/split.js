/* Rozdelená skupina: karty s najlacnejšími rozdeleniami a stav pri jednotlivých dňoch. Počíta sa v flights/split.py. */
const SPLITS = 3;
const splitting = () => !!state.data.params.split && state.data.params.adults > 1 && !isPlaces();
const splitOf = f => state.data.splits.find(s => stayKey(s) === stayKey(f));
const partBusy = part => !!part.verify && ['queued', 'running'].includes(part.verify.state);
const splitBusy = d => d.splits.some(s => s.status === 'pending' || s.parts.some(partBusy));
/* Cena na Skyscanneri, keď sa našla každá časť. */
const splitSky = s => s.parts.every(p => p.sky && p.sky.price) ? s.parts.reduce((sum, p) => sum + p.sky.price, 0) : null;
/* Rozdelenia, ktoré prejdú cez filtre. Keď je v tie dni celá skupina na Skyscanneri overená lacnejšie, rozdelenie nič neušetrí. */
function splitOffers() {
  if (!splitting()) return [];
  const checked = s => Math.min(...state.data.flights.filter(f => f.source === 'skyscanner' && stayKey(f) === stayKey(s)).map(f => f.fare));
  return state.data.splits.filter(s => s.status === 'ok' && (splitSky(s) || s.total) < checked(s) && s.parts.every(p => passes({ ...p.flight, origin: s.origin, price: s.total, source: 'kiwi' }))).sort((a, b) => a.total - b.total);
}

function renderSplits() {
  const box = $('split-list'), offers = splitOffers(), d = state.data, tried = splitting() && !isBusy(d) && d.splits.length > 0 && d.splits.every(s => s.status === 'none');
  box.hidden = !offers.length && !tried;
  box.replaceChildren(...!offers.length ? [el('p', { class: 'hint' }, t('split_none'))] : [
    el('div', { class: 'section-head' }, el('h3', {}, t('split_title'), el('small', {}, ' Beta')),
      offers.length > SPLITS && !state.splits ? el('button', { type: 'button', class: 'link', onclick: () => { state.splits = true; renderSplits(); } }, t('show_all')) : null),
    ...offers.slice(0, state.splits ? offers.length : SPLITS).map(splitCard),
    el('p', { class: 'hint' }, t('split_buy'))]);
}

function splitCard(s) {
  const p = state.data.params, sky = splitSky(s), busy = s.parts.some(partBusy);
  const apart = ['out_arr', 'in_arr'].map(k => s.parts.map(x => x.flight[k]).filter(Boolean).map(at => +new Date(at))).map(at => at.length ? hours(Math.round((Math.max(...at) - Math.min(...at)) / 6e4)) : null);
  const check = async () => { await api(`/searches/${state.id}/split/verify`, { method: 'POST', body: { dep: s.dep, ret: s.ret, origin: s.origin } }).catch(e => toast(e.message)); refresh(); };
  return el('article', { class: 'flight-card split-card', 'data-split': stayKey(s) },
    el('div', { class: 'card-main' },
      el('header', {}, el('h3', {}, datesText(s), isRange() ? el('small', {}, ` ${t('days', stayOf(s))}`) : null)),
      s.parts.map(splitPart),
      el('p', { class: 'hint' }, `${t('split_arrive')}: ${[lower(t('c_out')) + ' ' + apart[0], apart[1] ? lower(t('c_in')) + ' ' + apart[1] : null].filter(Boolean).join(', ')}`)),
    el('div', { class: 'card-price' },
      el('div', { class: 'state' }, el('span', { class: 'badge' }, t('estimated')), el('small', {}, ago(s.at))),
      el('strong', {}, money(s.total), eachPart(s.total, p)), el('small', {}, t('total_for', persons(p))),
      el('small', { class: 'good' }, t('split_save', money(s.whole - s.total), money(s.whole))),
      sky ? el('small', {}, `Skyscanner: ${withEach(sky, p)}`) : null,
      SETTINGS.desktop ? el('button', { type: 'button', class: 'primary', disabled: busy, title: t('verify_tip'), onclick: check }, t(busy ? 'checking' : 'verify')) : null));
}
/* Jedna časť skupiny: kto letí, čím, za koľko a kde sa to kúpi. */
function splitPart(part) {
  const f = part.flight, sky = part.sky, failed = part.verify && part.verify.state === 'failed', link = (href, name, text) => href ? el('a', { class: 'button', href, title: text, target: '_blank', rel: 'noopener' }, name) : null;
  return el('section', { class: 'split-part' },
    el('header', {}, el('div', {}, el('b', {}, peopleText(part)), el('span', {}, ` ${f.airlines || ''}`)), el('b', {}, money(part.price), eachPart(part.price, part))),
    legRow(f, 'out_'), legRow(f, 'in_'),
    el('div', { class: 'split-end' },
      el('small', { class: failed ? 'bad' : null }, partBusy(part) ? t('v_' + part.verify.message) : sky ? sky.price ? `Skyscanner: ${money(sky.price)}` : t('split_unseen') : failed ? 'Skyscanner: ' + t('v_' + part.verify.message) : bagText({ ...f, source: 'kiwi' }) || ''),
      el('div', { class: 'buy' }, link(part.sky_url, 'Skyscanner', t('open_sky')), link(f.url, 'Kiwi', t('open_kiwi')))));
}

/* Riadok v karte letu: cena rozdelenej skupiny v tie isté dni, alebo tlačidlo, ktoré ju zistí. */
function splitLine(f) {
  const d = state.data, s = splitting() && !isExact() && splitOf(f);
  if (!splitting() || isExact() || f.open_jaw || d.past || !settled(d)) return null;
  if (s && s.status === 'pending') return el('small', {}, `${t('split_title')}: ${lower(t('checking'))}`);
  if (s && s.status === 'none') return el('small', {}, t('split_none'));
  if (s && s.status === 'ok') return !splitOffers().includes(s) ? null : el('button', { type: 'button', class: 'link good', onclick: () => {
    state.splits = true; renderSplits();
    document.querySelector(`[data-split="${CSS.escape(stayKey(s))}"]`).scrollIntoView({ behavior: 'smooth', block: 'center' });
  } }, `${t('split_title')}: ${money(s.total)}`);
  return el('button', { type: 'button', class: 'link', onclick: async () => {
    await api(`/searches/${state.id}/split`, { method: 'POST', body: { dep: f.dep, ret: f.ret, origin: f.origin } }).catch(e => toast(e.message));
    refresh();
  } }, t('split_try'));
}

/* ---------- políčko pri zadaní hľadania ---------- */
function renderSplit() {
  const can = form.adults > 1 && !anywhere(form.dest), many = !!form.split && persons(form) > SETTINGS.split_most;
  $('split-box').hidden = !can;
  $('split-on').checked = !!form.split;
  $('split-more').hidden = !form.split;
  choices($('split-hours'), [[2, '2 h'], [3, '3 h'], [24, t('split_day')]], form.split, h => { form.split = h; renderSplit(); });
  $('split-note').textContent = many ? errorText('split_max', [SETTINGS.split_most]) : form.split ? t('split_hint') : '';
  $('split-note').classList.toggle('warn', many);
}
