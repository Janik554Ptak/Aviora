/* Rozhranie appky: zadanie hľadania, zoznam uložených hľadaní, graf a tabuľka. */
const $ = id => document.getElementById(id);
const SECONDS_PER_DATE = 1.2;  // namerané: 64 termínov za 77 sekúnd
const TOP = 10;
const CABIN = { economy: 'turistická trieda', premiumeconomy: 'vylepšená turistická trieda', business: 'biznis trieda', first: 'prvá trieda' };

const state = { id: null, data: null, view: 'best', sort: 'price', dir: 1, open: null, places: { origin: null, dest: null }, manualDep: null, signature: '' };

function el(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'class') node.className = v;
    else node.setAttribute(k, v === true ? '' : v);
  }
  node.append(...children.flat().filter(c => c != null && c !== false));
  return node;
}

async function api(path, options = {}) {
  const res = await fetch('/api' + path, {
    method: options.method || 'GET',
    headers: { 'X-Letenky': '1', ...(options.body ? { 'Content-Type': 'application/json' } : {}) },
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'Appka neodpovedala, skús to znova.');
  return data;
}

function toast(text) {
  $('toast').textContent = text;
  $('toast').hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { $('toast').hidden = true; }, 4500);
}

/* ---------- formátovanie ---------- */
const euro = v => Math.round(v).toLocaleString('sk-SK') + ' €';
const pad = n => String(n).padStart(2, '0');
const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseDay = s => new Date(s.slice(0, 10) + 'T12:00');
const addDays = (s, n) => { const d = parseDay(s); d.setDate(d.getDate() + n); return iso(d); };
const dayText = s => parseDay(s).toLocaleDateString('sk-SK', { weekday: 'short', day: 'numeric', month: 'numeric' });
const dayShort = s => { const d = parseDay(s); return `${d.getDate()}. ${d.getMonth() + 1}.`; };
const dayFull = s => parseDay(s).toLocaleDateString('sk-SK', { day: 'numeric', month: 'numeric', year: 'numeric' });
const clock = s => s ? s.slice(11, 16).replace(/^0/, '') : '';
const hours = m => m == null ? '–' : `${Math.floor(m / 60)} h${m % 60 ? ' ' + m % 60 + ' min' : ''}`;
const plural = (n, one, few, many) => `${n.toLocaleString('sk-SK')} ${n === 1 ? one : n >= 2 && n <= 4 ? few : many}`;
const dates = n => plural(n, 'termín', 'termíny', 'termínov');
const stopsText = n => n == null ? '–' : n === 0 ? 'priamy' : plural(n, 'prestup', 'prestupy', 'prestupov');
function duration(seconds) {
  if (seconds < 60) return 'menej než minútu';
  const m = Math.round(seconds / 30) / 2;
  return `asi ${m.toLocaleString('sk-SK')} min`;
}
function ago(at) {
  const min = Math.max(0, Math.round((Date.now() - new Date(at)) / 60000));
  if (min < 1) return 'práve teraz';
  if (min < 60) return `pred ${min} min`;
  if (min < 48 * 60) return `pred ${Math.round(min / 60)} h`;
  return `pred ${Math.round(min / 1440)} dňami`;
}

/* ---------- formulár ---------- */
function setupPlace(key) {
  const input = $(key), list = $(key + '-options');
  let items = [], active = -1, timer, seq = 0;
  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; };
  const pick = place => { state.places[key] = place; input.value = place.label; close(); };
  const mark = () => [...list.children].forEach((li, i) => {
    li.setAttribute('aria-selected', i === active);
    if (i === active) li.scrollIntoView({ block: 'nearest' });
  });
  const load = async () => {
    const mine = ++seq;
    const found = await api('/places?q=' + encodeURIComponent(input.value)).catch(() => []);
    if (mine !== seq) return;
    items = found;
    list.replaceChildren(...items.map(p => el('li', { role: 'option', onmousedown: e => { e.preventDefault(); pick(p); } }, p.label, el('small', {}, p.detail))));
    active = items.length ? 0 : -1;
    mark();
    list.hidden = !items.length;
    input.setAttribute('aria-expanded', String(!list.hidden));
  };
  input.addEventListener('input', () => { state.places[key] = null; clearTimeout(timer); timer = setTimeout(load, 130); });
  input.addEventListener('focus', () => input.select());
  input.addEventListener('blur', () => {
    // Kto napíše miesto a neklikne, dostane prvú možnosť.
    if (!state.places[key] && items.length && !list.hidden) pick(items[0]);
    close();
  });
  input.addEventListener('keydown', e => {
    if (list.hidden) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      active = (active + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      mark(); e.preventDefault();
    } else if (e.key === 'Enter' && active >= 0) { pick(items[active]); e.preventDefault(); }
    else if (e.key === 'Escape') close();
  });
}

