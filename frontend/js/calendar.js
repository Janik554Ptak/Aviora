/* Kalendár obdobia: výber dní a mesiacov, farby dní podľa ceny. */
const monthEnd = m => iso(new Date(+m.slice(0, 4), +m.slice(5), 0, 12));
const shiftMonth = (m, n) => iso(new Date(+m.slice(0, 4), +m.slice(5) - 1 + n, 1, 12)).slice(0, 7);
const thisMonth = () => iso(new Date()).slice(0, 7);

function pickMonth(m) {
  if (form.exact) { form.month = m > shiftMonth(thisMonth(), 11) ? shiftMonth(m, -1) : m; renderForm(); return; }
  // Ďalší mesiac obdobie predĺži, opätovné kliknutie ho začne odznova.
  let from = m, to = m;
  if (form.from && form.to) {
    const a = form.from.slice(0, 7), b = form.to.slice(0, 7);
    if (m < a) to = b; else if (m > b) from = a;
  }
  const tomorrow = addDays(iso(new Date()), 1);
  form.from = from + '-01' < tomorrow ? tomorrow : from + '-01';
  form.to = monthEnd(to);
  form.month = m > shiftMonth(thisMonth(), 11) ? shiftMonth(m, -1) : m;
  renderForm();
}
function pickDay(day) {
  if (form.exact && form.oneway) form.from = form.to = day;
  else if (!form.from || form.to || byDates() && day <= form.from) { form.from = day; form.to = null; }
  else if (day < form.from) form.from = day;
  else form.to = day;
  renderForm();
  const again = document.querySelector(`#cal [data-day="${day}"]`);
  if (again) again.focus();
}
function monthGrid(m) {
  const first = parseDay(m + '-01'), skip = (first.getDay() + 6) % 7, count = +monthEnd(m).slice(8), today = iso(new Date());
  const weekdays = [...Array(7)].map((_, i) => el('i', {}, new Date(2024, 0, i + 1).toLocaleDateString(LOCALE(), { weekday: 'short' }).slice(0, 2)));
  const cells = [...Array(count)].map((_, i) => {
    const day = `${m}-${pad(i + 1)}`, edge = day === form.from || day === form.to, inside = form.from && form.to && day > form.from && day < form.to;
    return el('button', { type: 'button', 'data-day': day, disabled: day <= today, class: (edge ? 'edge' : inside ? 'inside' : '') + (flyDay(day) ? '' : ' skip'), 'aria-label': dateText(day, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }), 'aria-pressed': String(!!edge),
      style: i === 0 ? `grid-column: ${skip + 1}` : null, onclick: () => pickDay(day) }, el('span', {}, String(i + 1)), el('small'));
  });
  return el('div', {}, el('h3', {}, `${monthName(m + '-01')} ${m.slice(0, 4)}`), el('div', { class: 'days' }, weekdays, cells));
}

/* ---------- farby dní podľa ceny ---------- */
const dayPrices = { key: '', days: {}, left: 0, left_s: 0, better: 0, ahead: 0, error: null };
const tripBody = () => ({ origin: form.origin, dest: form.dest, nearby: form.nearby, oneway: form.oneway, days: byDates() ? [] : form.days, exact: byDates(), nights: form.nights || (byDates() ? STAYS[1] : null), nights_to: byDates() ? null : form.nights_to,
  flex: byDates() ? 0 : form.flex, bags: form.bags, adults: form.adults, children: form.children,
  infants: form.infants, child_ages: form.child_ages, cabin: form.cabin, kinds: kindsOf(form), max_stops: form.via ? form.max_stops : 0, self_transfer: form.self_transfer });

/* Pri presných dátumoch sa po výbere odletu ukazujú ceny podľa dňa návratu. */
const backFrom = () => byDates() && !form.oneway && form.from || null;

