/* Grafy: čiara podľa dní, kalendár cien a vodorovné stĺpce. */
const svgEl = (tag, attrs, text) => {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const k in attrs) node.setAttribute(k, attrs[k]);
  if (text != null) node.textContent = text;
  return node;
};
function ticks(min, max, count = 4) {
  const raw = (max - min) / count || 1, pow = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map(m => m * pow).find(s => s >= raw), out = [];
  for (let v = Math.floor(min / step) * step; ; v += step) { out.push(v); if (v >= max) break; }
  return out;
}
const emptyPlot = box => box.replaceChildren(el('p', { class: 'none' }, t('no_prices')));

/* Bublina s údajmi. rows: [hodnota, popis, farba] */
function makeTip(box) {
  const tip = el('div', { class: 'tip', hidden: true });
  box.append(tip);
  return {
    show(x, y, title, rows) {
      tip.replaceChildren(el('div', {}, title), ...rows.map(([value, name, color]) => el('div', {}, color ? el('i', { style: `background: var(${color})` }) : null, el('b', {}, value), name || '')));
      tip.hidden = false;
      tip.style.left = Math.max(0, x + 14 + tip.offsetWidth > box.clientWidth ? x - 14 - tip.offsetWidth : x + 14) + 'px';
      tip.style.top = Math.max(0, Math.min(y, box.clientHeight - tip.offsetHeight)) + 'px';
    },
    hide() { tip.hidden = true; },
  };
}

/* series: [{ key, name, color, skyColor, kiwi: Map(deň -> cena), sky: Map }], jedna čiara pre každé miesto odletu.
   focus = zvýraznené miesto, ostatné zoslabnú. */
