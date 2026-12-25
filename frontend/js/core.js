/* Spoločné pomôcky: prvky stránky, volanie servera, formátovanie. */
const $ = id => document.getElementById(id);

function el(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'class') node.className = v;
    else node.setAttribute(k, v === true ? '' : v);
  }
  node.append(...children.flat(3).filter(c => c != null && c !== false));
  return node;
}

/* Klik do zoznamu ani ťahanie jeho posuvníka neberie poľu kurzor, inak by sa zoznam hneď zavrel. */
const keepFocus = list => list.addEventListener('mousedown', e => e.preventDefault());

/* Nakreslí zoznam znova. Čo bolo označené klávesnicou, ostane označené, inak by sa pri každej novej cene vrátila na začiatok stránky.
   Lety sa spoznajú podľa data-id, tlačidlá v rade podľa poradia. */
function swap(box, items) {
  const now = document.activeElement, at = [...box.children].findIndex(x => x.contains(now)), old = box.children[at], parts = x => [...x.querySelectorAll('button, a[href]')], part = old ? parts(old).indexOf(now) : -1;
  box.replaceChildren(...items);
  if (!old) return;
  const same = old.dataset.id ? items.find(x => x.dataset.id === old.dataset.id) : items[at], again = same && (part < 0 ? same : parts(same)[part]);
  if (again) again.focus({ preventScroll: true });
}

/* Skupina tlačidiel, z ktorých je zvolené jedno (alebo viac, ak je value množina). */
function choices(box, options, value, onPick) {
  swap(box, options.map(([key, label]) => el('button', { type: 'button', 'aria-pressed': String(value instanceof Set ? value.has(key) : value === key), onclick: () => onPick(key) }, label)));
}

async function api(path, options = {}) {
  let res, data;
  try {
    res = await fetch('/api' + path, {
      method: options.method || 'GET',
      headers: { 'X-Letenky': SETTINGS.key, ...(options.body ? { 'Content-Type': 'application/json' } : {}) },
      body: options.body ? JSON.stringify(options.body) : undefined,
    });
    data = await res.json();
  } catch (e) { throw new Error(t('e_offline')); }
  if (!res.ok) throw new Error(errorText(data.error || 'bad_request', data.args));
  return data;
}

/* Krátke hlásenie. Keď dostane aj názov a action, je v ňom tlačidlo. */
function toast(text, wait = 6000, label, action) {
  $('toast').replaceChildren(text, ...(action ? [el('button', { type: 'button', onclick: action }, label)] : []));
  $('toast').hidden = false;
  raiseToast();
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { $('toast').hidden = true; }, wait);
}
$('toast').addEventListener('click', () => { $('toast').hidden = true; });
/* Otvorené okno zakryje celú stránku, hlásenie sa preto kreslí v ňom. V index.html sú okná v poradí, v akom sa otvárajú nad sebou. */
function raiseToast() {
  const top = [...document.querySelectorAll('dialog[open]')].pop() || document.body;
  if ($('toast').parentElement !== top) top.append($('toast'));
}
for (const change of ['toggle', 'close']) document.addEventListener(change, raiseToast, true);