function buildMonths() {
  const now = new Date();
  for (let i = 0; i < 12; i++) {
    const first = new Date(now.getFullYear(), now.getMonth() + i, 1, 12);
    const name = first.toLocaleDateString('sk-SK', { month: 'long' }) + (first.getFullYear() !== now.getFullYear() ? ' ' + first.getFullYear() : '');
    $('months').append(el('button', { type: 'button', 'data-month': iso(first).slice(0, 7), 'aria-pressed': 'false', onclick: e => pickMonth(e.currentTarget.dataset.month) }, name));
  }
}
const monthEnd = m => iso(new Date(+m.slice(0, 4), +m.slice(5), 0, 12));
function pickMonth(m) {
  const on = [...document.querySelectorAll('#months [aria-pressed="true"]')].map(b => b.dataset.month);
  let from = m, to = m;
  if (on.length && !on.includes(m)) { from = m < on[0] ? m : on[0]; to = m > on[on.length - 1] ? m : on[on.length - 1]; }
  const tomorrow = addDays(iso(new Date()), 1);
  $('date-from').value = from + '-01' < tomorrow ? tomorrow : from + '-01';
  $('date-to').value = monthEnd(to);
  updateForm();
}

function dateCount() {
  const from = $('date-from').value, to = $('date-to').value, nights = +$('nights').value;
  if (!from || !to || !nights) return null;
  return Math.round((parseDay(to) - parseDay(from)) / 864e5) - nights + 1;
}
function updateForm() {
  const from = $('date-from').value, to = $('date-to').value;
  document.querySelectorAll('#months button').forEach(b => {
    const m = b.dataset.month;
    b.setAttribute('aria-pressed', String(!!from && !!to && m >= from.slice(0, 7) && m <= to.slice(0, 7)));
  });
  const n = dateCount();
  $('estimate').textContent = n == null ? '' : n < 1 ? 'Do tohto obdobia sa pobyt nezmestí.' : `Prejde ${dates(n)}, potrvá to ${duration(n * SECONDS_PER_DATE)}.`;
}

async function submitForm(e) {
  e.preventDefault();
  $('form-error').hidden = true;
  $('submit').disabled = true;
  const num = id => $(id).value === '' ? null : +$(id).value;
  const body = {
    origin: state.places.origin, dest: state.places.dest, nights: num('nights'), date_from: $('date-from').value, date_to: $('date-to').value,
    adults: num('adults'), children: num('children'), infants: num('infants'), cabin: $('cabin').value, max_stops: num('max-stops'), self_transfer: $('self-transfer').checked,
  };
  try {
    const { id } = await api('/searches', { method: 'POST', body });
    localStorage.setItem('origin', JSON.stringify(body.origin));
    await openSearch(id);
  } catch (err) {
    $('form-error').textContent = err.message;
    $('form-error').hidden = false;
  } finally { $('submit').disabled = false; }
}

function showForm() {
  state.id = null; state.data = null;
  $('form-view').hidden = false; $('result-view').hidden = true;
  if (!state.places.origin) {
    try {
      const saved = JSON.parse(localStorage.getItem('origin'));
      if (saved) { state.places.origin = saved; $('origin').value = saved.label; }
    } catch (e) { /* poškodený záznam sa ignoruje */ }
  }
  updateForm();
  loadList();
  $(state.places.origin ? 'dest' : 'origin').focus();
}

/* ---------- zoznam hľadaní ---------- */
async function loadList() {
  const rows = await api('/searches');
  $('search-list').replaceChildren(...(rows.length ? rows.map(s => el('li', {},
    el('button', { type: 'button', 'aria-current': String(s.id === state.id), onclick: () => openSearch(s.id) },
      el('strong', {}, s.name),
      el('span', {}, `${plural(s.params.nights, 'deň', 'dni', 'dní')}, ${dayShort(s.params.date_from)} – ${dayFull(s.params.date_to)}`),
      el('span', {}, s.status === 'running' ? `hľadá sa, ${s.done} z ${s.total}` : s.status === 'queued' ? 'čaká v poradí' : s.best != null ? 'od ' + euro(s.best) : 'bez výsledkov'))))
    : [el('li', { class: 'hint', style: 'padding: 0 8px' }, 'Tu sa zobrazia tvoje hľadania.')]));
}