const priceAt = (s, dep) => s.sky.get(dep) ?? s.kiwi.get(dep);  // overená cena má prednosť
const dimmed = (s, focus) => focus != null && s.key !== focus;
function drawLine(box, points, series, focus, onPick) {
  const values = series.flatMap(s => [...s.kiwi.values(), ...s.sky.values()]);
  if (!values.length) return emptyPlot(box);
  box.replaceChildren();
  const W = box.clientWidth, H = box.clientHeight, L = 58, R = 14, T = 22, B = 26;
  const scale = ticks(Math.min(...values), Math.max(...values)), lo = scale[0], hi = scale[scale.length - 1];
  const x = i => points.length === 1 ? (L + W - R) / 2 : L + i * (W - L - R) / (points.length - 1);
  const y = v => H - B - (v - lo) / (hi - lo || 1) * (H - T - B);
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, tabindex: 0, role: 'img', 'aria-label': t('g_line_aria') });
  for (const v of scale) svg.append(svgEl('line', { x1: L, x2: W - R, y1: y(v), y2: y(v), class: v === lo ? 'axis' : 'grid' }), svgEl('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, euro(v)));
  const every = Math.max(1, Math.ceil(points.length / Math.max(2, Math.floor((W - L - R) / 76))));
  points.forEach((p, i) => { if (i % every === 0 && (i === 0 || W - R - x(i) > 14)) svg.append(svgEl('text', { x: x(i), y: H - 7, 'text-anchor': i === 0 ? 'start' : 'middle' }, p.short)); });

  const labels = [];
  for (const s of [...series].sort((a, b) => dimmed(b, focus) - dimmed(a, focus))) {  // zvýraznené ide navrch
    const group = svgEl('g', { class: dimmed(s, focus) ? 'dim' : '', style: `--c: var(${s.color}); --s: var(${s.skyColor})` });
    svg.append(group);
    let path = '', pen = false;
    points.forEach((p, i) => {
      const v = s.kiwi.get(p.dep);
      if (v == null) { pen = false; return; }
      if (!pen && (!points[i + 1] || !s.kiwi.has(points[i + 1].dep))) group.append(svgEl('circle', { cx: x(i), cy: y(v), r: 4, class: 'kiwi' }));
      path += `${pen ? 'L' : 'M'}${x(i)},${y(v)}`;
      pen = true;
    });
    group.append(svgEl('path', { d: path, class: 'line' }));
    points.forEach((p, i) => { if (s.sky.has(p.dep)) group.append(svgEl('circle', { cx: x(i), cy: y(s.sky.get(p.dep)), r: 5, class: 'sky ring' })); });

    // Popis dostane len najlacnejší deň každej čiary, a to iba ak sa popisy neprekryjú.
    const priced = points.map((p, i) => [priceAt(s, p.dep), i]).filter(p => p[0] != null).sort((a, b) => a[0] - b[0])[0];
    if (!priced || dimmed(s, focus)) continue;
    const [low, best] = priced, bx = x(best), by = y(low), under = by + 18 > H - B - 2, right = bx < W - R - 70;
    if (!s.sky.has(points[best].dep)) group.append(svgEl('circle', { cx: bx, cy: by, r: 5, class: 'kiwi ring' }));
    const at = under ? { x: bx + (right ? 10 : -10), y: by + 4, 'text-anchor': right ? 'start' : 'end' } : { x: Math.min(Math.max(bx, L + 24), W - R - 24), y: by + 19, 'text-anchor': 'middle' };
    if (labels.some(l => Math.abs(l.x - at.x) < 64 && Math.abs(l.y - at.y) < 16)) continue;
    labels.push(at);
    svg.append(svgEl('text', { class: 'strong', ...at }, euro(low)));
  }

  const hair = svgEl('line', { y1: T - 8, y2: H - B, class: 'hair', visibility: 'hidden' });
  svg.append(hair);
  box.append(svg);
  const tip = makeTip(box);
  let at = -1;
  const show = i => {
    at = Math.min(Math.max(i, 0), points.length - 1);
    const p = points[at];
    hair.setAttribute('x1', x(at)); hair.setAttribute('x2', x(at)); hair.setAttribute('visibility', 'visible');
    const rows = series.flatMap(s => {
      const sky = s.sky.get(p.dep), kiwi = s.kiwi.get(p.dep), many = series.length > 1;
      if (many && sky == null && kiwi == null) return [[t('no_flight'), s.name, s.color]];
      return [sky != null ? [euro(sky), many ? `${s.name}, Skyscanner` : t('l_sky'), s.skyColor] : null, kiwi != null ? [euro(kiwi), many ? s.name : t('l_kiwi'), s.color] : null].filter(Boolean);
    });
    tip.show(x(at), 0, p.label, rows.length ? rows : [[t('no_flight')]]);
  };
  const hide = () => { tip.hide(); hair.setAttribute('visibility', 'hidden'); };
  svg.addEventListener('pointermove', e => show(points.length === 1 ? 0 : Math.round((e.clientX - svg.getBoundingClientRect().left - L) / ((W - L - R) / (points.length - 1)))));
  svg.addEventListener('pointerleave', hide);
  svg.addEventListener('blur', hide);
  svg.addEventListener('click', () => at >= 0 && onPick(points[at].dep));
  svg.addEventListener('keydown', e => {
    if (e.key === 'ArrowRight') show(at + 1);
    else if (e.key === 'ArrowLeft') show(at < 0 ? points.length - 1 : at - 1);
    else if (e.key === 'Enter' && at >= 0) onPick(points[at].dep);
    else return;
    e.preventDefault();
  });
}

/* Deň má cenu zvýrazneného miesta odletu, bez zvýraznenia najnižšiu zo všetkých. Bodka ukazuje, z ktorého miesta je. */
function drawHeat(box, points, series, focus, onPick) {
  const many = series.length > 1, shown = series.filter(s => !dimmed(s, focus));
  const cheapest = dep => shown.map(s => [priceAt(s, dep), s]).filter(p => p[0] != null).sort((a, b) => a[0] - b[0])[0] || [null];
  const cells = points.map(p => { const [price, from] = cheapest(p.dep); return { ...p, price, from }; });
  const prices = cells.map(p => p.price).filter(v => v != null);
  if (!prices.length) return emptyPlot(box);
  const lo = Math.min(...prices), limits = priceLimits(prices), months = new Map();
  for (const p of cells) { const m = p.dep.slice(0, 7); months.has(m) ? months.get(m).push(p) : months.set(m, [p]); }
  const color = v => v <= limits[0] ? 'c1' : v <= limits[1] ? 'c2' : 'c3';  // rovnaké farby ako v kalendári, kde sa vyberá obdobie
  const text = p => many ? [p.label, ...series.map(s => { const v = priceAt(s, p.dep); return `${s.name}: ${v == null ? t('no_flight') : euro(v)}`; })].join('\n') : `${p.label}: ${p.price == null ? t('no_flight') : euro(p.price)}`;
  box.replaceChildren(...[...months].map(([m, list]) => el('div', { class: 'heat-month' }, el('h4', {}, `${monthName(m + '-01')} ${m.slice(0, 4)}`),
    el('div', { class: 'heat-days' }, [...Array(7)].map((_, i) => el('i', {}, new Date(2024, 0, i + 1).toLocaleDateString(LOCALE(), { weekday: 'short' }).slice(0, 2))),
      list.map(p => el('button', { type: 'button', disabled: p.price == null, class: p.price == null ? 'empty' : color(p.price) + (p.price === lo ? ' lowest' : ''), title: text(p), 'aria-label': text(p),
        style: `grid-column: ${(parseDay(p.dep).getDay() + 6) % 7 + 1}`, onclick: () => onPick(p.dep) },
        el('small', {}, String(+p.dep.slice(8)), many && p.from ? el('i', { class: 'from', style: `background: var(${p.from.color})` }) : null), p.price == null ? '–' : Math.round(p.price).toLocaleString(LOCALE())))))));
}

/* rows: [{ label, values: [[miesto odletu, cena]] }] */
function drawBars(box, rows, series, focus) {
  const all = rows.flatMap(r => r.values.map(v => v[1]));
  if (!all.length) return emptyPlot(box);
  const max = Math.max(...all), low = Math.min(...rows.flatMap(r => r.values.filter(([s]) => !dimmed(s, focus)).map(v => v[1])));
  box.replaceChildren(...rows.map(r => el('div', { class: 'hbar' + (series.length > 1 ? ' many' : '') }, el('span', { title: r.label }, r.label), el('div', { class: 'group' }, r.values.map(([s, value]) =>
    el('div', { class: dimmed(s, focus) ? 'dim' : null, title: series.length > 1 ? `${s.name}: ${euro(value)}` : null }, el('i', { style: `width: ${100 * value / max}%; background: var(${s.color})` })))),
    el('div', { class: 'group' }, r.values.map(([s, value]) => el('b', { class: [value === low ? 'low' : '', dimmed(s, focus) ? 'dim' : ''].join(' ') }, euro(value)))))));
}
