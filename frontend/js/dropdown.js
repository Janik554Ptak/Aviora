/* Rozbaľovací zoznam pre jazyky a meny. Napísané písmeno skočí na prvú položku, ktorá sa ním začína, to isté písmeno znova na ďalšiu.
   options: [{ key, label, note }], hľadá sa v label a až potom v note. Diakritika nerozhoduje. */
function dropdown(box, options, value, onPick) {
  const id = box.id + '-list', chosen = Math.max(0, options.findIndex(o => o.key === value));
  let active = chosen, typed = '', timer;
  const face = o => [el('span', {}, o.label), o.note ? el('small', {}, o.note) : null];
  const button = el('button', { type: 'button', role: 'combobox', 'aria-haspopup': 'listbox', 'aria-expanded': 'false', 'aria-controls': id, 'aria-labelledby': box.id + '-name' }, face(options[chosen]), icon('down'));
  const list = el('ul', { class: 'options', id, role: 'listbox', hidden: true }, options.map((o, i) => el('li', { role: 'option', id: `${id}-${i}`, onpointerdown: e => { e.preventDefault(); pick(i); } }, face(o))));

  const mark = () => {
    [...list.children].forEach((li, i) => li.setAttribute('aria-selected', String(i === active)));
    button.setAttribute('aria-activedescendant', list.children[active].id);
    const li = list.children[active];
    if (li.offsetTop < list.scrollTop || li.offsetTop + li.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = li.offsetTop - 6;
  };
  const open = () => { if (!list.hidden) return; list.hidden = false; button.setAttribute('aria-expanded', 'true'); active = chosen; mark(); list.scrollIntoView({ block: 'nearest' }); };
  const close = () => { list.hidden = true; button.setAttribute('aria-expanded', 'false'); };
  const pick = i => { close(); if (options[i].key !== value) onPick(options[i].key); };

  function jump(letter) {
    clearTimeout(timer);
    timer = setTimeout(() => { typed = ''; }, 1000);
    typed += plainText(letter);
    const same = [...typed].every(c => c === typed[0]), text = same ? typed[0] : typed, from = same ? active + 1 : active;
    const order = options.map((_, i) => (from + i) % options.length);
    const found = key => order.find(i => plainText(options[i][key] || '').startsWith(text));
    // Prvé písmeno začína hľadať od začiatku zoznamu, nie od práve zvolenej položky.
    const first = typed.length === 1 ? ['label', 'note'].map(key => options.findIndex(o => plainText(o[key] || '').startsWith(text))).find(i => i >= 0) : null;
    const next = first ?? found('label') ?? found('note');
    if (next != null) { active = next; mark(); }
  }
  button.addEventListener('click', () => list.hidden ? open() : close());
  button.addEventListener('blur', close);
  keepFocus(list);
  button.addEventListener('keydown', e => {
    const step = { ArrowDown: 1, ArrowUp: -1, PageDown: 8, PageUp: -8, Home: -1000, End: 1000 }[e.key];
    if (step) { open(); active = Math.min(options.length - 1, Math.max(0, active + step)); mark(); }
    else if ((e.key === 'Enter' || e.key === ' ' && !typed) && !list.hidden) pick(active);
    else if (e.key === 'Escape' && !list.hidden) close();
    else if (e.key.length === 1 && e.key !== ' ' && !e.ctrlKey && !e.altKey && !e.metaKey) { open(); jump(e.key); }
    else return;
    e.preventDefault(); e.stopPropagation();
  });
  box.replaceChildren(button, list);
}