/* ---------- výsledky ---------- */
async function openSearch(id) {
  Object.assign(state, { id, view: 'best', sort: 'price', dir: 1, open: null, signature: '' });
  for (const f of ['f-airline', 'f-stops', 'f-hours']) $(f).value = '';
  $('f-jaw').checked = false;
  $('form-view').hidden = true; $('result-view').hidden = false;
  await refresh();
  loadList();
}

async function refresh() {
  const id = state.id;
  if (id == null) return;
  clearTimeout(refresh.timer);
  let again = 1200;
  try {
    const data = await api('/searches/' + id);
    if (id !== state.id) return;
    state.data = data;
    const signature = JSON.stringify([data.status, data.days.map(d => d.status + d.fetched_at), data.verify, data.flights.length, data.flights.map(f => f.id).join()]);
    if (signature !== state.signature) { state.signature = signature; render(); loadList(); }
    const busy = ['queued', 'running'].includes(data.status) || Object.values(data.verify).some(v => v.state === 'queued' || v.state === 'running');
    again = busy ? 1200 : 0;
  } catch (err) { toast(err.message); again = 4000; }
  if (again && id === state.id) refresh.timer = setTimeout(refresh, again);
}

const total = f => f.out_min == null || f.in_min == null ? null : f.out_min + f.in_min;
const stops = f => f.out_stops == null || f.in_stops == null ? null : Math.max(f.out_stops, f.in_stops);
const longest = f => f.out_min == null || f.in_min == null ? null : Math.max(f.out_min, f.in_min);

function filtered() {
  const airline = $('f-airline').value, maxStops = $('f-stops').value, maxHours = $('f-hours').value;
  const jaw = $('f-jaw').checked;
  return state.data.flights.filter(f =>
    (jaw || !f.open_jaw) &&
    (!airline || (f.airlines || '').split(', ').includes(airline)) &&
    (maxStops === '' || (stops(f) != null && stops(f) <= +maxStops)) &&
    (maxHours === '' || (longest(f) != null && longest(f) <= +maxHours * 60)));
}

/* Najlepší let pre každý termín. Overená cena má prednosť pred orientačnou. */
function bestByDate(flights) {
  const map = new Map();
  for (const f of flights) {
    const cur = map.get(f.dep);
    if (!cur || (f.source === 'skyscanner' && cur.source !== 'skyscanner') || (f.source === cur.source && f.price < cur.price)) map.set(f.dep, f);
  }
  return [...map.values()];
}

const COLUMNS = [
  ['price', 'Cena', f => f.price], ['source', 'Stav ceny', f => f.source === 'skyscanner' ? 0 : 1], [null, ''], ['dep', 'Odlet', f => f.out_dep || f.dep],
  ['ret', 'Návrat', f => f.in_dep || f.ret], ['airlines', 'Aerolinka', f => f.airlines || 'žž'], ['out', 'Let tam', f => f.out_min ?? 1e9],
  ['in', 'Let späť', f => f.in_min ?? 1e9], ['total', 'Spolu v lete', f => total(f) ?? 1e9],
];
function sorted(rows) {
  const value = COLUMNS.find(c => c[0] === state.sort)[2];
  return [...rows].sort((a, b) => {
    const x = value(a), y = value(b);
    return (typeof x === 'string' ? x.localeCompare(y, 'sk') : x - y) * state.dir || a.price - b.price || a.id - b.id;
  });
}

function people(p) {
  const parts = [plural(p.adults, 'dospelý', 'dospelí', 'dospelých')];
  if (p.children) parts.push(plural(p.children, 'dieťa', 'deti', 'detí'));
  if (p.infants) parts.push(plural(p.infants, 'dieťa do 2 rokov', 'deti do 2 rokov', 'detí do 2 rokov'));
  return parts.join(', ');
}

