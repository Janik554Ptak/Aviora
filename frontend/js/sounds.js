/* Zvuky sa skladajú priamo v appke, takže netreba žiadne súbory ani licencie.
   Nota: [frekvencia v Hz, začiatok v s, dĺžka v s, tvar vlny, hlasitosť, cieľová frekvencia] */
const SOUNDS = {
  cabin: [[784, 0, 1.1, 'sine', 1], [1568, 0, .5, 'sine', .15], [622, .5, 1.5, 'sine', 1], [1244, .5, .6, 'sine', .15]],
  airport: [[523, 0, .9, 'sine', .8], [659, .22, .9, 'sine', .8], [784, .44, .9, 'sine', .8], [1047, .66, 1.6, 'sine', .9], [2093, .66, .7, 'sine', .1]],
  drop: [[420, 0, .22, 'sine', 1, 1250], [620, .17, .2, 'sine', .6, 1500]],
  bell: [[1319, 0, 1.8, 'sine', .8], [2637, 0, 1.1, 'sine', .35], [3951, 0, .6, 'sine', .2], [5274, 0, .3, 'sine', .1]],
  marimba: [[523, 0, .4, 'sine', 1], [2092, 0, .09, 'sine', .3], [784, .14, .4, 'sine', 1], [3136, .14, .09, 'sine', .3], [1047, .28, .6, 'sine', 1], [4188, .28, .09, 'sine', .3]],
  harp: [[392, 0, 1.6, 'triangle', .7], [494, .08, 1.6, 'triangle', .7], [587, .16, 1.6, 'triangle', .7], [784, .24, 1.6, 'triangle', .7], [988, .32, 1.6, 'triangle', .7], [1175, .4, 1.9, 'triangle', .7]],
  beep: [[988, 0, .1, 'square', .85], [988, .16, .1, 'square', .85], [1319, .32, .2, 'square', .85]],
  sonar: [[880, 0, 1.7, 'sine', 1, 840], [880, .62, 1.3, 'sine', .28, 840]],
  fanfare: [[392, 0, .16, 'sawtooth', .75], [523, .16, .16, 'sawtooth', .75], [659, .32, .16, 'sawtooth', .75], [784, .48, .8, 'sawtooth', .75], [523, .48, .8, 'sawtooth', .4]],
  crystal: [[2093, 0, .9, 'sine', .7], [2637, .09, .9, 'sine', .7], [3136, .18, .9, 'sine', .6], [4186, .27, 1.4, 'sine', .5]],
};

function scheduleSound(ctx, id, volume) {
  const out = ctx.createGain(), soft = ctx.createBiquadFilter(), start = ctx.currentTime + .03;
  soft.type = 'lowpass'; soft.frequency.value = id === 'fanfare' || id === 'beep' ? 2600 : 9000;
  out.gain.value = .45 * (volume / 100) ** 1.5;
  soft.connect(out); out.connect(ctx.destination);
  for (const [freq, at, len, shape, gain, glide] of SOUNDS[id]) {
    const osc = ctx.createOscillator(), env = ctx.createGain(), from = start + at;
    osc.type = shape;
    osc.frequency.setValueAtTime(freq, from);
    if (glide) osc.frequency.exponentialRampToValueAtTime(glide, from + len);
    env.gain.setValueAtTime(.0001, from);
    env.gain.exponentialRampToValueAtTime(gain, from + .008);
    env.gain.exponentialRampToValueAtTime(.0001, from + len);
    osc.connect(env); env.connect(soft);
    osc.start(from); osc.stop(from + len + .02);
  }
}

let audio = null;
function wakeAudio() {
  audio = audio || new AudioContext();
  return audio.state === 'suspended' ? audio.resume() : Promise.resolve();
}
async function playSound(id = SETTINGS.sound, volume = SETTINGS.volume) {
  if (!SOUNDS[id] || !volume) return;
  await wakeAudio();
  scheduleSound(audio, id, volume);
}
/* Prehliadač dovolí zvuk až po prvom kliknutí, preto sa pri ňom pripraví. */
addEventListener('pointerdown', () => wakeAudio(), { once: true });
