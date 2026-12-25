/* Zvuky hrá appka (desktop/sounds.py), stránka si ich iba pýta. what: sound a volume na ukážku v nastaveniach, news k správe o cene. */
const playSound = (what = {}) => api('/sound', { method: 'POST', body: what }).catch(() => {});
