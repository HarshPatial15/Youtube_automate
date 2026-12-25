"""
vfx.py: per-frame visual effects drawn over the character strip and full frame.

Everything is generated procedurally with PIL so there are no downloads, no licences
and no per-video cost. Effects are driven by the emotion of the current line and its
intensity, so a 0.9-intensity "shocked" line genuinely looks louder than a 0.3 one.

Each effect takes (draw/image, t, strength) where:
  t        seconds since the effect started
  strength 0..1 emotion intensity for the active line
"""
import math
import random

from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920


# ---------------------------------------------------------------- helpers
def _rng(seed):
    return random.Random(seed)


def ease_out(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def fade(t, dur):
    """1 at t=0 falling to 0 at t=dur."""
    if t < 0 or t >= dur:
        return 0.0
    return 1 - (t / dur)


# ---------------------------------------------------------------- impact effects
def speed_lines(img, t, strength, color=(255, 255, 255), count=34):
    """Radial manga speed lines -- the classic shock/impact frame."""
    k = fade(t, 0.42) * strength
    if k <= 0.02:
        return
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = img.width / 2, img.height * 0.42
    rng = _rng(7)
    for i in range(count):
        a = (i / count) * math.tau + rng.uniform(-0.05, 0.05)
        inner = img.width * (0.34 + rng.uniform(0, 0.12)) * (1.15 - 0.3 * k)
        outer = img.width * 1.25
        wdt = int(rng.uniform(5, 16) * k) + 1
        d.line([cx + math.cos(a) * inner, cy + math.sin(a) * inner,
                cx + math.cos(a) * outer, cy + math.sin(a) * outer],
               fill=(*color, int(215 * k)), width=wdt)
    img.alpha_composite(layer)


def impact_flash(img, t, strength, color=(255, 255, 255)):
    """One-frame white/colour slam on a punch beat."""
    k = fade(t, 0.16) * strength
    if k <= 0.02:
        return
    layer = Image.new("RGBA", img.size, (*color, int(150 * k)))
    img.alpha_composite(layer)


def shake_offset(t, strength, dur=0.45, amp=26):
    """(dx, dy) camera shake that decays over dur seconds."""
    k = fade(t, dur) * strength
    if k <= 0.01:
        return 0, 0
    return (int(math.sin(t * 73) * amp * k), int(math.cos(t * 91) * amp * 0.7 * k))


# ---------------------------------------------------------------- particles
def confetti(img, t, strength, seed=3, count=46):
    """Comedy punchline celebration: tumbling colour chips."""
    if t < 0 or strength <= 0.05:
        return
    rng = _rng(seed)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    palette = [(255, 92, 120), (255, 206, 70), (108, 224, 160),
               (120, 190, 255), (210, 150, 255)]
    for i in range(int(count * strength)):
        x0 = rng.uniform(0, img.width)
        delay = rng.uniform(0, 0.5)
        age = t - delay
        if age < 0:
            continue
        y = -60 + age * rng.uniform(420, 900)
        if y > img.height:
            continue
        x = x0 + math.sin(age * rng.uniform(3, 7) + i) * 44
        w, h = rng.uniform(12, 26) / 2, rng.uniform(7, 16) / 2
        a = age * rng.uniform(4, 11)
        ca, sa = math.cos(a), math.sin(a)
        # drawn as polygons: rotating a small image per chip dominated render time
        d.polygon([(x + px * ca - py * sa, y + px * sa + py * ca)
                   for px, py in ((-w, -h), (w, -h), (w, h), (-w, h))],
                  fill=(*rng.choice(palette), 235))
    img.alpha_composite(layer)


def hearts(img, t, strength, seed=11, count=16):
    """Warm/sad payoff: soft hearts drifting up."""
    if t < 0 or strength <= 0.05:
        return
    rng = _rng(seed)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i in range(int(count * strength)):
        delay = rng.uniform(0, 1.1)
        age = t - delay
        if age < 0:
            continue
        x = rng.uniform(img.width * 0.12, img.width * 0.88) + math.sin(age * 2.2 + i) * 40
        y = img.height * 0.78 - age * rng.uniform(150, 290)
        if y < -70:
            continue
        s = rng.uniform(22, 46)
        alpha = int(210 * max(0.0, min(1.0, age * 2)) * max(0.0, 1 - age / 3.4))
        col = (255, rng.randint(90, 150), rng.randint(140, 190), alpha)
        for dx in (-s * 0.28, s * 0.28):
            d.ellipse([x + dx - s * 0.3, y - s * 0.28, x + dx + s * 0.3, y + s * 0.3], fill=col)
        d.polygon([(x - s * 0.56, y + s * 0.06), (x + s * 0.56, y + s * 0.06), (x, y + s * 0.72)],
                  fill=col)
    img.alpha_composite(layer)


_FOG_CACHE = {}
FOG_FRAMES = 24          # one slow loop, reused all video long
FOG_PERIOD = 4.0         # seconds per loop


def _fog_bank(size, strength, seed=5):
    """Pre-render the mist loop once at 1/4 scale (blur is far too slow per frame)."""
    key = (size, round(strength, 2), seed)
    bank = _FOG_CACHE.get(key)
    if bank is not None:
        return bank
    w, h = size[0] // 4, size[1] // 4
    bank = []
    for f in range(FOG_FRAMES):
        t = FOG_PERIOD * f / FOG_FRAMES
        rng = _rng(seed)
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        for i in range(7):
            phase = rng.uniform(0, math.tau)
            y = h * (0.62 + 0.055 * i) + math.sin(t * 0.55 + phase) * 7
            rx = w * rng.uniform(0.45, 0.85)
            ry = rng.uniform(22, 48)
            x = w / 2 + math.sin(t * 0.3 + phase) * 38
            d.ellipse([x - rx, y - ry, x + rx, y + ry],
                      fill=(180, 190, 215, int(30 * strength)))
        layer = layer.filter(ImageFilter.GaussianBlur(12)).resize(size, Image.BILINEAR)
        bank.append(layer)
    _FOG_CACHE[key] = bank
    return bank


def fog(img, t, strength, seed=5):
    """Horror: slow creeping mist along the bottom third (served from a cached loop)."""
    if strength <= 0.05:
        return
    bank = _fog_bank(img.size, strength, seed)
    img.alpha_composite(bank[int(t / FOG_PERIOD * FOG_FRAMES) % FOG_FRAMES])


def sparkle_burst(img, t, strength, seed=17, count=20):
    """Proud/excited beat: four-point stars popping outward."""
    k = fade(t, 0.75) * strength
    if k <= 0.03:
        return
    rng = _rng(seed)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = img.width / 2, img.height * 0.40
    for i in range(count):
        a = rng.uniform(0, math.tau)
        dist = ease_out(min(1.0, t / 0.5)) * rng.uniform(140, 440)
        x, y = cx + math.cos(a) * dist, cy + math.sin(a) * dist * 0.8
        r = rng.uniform(9, 22) * k
        col = (255, 232, 120, int(240 * k))
        d.line([x - r, y, x + r, y], fill=col, width=max(1, int(5 * k)))
        d.line([x, y - r, x, y + r], fill=col, width=max(1, int(5 * k)))
    img.alpha_composite(layer)


def rain_streaks(img, t, strength, seed=23, count=90):
    """Sad atmosphere: thin diagonal drizzle."""
    if strength <= 0.05:
        return
    rng = _rng(seed)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i in range(int(count * strength)):
        speed = rng.uniform(900, 1500)
        x0 = rng.uniform(-100, img.width)
        y = (rng.uniform(0, img.height) + t * speed) % (img.height + 200) - 100
        length = rng.uniform(26, 62)
        d.line([x0, y, x0 + 13, y + length], fill=(190, 215, 255, int(70 * strength)), width=2)
    img.alpha_composite(layer)


# ---------------------------------------------------------------- full-frame grades
def vignette_mask(size, strength=0.55):
    """Cached-friendly radial darkening mask; multiply over the frame."""
    w, h = size
    mask = Image.new("L", (w // 8, h // 8), 0)
    d = ImageDraw.Draw(mask)
    d.ellipse([-w // 24, -h // 24, w // 8 + w // 24, h // 8 + h // 24], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(26)).resize((w, h), Image.BILINEAR)
    layer = Image.new("RGBA", (w, h), (0, 0, 0, int(225 * strength)))
    layer.putalpha(Image.eval(mask, lambda v: int((255 - v) * strength)))
    return layer


def zoom_frame(img, scale, dx=0, dy=0):
    """Push-in / punch-zoom without changing the output resolution."""
    if abs(scale - 1.0) < 0.002 and dx == 0 and dy == 0:
        return img
    w, h = img.size
    nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
    big = img.resize((nw, nh), Image.BILINEAR)
    left = max(0, min(nw - w, (nw - w) // 2 + dx))
    top = max(0, min(nh - h, (nh - h) // 2 + dy))
    return big.crop((left, top, left + w, top + h))


# ---------------------------------------------------------------- emotion routing
# Which effect fires for which emotion, and how long it lasts from line start.
EMOTION_FX = {
    "shocked":   [("speed_lines", 0.45), ("impact_flash", 0.16)],
    "panic":     [("speed_lines", 0.40)],
    "scared":    [("speed_lines", 0.30)],
    "angry":     [("impact_flash", 0.14)],
    "excited":   [("sparkle_burst", 0.75)],
    "proud":     [("sparkle_burst", 0.75)],
    "happy":     [],
    "crying":    [],
    "sad":       [],
    "confused":  [],
    "sly":       [],
    "smug":      [],
    "disgust":   [],
    "neutral":   [],
}

GENRE_AMBIENT = {"horror": "fog", "sad": "rain_streaks", "comedy": None}

PUNCH_FX = {"comedy": "confetti", "sad": "hearts", "horror": None}

_EFFECTS = {
    "speed_lines": speed_lines, "impact_flash": impact_flash, "confetti": confetti,
    "hearts": hearts, "fog": fog, "sparkle_burst": sparkle_burst, "rain_streaks": rain_streaks,
}


def apply_line_fx(img, emotion, dt_line, strength, genre="comedy"):
    """Draw whichever effects this line's emotion triggers."""
    for name, dur in EMOTION_FX.get(emotion, []):
        if 0 <= dt_line <= dur + 0.05:
            colour = (255, 215, 215) if genre == "horror" else (255, 255, 255)
            fn = _EFFECTS[name]
            if name in ("speed_lines", "impact_flash"):
                fn(img, dt_line, strength, color=colour)
            else:
                fn(img, dt_line, strength)


def apply_ambient(img, genre, t, strength=1.0):
    name = GENRE_AMBIENT.get(genre)
    if name:
        _EFFECTS[name](img, t, strength)


def apply_punch_fx(img, genre, dt_punch, strength=1.0):
    name = PUNCH_FX.get(genre)
    if name and dt_punch >= 0:
        _EFFECTS[name](img, dt_punch, strength)