/* Lietadlo letí po trase, poloha ukazuje, koľko je hotové. */
function flyScene(from, to, share) {
  return [el('b', {}, from), el('div', { class: 'fly-track' }, el('i', { style: `width: ${100 * share}%` }),
    el('span', { class: 'plane', style: `left: ${100 * share}%` }, icon('plane'))), el('b', {}, to)];
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', '#i-' + name); svg.append(use); svg.setAttribute('aria-hidden', 'true');
  return svg;
}
const pad = n => String(n).padStart(2, '0');
const iso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseDay = s => new Date(s.slice(0, 10) + 'T12:00');
const addDays = (s, n) => { const d = parseDay(s); d.setDate(d.getDate() + n); return iso(d); };
const daysBetween = (a, b) => Math.round((parseDay(b) - parseDay(a)) / 864e5);
const dateText = (s, opts) => parseDay(s).toLocaleDateString(LOCALE(), opts);
const monthStyle = () => /^(sk|cs|sl|hr|ca|ko|lv|uk)/.test(LOCALE()) ? 'numeric' : 'short';
const dayText = s => dateText(s, { weekday: 'short', day: 'numeric', month: monthStyle() });
const dayShort = s => dateText(s, { day: 'numeric', month: monthStyle() });
const dayFull = s => dateText(s, { day: 'numeric', month: monthStyle(), year: 'numeric' });
const monthName = s => { const m = dateText(s, { month: 'long' }); return m[0].toUpperCase() + m.slice(1); };
const clock = s => s ? (monthStyle() === 'short' ? s.slice(11, 16) : s.slice(11, 16).replace(/^0/, '')) : '';
const hours = m => m == null ? '–' : [m >= 60 || !m ? `${Math.floor(m / 60)} h` : '', m % 60 ? `${m % 60} min` : ''].filter(Boolean).join(' ');
const stopsText = n => n == null ? '–' : n === 0 ? t('direct') : t('n_stops', n);
const originText = p => [p.origin, ...(p.nearby || [])].map(o => o.label).join(', ');
const searchName = p => `${originText(p)} – ${p.dest.label}`;
const placeCode = p => p.type === 'airport' ? p.kiwi : p.label;
/* Skratky dní od pondelka, najmenej s least písmenami. Skráti sa iba tak, aby bol každý deň iný: vietnamsky by dve písmená boli šesťkrát „Th“. */
function weekdays(least) {
  const names = style => [...Array(7)].map((_, i) => new Date(2024, 0, i + 1).toLocaleDateString(LOCALE(), { weekday: style })), full = names('short');
  const letters = new Intl.Segmenter(LOCALE()), cut = n => full.map(name => [...letters.segment(name)].slice(0, n).map(s => s.segment).join('').replace(/[.\s]+$/, ''));
  return [cut(least), cut(3), names('narrow')].find(list => new Set(list).size === 7) || full;
}
const daysList = days => { const names = weekdays(3); return days.map(d => names[d]).join(', '); };
const persons = p => p.adults + p.children + p.infants;

function duration(seconds) {
  if (seconds < 60) return t('under_minute');
  return t('about_min', (Math.round(seconds / 30) / 2).toLocaleString(LOCALE()));
}
/* „20 s“ alebo „1,5 min“ podľa zvoleného jazyka. Sekundy idú po piatich, aby číslo neposkakovalo. */
function shortTime(seconds) {
  const minutes = seconds > 75, time = minutes ? Math.round(seconds / 30) / 2 : Math.max(5, Math.ceil(seconds / 5) * 5);
  return new Intl.NumberFormat(LOCALE(), { style: 'unit', unit: minutes ? 'minute' : 'second', unitDisplay: 'short' }).format(time);
}
function ago(at) {
  const min = Math.max(0, Math.round((Date.now() - new Date(at)) / 60000));
  if (min < 1) return t('now');
  const before = (n, unit, style) => new Intl.RelativeTimeFormat(LOCALE(), { style }).format(-n, unit);
  return min < 60 ? before(min, 'minute', 'short') : min < 48 * 60 ? before(Math.round(min / 60), 'hour', 'short') : before(Math.round(min / 1440), 'day', 'long');
}