function render() {
  const d = state.data, p = d.params;
  const done = d.days.filter(x => x.status !== 'pending').length, failed = d.days.filter(x => x.status === 'error').length, missing = d.days.length - done + failed;
  const busy = d.status === 'running' || d.status === 'queued';
  $('r-title').textContent = `${d.name}, ${plural(p.nights, 'deň', 'dni', 'dní')}`;
  $('r-sub').textContent = [`od ${dayFull(p.date_from)} do ${dayFull(p.date_to)}`, people(p), CABIN[p.cabin],
    p.max_stops === 0 ? 'iba priame lety' : p.max_stops != null ? `najviac ${stopsText(p.max_stops)}` : null].filter(Boolean).join(' · ');

  const act = (path, text) => el('button', { type: 'button', onclick: async () => { await api(`/searches/${d.id}/${path}`, { method: 'POST' }).catch(e => toast(e.message)); refresh(); } }, text);
  $('r-actions').replaceChildren(...[
    busy ? act('stop', 'Zastaviť') : null,
    !busy && missing ? act('continue', `Dokončiť zvyšných ${missing}`) : null,
    !busy && !missing ? act('refresh', 'Aktualizovať ceny') : null,
    el('button', { type: 'button', onclick: askDelete }, 'Vymazať')].filter(Boolean));

  $('r-progress').hidden = !busy;
  $('r-progress').querySelector('i').style.width = 100 * done / d.days.length + '%';
  $('r-progress').querySelector('span').textContent = d.status === 'queued' ? 'Čaká, kým sa dokončí iné hľadanie.' :
    `Hotové ${done} z ${d.days.length}, zostáva ${duration((d.days.length - done) * SECONDS_PER_DATE)}.`;
  const notice = d.status === 'error' ? `${d.error}. Skús to dokončiť o pár minút.` : !busy && failed ? `Pre ${dates(failed)} sa ceny nepodarilo načítať.` : '';
  $('r-notice').hidden = !notice;
  $('r-notice').textContent = notice;

  const names = [...new Set(d.flights.flatMap(f => (f.airlines || '').split(', ')).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'sk'));
  const current = $('f-airline').value;
  $('f-airline').replaceChildren(el('option', { value: '' }, 'všetky'), ...names.map(n => el('option', { value: n }, n)));
  $('f-airline').value = names.includes(current) ? current : '';
  $('jaw-label').hidden = !d.flights.some(f => f.open_jaw);
  renderRows();
}

function renderRows() {
  const d = state.data, flights = filtered(), best = bestByDate(flights);
  $('f-clear').hidden = !['f-airline', 'f-stops', 'f-hours'].some(f => $(f).value);

  const kiwiBest = new Map(bestByDate(flights.filter(f => f.source === 'kiwi')).map(f => [f.dep, f.price]));
  const skyBest = new Map(bestByDate(flights.filter(f => f.source === 'skyscanner')).map(f => [f.dep, f.price]));
  drawChart($('chart'), d.days.map(x => ({ dep: x.dep, label: `${dayText(x.dep)} – ${dayText(x.ret)}`, short: dayShort(x.dep), kiwi: kiwiBest.get(x.dep), sky: skyBest.get(x.dep) })), euro, pickDate);

  let rows;
  if (state.view === 'all') rows = flights;
  else if (state.view === 'dates') rows = best;
  else rows = [...best].sort((a, b) => a.price - b.price || a.id - b.id).slice(0, TOP);
  rows = sorted(rows);

  const labels = { best: `${Math.min(TOP, best.length) || TOP} najlepších termínov`, dates: `Všetky termíny (${best.length})`, all: `Všetky lety (${flights.length})` };
  document.querySelectorAll('#views button').forEach(b => { b.setAttribute('aria-pressed', String(b.dataset.view === state.view)); b.textContent = labels[b.dataset.view]; });
  const persons = d.params.adults + d.params.children + d.params.infants;
  $('price-note').textContent = (persons > 1 ? 'Ceny sú spolu za všetkých. ' : '') + 'Orientačné ceny z Kiwi bývajú vyššie než na Skyscanneri.';

  $('thead').replaceChildren(...COLUMNS.map(([key, text]) => key
    ? el('th', { 'aria-sort': key === state.sort ? (state.dir > 0 ? 'ascending' : 'descending') : null },
        el('button', { type: 'button', onclick: () => { state.dir = state.sort === key ? -state.dir : 1; state.sort = key; renderRows(); } }, text + (key === state.sort ? (state.dir > 0 ? ' ↑' : ' ↓') : '')))
    : el('th', {}, el('span', {}, text))));
  const body = rows.flatMap(f => state.open === f.id ? [flightRow(f), detailRow(f)] : [flightRow(f)]);
  $('tbody').replaceChildren(...(body.length ? body : [el('tr', {}, el('td', { colspan: COLUMNS.length, class: 'none' },
    d.flights.length ? 'Týmto filtrom nevyhovuje žiadny let.' : ['queued', 'running'].includes(d.status) ? 'Hľadám prvé lety…' : 'Na tejto trase a v tomto období sa nič nenašlo.'))]));

  const rest = best.length - Math.min(TOP, best.length);
  $('more').hidden = state.view === 'all' || (state.view === 'best' && !rest);
  $('more').textContent = state.view === 'best' ? `Zobraziť zvyšných ${dates(rest)}` : 'Zobraziť len 10 najlepších';
}