const calendarOpen = () => !$('when-pop').hidden;
function stopPrices() { clearTimeout(askPrices.timer); askPrices.seq = (askPrices.seq || 0) + 1; }
/* Ceny sa začnú chystať, len čo je jasné odkiaľ a kam. Počas hľadania nie, zdržali by ho. */
function loadAhead() {
  stopPrices();
  if (form.origin && form.dest && !anywhere(form.dest) && !runningNow()) askPrices.timer = setTimeout(askPrices, 400);
}
/* Pýta sa na ceny dvoch zobrazených mesiacov, kým niečo chýba. */
async function askPrices() {
  stopPrices();
  const mine = askPrices.seq, open = calendarOpen();
  const body = { ...tripBody(), back: backFrom() }, key = JSON.stringify({ ...body, origin: form.origin && form.origin.kiwi, dest: form.dest && form.dest.kiwi });
  if (key !== dayPrices.key) Object.assign(dayPrices, { key, days: {}, left: 0, better: 0, error: null });
  if (form.origin && form.dest && (body.nights || form.oneway)) {
    try {
      const got = await api('/calendar', { method: 'POST', body: { ...body, open, from: form.month + '-01', to: monthEnd(shiftMonth(form.month, 1)) } });
      if (mine !== askPrices.seq) return;
      Object.assign(dayPrices.days, got.days);
      dayPrices.left = got.left; dayPrices.left_s = got.left_s; dayPrices.better = got.better; dayPrices.ahead = got.ahead; dayPrices.error = got.error ? errorText(got.error) : null;
    } catch (e) {
      if (mine !== askPrices.seq) return;
      dayPrices.left = dayPrices.better = dayPrices.ahead = 0; dayPrices.error = e.message;
    }
    const wait = dayPrices.left ? 300 : !open ? 0 : dayPrices.better || dayPrices.ahead ? 2000 : dayPrices.error ? 10000 : 0;  // po chybe to skúša ďalej
    if (wait) askPrices.timer = setTimeout(askPrices, wait);
  }
  paintPrices();
}

/* Tretina najlacnejších dní je zelená, tretina najdrahších červená. Pri malých rozdieloch rozhoduje vzdialenosť od najnižšej ceny. */
function priceLimits(prices) {
  const list = [...prices].sort((a, b) => a - b), at = share => list[Math.floor(share * (list.length - 1))];
  return [Math.max(at(1 / 3), list[0] * 1.08), Math.max(at(2 / 3), list[0] * 1.25)];
}
/* Deň, na ktorý sa ešte čaká, dostane bledšiu farbu podľa najbližších známych dní. */
function guessPrice(day) {
  const near = n => { for (let i = 1; i <= 4; i++) { const found = dayPrices.days[addDays(day, n * i)]; if (found && found.price != null) return found.price; } return null; };
  const sides = [near(-1), near(1)].filter(p => p != null);
  return sides.length ? sides.reduce((a, b) => a + b) / sides.length : null;
}
function paintPrices() {
  const known = Object.values(dayPrices.days).map(d => d.price).filter(p => p != null), limits = known.length >= 4 ? priceLimits(known) : null;
  for (const button of $('cal').querySelectorAll('[data-day]')) {
    const day = dayPrices.days[button.dataset.day], price = day && !button.disabled ? day.price : undefined, note = button.lastElementChild;
    const guess = !day && !button.disabled && dayPrices.left && limits ? guessPrice(button.dataset.day) : null, value = price ?? guess;
    const level = value != null && limits && flyDay(button.dataset.day) ? (value <= limits[0] ? 'c1' : value <= limits[1] ? 'c2' : 'c3') : null;
    button.classList.remove('c1', 'c2', 'c3', 'rough', 'guess');
    if ((guess != null || price != null && day.old) && !button.classList.contains('edge')) button.classList.add('guess');
    if (level) button.classList.add(level);
    if (price != null && !day.exact) button.classList.add('rough');
    note.textContent = price != null ? (day.exact ? '' : '~') + moneyShort(price) : day && !button.disabled ? '–' : '';
    note.classList.toggle('long', note.textContent.length > 7);
    button.title = price != null ? `${day.exact ? '' : t('about') + ' '}${withEach(price, form)}` : day ? t('no_flight') : '';
  }
  $('cal-status').textContent = !form.origin || !form.dest ? t('cal_need') : dayPrices.error && !dayPrices.left ? dayPrices.error
    : [backFrom() ? t('cal_back', dayFull(form.from)) : t('cal_what', lower(byDates() && !form.oneway ? t('days', form.nights || STAYS[1]) : tripText(form))), persons(form) > 1 ? t('note_all') : null, dayPrices.left ? t('cal_left', shortTime(dayPrices.left_s)) : dayPrices.better ? t('cal_better', dayPrices.better) : null].filter(Boolean).join(' ');
}
