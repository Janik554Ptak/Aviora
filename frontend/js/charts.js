/* Grafy: čiara podľa dní, kalendár cien, body, cesty v čase a vodorovné stĺpce. */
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
const full = euros => withEach(euros, state.data.params);  // do bubliny sa zmestí aj cena na osobu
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
function drawLine(box, points, series, focus, usual, onPick) {
  const values = series.flatMap(s => [...s.kiwi.values(), ...s.sky.values()]);
  if (!values.length) return emptyPlot(box);
  box.replaceChildren();
  const W = box.clientWidth, H = box.clientHeight, R = 14, T = 22, B = 26;
  const scale = moneyTicks(values), L = axisWidth(scale), lo = scale[0], hi = scale[scale.length - 1];
  const x = i => points.length === 1 ? (L + W - R) / 2 : L + i * (W - L - R) / (points.length - 1);
  const y = v => H - B - (v - lo) / (hi - lo || 1) * (H - T - B);
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, tabindex: 0, role: 'img', 'aria-label': t('g_line_aria') });
  for (const v of scale) svg.append(svgEl('line', { x1: L, x2: W - R, y1: y(v), y2: y(v), class: v === lo ? 'axis' : 'grid' }), svgEl('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, moneyShort(v)));
  if (usual) svg.append(svgEl('rect', { x: L, y: y(usual[1]), width: W - R - L, height: Math.max(2, y(usual[0]) - y(usual[1])), class: 'band' }));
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
    svg.append(svgEl('text', { class: 'strong', ...at }, money(low)));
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
      return [sky != null ? [full(sky), many ? `${s.name}, Skyscanner` : t('l_sky'), s.skyColor] : null, kiwi != null ? [full(kiwi), many ? s.name : t('l_kiwi'), s.color] : null].filter(Boolean);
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

/* Každý bod je let: vpravo dlhšia cesta, hore vyššia cena. Zvýraznené sú tie, ktoré žiadny iný neprekoná oboma naraz.
   points: [{ price, time (v minútach), color, title, rows (riadky bubliny) }], axis je popis vodorovnej osi. */
function drawScatter(box, points, axis, onPick) {
  if (!points.length) return emptyPlot(box);
  box.replaceChildren();
  const W = box.clientWidth, H = box.clientHeight, R = 20, T = 14, B = 42, prices = points.map(p => p.price), times = points.map(p => p.time / 60);
  const rows = moneyTicks(prices), cols = ticks(Math.min(...times), Math.max(...times), Math.max(3, Math.floor(W / 130))), L = axisWidth(rows);
  const x = v => L + (v - cols[0]) / (cols[cols.length - 1] - cols[0] || 1) * (W - L - R), y = v => H - B - (v - rows[0]) / (rows[rows.length - 1] - rows[0] || 1) * (H - T - B);
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, tabindex: 0, role: 'img', 'aria-label': t('g_scatter') });
  for (const v of rows) svg.append(svgEl('line', { x1: L, x2: W - R, y1: y(v), y2: y(v), class: v === rows[0] ? 'axis' : 'grid' }), svgEl('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, moneyShort(v)));
  cols.forEach(v => svg.append(svgEl('text', { x: x(v), y: H - B + 17, 'text-anchor': 'middle' }, `${v.toLocaleString(LOCALE())} h`)));
  svg.append(svgEl('text', { x: (L + W - R) / 2, y: H - 4, 'text-anchor': 'middle' }, axis));
  let fastest = Infinity;
  const list = [...points].sort((a, b) => a.price - b.price || a.time - b.time).map(p => {
    const top = p.time < fastest;
    fastest = Math.min(fastest, p.time);
    return { ...p, top, x: x(p.time / 60), y: y(p.price) };
  });
  for (const p of [...list].reverse().sort((a, b) => a.top - b.top)) svg.append(svgEl('circle', { cx: p.x, cy: p.y, r: p.top ? 6 : 4, class: p.top ? 'ring' : 'weak', style: `fill: var(${p.color})` }));
  const mark = svgEl('circle', { r: 9, class: 'mark', visibility: 'hidden' });
  svg.append(mark);
  box.append(svg);
  const tip = makeTip(box), best = list.filter(p => p.top);
  let at = null;
  const show = p => {
    at = p;
    mark.setAttribute('visibility', p ? 'visible' : 'hidden');
    svg.style.cursor = p ? 'pointer' : '';
    if (!p) return tip.hide();
    mark.setAttribute('cx', p.x); mark.setAttribute('cy', p.y);
    tip.show(p.x, p.y - 30, p.title, p.rows);
  };
  svg.addEventListener('pointermove', e => {
    const r = svg.getBoundingClientRect(), far = p => Math.hypot(p.x - (e.clientX - r.left), p.y - (e.clientY - r.top)) - (p.top ? 5 : 0), near = list.reduce((a, b) => far(a) <= far(b) ? a : b);
    show(far(near) < 22 ? near : null);
  });
  svg.addEventListener('pointerleave', () => show(null));
  svg.addEventListener('blur', () => show(null));
  svg.addEventListener('click', () => at && onPick(at));
  svg.addEventListener('keydown', e => {  // šípkami po zvýraznených letoch
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (step) show(best[Math.min(Math.max(best.indexOf(at) + step, 0), best.length - 1)]);
    else if (e.key === 'Enter' && at) onPick(at);
    else return;
    e.preventDefault();
  });
}

/* Riadok je počet nocí, stĺpec deň odletu. flights: najlacnejší let každej dvojice. */
function drawGrid(box, flights, days, colorOf, onPick) {
  if (!flights.length) return emptyPlot(box);
  const lengths = [...new Set(flights.map(stayOf))].sort((a, b) => a - b), prices = flights.map(f => f.price), low = Math.min(...prices), limits = priceLimits(prices), cells = new Map();
  for (const f of flights) { const key = `${stayOf(f)}|${f.dep}`, old = cells.get(key); if (!old || f.price < old.price) cells.set(key, f); }
  const cell = f => {
    const text = `${datesText(f)}: ${full(f.price)}`;
    return el('button', { type: 'button', class: (f.price <= limits[0] ? 'c1' : f.price <= limits[1] ? 'c2' : 'c3') + (f.price === low ? ' lowest' : ''), title: text, 'aria-label': text, onclick: () => onPick(f) },
      moneyShort(f.price), colorOf ? el('i', { class: 'from', style: `background: var(${colorOf(f)})` }) : null);
  };
  box.replaceChildren(el('div', { class: 'price-grid', style: `grid-template-columns: max-content repeat(${days.length}, minmax(52px, 1fr))` },
    el('span'), days.map(dep => el('span', { class: 'day' }, dateText(dep, { weekday: 'short' }), el('b', {}, dayShort(dep)))),
    lengths.map(n => [el('span', { class: 'side' }, t('days', n)), days.map(dep => { const f = cells.get(`${n}|${dep}`); return f ? cell(f) : el('span', { class: 'empty' }, '–'); })])));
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
  const text = p => many ? [p.label, ...series.map(s => { const v = priceAt(s, p.dep); return `${s.name}: ${v == null ? t('no_flight') : full(v)}`; })].join('\n') : `${p.label}: ${p.price == null ? t('no_flight') : full(p.price)}`;
  box.replaceChildren(...[...months].map(([m, list]) => el('div', { class: 'heat-month' }, el('h4', {}, `${monthName(m + '-01')} ${m.slice(0, 4)}`),
    el('div', { class: 'heat-days' }, weekdays(2).map(name => el('i', {}, name)),
      list.map(p => el('button', { type: 'button', disabled: p.price == null, class: p.price == null ? 'empty' : color(p.price) + (p.price === lo ? ' lowest' : ''), title: text(p), 'aria-label': text(p),
        style: `grid-column: ${(parseDay(p.dep).getDay() + 6) % 7 + 1}`, onclick: () => onPick(p.dep) },
        el('small', {}, String(+p.dep.slice(8)), many && p.from ? el('i', { class: 'from', style: `background: var(${p.from.color})` }) : null), el('span', {}, p.price == null ? '–' : moneyShort(p.price))))))));
}

/* Cesty pod sebou v čase: pruh ide od odletu po návrat, farba hovorí o cene. trips: [{ dep, ret (pri ceste iba tam chýba), level, label, sub, side, price, title }] */
function drawTrips(box, trips, onPick) {
  const days = trips.flatMap(x => [x.dep, x.ret || x.dep]).sort(), first = addDays(days[0], -1), last = addDays(days[days.length - 1], 1), span = daysBetween(first, last), at = day => 100 * daysBetween(first, day) / span;
  const starts = span > 100 ? [1] : span > 45 ? [1, 15] : [1, 8, 15, 22], every = [...Array(span)].map((_, i) => addDays(first, i)), marks = every.filter(day => span < 15 || starts.includes(+day.slice(8)));
  const step = Math.ceil(marks.length / Math.max(2, Math.floor(box.clientWidth * .5 / 66))), shown = marks.filter((_, i) => i % step === 0 && at(marks[i]) < 97);
  box.replaceChildren(el('div', { class: 'trips' },
    el('div', { class: 'trip axis', 'aria-hidden': 'true' }, el('span', { class: 'name' }), el('span', { class: 'line' }, shown.map(day => el('small', { style: `left: ${at(day)}%` }, dayShort(day))))),
    trips.map(x => el('button', { type: 'button', class: 'trip', title: x.title, onclick: () => onPick(x) }, el('span', { class: 'name' }, el('b', {}, x.label), x.sub ? el('small', {}, x.sub) : null),
      el('span', { class: 'line' }, shown.map(day => el('i', { class: 'mark', style: `left: ${at(day)}%` })), el('i', { class: `bar ${x.level}${x.ret ? '' : ' point'}`, style: `left: ${at(x.dep)}%; width: ${x.ret ? at(x.ret) - at(x.dep) : 0}%` })),
      el('span', { class: 'nights' }, x.side), el('b', { class: 'cost' }, x.price)))));
}

/* Malá čiara vývoja ceny do riadka tabuľky, bez osí. Presné čísla sú v podrobnostiach letu. */
function sparkLine(points) {
  const W = 84, H = 26, times = points.map(p => +new Date(p.at)), values = points.map(p => p.value), lo = Math.min(...values), hi = Math.max(...values);
  const x = v => 4 + (v - times[0]) / (times[times.length - 1] - times[0] || 1) * (W - 8), y = v => hi === lo ? H / 2 : H - 4 - (v - lo) / (hi - lo) * (H - 8);
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, class: 'spark', 'aria-hidden': 'true' });
  svg.append(svgEl('path', { d: points.map((p, i) => i ? `H${x(times[i])}V${y(p.value)}` : `M${x(times[0])},${y(p.value)}`).join('') }), svgEl('circle', { cx: x(times[times.length - 1]), cy: y(values[values.length - 1]), r: 3 }));
  return svg;
}

/* rows: [{ label, values: [[miesto odletu, cena]] }], say je cena do bubliny */
function drawBars(box, rows, series, focus, say = full) {
  const all = rows.flatMap(r => r.values.map(v => v[1]));
  if (!all.length) return emptyPlot(box);
  const max = Math.max(...all), low = Math.min(...rows.flatMap(r => r.values.filter(([s]) => !dimmed(s, focus)).map(v => v[1])));
  box.replaceChildren(...rows.map(r => el('div', { class: 'hbar' + (series.length > 1 ? ' many' : '') }, el('span', { title: r.label }, r.label), el('div', { class: 'group' }, r.values.map(([s, value]) =>
    el('div', { class: dimmed(s, focus) ? 'dim' : null, title: (series.length > 1 ? s.name + ': ' : '') + say(value) }, el('i', { style: `width: ${100 * value / max}%; background: var(${s.color})` })))),
    el('div', { class: 'group' }, r.values.map(([s, value]) => el('b', { class: [value === low ? 'low' : '', dimmed(s, focus) ? 'dim' : ''].join(' ') }, money(value)))))));
}
