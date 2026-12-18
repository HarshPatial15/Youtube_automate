"""
sfx.py: generates sound effects and an ORIGINAL background beat from scratch
(no downloads, no copyright problems). Every video gets a different tempo/key/pattern.
"""
import random
import wave

import numpy as np

SR = 44100


def _t(dur):
    return np.arange(int(dur * SR)) / SR


def _norm(x, peak=0.75):
    m = np.max(np.abs(x)) or 1.0
    return (x / m * peak).astype(np.float32)


# ------------------------------------------------------------ effects
def pop():
    t = _t(0.14)
    f = 520 * np.exp(-t * 28) + 140
    return _norm(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 28))


def whoosh(dur=0.38):
    n = int(dur * SR)
    noise = np.random.randn(n)
    low = np.convolve(noise, np.ones(48) / 48, "same")
    high = np.convolve(noise, np.ones(5) / 5, "same")
    mix = low * np.linspace(1, 0, n) + high * np.linspace(0, 0.6, n)
    return _norm(mix * np.hanning(n))


def boing():
    t = _t(0.75)
    f = 210 + 280 * np.exp(-t * 5) * (1 + 0.45 * np.sin(2 * np.pi * 11 * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    return _norm((np.sin(ph) + 0.3 * np.sin(2 * ph)) * np.exp(-t * 4))


def ding():
    t = _t(1.0)
    return _norm((np.sin(2 * np.pi * 659.25 * t) + 0.4 * np.sin(2 * np.pi * 987.77 * t)) * np.exp(-t * 4.5))


def _kick(dur=0.28):
    t = _t(dur)
    f = 130 * np.exp(-t * 24) + 48
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 11)


def _snare(dur=0.22):
    t = _t(dur)
    return (np.random.randn(len(t)) * np.exp(-t * 24) * 0.7
            + np.sin(2 * np.pi * 185 * t) * np.exp(-t * 32) * 0.5)


def _hat(dur=0.07):
    t = _t(dur)
    raw = np.convolve(np.diff(np.random.randn(len(t) + 1)), np.ones(4) / 4, "same")
    return raw * np.exp(-t * 75)


def _crash(dur=0.8):
    t = _t(dur)
    raw = np.convolve(np.diff(np.random.randn(len(t) + 1)), np.ones(5) / 5, "same")
    return raw * np.exp(-t * 5)


def _put(buf, sample, at, gain=1.0):
    i = int(at * SR)
    if i < 0 or i >= len(buf):
        return
    j = min(len(buf), i + len(sample))
    buf[i:j] += sample[: j - i] * gain


def rimshot():
    buf = np.zeros(int(1.0 * SR))
    _put(buf, _snare(), 0.00, 0.8)
    _put(buf, _snare(), 0.15, 0.9)
    _put(buf, _kick(), 0.38, 1.0)
    _put(buf, _crash(), 0.38, 0.7)
    return _norm(buf)


def sting():
    """Eerie suspense hit for horror/twist endings (warm sub-boom + dissonant chime)."""
    t = _t(1.4)
    boom = np.sin(2 * np.pi * np.cumsum(110 * np.exp(-t * 10) + 36) / SR) * np.exp(-t * 3.5)
    chime = (np.sin(2 * np.pi * 311.13 * t) + 0.7 * np.sin(2 * np.pi * 329.63 * t)) * np.exp(-t * 2.5) * 0.45
    return _norm(boom + chime, peak=0.8)


def horror_riser(dur=1.2):
    """Creepy low tension swell leading into a horror twist."""
    t = _t(dur)
    env = (t / dur) ** 1.8 * np.exp(-np.maximum(0, t - dur * 0.85) * 12)
    f = 65 + 95 * (t / dur) ** 1.5
    drone = np.sin(2 * np.pi * np.cumsum(f) / SR) + 0.5 * np.sin(2 * np.pi * np.cumsum(f * 1.414) / SR)
    tremolo = 0.65 + 0.35 * np.sin(2 * np.pi * 7.5 * t)
    return _norm(drone * env * tremolo, peak=0.7)


def funny_boink():
    """Playful cartoon spring-boink + pop for comedy punchlines."""
    t = _t(0.65)
    f = 180 + 320 * np.exp(-t * 6) * (1 + 0.5 * np.sin(2 * np.pi * 14 * t))
    ph = 2 * np.pi * np.cumsum(f) / SR
    return _norm((np.sin(ph) + 0.25 * np.sin(2 * ph)) * np.exp(-t * 4.5), peak=0.75)


def warm_chord():
    """Soft emotional chime chord for heartwarming/sad turns."""
    t = _t(1.5)
    notes = (261.63, 329.63, 392.00, 493.88)  # Cmaj7 warm pad
    sig = sum(np.sin(2 * np.pi * f * t) for f in notes) / len(notes)
    env = (1 - np.exp(-t * 8)) * np.exp(-t * 2.0)
    return _norm(sig * env, peak=0.7)


SFX = {
    "pop": pop, "whoosh": whoosh, "boing": boing, "ding": ding,
    "rimshot": rimshot, "sting": sting, "horror_riser": horror_riser,
    "funny_boink": funny_boink, "warm_chord": warm_chord,
}


def sfx_track(path, total, events):
    """events: list of (time_seconds, name, gain)"""
    buf = np.zeros(int((total + 1.5) * SR))
    for at, name, gain in events:
        _put(buf, SFX[name](), at, gain)
    _write(path, np.clip(buf, -1, 1))


# ------------------------------------------------------------ music
def music_track(path, total, seed=None, mood="comedy"):
    rng = random.Random(seed)
    if mood == "horror":
        bpm = rng.choice([68, 74, 80])
        root = rng.choice([110.0, 123.47, 130.81])
        scale = [0, 1, 3, 6, 7]  # Phrygian / diminished suspense
        swing = 0.0
    elif mood == "sad":
        bpm = rng.choice([72, 78, 84])
        root = rng.choice([196.0, 220.0, 246.94])
        scale = [0, 3, 5, 7, 10]  # minor pentatonic
        swing = 0.0
    else:
        bpm = rng.choice([94, 100, 104, 108, 114])
        root = rng.choice([220.0, 246.94, 261.63, 293.66, 329.63])
        scale = rng.choice([[0, 3, 5, 7, 10], [0, 2, 4, 7, 9]])  # minor / major pentatonic
        swing = rng.choice([0.0, 0.05])

    beat = 60.0 / bpm

    def freq(deg, octave):
        return root * 2 ** ((scale[deg % 5] + 12 * (deg // 5) + 12 * octave) / 12)

    prog = [rng.choice([0, 0, 2, 3, 4]) for _ in range(4)]
    buf = np.zeros(int((total + 1.5) * SR))
    steps = int((total + 1.5) / (beat / 2)) + 1
    for s in range(steps):
        pos, bar = s % 8, (s // 8) % 4
        t = s * beat / 2 + (swing * beat if pos % 2 else 0)
        if mood == "horror":
            if pos in (0, 1):
                _put(buf, _kick(), t, 0.65 if pos == 0 else 0.35)  # heartbeat thump
            if pos % 2 == 0:
                _put(buf, _hat(), t, 0.08)
            if pos in (0, 4):
                f = freq(prog[bar], -1)
                tt = _t(0.7)
                ph = 2 * np.pi * f * tt
                _put(buf, (np.sin(ph) + 0.4 * np.sin(1.414 * ph)) * np.exp(-tt * 3.2), t, 0.40)
            if pos == 6 and rng.random() < 0.6:
                f = freq(prog[bar] + rng.choice([1, 3, 4]), 1)
                tt = _t(0.45)
                _put(buf, np.sin(2 * np.pi * f * tt) * np.exp(-tt * 6), t, 0.16)
        elif mood == "sad":
            if pos == 0:
                _put(buf, _kick(), t, 0.4)
            if pos in (0, 4):
                f = freq(prog[bar], -2)
                tt = _t(0.6)
                _put(buf, np.sin(2 * np.pi * f * tt) * np.exp(-tt * 4), t, 0.35)
            if pos in (0, 2, 4, 6) and rng.random() < 0.7:
                f = freq(prog[bar] + rng.choice([0, 2, 3, 4]), 0)
                tt = _t(0.45)
                _put(buf, (np.sin(2 * np.pi * f * tt) + 0.2 * np.sin(4 * np.pi * f * tt)) * np.exp(-tt * 5), t, 0.22)
        else:
            if pos in (0, 4) or (pos == 6 and rng.random() < 0.3):
                _put(buf, _kick(), t, 0.9)
            if pos in (2, 6):
                _put(buf, _snare(), t, 0.4)
            _put(buf, _hat(), t, 0.16 if pos % 2 == 0 else 0.10)
            if pos in (0, 3, 4, 6):
                f = freq(prog[bar], -2)
                tt = _t(0.34)
                ph = 2 * np.pi * f * tt
                _put(buf, (np.sin(ph) + 0.35 * np.sin(2 * ph)) * np.exp(-tt * 7), t, 0.45)
            if pos % 2 == 1 and rng.random() < 0.55:
                f = freq(prog[bar] + rng.choice([0, 2, 4, 5, 7]), 0)
                tt = _t(0.26)
                ph = 2 * np.pi * f * tt
                tone = (np.sin(ph) + 0.4 * np.sin(2 * ph) + 0.2 * np.sin(3 * ph)) * np.exp(-tt * 9)
                _put(buf, tone, t, 0.22)
    _write(path, _norm(buf, 0.8))


def _write(path, x):
    data = (np.clip(x, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())