function badge(f) {
  const job = state.data.verify[f.dep];
  if (job && (job.state === 'queued' || job.state === 'running')) return el('span', { class: 'badge' }, job.message + '…');
  if (f.source === 'skyscanner') return [el('span', { class: 'badge ok' }, f.manual ? '✓ zapísaná ručne' : f.partial ? '✓ overená čiastočne' : '✓ overená'), el('small', {}, ago(f.fetched_at))];
  return [el('span', { class: 'badge' }, 'orientačná'), job && job.state === 'failed' ? el('small', { class: 'badge fail' }, job.message) : el('small', {}, ago(f.fetched_at))];
}

function flightRow(f) {
  const job = state.data.verify[f.dep], working = job && (job.state === 'queued' || job.state === 'running');
  const leg = (min, n, via) => el('td', {}, hours(min), el('small', {}, stopsText(n) + (via ? ` (${via})` : '')));
  const toggle = () => { state.open = state.open === f.id ? null : f.id; renderRows(); };
  return el('tr', { class: 'flight' + (state.open === f.id ? ' open' : ''), 'data-dep': f.dep, tabindex: 0, 'aria-expanded': String(state.open === f.id), onclick: toggle,
    onkeydown: e => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); toggle(); } } },
    el('td', { class: 'price' }, euro(f.price)), el('td', {}, badge(f)),
    el('td', { class: 'go' }, el('button', { type: 'button', disabled: working, title: 'Otvorí Skyscanner a uloží jeho cenu pre tento termín', onclick: e => { e.stopPropagation(); verify(f.dep); } }, f.source === 'skyscanner' ? 'Znova' : 'Overiť')),
    el('td', {}, dayText(f.dep), el('small', {}, f.out_dep ? `${clock(f.out_dep)} ${f.out_from || ''}${f.out_to ? ' → ' + f.out_to : ''}` : '')),
    el('td', {}, dayText(f.ret), el('small', {}, f.in_dep ? `${clock(f.in_dep)} ${f.in_from || ''}${f.in_to ? ' → ' + f.in_to : ''}` : '')),
    el('td', { class: 'wrap' }, f.airlines || '–'), leg(f.out_min, f.out_stops, f.out_via), leg(f.in_min, f.in_stops, f.in_via), el('td', {}, hours(total(f))));
}

