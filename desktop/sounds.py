"""Zvuky appky. Skladajú sa z nôt priamo tu, takže netreba žiadne súbory ani licencie.

Hrá ich appka, nie jej stránka. Zaznejú tak hneď po skončení hľadania, naraz s okienkom, a aj vtedy, keď appka iba stráži pri hodinách a stránku vôbec nemá.
"""
import array
import ctypes
import functools
import math
import struct
import threading

RATE = 44100
HIGHEST = 12000             # vyššie násobky základnej frekvencie už po stlmení nepočuť
SIZE = 4096                 # toľko bodov má jedna vlna v tabuľke
QUIET, RISE = .0001, .008   # nota sa z ticha rozozvučí za osem tisícin sekundy
SHARP = ("beep", "fanfare")  # ostré vlny sa viac stlmia
# Nota: (frekvencia v Hz, začiatok v s, dĺžka v s, tvar vlny, hlasitosť, cieľová frekvencia)
NOTES = {
    "cabin": ((784, 0, 1.1, "sine", 1), (1568, 0, .5, "sine", .15), (622, .5, 1.5, "sine", 1), (1244, .5, .6, "sine", .15)),
    "airport": ((523, 0, .9, "sine", .8), (659, .22, .9, "sine", .8), (784, .44, .9, "sine", .8), (1047, .66, 1.6, "sine", .9), (2093, .66, .7, "sine", .1)),
    "drop": ((420, 0, .22, "sine", 1, 1250), (620, .17, .2, "sine", .6, 1500)),
    "bell": ((1319, 0, 1.8, "sine", .8), (2637, 0, 1.1, "sine", .35), (3951, 0, .6, "sine", .2), (5274, 0, .3, "sine", .1)),
    "marimba": ((523, 0, .4, "sine", 1), (2092, 0, .09, "sine", .3), (784, .14, .4, "sine", 1), (3136, .14, .09, "sine", .3), (1047, .28, .6, "sine", 1), (4188, .28, .09, "sine", .3)),
    "harp": ((392, 0, 1.6, "triangle", .7), (494, .08, 1.6, "triangle", .7), (587, .16, 1.6, "triangle", .7), (784, .24, 1.6, "triangle", .7), (988, .32, 1.6, "triangle", .7), (1175, .4, 1.9, "triangle", .7)),
    "beep": ((988, 0, .1, "square", .85), (988, .16, .1, "square", .85), (1319, .32, .2, "square", .85)),
    "sonar": ((880, 0, 1.7, "sine", 1, 840), (880, .62, 1.3, "sine", .28, 840)),
    "fanfare": ((392, 0, .16, "sawtooth", .75), (523, .16, .16, "sawtooth", .75), (659, .32, .16, "sawtooth", .75), (784, .48, .8, "sawtooth", .75), (523, .48, .8, "sawtooth", .4)),
    "crystal": ((2093, 0, .9, "sine", .7), (2637, .09, .9, "sine", .7), (3136, .18, .9, "sine", .6), (4186, .27, 1.4, "sine", .5)),
}
PARTS = {  # sila n-tého násobku základnej frekvencie
    "sine": lambda n: float(n == 1),
    "triangle": lambda n: 8 * math.sin(n * math.pi / 2) / (math.pi * n) ** 2,
    "square": lambda n: 4 / (math.pi * n) / 1.179 if n % 2 else 0.0,      # 1.179: ostré vlny pri skoku prekmitnú, takto ostanú v rozsahu
    "sawtooth": lambda n: (-1) ** (n + 1) * 2 / (math.pi * n) / 1.179,
}
MEMORY, ASYNC, NO_DEFAULT = 4, 1, 2  # SND_MEMORY, SND_ASYNC, SND_NODEFAULT

winmm = ctypes.WinDLL("winmm")
winmm.PlaySoundW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
_lock, _playing = threading.Lock(), None  # Windows číta zvuk z pamäte, kým hrá, preto musí niekde ostať


@functools.lru_cache(32)
def _wave(shape, top):
    """Jedna vlna zložená z prvých top násobkov základnej frekvencie."""
    parts = [(n, PARTS[shape](n)) for n in range(1, 2 if shape == "sine" else top + 1)]
    return [sum(k * math.sin(2 * math.pi * n * i / SIZE) for n, k in parts if k) for i in range(SIZE)]


def _soften(samples, cutoff):
    """Dolný priepust, aby zvuk nebol ostrý."""
    w = 2 * math.pi * cutoff / RATE
    alpha, cos = math.sin(w) / (2 * 10 ** (1 / 20)), math.cos(w)
    a0 = 1 + alpha
    b, a1, a2 = (1 - cos) / 2 / a0, -2 * cos / a0, (1 - alpha) / a0
    x1 = x2 = y1 = y2 = 0.0
    for i, x in enumerate(samples):
        y = b * (x + 2 * x1 + x2) - a1 * y1 - a2 * y2
        samples[i], x2, x1, y2, y1 = y, x1, x, y1, y


@functools.lru_cache(4)
def wav(name, volume):
    """Celý zvuk ako súbor WAV v pamäti."""
    out = [0.0] * int(RATE * (max(n[1] + n[2] for n in NOTES[name]) + .1))
    for freq, at, length, shape, gain, *glide in NOTES[name]:
        table, last = _wave(shape, int(HIGHEST / freq)), SIZE - 1
        step, phase, level = freq * SIZE / RATE, 0.0, QUIET
        bend = (glide[0] / freq) ** (1 / (length * RATE)) if glide else 1.0
        rise, fall = (gain / QUIET) ** (1 / (RISE * RATE)), (QUIET / gain) ** (1 / ((length - RISE) * RATE))
        start, peak = int(at * RATE), int((at + RISE) * RATE)
        for i in range(start, int((at + length) * RATE)):
            out[i] += table[int(phase) & last] * level
            phase += step
            step *= bend
            level *= rise if i < peak else fall
    _soften(out, 2600 if name in SHARP else 9000)
    loud = .45 * (volume / 100) ** 1.5 * 32767
    data = array.array("h", (max(-32767, min(32767, int(v * loud))) for v in out)).tobytes()
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16, 1, 1, RATE, 2 * RATE, 2, 16, b"data", len(data)) + data


def play(name, volume):
    """Zahrá zvuk a hneď sa vráti. Predchádzajúci sa tým skončí. Vráti, či sa začalo hrať."""
    global _playing
    if name not in NOTES or not volume:
        return False
    sound = ctypes.create_string_buffer(wav(name, volume))
    with _lock:
        winmm.PlaySoundW(None, None, 0)  # starý zvuk musí skončiť skôr, než sa jeho pamäť uvoľní
        _playing = sound
        return bool(winmm.PlaySoundW(ctypes.addressof(sound), None, MEMORY | ASYNC | NO_DEFAULT))
