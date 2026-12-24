/* Ceny v zvolenej mene. Appka ich má v eurách, tu sa prepočítajú kurzom zo servera (currencies/rates.py). */
const rate = () => SETTINGS.currency === 'EUR' ? 1 : SETTINGS.rates.rates[SETTINGS.currency];
const moneyFormat = () => new Intl.NumberFormat(LOCALE(), { style: 'currency', currency: SETTINGS.currency, currencyDisplay: 'narrowSymbol', minimumFractionDigits: 0, maximumFractionDigits: 0 });
const money = euros => moneyFormat().format(Math.round(euros * rate()));
/* Cena na osobu v zátvorke za sumou. Pri jednom cestujúcom nič nepridá, s deťmi je to priemer. */
const eachText = (euros, who) => persons(who) < 2 ? '' : ` (${t(who.children || who.infants ? 'each_avg' : 'each', money(euros / persons(who)))})`;
const withEach = (euros, who) => money(euros) + eachText(euros, who);
const eachPart = (euros, who) => persons(who) < 2 ? null : el('small', { class: 'each' }, eachText(euros, who));
const currencySign = () => moneyFormat().formatToParts(0).find(p => p.type === 'currency').value;

/* Cena do malého miesta. Veľké sumy sa skrátia: 231k ¥, 12,6M Rp. */
function moneyShort(euros) {
  const value = Math.round(euros * rate());
  if (value < 1e5) return money(euros);
  const short = value < 1e6 ? Math.round(value / 1e3) + 'k' : (value / 1e6).toLocaleString(LOCALE(), { maximumFractionDigits: 1 }) + 'M';
  let done = false;
  return moneyFormat().formatToParts(0).map(p => p.type !== 'integer' ? p.value : done ? '' : (done = true, short)).join('');
}

/* Okrúhle hodnoty na osi grafu, okrúhle majú byť v zobrazenej mene. */
const moneyTicks = (values, count) => ticks(Math.min(...values) * rate(), Math.max(...values) * rate(), count).map(v => v / rate());
/* Miesto pre popisy osi, dlhšie sumy (15 590 Kč) ho potrebujú viac. */
const axisWidth = scale => Math.max(58, 14 + 7 * Math.max(...scale.map(v => moneyShort(v).length)));