/* Logá aeroliniek sú z verejného servera Kiwi. Ktorú nepoznáme, dostane iniciálky. */
const AIRLINE_CODES = {
  'Aegean Airlines': 'A3', 'Aer Lingus': 'EI', 'airBaltic': 'BT', 'Air Baltic': 'BT', 'Air Canada': 'AC', 'Air China': 'CA', 'Air Europa': 'UX', 'Air France': 'AF', 'Air India': 'AI',
  'All Nippon Airways': 'NH', 'ANA (All Nippon Airways)': 'NH', 'American Airlines': 'AA', 'Asiana Airlines': 'OZ', 'Austrian Airlines': 'OS', 'British Airways': 'BA', 'Brussels Airlines': 'SN',
  'Cathay Pacific': 'CX', 'China Airlines': 'CI', 'China Eastern Airlines': 'MU', 'China Eastern': 'MU', 'China Southern Airlines': 'CZ', 'China Southern': 'CZ', 'Condor': 'DE', 'Delta Air Lines': 'DL', 'Delta': 'DL', 'easyJet': 'U2',
  'Emirates': 'EK', 'Ethiopian Airlines': 'ET', 'Etihad Airways': 'EY', 'Eurowings': 'EW', 'EVA Air': 'BR', 'Finnair': 'AY', 'flydubai': 'FZ', 'Hainan Airlines': 'HU', 'Hong Kong Airlines': 'HX', 'Iberia': 'IB', 'IndiGo': '6E',
  'ITA Airways': 'AZ', 'Japan Airlines': 'JL', 'KLM Royal Dutch Airlines': 'KL', 'KLM': 'KL', 'Korean Air': 'KE', 'LOT Polish Airlines': 'LO', 'LOT': 'LO', 'Lufthansa': 'LH', 'Malaysia Airlines': 'MH', 'Norwegian': 'DY', 'Oman Air': 'WY', 'Peach': 'MM', 'Pegasus': 'PC', 'Pegasus Airlines': 'PC',
  'Qantas': 'QF', 'Qatar Airways': 'QR', 'Ryanair': 'FR', 'SAS': 'SK', 'Scandinavian Airlines': 'SK', 'Saudia': 'SV', 'Scoot': 'TR', 'Shenzhen Airlines': 'ZH', 'Sichuan Airlines': '3U', 'Singapore Airlines': 'SQ', 'STARLUX Airlines': 'JX', 'Starlux Airlines': 'JX',
  'Swiss International Air Lines': 'LX', 'SWISS': 'LX', 'TAP Air Portugal': 'TP', 'TAP Portugal': 'TP', 'Thai Airways': 'TG', 'THAI': 'TG', 'Turkish Airlines': 'TK', 'United Airlines': 'UA', 'United': 'UA', 'Vietnam Airlines': 'VN', 'Virgin Atlantic': 'VS', 'Volotea': 'V7', 'Vueling': 'VY', 'Vueling Airlines': 'VY', 'Wizz Air': 'W6', 'Wizz Air Malta': 'W6', 'Wizz Air UK': 'W6', 'Wizz Air Abu Dhabi': 'W6', 'Buzz': 'FR', 'Malta Air': 'FR', 'Lauda Europe': 'FR', 'Ryanair UK': 'FR', 'easyJet Europe': 'U2', 'easyJet Switzerland': 'U2', 'Eurowings Europe': 'EW', 'Pobeda': 'DP', 'AJet': 'VF', 'Transavia': 'HV', 'Transavia France': 'TO', 'Air Arabia': 'G9', 'Air Serbia': 'JU', 'Icelandair': 'FI', 'PLAY': 'OG', 'SunExpress': 'XQ', 'Smartwings': 'QS', 'Croatia Airlines': 'OU', 'Royal Jordanian': 'RJ', 'Egyptair': 'MS', 'Royal Air Maroc': 'AT', 'Jetstar': 'JQ', 'AirAsia': 'AK', 'AirAsia X': 'D7', 'Batik Air Malaysia': 'OD', 'VietJet Air': 'VJ', 'JetBlue': 'B6', 'Air New Zealand': 'NZ', 'Virgin Australia': 'VA', 'XiamenAir': 'MF', 'ZIPAIR': 'ZG',
};
/* Kiwi a Skyscanner píšu tú istú aerolinku rôzne, v appke má jeden názov (prvý v zozname vyššie). */
const AIRLINE_NAMES = {};
for (const [name, code] of Object.entries(AIRLINE_CODES)) AIRLINE_NAMES[code] = AIRLINE_NAMES[code] || name;
const oneName = list => list && [...new Set(list.split(', ').map(n => AIRLINE_NAMES[AIRLINE_CODES[n]] || n))].join(', ');
function airlineLogo(names) {
  const name = (names || '').split(', ')[0];
  const initials = () => el('span', { class: 'mono', 'aria-hidden': 'true' }, name.split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase() || '–');
  const code = AIRLINE_CODES[name];
  const box = el('span', { class: 'airline-logo' }, code ? el('img', { src: `https://images.kiwi.com/airlines/64/${code}.png`, alt: '', loading: 'lazy', width: 32, height: 32, onerror: () => box.replaceChildren(initials()) }) : initials());
  return box;
}

/* Naposledy otvorené hľadanie, miesto odletu a mesto patria človeku, nie počítaču. Keď sa prihlási niekto iný, začína bez nich. */
const PERSON = SETTINGS.account.user ? SETTINGS.account.user.id : '';
if ((localStorage.getItem('person') ?? PERSON) !== PERSON) for (const key of ['last', 'origin', 'home']) localStorage.removeItem(key);
localStorage.setItem('person', PERSON);