function detailRow(f) {
  const d = state.data, day = d.days.find(x => x.dep === f.dep);
  const leg = (title, prefix) => el('div', {}, el('h4', {}, title), f[prefix + 'dep']
    ? [el('p', {}, `${dayText(f[prefix + 'dep'])} ${clock(f[prefix + 'dep'])} ${f[prefix + 'from'] || ''} → ${dayText(f[prefix + 'arr'])} ${clock(f[prefix + 'arr'])} ${f[prefix + 'to'] || ''}`),
       el('p', { class: 'hint' }, `${f[prefix + 'airlines'] || f.airlines}, ${hours(f[prefix + 'min'])}, ${stopsText(f[prefix + 'stops'])}${f[prefix + 'via'] ? ' cez ' + f[prefix + 'via'] : ''}`)]
    : el('p', { class: 'hint' }, 'Pri ručne zapísanej cene podrobnosti nie sú.'));
  const history = el('ul', {}, el('li', { class: 'hint' }, 'Načítavam…'));
  api(`/searches/${d.id}/history/${f.dep}`).then(rows => history.replaceChildren(...rows.slice(-8).reverse().map(h =>
    el('li', {}, `${euro(h.price)} `, el('span', { class: 'hint' }, `${h.source === 'kiwi' ? 'Kiwi' : 'Skyscanner'}, ${new Date(h.at).toLocaleString('sk-SK', { day: 'numeric', month: 'numeric', hour: 'numeric', minute: '2-digit' })}`)))))
    .catch(() => history.replaceChildren(el('li', { class: 'hint' }, 'Vývoj ceny sa nenačítal.')));
  const kiwiUrl = f.source === 'kiwi' ? f.url : (d.flights.find(x => x.dep === f.dep && x.source === 'kiwi') || {}).url;
  const bags = f.source !== 'kiwi' ? null : [f.cabin_bags ? `${f.cabin_bags}× príručná` : null, f.checked_bags ? `${f.checked_bags}× podaná` : null].filter(Boolean).join(', ') || 'iba malá taška pod sedadlo';
  return el('tr', { class: 'detail' }, el('td', { colspan: COLUMNS.length }, el('div', { class: 'detail-grid' },
    leg('Let tam', 'out_'), leg('Let späť', 'in_'),
    el('div', {}, el('h4', {}, 'Vývoj najnižšej ceny termínu'), history),
    el('div', {}, bags ? [el('h4', {}, 'Batožina v cene'), el('p', { style: 'margin-bottom: 10px' }, bags)] : null, el('div', { class: 'links' },
      day.sky_url ? el('a', { class: 'button', href: day.sky_url, target: '_blank', rel: 'noopener' }, 'Otvoriť Skyscanner') : null,
      kiwiUrl ? el('a', { class: 'button', href: kiwiUrl, target: '_blank', rel: 'noopener' }, 'Otvoriť Kiwi') : null)))));
}

/* Kliknutie do grafu otvorí termín v tabuľke. */
function pickDate(dep) {
  const f = bestByDate(filtered()).find(x => x.dep === dep);
  if (!f) return;
  state.open = f.id;
  const visible = [...document.querySelectorAll('#tbody tr.flight')].some(r => r.dataset.dep === dep);
  if (!visible || state.view === 'all') state.view = 'dates';
  renderRows();
  const row = document.querySelector('#tbody tr.open');
  if (row) row.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
}

async function verify(dep) {
  try {
    const res = await api(`/searches/${state.id}/verify/${dep}`, { method: 'POST' });
    if (res.mode === 'window') { refresh(); return; }
    state.manualDep = dep;
    $('manual-link').href = res.url;
    $('manual-price').value = '';
    $('manual-error').hidden = true;
    $('manual').showModal();
  } catch (err) { toast(err.message); }
}
async function saveManual() {
  try {
    await api(`/searches/${state.id}/manual/${state.manualDep}`, { method: 'POST', body: { price: $('manual-price').value === '' ? null : +$('manual-price').value } });
    $('manual').close();
    refresh();
  } catch (err) { $('manual-error').textContent = err.message; $('manual-error').hidden = false; }
}

function askDelete() {
  $('delete-text').textContent = `${state.data.name}: vymažú sa všetky uložené lety aj vývoj cien. Nedá sa to vrátiť.`;
  $('confirm-delete').showModal();
}
async function deleteSearch() {
  await api('/searches/' + state.id, { method: 'DELETE' }).catch(e => toast(e.message));
  $('confirm-delete').close();
  showForm();
}

/* ---------- štart ---------- */
setupPlace('origin'); setupPlace('dest'); buildMonths();
$('form').addEventListener('submit', submitForm);
for (const id of ['date-from', 'date-to', 'nights']) $(id).addEventListener('input', updateForm);
$('date-from').min = $('date-to').min = iso(new Date());
$('new-btn').addEventListener('click', showForm);
$('manual-save').addEventListener('click', saveManual);
$('manual-price').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); saveManual(); } });
$('delete-yes').addEventListener('click', deleteSearch);
$('views').addEventListener('click', e => { if (e.target.dataset.view) { state.view = e.target.dataset.view; renderRows(); } });
$('more').addEventListener('click', () => { state.view = state.view === 'best' ? 'dates' : 'best'; renderRows(); });
for (const id of ['f-airline', 'f-stops', 'f-hours', 'f-jaw']) $(id).addEventListener('change', renderRows);
$('f-clear').addEventListener('click', () => { for (const id of ['f-airline', 'f-stops', 'f-hours']) $(id).value = ''; renderRows(); });
let resizeTimer;
addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => state.data && renderRows(), 150); });
api('/searches').then(rows => rows.length ? openSearch(rows[0].id) : showForm()).catch(showForm);
