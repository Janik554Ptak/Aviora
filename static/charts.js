/* Grafy: čiara podľa dní, kalendár cien, vodorovné stĺpce a body cena/dĺžka cesty. */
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

function drawLine(box, points, onPick) {
  const values = points.flatMap(p => [p.kiwi, p.sky]).filter(v => v != null);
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

  let path = '', pen = false;
  points.forEach((p, i) => {
    if (p.kiwi == null) { pen = false; return; }
    if (!pen && (points[i + 1] || {}).kiwi == null) svg.append(svgEl('circle', { cx: x(i), cy: y(p.kiwi), r: 4, class: 'kiwi' }));
    path += `${pen ? 'L' : 'M'}${x(i)},${y(p.kiwi)}`;
    pen = true;
  });
  svg.append(svgEl('path', { d: path, class: 'line' }));
  points.forEach((p, i) => { if (p.sky != null) svg.append(svgEl('circle', { cx: x(i), cy: y(p.sky), r: 5, class: 'sky ring' })); });

  // Popis dostane len najlacnejší deň.
  const priced = points.map((p, i) => [p.price, i]).filter(p => p[0] != null).sort((a, b) => a[0] - b[0])[0];
  const [low, best] = priced, bx = x(best), by = y(low), under = by + 18 > H - B - 2, right = bx < W - R - 70;
  if (points[best].sky == null) svg.append(svgEl('circle', { cx: bx, cy: by, r: 5, class: 'kiwi ring' }));
  svg.append(svgEl('text', under ? { class: 'strong', x: bx + (right ? 10 : -10), y: by + 4, 'text-anchor': right ? 'start' : 'end' } : { class: 'strong', x: Math.min(Math.max(bx, L + 24), W - R - 24), y: by + 19, 'text-anchor': 'middle' }, euro(low)));

  const hair = svgEl('line', { y1: T - 8, y2: H - B, class: 'hair', visibility: 'hidden' });
  svg.append(hair);
  box.append(svg);
  const tip = makeTip(box);
  let at = -1;
  const show = i => {
    at = Math.min(Math.max(i, 0), points.length - 1);
    const p = points[at];
    hair.setAttribute('x1', x(at)); hair.setAttribute('x2', x(at)); hair.setAttribute('visibility', 'visible');
    const rows = [p.sky != null ? [euro(p.sky), t('l_sky'), '--sky'] : null, p.kiwi != null ? [euro(p.kiwi), t('l_kiwi'), '--kiwi'] : null].filter(Boolean);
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

function drawHeat(box, points, onPick) {
  const prices = points.map(p => p.price).filter(v => v != null);
  if (!prices.length) return emptyPlot(box);
  const lo = Math.min(...prices), hi = Math.max(...prices), months = new Map();
  for (const p of points) { const m = p.dep.slice(0, 7); months.has(m) ? months.get(m).push(p) : months.set(m, [p]); }
  const step = v => 5 - Math.min(4, Math.floor(5 * (v - lo) / (hi - lo || 1)));  // 5 = najlacnejšie
  box.replaceChildren(...[...months].map(([m, list]) => el('div', { class: 'heat-month' }, el('h4', {}, `${monthName(m + '-01')} ${m.slice(0, 4)}`),
    el('div', { class: 'heat-days' }, [...Array(7)].map((_, i) => el('i', {}, new Date(2024, 0, i + 1).toLocaleDateString(LOCALE(), { weekday: 'short' }).slice(0, 2))),
      list.map((p, i) => el('button', { type: 'button', disabled: p.price == null, class: p.price == null ? 'h0' : 'h' + step(p.price) + (p.price === lo ? ' lowest' : ''), title: `${p.label}: ${p.price == null ? t('no_flight') : euro(p.price)}`,
        'aria-label': `${p.label}: ${p.price == null ? t('no_flight') : euro(p.price)}`, style: i === 0 ? `grid-column: ${(parseDay(p.dep).getDay() + 6) % 7 + 1}` : null, onclick: () => onPick(p.dep) },
        el('small', {}, String(+p.dep.slice(8))), p.price == null ? '–' : Math.round(p.price).toLocaleString(LOCALE())))))));
}

function drawBars(box, rows) {
  if (!rows.length) return emptyPlot(box);
  const max = Math.max(...rows.map(r => r.value)), low = Math.min(...rows.map(r => r.value));
  box.replaceChildren(...rows.map(r => el('div', { class: 'hbar' }, el('span', {}, r.label), el('div', {}, el('i', { style: `width: ${100 * r.value / max}%` })), el('b', { class: r.value === low ? 'low' : null }, euro(r.value)))));
}

function drawScatter(box, flights, onPick) {
  if (!flights.length) return emptyPlot(box);
  box.replaceChildren();
  const W = box.clientWidth, H = box.clientHeight, L = 58, R = 20, T = 14, B = 42;
  const xs = flights.map(f => total(f) / 60), ys = flights.map(f => f.price);
  const sx = ticks(Math.min(...xs), Math.max(...xs), 6), sy = ticks(Math.min(...ys), Math.max(...ys));
  const x = v => L + (v - sx[0]) / (sx[sx.length - 1] - sx[0] || 1) * (W - L - R), y = v => H - B - (v - sy[0]) / (sy[sy.length - 1] - sy[0] || 1) * (H - T - B);
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `${t('g_scatter')}. ${t('g_scatter_sub')}` });
  for (const v of sy) svg.append(svgEl('line', { x1: L, x2: W - R, y1: y(v), y2: y(v), class: v === sy[0] ? 'axis' : 'grid' }), svgEl('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, euro(v)));
  for (const v of sx) svg.append(svgEl('text', { x: x(v), y: H - B + 18, 'text-anchor': 'middle' }, `${v} h`));
  svg.append(svgEl('text', { x: W - R, y: H - 4, 'text-anchor': 'end' }, t('g_x')));
  const dots = [...flights].sort((a, b) => (a.source === 'skyscanner') - (b.source === 'skyscanner')).map(f => ({ f, x: x(total(f) / 60), y: y(f.price) }));
  for (const d of dots) svg.append(svgEl('circle', { cx: d.x, cy: d.y, r: 4.5, class: (d.f.source === 'skyscanner' ? 'sky' : 'kiwi') + ' ring thin' }));
  const mark = svgEl('circle', { r: 8, class: 'mark', visibility: 'hidden' });
  svg.append(mark);
  box.append(svg);
  const tip = makeTip(box);
  let near = null;
  svg.addEventListener('pointermove', e => {
    const r = svg.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top, far = d => (d.x - px) ** 2 + (d.y - py) ** 2;
    near = dots.reduce((a, b) => far(b) <= far(a) ? b : a);
    if (far(near) > 900) near = null;
    mark.setAttribute('visibility', near ? 'visible' : 'hidden');
    svg.style.cursor = near ? 'pointer' : 'default';
    if (!near) { tip.hide(); return; }
    mark.setAttribute('cx', near.x); mark.setAttribute('cy', near.y);
    tip.show(near.x, near.y - 30, `${dayText(near.f.dep)} – ${dayText(near.f.ret)}`, [[euro(near.f.price), near.f.airlines, near.f.source === 'skyscanner' ? '--sky' : '--kiwi'], [hours(total(near.f)), t('g_x')]]);
  });
  svg.addEventListener('pointerleave', () => { near = null; tip.hide(); mark.setAttribute('visibility', 'hidden'); });
  svg.addEventListener('click', () => near && onPick(near.f.dep, near.f));
}
