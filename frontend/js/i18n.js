/* Texty appky v zvolenom jazyku. Samotné vety sú v priečinku languages, každý jazyk v jednom súbore. */
const SETTINGS = JSON.parse(document.getElementById('settings-data').textContent);
let TEXT, wordRules, wordForms;
const LOCALE = () => TEXT.locale;

function useTexts(data) {
  TEXT = data;
  wordRules = new Intl.PluralRules(TEXT.locale);
  // Tvary slova, ktoré jazyk pri celých číslach používa: v slovenčine 1 noc, 2 noci, 5 nocí.
  const used = new Set([...Array(200).keys()].map(n => wordRules.select(n)));
  wordForms = ['zero', 'one', 'two', 'few', 'many', 'other'].filter(f => used.has(f));
}
useTexts(JSON.parse(document.getElementById('text-data').textContent));

/* {0} je údaj, {0:noc|noci|nocí} číslo so správnym tvarom slova, {0;je|sú} iba tvar slova. */
function t(key, ...args) {
  return (TEXT[key] ?? key).replace(/\{(\d)(?:([:;])([^}]*))?\}(\.?)/g, (_, i, kind, words, dot) => {
    const value = args[i], shown = typeof value === 'number' ? value.toLocaleString(LOCALE()) : value ?? '';
    if (!kind) return shown + (String(shown).endsWith('.') ? '' : dot);  // „5 Min.“ na konci vety už bodku má
    const word = words.split('|')[wordForms.indexOf(wordRules.select(+value))];
    return (kind === ':' ? `${shown} ${word}` : word) + dot;
  });
}
/* Názov uprostred vety. V nemčine sa podstatné mená píšu s veľkým písmenom všade. */
const lower = text => LOCALE().startsWith('de') ? text : text.toLocaleLowerCase(LOCALE());

/* Chyba zo servera: kód a prípadné údaje. Neznámy text (starší záznam) sa ukáže tak, ako je. */
function errorText(code, args = []) {
  let [key, ...rest] = String(code).split('|');
  rest = [...rest, ...args];
  if (key === 'range') key = rest.shift().startsWith('nights') ? 'range_nights' : 'range_people';
  if (key === 'too_short' && !+rest[0]) key = 'no_day';
  return TEXT['e_' + key] ? t('e_' + key, ...rest) : String(code);
}
function translatePage() {
  document.documentElement.lang = SETTINGS.lang;
  document.querySelectorAll('[data-t]').forEach(n => { n.textContent = t(n.dataset.t); });
  document.querySelectorAll('[data-t-label]').forEach(n => { n.setAttribute('aria-label', t(n.dataset.tLabel)); n.title = t(n.dataset.tLabel); });
  document.querySelectorAll('[data-t-ph]').forEach(n => { n.placeholder = t(n.dataset.tPh); });
}
