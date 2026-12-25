/* Miesta odletu a príletu: našepkávač a ďalšie miesta odletu. */
const plainText = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
let nearYou = [];  // letiská v okolí človeka, ponúknu sa v prázdnom poli „Odkiaľ“
const loadNear = () => api('/near').then(found => { nearYou = found; }, () => {});
const commits = {};  // potvrdenie rozpísaného miesta pred odoslaním

function setupPlace(key) {
  const input = $(key), list = $(key + '-options'), add = { extra: p => addOrigin(p), back: p => addBack(p) }[key];  // do týchto polí sa dá pridať viac miest
  let items = [], active = -1, seq = 0, typed = '', pending = Promise.resolve();
  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; };
  const pick = place => {
    if (add) { items = []; typed = input.value = ''; close(); add(place); return; }
    form[key] = place; items = []; input.value = place.label; close(); if (key === 'origin') originChanged(); else renderEstimate(); loadAhead(); };
  const mark = () => [...list.children].forEach((li, i) => {
    li.setAttribute('aria-selected', i === active);
    if (i === active) li.scrollIntoView({ block: 'nearest' });
  });
  const load = async complete => {
    const mine = ++seq;
    typed = input.value;
    const empty = !typed.trim();
    const found = empty && key !== 'dest' ? (key === 'origin' ? nearYou : []) : await api(`/places?for=${key === 'dest' ? 'dest' : 'origin'}&q=${encodeURIComponent(typed)}`).catch(() => []);
    if (mine !== seq) return;
    items = add ? found.filter(p => p.type === 'airport' || p.type === 'city') : found;
    if (document.activeElement !== input) return;
    // Zvyšok názvu sa doplní rovno do poľa a ostane označený, takže ďalšie písmeno ho prepíše.
    const best = !empty && items[0] && items[0].label;
    if (complete && best && !items[0].weak && input.selectionEnd === typed.length && plainText(best).startsWith(plainText(typed)) && best.length > typed.length) {
      input.value = typed + best.slice(typed.length);
      input.setSelectionRange(typed.length, best.length);
    }
    list.replaceChildren(...items.map(p => el('li', { role: 'option', class: p.child ? 'child' : null, onmousedown: e => { e.preventDefault(); pick(p); } },
      el('span', {}, p.label), el('small', {}, p.km ? [p.detail, p.reach ? t('reach', p.reach) : null, `${p.km} km`].filter(Boolean).join(' · ') : p.detail))));
    if (!items.length && typed.trim()) list.replaceChildren(el('li', { class: 'nothing', 'aria-disabled': 'true' }, t('place_none')));
    active = items.length && !empty ? 0 : -1;
    mark();
    list.hidden = empty && !items.length;
    input.setAttribute('aria-expanded', String(!list.hidden));
  };
  commits[key] = async sure => {
    // Kto napíše miesto a neklikne naň, dostane prvú možnosť. Pri slabej zhode iba po stlačení Enter.
    await pending;
    if (!form[key] && items.length && (typed.trim() ? sure || !items[0].weak : sure && active >= 0)) pick(items[Math.max(active, 0)]);
  };
  input.addEventListener('input', e => { form[key] = null; items = []; active = -1;  // starý zoznam už neplatí
     if (key === 'origin') originChanged(); pending = load(!/^delete/.test(e.inputType || '')); });
  input.addEventListener('focus', () => { closePops(); input.select(); if (!input.value.trim()) pending = load(false); });
  input.addEventListener('blur', () => { if (!add) commits[key](); close(); });
  keepFocus(list);
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && (!form[key] || add)) { e.preventDefault(); commits[key](true); return; }
    if (list.hidden || !items.length) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      active = (active + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
      mark(); e.preventDefault();
    } else if (e.key === 'Escape') close();
  });
}

/* Ďalšie miesta odletu: ponúkne letiská v okolí (pri Viedni Bratislavu), pridať sa dá hociktoré. */
async function originChanged(keep) {
  const place = form.origin, mine = originChanged.seq = (originChanged.seq || 0) + 1;
  if (!keep) form.nearby = [];
  form.around = keep || [];
  renderNearby(); renderEstimate();
  if (!place) return;
  const found = await api(`/nearby?type=${place.type}&kiwi=${encodeURIComponent(place.kiwi)}`).catch(() => []);
  if (mine !== originChanged.seq) return;
  form.around = [...form.nearby.filter(p => !found.some(x => x.kiwi === p.kiwi)), ...found];
  renderNearby();
}
function renderNearby() {
  const on = new Set(form.nearby.map(p => p.kiwi)), full = 1 + on.size >= SETTINGS.max_origins;
  $('nearby').hidden = !form.origin;
  $('add-place').hidden = full;
  $('origins-note').textContent = full ? t('origins_max', SETTINGS.max_origins) : form.around.some(p => p.you) ? t('near_note') : '';
  choices($('nearby-list'), form.around.map(p => [p.kiwi, [p.label, p.km ? el('small', {}, [p.reach ? t('reach', p.reach) : null, `${p.km} km`].filter(Boolean).join(' · ')) : null].filter(Boolean)]), on, code => {
    form.nearby = on.has(code) ? form.nearby.filter(p => p.kiwi !== code) : [...form.nearby, form.around.find(p => p.kiwi === code)];
    renderNearby(); renderEstimate(); loadAhead();
  });
  if (full) for (const b of $('nearby-list').children) b.disabled = b.getAttribute('aria-pressed') !== 'true';
}
function addOrigin(place) {
  if (place.kiwi === form.origin.kiwi) return;
  if (!form.around.some(p => p.kiwi === place.kiwi)) form.around = [place, ...form.around];
  if (!form.nearby.some(p => p.kiwi === place.kiwi)) form.nearby = [...form.nearby, place];
  renderNearby(); renderEstimate(); loadAhead();
}
const anywhere = p => !!p && p.type === 'anywhere';
const flyDay = day => byDates() || !form.days.length || form.days.includes((parseDay(day).getDay() + 6) % 7);
