/* Graf najnižšej ceny podľa dňa odletu. points: [{dep, label, kiwi, sky}] */
(function () {
  const NS = 'http://www.w3.org/2000/svg';
  const svgEl = (tag, attrs, text) => {
    const el = document.createElementNS(NS, tag);
    for (const k in attrs) el.setAttribute(k, attrs[k]);
    if (text != null) el.textContent = text;
    return el;
  };

  function ticks(min, max) {
    const raw = (max - min) / 4 || 1;
    const pow = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 5, 10].map(m => m * pow).find(s => s >= raw);
    const out = [];
    for (let v = Math.floor(min / step) * step; ; v += step) { out.push(v); if (v >= max) break; }
    return out;
  }

  window.drawChart = function (box, points, euro, onPick) {
    box.replaceChildren();
    const values = points.flatMap(p => [p.kiwi, p.sky]).filter(v => v != null);
    if (!values.length) {
      const empty = document.createElement('p');
      empty.className = 'empty';
      empty.textContent = 'Zatiaľ tu nie sú žiadne ceny.';
      box.append(empty);
      return;
    }
    const W = box.clientWidth, H = box.clientHeight, L = 58, R = 14, T = 26, B = 26;
    const scale = ticks(Math.min(...values), Math.max(...values));
    const lo = scale[0], hi = scale[scale.length - 1];
    const x = i => points.length === 1 ? (L + W - R) / 2 : L + i * (W - L - R) / (points.length - 1);
    const y = v => H - B - (v - lo) / (hi - lo || 1) * (H - T - B);
    const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, tabindex: 0, role: 'img',
      'aria-label': 'Najnižšia cena podľa dňa odletu. Šípkami vľavo a vpravo prechádzaš dni, Enter otvorí termín.' });

    for (const v of scale) {
      svg.append(svgEl('line', { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: v === lo ? 'var(--axis)' : 'var(--grid)' }));
      svg.append(svgEl('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, euro(v)));
    }
    const every = Math.max(1, Math.ceil(points.length / Math.max(2, Math.floor((W - L - R) / 76))));
    points.forEach((p, i) => {
      if (i % every === 0 && (i === 0 || W - R - x(i) > 12)) {
        svg.append(svgEl('text', { x: x(i), y: H - 7, 'text-anchor': i === 0 ? 'start' : 'middle' }, p.short));
      }
    });

    let path = '', pen = false;
    points.forEach((p, i) => {
      if (p.kiwi == null) { pen = false; return; }
      const alone = !pen && (points[i + 1] == null || points[i + 1].kiwi == null);
      path += `${pen ? 'L' : 'M'}${x(i)},${y(p.kiwi)}`;
      pen = true;
      if (alone) svg.append(svgEl('circle', { cx: x(i), cy: y(p.kiwi), r: 4, fill: 'var(--series-1)' }));
    });
    svg.append(svgEl('path', { d: path, fill: 'none', stroke: 'var(--series-1)', 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
    points.forEach((p, i) => {
      if (p.sky != null) svg.append(svgEl('circle', { cx: x(i), cy: y(p.sky), r: 5, fill: 'var(--series-2)', stroke: 'var(--surface)', 'stroke-width': 2 }));
    });

    // Popis dostane len najlacnejší deň.
    const shown = p => p.sky != null ? p.sky : p.kiwi;
    let best = -1;
    points.forEach((p, i) => { if (shown(p) != null && (best < 0 || shown(p) < shown(points[best]))) best = i; });
    const bx = x(best), by = y(shown(points[best]));
    if (points[best].sky == null) svg.append(svgEl('circle', { cx: bx, cy: by, r: 5, fill: 'var(--series-1)', stroke: 'var(--surface)', 'stroke-width': 2 }));
    const low = by + 18 > H - B - 2, right = bx < W - R - 70;  // pri spodnom okraji ide popis vedľa bodu
    svg.append(svgEl('text', low ? { class: 'strong', x: bx + (right ? 10 : -10), y: by + 4, 'text-anchor': right ? 'start' : 'end' }
      : { class: 'strong', x: Math.min(Math.max(bx, L + 24), W - R - 24), y: by + 18, 'text-anchor': 'middle' }, euro(shown(points[best]))));

    const hair = svgEl('line', { y1: T - 8, y2: H - B, stroke: 'var(--ink-2)', visibility: 'hidden' });
    svg.append(hair);
    const tip = document.createElement('div');
    tip.className = 'tip';
    tip.hidden = true;
    box.append(svg, tip);

    let at = -1;
    const show = i => {
      at = Math.min(Math.max(i, 0), points.length - 1);
      const p = points[at];
      hair.setAttribute('x1', x(at)); hair.setAttribute('x2', x(at)); hair.setAttribute('visibility', 'visible');
      tip.replaceChildren();
      const head = document.createElement('div');
      head.textContent = p.label;
      tip.append(head);
      for (const [value, name, color] of [[p.sky, 'overená', '--series-2'], [p.kiwi, 'orientačná', '--series-1']]) {
        if (value == null) continue;
        const row = document.createElement('div'), key = document.createElement('i'), b = document.createElement('b');
        key.style.background = `var(${color})`;
        b.textContent = euro(value);
        row.append(key, b, name);
        tip.append(row);
      }
      if (p.sky == null && p.kiwi == null) { const none = document.createElement('div'); none.textContent = 'bez letu'; tip.append(none); }
      tip.hidden = false;
      const left = x(at) + 12 + tip.offsetWidth > W ? x(at) - 12 - tip.offsetWidth : x(at) + 12;
      tip.style.left = Math.max(0, left) + 'px';
    };
    const hide = () => { tip.hidden = true; hair.setAttribute('visibility', 'hidden'); };
    svg.addEventListener('pointermove', e => {
      const px = e.clientX - svg.getBoundingClientRect().left;
      show(points.length === 1 ? 0 : Math.round((px - L) / ((W - L - R) / (points.length - 1))));
    });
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
  };
})();
