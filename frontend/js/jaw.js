/* Rozbitý let: tam do jedného mesta a späť z iného. Políčko pri zadaní a karty nad výsledkami, hľadá flights/jaw.py. */
const JAWS = { save: 3, any: 10 };  // toľko dní ukáže stránka hneď, zvyšok po kliknutí
const jawBusy = j => !!j.verify && ['queued', 'running'].includes(j.verify.state);
const euro = n => Math.round(n);

/* Let na karte: overený zo Skyscannera, inak ten z Kiwi. fare je cena letu, price aj s cestou na letisko. */
function jawFlight(j) {
  const sky = j.sky && j.sky.flight, own = j.flight, ride = j.ride ? j.ride[0] : 0, fare = j.sky ? j.sky.price : own.price;
  const places = Object.fromEntries(['out_from', 'out_to', 'in_from', 'in_to'].map(k => [k, sky && sky[k] || own[k]]));
  return { ...(sky || own), ...places, dep: j.dep, ret: j.ret, origin: j.origin, ride: j.ride, fare, price: fare + ride, source: j.sky ? 'skyscanner' : 'kiwi' };
}
/* Najlacnejší bežný let toho istého dňa odletu. Kiwi sa porovnáva s Kiwi a Skyscanner so Skyscannerom, inak by rozdiel nič neznamenal.
   saves: o koľko je rozbitý lacnejší, check: bežný let je už overený, tento ešte nie, none: v ten deň bežný let nie je. */
function jawThan(j) {
  const day = state.data.flights.filter(f => f.dep === j.dep && !f.open_jaw), of = source => day.filter(f => f.source === source), low = list => Math.min(...list.map(f => f.price));
  const kiwi = of('kiwi'), before = (a, b) => a.fare - b.fare || (total(a) ?? 1e9) - (total(b) ?? 1e9) || a.id - b.id, first = kiwi.length ? kiwi.reduce((a, b) => before(b, a) < 0 ? b : a) : null;  // ten istý let, ktorý sa overuje spolu s rozbitým (server/server.py)
  const checked = first && of('skyscanner').some(f => stayKey(f) === stayKey(first)) ? low(of('skyscanner')) : null, own = jawFlight(j).price;
  if (!kiwi.length) return { none: true };
  if (j.sky) return checked == null ? null : { price: checked, saves: euro(checked) - euro(own) };
  return { price: low(kiwi), saves: euro(low(kiwi)) - euro(own), check: checked != null && checked < low(kiwi) ? checked : null };
}
/* Od najlacnejšieho. Čo po oprave bežnej ceny už nič neušetrí, sa neukáže, overený let však nezmizne. every: bez filtrov */
function jawOffers(every) {
  const any = state.data.params.jaw === 'any';
  return state.data.jaws.map(j => ({ ...j, shown: jawFlight(j), than: jawThan(j) })).filter(j => (any || j.sky || !j.than || j.than.none || j.than.saves > 0) && (every || passes(j.shown)))
    .sort((a, b) => byPrice(a.shown, b.shown) || a.id - b.id);
}

function renderJaws() {
  const d = state.data, mode = d.params.jaw, box = $('jaws'), offers = jawOffers();
  const none = !!mode && d.status === 'done' && !d.jaw_left && !d.check_failed && !d.past && d.flights.length > 0 && !jawOffers(true).length;
  const best = offers.filter((j, i) => offers.findIndex(x => x.dep === j.dep) === i).slice(0, JAWS[mode]), shown = state.jaws ? offers : best;
  box.hidden = !offers.length && !none;
  box.replaceChildren(...!offers.length ? [el('p', { class: 'hint' }, t(mode === 'any' ? 'jaw_empty' : 'jaw_none'))] : [
    el('div', { class: 'section-head' }, el('h3', {}, t('jaw_title'), el('small', {}, ' Beta')),
      offers.length > shown.length ? el('button', { type: 'button', class: 'link', onclick: () => { state.jaws = true; renderJaws(); } }, t('show_all')) : null),
    ...shown.map(jawCard)]);
}

