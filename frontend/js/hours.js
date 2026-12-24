/* Otázky na presné hodiny: políčko pri zadaní, riadok v karte a súhrn nad kartami. Pýta sa flights/hours.py. */
const seats = p => p.adults + p.children;  // dieťa do 2 rokov sedadlo nemá
const askingHours = () => state.data.params.hours && seats(state.data.params) > 1 && !isPlaces();
const hiddenBefore = f => f.source === 'kiwi' && f.usual > f.fare;

/* Čo by Kiwi v tie dni ukázalo na bežnú otázku. */
const hoursLine = f => hiddenBefore(f) ? el('small', { class: 'good', title: t('by_hours_hint') }, t('hours_usual', withEach(f.usual, state.data.params))) : null;

/* V koľkých dňoch otázky na presné hodiny cenu znížili. Že nenašli nič, sa povie, až keď prešli všetky dni. */
function renderHoursFound() {
  const d = state.data, found = d.flights.filter(hiddenBefore), none = askingHours() && !found.length && d.status === 'done' && !d.hours_left;
  $('hours-found').hidden = !found.length && !none;
  $('hours-found').textContent = found.length ? t('hours_found', new Set(found.map(f => f.dep)).size, money(Math.max(...found.map(f => f.usual - f.fare)))) : none ? t('hours_none') : '';
}

/* ---------- políčko pri zadaní hľadania ---------- */
const canAskHours = () => seats(form) > 1 && !anywhere(form.dest);
function renderHours() {
  $('hours-box').hidden = !canAskHours();
  $('hours-on').checked = form.hours;
  $('hours-on').parentElement.title = $('hours-note').textContent = t('by_hours_hint');
  $('hours-note').hidden = !form.hours;
}