function jawCard(j) {
  const p = state.data.params, f = j.shown, n = persons(p), [from, to, back, home] = j.cities, busy = jawBusy(j), failed = j.verify && j.verify.state === 'failed';
  const check = async () => { await api(`/jaws/${j.id}/verify`, { method: 'POST' }).catch(e => toast(e.message)); refresh(); };
  const link = (href, name, text, main) => href ? el('a', { class: 'button' + (main ? ' primary' : ''), href, title: main ? null : text, target: '_blank', rel: 'noopener' }, main ? text : name) : null;
  const when = at => el('small', { class: failed ? 'bad' : null }, failed ? t('v_' + j.verify.message) : ago(at));
  const mark = busy ? el('span', { class: 'badge busy' }, t('v_' + j.verify.message)) : j.sky ? [el('span', { class: 'badge ok' }, '✓ ' + t(j.sky.partial ? 'verified_part' : 'verified')), when(j.sky.at)]
    : [el('span', { class: 'badge' }, t('estimated')), when(j.at)];
  const kept = j.sky && j.sky.flight.out_from && j.sky.flight.in_to ? j.sky.flight : j.flight;  // čo sa uloží medzi obľúbené
  return el('article', { class: 'flight-card split-card jaw-card' },
    el('div', { class: 'card-main' },
      el('header', {}, el('h3', {}, `${from} → ${to}, ${back} → ${home}`), el('span', {}, datesText(f) + (isRange() ? `, ${t('days', stayOf(f))}` : ''))),
      legRow(f, 'out_'), legRow(f, 'in_'),
      el('p', { class: 'hint' }, [f.airlines, bagText(f) ? `${t('bags')}: ${bagText(f)}` : null].filter(Boolean).join(' · ')),
      to !== back ? el('p', { class: 'hint' }, t('jaw_between', to, back)) : null,
      from !== home ? el('p', { class: 'hint' }, t('jaw_home', home)) : null),
    el('div', { class: 'card-price' },
      el('div', { class: 'state' }, mark, heart(kept, { jaw: j.id })),
      el('strong', {}, money(f.price), eachPart(f.price, p)), rideText(f), n > 1 ? el('small', {}, t('total_for', n)) : null, jawLine(j.than),
      j.sky ? el('small', { class: j.flight.price < f.fare ? 'good' : null }, t(j.flight.price < f.fare ? 'kiwi_less' : 'kiwi_price', withEach(j.flight.price, p))) : null,
      j.sky ? link(j.sky_url, '', t('open_sky'), true) : SETTINGS.desktop ? el('button', { type: 'button', class: 'primary', disabled: busy, title: t('verify_tip'), onclick: check }, t(busy ? 'checking' : 'verify')) : null,
      el('div', { class: 'buy' }, j.sky ? null : link(j.sky_url, 'Skyscanner', t('open_sky')), link(j.flight.url, 'Kiwi', t('open_kiwi')),
        j.sky && SETTINGS.desktop ? el('button', { type: 'button', class: 'button', disabled: busy, title: t('verify_tip'), onclick: check }, t('verify_again')) : null)));
}
function jawLine(than) {
  if (!than) return null;
  if (than.none) return el('small', {}, t('jaw_only'));
  if (than.check) return el('small', {}, t('jaw_check', money(than.check)));
  return than.saves > 0 ? el('small', { class: 'good' }, t('jaw_saves', money(than.saves), money(than.price))) : el('small', {}, than.saves ? t('jaw_more', money(-than.saves), money(than.price)) : t('jaw_same'));
}

/* ---------- políčko pri zadaní hľadania ---------- */
const canJaw = () => !form.oneway && !anywhere(form.dest);
const wide = p => !!p && (p.type === 'country' || p.type === 'region');
const jawElsewhere = () => form.back_from.length > 0 || wide(form.dest);  // v krajine sa dá priletieť do jedného mesta a odletieť z druhého
const jawPossible = () => jawElsewhere() || form.nearby.length > 0 || wide(form.origin);
function renderJaw() {
  destChanged();
  if (form.jaw === 'any' && form.dest && !jawElsewhere()) form.jaw = 'save';
  const on = !!form.jaw, missing = on && !!form.origin && !!form.dest && !jawPossible();
  $('jaw-box').hidden = !canJaw();
  $('jaw-on').checked = on;
  $('jaw-on').parentElement.title = t('jaw_hint');
  $('jaw-more').hidden = !on;
  $('jaw-back').replaceChildren(...form.back_from.map(p => el('button', { type: 'button', 'aria-pressed': 'true', title: t('delete'), 'aria-label': `${t('delete')}: ${p.label}`, onclick: () => {
    form.back_from = form.back_from.filter(x => x !== p); renderEstimate(); $('back').focus();
  } }, p.label, el('small', { 'aria-hidden': 'true' }, '✕'))));
  $('jaw-add').hidden = form.back_from.length >= SETTINGS.jaw_most;
  $('jaw-mode').hidden = !jawElsewhere();
  choices($('jaw-mode'), [['save', t('jaw_save')], ['any', t('jaw_any')]], form.jaw, m => { form.jaw = m; renderEstimate(); });
  $('jaw-note').textContent = missing ? errorText('jaw_need') : on ? t('jaw_hint') : '';
  $('jaw-note').classList.toggle('warn', missing);
}
let backOf = null;  // cieľ, ku ktorému sú mestá na cestu späť vybrané
function addBack(place) {
  if (form.back_from.length >= SETTINGS.jaw_most) return;
  if ([form.origin, ...form.nearby].some(p => p && p.kiwi === place.kiwi)) return toast(errorText('same_place'));
  if (form.dest && form.dest.kiwi === place.kiwi) return toast(errorText('jaw_need'));
  if (!form.back_from.some(p => p.kiwi === place.kiwi)) form.back_from = [...form.back_from, place];
  renderEstimate();
}
/* Pri inom cieli mestá na cestu späť už nedávajú zmysel. Kým človek cieľ iba prepisuje, ostanú. */
function destChanged() {
  const now = form.dest && form.dest.kiwi;
  if (!now || now === backOf) return;
  form.back_from = backOf ? [] : form.back_from.filter(p => p.kiwi !== now);
  backOf = now;
}
/* Čo pošle formulár. Mesto napísané, ale nepotvrdené, sa ešte pridá. */
async function jawBody() {
  if (!form.jaw || !canJaw()) return { jaw: '', back_from: [] };
  if (form.back_from.length < SETTINGS.jaw_most) await commits.back();
  return { jaw: form.jaw, back_from: form.back_from };
}
/* Mená miest v zozname obľúbených: rozbitý let má dve cesty. */
const favoriteName = v => v.open_jaw ? `${v.flight.out_from} → ${v.flight.out_to}, ${v.flight.in_from} → ${v.flight.in_to}` : `${v.flight.out_from} – ${v.params.dest.label}`;
