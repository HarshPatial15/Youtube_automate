"""
animator.py v2: makes the video feel like a real cartoon channel.

Visuals
- Bobo, a talking cartoon character: mouth follows the voice, blinks, looks around,
  7 emotions (neutral/happy/smug/angry/shocked/sad/panic), pop on every new line,
  grand entrance, screen-shake + arms up on the punchline, random outfit each video.
- Cast dialogue stages both characters side-by-side, with a reaction from the listener.
- Emoji stickers that pop in beside Bobo for each joke beat.
- Word-by-word pop captions, spoken word highlighted.
- Hard cuts: background colour changes + white flash on every line.
- Thin progress bar at the top (keeps people watching to the end).
Audio
- Original generated beat (sfx.py) ducked under the voice, whooshes on cuts,
  pops on stickers and a rimshot/boing/ding after the punchline.
  Put your own tracks in a folder called  music/  and they are used instead.
"""
import array
import json
import math
import multiprocessing
import os
import random
import subprocess
import wave
import shutil
import imageio_ffmpeg
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
import cast as cast_model

import faces
import sfx
import vfx

FPS = 30
CH = 700  # character canvas size
SS = 2  # supersampling
INK = (35, 25, 40)

PALETTES = [
    ((255, 196, 61), (214, 150, 20), (230, 70, 70)),
    ((120, 200, 255), (60, 140, 210), (255, 200, 60)),
    ((255, 140, 170), (210, 90, 125), (90, 90, 220)),
    ((150, 230, 150), (90, 180, 90), (240, 110, 60)),
    ((190, 160, 255), (140, 105, 220), (255, 215, 80)),
    ((255, 160, 90), (215, 115, 45), (60, 120, 220)),
]
GRADIENTS = [
    ("0x1b1b3a", "0x693668", "0xa74482"),
    ("0x0f2027", "0x203a43", "0x2c5364"),
    ("0x42275a", "0x734b6d", "0x1d2b64"),
    ("0x232526", "0x414345", "0x0f9b8e"),
    ("0x30104d", "0x7b2d8e", "0xe94057"),
]
GENRE_BACKDROPS = {
    "horror": ("0x090612", "0x240b24", "0x5c0a1e"),
    "sad": ("0x0d1b2a", "0x1b263b", "0x415a77"),
}
CAST_BACKDROPS = {
    "dadi": ("0x641e46", "0xbc4774", "0xf5b35c"),
    "dada": ("0x1d3557", "0x457b9d", "0xe9c46a"),
    "chintu": ("0x12304a", "0x2374ab", "0x5bc0be"),
    "pinky": ("0x4a1942", "0xb5179e", "0xff70a6"),
    "mummy": ("0x173f35", "0x2a9d8f", "0xf4a261"),
    "papa": ("0x1d3557", "0x3a86ff", "0x8338ec"),
    "bobo": ("0x42275a", "0x734b6d", "0xe94057"),
}
# raise_  eyebrow height      tilt   eyebrow angle        idle  closed-mouth shape
# pupil   pupil size multiplier asym   one-brow offset      extra face decoration
# lean    body lean degrees     bounce idle bob multiplier
EMOTIONS = {
    "neutral":  dict(raise_=0,  tilt=0,   idle="flat",     pupil=1.00, extra=None,    asym=0,  lean=0,    bounce=1.0),
    "happy":    dict(raise_=8,  tilt=0,   idle="smile",    pupil=1.10, extra=None,    asym=0,  lean=0,    bounce=1.25),
    "smug":     dict(raise_=0,  tilt=0,   idle="smirk",    pupil=0.90, extra=None,    asym=22, lean=-4,   bounce=0.8),
    "angry":    dict(raise_=-6, tilt=16,  idle="frown",    pupil=0.80, extra="vein",  asym=0,  lean=7,    bounce=1.3),
    "shocked":  dict(raise_=30, tilt=0,   idle="o",        pupil=0.55, extra="sweat", asym=0,  lean=-8,   bounce=1.4),
    "sad":      dict(raise_=4,  tilt=-14, idle="frown",    pupil=1.15, extra="tear",  asym=0,  lean=5,    bounce=0.55),
    "panic":    dict(raise_=24, tilt=-8,  idle="wobble",   pupil=0.60, extra="sweat", asym=0,  lean=0,    bounce=1.6),
    # --- added in the expanded emotion pass ---
    "confused": dict(raise_=12, tilt=-10, idle="squiggle", pupil=1.05, extra="quest", asym=26, lean=-5,   bounce=0.85),
    "excited":  dict(raise_=18, tilt=4,   idle="grin",     pupil=1.20, extra="star",  asym=0,  lean=-6,   bounce=1.55),
    "scared":   dict(raise_=26, tilt=-6,  idle="tremble",  pupil=0.50, extra="sweat", asym=0,  lean=9,    bounce=1.35),
    "crying":   dict(raise_=8,  tilt=-18, idle="sob",      pupil=1.25, extra="tear2", asym=0,  lean=6,    bounce=0.5),
    "proud":    dict(raise_=6,  tilt=6,   idle="smile",    pupil=1.00, extra="star",  asym=0,  lean=-9,   bounce=0.9),
    "sly":      dict(raise_=-4, tilt=10,  idle="smirk",    pupil=0.75, extra=None,    asym=30, lean=-3,   bounce=0.7),
    "disgust":  dict(raise_=-2, tilt=12,  idle="grimace",  pupil=0.85, extra=None,    asym=18, lean=4,    bounce=0.75),
}

# How the LISTENER reacts while someone else is speaking: a real conversation needs
# the silent character to respond, not idle at neutral.
REACTION = {
    "neutral": "neutral", "happy": "happy", "smug": "shocked", "angry": "scared",
    "shocked": "panic", "sad": "sad", "panic": "shocked", "confused": "smug",
    "excited": "happy", "scared": "scared", "crying": "sad", "proud": "smug",
    "sly": "confused", "disgust": "confused",
}
TWO_D_CAST = {"bobo", "dadi"}
STRIP_W, STRIP_H = 1080, 760
EMOJI_FONTS = [
    "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/noto/NotoColorEmoji.ttf",
    "/usr/share/fonts/google-noto-emoji/NotoColorEmoji.ttf",
]


# ------------------------------------------------------------------ helpers
def ease_out_back(x):
    x = max(0.0, min(1.0, x))
    return 1 + 2.70158 * (x - 1) ** 3 + 1.70158 * (x - 1) ** 2


def emoji_image(e, size=210):
    """Emoji as a white-outlined sticker. Returns None if no emoji font is installed."""
    font = None
    for p in EMOJI_FONTS:
        if os.path.exists(p):
            try:
                font = ImageFont.truetype(p, 109)
                break
            except Exception:
                pass
    if not font or not e:
        return None
    try:
        tmp = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        ImageDraw.Draw(tmp).text((20, 20), e, font=font, embedded_color=True)
        box = tmp.getbbox()
        if not box:
            return None
        tmp = tmp.crop(box)
        k = size / max(tmp.size)
        tmp = tmp.resize((max(1, int(tmp.width * k)), max(1, int(tmp.height * k))), Image.LANCZOS)
        pad = 14
        base = Image.new("RGBA", (tmp.width + pad * 2, tmp.height + pad * 2), (0, 0, 0, 0))
        base.paste(tmp, (pad, pad), tmp)
        alpha = base.split()[3].filter(ImageFilter.MaxFilter(13))
        white = Image.new("RGBA", base.size, (255, 255, 255, 255))
        white.putalpha(alpha)
        white.alpha_composite(base)
        return white
    except Exception:
        return None


def audio_levels(audio_path, workdir):
    wav = Path(workdir) / "levels.wav"
    ffmpeg_bin = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([ffmpeg_bin, "-y", "-i", str(audio_path), "-ac", "1", "-ar", "16000",
                    "-f", "wav", str(wav)], check=True, capture_output=True)
    with wave.open(str(wav)) as w:
        raw = w.readframes(w.getnframes())
    samples = array.array("h")
    samples.frombytes(raw)
    spf = 16000 // FPS
    rms = []
    for i in range(0, len(samples) - spf, spf):
        chunk = samples[i:i + spf]
        rms.append(math.sqrt(sum(x * x for x in chunk) / spf))
    if not rms:
        return []
    ref = sorted(rms)[int(len(rms) * 0.9)] or 1.0
    out, prev = [], 0.0
    for r in rms:
        v = min(1.0, r / ref)
        v = 0.0 if v < 0.12 else v
        prev = max(v, prev * 0.62)
        out.append(prev)
    return out


# ------------------------------------------------------------------ the character
def _e(d, cx, cy, rx, ry, fill=None, outline=None, width=0):
    d.ellipse([(cx - rx) * SS, (cy - ry) * SS, (cx + rx) * SS, (cy + ry) * SS],
              fill=fill, outline=outline, width=int(width * SS))


def _line(d, p0, p1, width, fill=INK):
    d.line([p0[0] * SS, p0[1] * SS, p1[0] * SS, p1[1] * SS], fill=fill, width=int(width * SS))
    for p in (p0, p1):
        _e(d, p[0], p[1], width / 2, width / 2, fill=fill)


def _arc(d, box, a0, a1, width=9):
    d.arc([box[0] * SS, box[1] * SS, box[2] * SS, box[3] * SS], a0, a1, fill=INK, width=int(width * SS))


def _blend(a, b, amount):
    return tuple(int(a[i] * (1 - amount) + b[i] * amount) for i in range(3))


def _soft_ellipse(img, box, fill, alpha=235):
    """A smooth, slightly dimensional ellipse with a soft shadow edge."""
    x0, y0, x1, y1 = (int(v) for v in box)
    w, h = max(1, x1 - x0), max(1, y1 - y0)
    temp = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
    td = ImageDraw.Draw(temp)
    td.ellipse((0, 0, w * SS - 1, h * SS - 1),
               fill=(*fill[:3], alpha))
    temp = temp.filter(ImageFilter.GaussianBlur(2 * SS))
    img.alpha_composite(temp, (x0 * SS, y0 * SS))


def _draw_3d_ellipse(d, cx, cy, rx, ry, base, outline=INK, width=7, highlight=True):
    """Cartoon-3D sphere: saturated rim, soft lower shading and glossy highlight."""
    cx, cy, rx, ry = int(cx), int(cy), int(rx), int(ry)
    dark = _blend(base, (35, 25, 45), 0.30)
    mid = _blend(base, (255, 255, 255), 0.08)
    for yy in range(cy - ry, cy + ry + 1, 3):
        amount = max(0.0, min(1.0, (yy - (cy - ry)) / max(1, ry * 2)))
        color = _blend(mid, dark, amount * 0.75)
        rr = int(rx * math.sqrt(max(0.0, 1 - ((yy - cy) / max(1, ry)) ** 2)))
        d.ellipse([(cx - rr) * SS, (yy - 2) * SS, (cx + rr) * SS, (yy + 2) * SS], fill=color)
    _e(d, cx, cy, rx, ry, outline=outline, width=width)
    if highlight:
        _e(d, cx - rx * 0.35, cy - ry * 0.42, max(8, rx * 0.18), max(8, ry * 0.12),
           fill=(255, 255, 255, 185))


def draw_char(t, lvl, style, emo, punch, speaker="bobo", gaze_x=0.0, intensity=1.0):
    """One character frame. `intensity` (0..1) scales how hard the emotion is played,
    so the writer can ask for a small worry or a full meltdown with the same emotion."""
    intensity = max(0.15, min(1.4, intensity))
    emo = dict(emo)
    for k in ("raise_", "tilt", "asym", "lean"):
        emo[k] = emo.get(k, 0) * intensity
    emo["pupil"] = 1.0 + (emo.get("pupil", 1.0) - 1.0) * intensity
    emo.setdefault("bounce", 1.0)
    img = Image.new("RGBA", (CH * SS, CH * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    body, shade, accent = style["body"], style["shade"], style["accent"]
    cast_info = cast_model.CAST.get(speaker)
    look = cast_info.get("look") if cast_info else None
    if look:
        body = look["skin"]
        shade = look["outfit"]
        accent = look.get("accent", shade)
    bob = math.sin(t * 7) * 6 * emo["bounce"] - lvl * 14
    sx, sy = 1 - 0.05 * lvl, 1 + 0.07 * lvl
    hx, hy = 350, 300 + bob

    # Ground shadow and soft depth make the character feel like a 3D puppet.
    _soft_ellipse(img, (190, 685 + bob * 0.25, 510, 720 + bob * 0.25),
                  (20, 16, 35), alpha=90)

    # arms
    for side in (-1, 1):
        sh = (350 + side * 125, 560 + bob)
        if punch:
            hand = (350 + side * (190 + 20 * math.sin(t * 14)), 360 + bob + 18 * math.sin(t * 14 + side))
        else:
            lift = lvl * (110 if side == 1 else 40) + 8 * math.sin(t * 5 + side)
            hand = (350 + side * (205 + 25 * lvl), 650 + bob - lift)
        _line(d, sh, hand, 34, fill=INK)
        _line(d, sh, hand, 22, fill=_blend(body, (255, 255, 255), 0.10))
        _draw_3d_ellipse(d, hand[0], hand[1], 24, 24, body, width=5)

    # torso + head
    _draw_3d_ellipse(d, 350, 600 + bob * 0.5, 135, 95, shade, width=7)
    _draw_3d_ellipse(d, hx, hy, 235 * sx, 215 * sy, body, width=8)
    for side in (-1, 1):
        _e(d, hx + side * 140, hy + 60, 30, 19, fill=(255, 135, 155, 210),
           outline=(180, 70, 100), width=2)

    # eyes + brows
    blink_phase = t % 3.4
    blink = 1 - abs(blink_phase - 0.08) / 0.08 if blink_phase < 0.16 else 0.0
    gx, gy = gaze_x + math.sin(t * 0.9) * 6, math.cos(t * 1.3) * 5
    for side in (-1, 1):
        ex, ey = hx + side * 78, hy - 28
        ry = max(5, 62 * (1 - blink))
        _e(d, ex, ey, 52, ry, fill=(255, 255, 255), outline=INK, width=6)
        if ry > 22:
            pr = 23 * emo["pupil"]
            px, py = ex + gx, ey + gy
            eye_color = (55, 75, 95) if look else INK
            _draw_3d_ellipse(d, px, py, pr, pr, eye_color, width=4, highlight=True)
            _e(d, px - 7, py - 8, 7, 7, fill=(255, 255, 255))
        rz = emo["raise_"] + 8 * lvl + (10 if punch else 0) + (emo["asym"] if side == 1 else 0)
        a = emo["tilt"] * (1.0 - 0.5 * lvl)
        by = ey - 85 - rz
        _line(d, (ex - 42, by + side * a), (ex + 42, by - side * a), 12)

    # mouth
    mx, my = hx, hy + 105
    if lvl < 0.08:
        idle = emo["idle"]
        if idle == "smile":
            _arc(d, (mx - 62, my - 38, mx + 62, my + 28), 15, 165)
        elif idle == "frown":
            _arc(d, (mx - 52, my + 5, mx + 52, my + 65), 200, 340)
        elif idle == "smirk":
            _arc(d, (mx - 40, my - 30, mx + 80, my + 20), 20, 110)
        elif idle == "o":
            _e(d, mx, my + 10, 24, 30, fill=(120, 30, 50), outline=INK, width=7)
        elif idle == "wobble":
            pts = [(mx - 55 + i * 22, my + 12 + (9 if i % 2 else -9)) for i in range(6)]
            d.line([(x * SS, y * SS) for x, y in pts], fill=INK, width=8 * SS, joint="curve")
        elif idle == "squiggle":          # confused: lopsided wavy mouth
            pts = [(mx - 48 + i * 24, my + 10 + (7 if i % 2 else -7) + i * 2) for i in range(5)]
            d.line([(x * SS, y * SS) for x, y in pts], fill=INK, width=8 * SS, joint="curve")
        elif idle == "grin":              # excited/proud: wide open grin with teeth
            _e(d, mx, my + 8, 72, 44, fill=(120, 30, 50), outline=INK, width=7)
            d.rectangle([(mx - 66) * SS, (my - 30) * SS, (mx + 66) * SS, (my - 6) * SS],
                        fill=(255, 255, 255))
            _arc(d, (mx - 72, my - 36, mx + 72, my + 52), 10, 170)
        elif idle == "tremble":           # scared: small shivering worried mouth
            shake = 4 * math.sin(t * 34)
            pts = [(mx - 44 + i * 22, my + 6 + shake * (1 if i % 2 else -1)
                    + (6 if i % 2 else -6)) for i in range(5)]
            d.line([(x * SS, y * SS) for x, y in pts], fill=INK, width=8 * SS, joint="curve")
            _arc(d, (mx - 52, my + 22, mx + 52, my + 74), 200, 340, width=6)
        elif idle == "sob":               # crying: open wailing mouth
            _e(d, mx, my + 18, 40, 34 + 6 * math.sin(t * 7), fill=(120, 30, 50),
               outline=INK, width=7)
            _arc(d, (mx - 56, my + 30, mx + 56, my + 86), 200, 340)
        elif idle == "grimace":           # disgust: clenched zigzag
            pts = [(mx - 52 + i * 21, my + 10 + (11 if i % 2 else -11)) for i in range(6)]
            d.line([(x * SS, y * SS) for x, y in pts], fill=INK, width=9 * SS)
            d.rectangle([(mx - 46) * SS, (my - 2) * SS, (mx + 46) * SS, (my + 6) * SS],
                        fill=(255, 255, 255))
        else:
            _line(d, (mx - 40, my + 8), (mx + 40, my + 8), 9)
    else:
        mh = 8 + 98 * lvl
        _e(d, mx, my + mh / 4, 58 - 8 * lvl, mh / 2, fill=(120, 30, 50), outline=INK, width=7)
        if mh > 44:
            _e(d, mx, my + mh * 0.62, 30, min(20, mh * 0.2), fill=(255, 120, 140))

    # emotion extras
    extra = emo["extra"]
    if extra == "sweat":
        x, y = hx + 178, hy - 110 + 10 * math.sin(t * 4)
        d.polygon([(x * SS, (y - 30) * SS), ((x - 17) * SS, (y + 6) * SS), ((x + 17) * SS, (y + 6) * SS)],
                  fill=(120, 200, 255))
        _e(d, x, y + 8, 17, 17, fill=(120, 200, 255), outline=INK, width=4)
    elif extra == "vein":
        x, y = hx + 150, hy - 165
        for a0, b0 in (((-18, -6), (-4, -6)), ((-4, -6), (-4, -20)), ((18, 6), (4, 6)), ((4, 6), (4, 20))):
            _line(d, (x + a0[0], y + a0[1]), (x + b0[0], y + b0[1]), 7, fill=(225, 40, 40))
    elif extra == "tear":
        _e(d, hx - 96, hy + 28 + (t * 70) % 45, 9, 14, fill=(120, 200, 255), outline=INK, width=3)
    elif extra == "tear2":   # crying: a stream from both eyes
        for side in (-1, 1):
            for k in range(3):
                drop = (t * 150 + k * 30) % 110
                _e(d, hx + side * 92, hy + 20 + drop, 8 + k, 13 + k,
                   fill=(120, 200, 255, 220), outline=INK, width=2)
    elif extra == "quest":   # confused: floating question mark
        qx, qy = hx + 252, hy - 152 + 9 * math.sin(t * 3)
        _arc(d, (qx - 26, qy - 34, qx + 26, qy + 10), 160, 20, width=9)
        _line(d, (qx + 4, qy + 8), (qx + 4, qy + 26), 9)
        _e(d, qx + 4, qy + 42, 6, 6, fill=INK)
    elif extra == "star":    # excited/proud: twinkles by the head
        for sx0, sy0, ph in ((hx - 196, hy - 150, 0.0), (hx + 196, hy - 125, 1.7)):
            r_sp = 13 + 6 * math.sin(t * 9 + ph)
            _line(d, (sx0 - r_sp, sy0), (sx0 + r_sp, sy0), 6, fill=(255, 225, 80))
            _line(d, (sx0, sy0 - r_sp), (sx0, sy0 + r_sp), 6, fill=(255, 225, 80))
    if punch and emo["idle"] in ("smile", "grin"):
        # Happy sparkles on heartwarming/comedy punchline
        for sx0, sy0 in ((hx - 175, hy - 140), (hx + 175, hy - 135)):
            r_sp = 10 + 4 * math.sin(t * 12)
            _line(d, (sx0 - r_sp, sy0), (sx0 + r_sp, sy0), 5, fill=(255, 225, 80))
            _line(d, (sx0, sy0 - r_sp), (sx0, sy0 + r_sp), 5, fill=(255, 225, 80))

    # Fixed cast looks use their designed accessories; Bobo keeps a random outfit.
    acc = look["acc"] if look else style["acc"]
    accessories = set(acc.split("+"))
    hair = look["hair"] if look else (70, 40, 30)
    if look:
        if accessories & {"hair", "pigtails", "bun"}:
            d.pieslice([(hx - 208) * SS, (hy - 228) * SS, (hx + 208) * SS, (hy - 50) * SS],
                       180, 360, fill=hair, outline=INK, width=7 * SS)
        if "bun" in accessories:
            _e(d, hx, hy - 242, 46, 46, fill=hair, outline=INK, width=7)
        if "pigtails" in accessories:
            for side in (-1, 1):
                _e(d, hx + side * 222, hy - 105, 46, 52, fill=hair, outline=INK, width=7)
                _e(d, hx + side * 200, hy - 150, 19, 19, fill=accent, outline=INK, width=4)
        if "spiky" in accessories:
            points = [(hx - 183, hy - 135), (hx - 190, hy - 215), (hx - 120, hy - 175),
                      (hx - 85, hy - 262), (hx - 20, hy - 197), (hx + 40, hy - 272),
                      (hx + 95, hy - 190), (hx + 160, hy - 252), (hx + 186, hy - 150),
                      (hx + 183, hy - 135)]
            d.polygon([(x * SS, y * SS) for x, y in points], fill=hair, outline=INK, width=7 * SS)
        if "bald_sides" in accessories:
            for side in (-1, 1):
                _e(d, hx + side * 205, hy - 45, 38, 52, fill=hair, outline=INK, width=6)
        if "topi" in accessories:
            points = [(hx - 190, hy - 148), (hx - 138, hy - 236),
                      (hx + 138, hy - 236), (hx + 190, hy - 148)]
            d.polygon([(x * SS, y * SS) for x, y in points],
                      fill=(250, 250, 250), outline=INK, width=7 * SS)
        if "bindi" in accessories:
            _e(d, hx, hy - 112, 11, 11, fill=(210, 30, 50))
        if "wrinkles" in accessories:
            for offset in (190, 160):
                d.arc([(hx - 85) * SS, (hy - offset) * SS,
                       (hx + 85) * SS, (hy - offset + 40) * SS],
                      200, 340, fill=(150, 105, 85), width=4 * SS)
        for side in (-1, 1):
            ex, ey = hx + side * 78, hy - 28
            rz = emo["raise_"] + 8 * lvl + (10 if punch else 0) + (emo["asym"] if side == 1 else 0)
            angle = emo["tilt"] * (1.0 - 0.5 * lvl)
            by = ey - 85 - rz
            _line(d, (ex - 42, by + side * angle), (ex + 42, by - side * angle), 12)
    if "mustache" in accessories:
        _e(d, mx - 32, hy + 72, 46, 17, fill=hair, outline=INK, width=3)
        _e(d, mx + 32, hy + 72, 46, 17, fill=hair, outline=INK, width=3)
    if "glasses" in accessories:
        for side in (-1, 1):
            _e(d, hx + side * 78, hy - 28, 70, 70, outline=INK, width=9)
        _line(d, (hx - 10, hy - 30), (hx + 10, hy - 30), 9)
    if "beanie" in accessories or "cap" in accessories:
        d.pieslice([(hx - 225) * SS, (hy - 290) * SS, (hx + 225) * SS, hy * SS],
                   180, 360, fill=accent, outline=INK, width=7 * SS)
        if "beanie" in accessories:
            d.rounded_rectangle([(hx - 236) * SS, (hy - 175) * SS,
                                 (hx + 236) * SS, (hy - 118) * SS],
                                radius=26 * SS, fill=tuple(min(255, c + 30) for c in accent),
                                outline=INK, width=7 * SS)
            _e(d, hx, hy - 292, 32, 32, fill=(255, 255, 255), outline=INK, width=6)
        else:
            d.polygon([((hx - 30) * SS, (hy - 150) * SS), ((hx + 265) * SS, (hy - 128) * SS),
                       ((hx + 250) * SS, (hy - 98) * SS), ((hx - 30) * SS, (hy - 120) * SS)],
                      fill=tuple(max(0, c - 40) for c in accent), outline=INK, width=6 * SS)
    if "none" in accessories:
        for offset in (-35, 0, 35):
            _line(d, (hx + offset, hy - 208), (hx + offset * 1.9, hy - 262 + abs(offset) * 0.2), 9)
    return img.reduce(SS)


def _pose_sprite(sprite, t, motion, phase, size, lean=0.0):
    """Scale and rotate in a single pass (separate passes cost about 3x as much)."""
    motion = max(0.0, min(1.0, motion))
    side = max(1.0, size * (1 + 0.04 * math.sin(t * 5 + phase) + 0.035 * motion))
    angle = math.radians(4.5 * math.sin(t * 3.4 + phase) + 2.5 * motion + lean)
    k = sprite.width / side
    ca, sa = math.cos(angle), math.sin(angle)
    out = int(side * (abs(ca) + abs(sa))) + 1
    half, mid = out / 2, sprite.width / 2
    a, b, d, e = ca * k, -sa * k, sa * k, ca * k
    posed = sprite.transform((out, out), Image.AFFINE,
                             (a, b, mid - (a + b) * half, d, e, mid - (d + e) * half),
                             resample=Image.BILINEAR)
    return posed, int(13 * math.sin(t * 6 + phase) - 10 * motion)


def compose(base, t, dt_line, sticker, dt_sticker, punch_dt, companion=None, speaker="bobo",
            cast_size=1.0, motion=0.0, companion_speaker=None):
    """Apply entrance, per-line pop, punchline shake, then sticker."""
    s = cast_size * (1.0 + 0.12 * math.exp(-10 * dt_line))
    if t < 0.45:
        s *= max(0.05, ease_out_back(t / 0.45))
    canvas = Image.new("RGBA", (CH, CH), (0, 0, 0, 0))
    if companion is not None:
        im, active_bob = _pose_sprite(base, t, motion, 0.0, 490)
        ct, companion_bob = _pose_sprite(companion, t, 0.12, 2.2, 450)
        canvas.alpha_composite(im, (max(0, (490 - im.width) // 2),
                                    max(0, 100 + active_bob + (490 - im.height) // 2)))
        canvas.alpha_composite(ct, (max(0, 280 + (450 - ct.width) // 2),
                                    max(0, 130 + companion_bob + (450 - ct.height) // 2)))
    else:
        im = base if abs(s - 1) < 0.003 else base.resize((int(CH * s), int(CH * s)), Image.BILINEAR)
        ox = (CH - im.width) // 2
        oy = CH - im.height
        if 0 <= punch_dt < 0.5:
            ox += int(random.uniform(-9, 9) * (1 - punch_dt / 0.5))
            oy += int(random.uniform(-7, 7) * (1 - punch_dt / 0.5))
        canvas.paste(im, (ox, oy), im)
    if speaker != "bobo":
        label = cast_model.CAST.get(speaker, cast_model.CAST["bobo"])["label"].upper()
        d = ImageDraw.Draw(canvas)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 38)
        except OSError:
            font = ImageFont.load_default()
        box = d.textbbox((0, 0), label, font=font)
        x, y = (245 if companion is not None else CH // 2) - (box[2] - box[0]) // 2, 595
        pad = 18
        d.rounded_rectangle((x - pad, y - 8, x + box[2] - box[0] + pad, y + box[3] + 10),
                            radius=22, fill=(255, 255, 255, 235), outline=INK, width=5)
        d.text((x, y), label, font=font, fill=INK)
    if companion is not None and companion_speaker and companion_speaker != "bobo":
        label = cast_model.CAST.get(companion_speaker, cast_model.CAST["bobo"])["label"].upper()
        d = ImageDraw.Draw(canvas)
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 34)
        except OSError:
            font = ImageFont.load_default()
        box = d.textbbox((0, 0), label, font=font)
        x, y = 505 - (box[2] - box[0]) // 2, 595
        pad = 16
        d.rounded_rectangle((x - pad, y - 8, x + box[2] - box[0] + pad, y + box[3] + 10),
                            radius=20, fill=(255, 255, 255, 235), outline=INK, width=5)
        d.text((x, y), label, font=font, fill=INK)
    if sticker is not None and dt_sticker >= 0:
        k = max(0.05, ease_out_back(dt_sticker / 0.28)) * (1 + 0.04 * math.sin(t * 8))
        st = sticker.resize((max(1, int(sticker.width * k)), max(1, int(sticker.height * k))), Image.BILINEAR)
        st = st.rotate(9 * math.sin(t * 5), expand=True, resample=Image.BILINEAR)
        x = max(8, min(CH - st.width - 8, 80 - st.width // 2))
        y = max(8, min(CH - st.height - 8, 18))
        canvas.alpha_composite(st, (x, y))
    return canvas


def _blit(dst, src, x, y):
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(dst.width, x + src.width), min(dst.height, y + src.height)
    if x1 > x0 and y1 > y0:
        dst.alpha_composite(src.crop((x0 - x, y0 - y, x1 - x, y1 - y)), (x0, y0))


def _label(draw, text, cx, y, size, active=False):
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    except OSError:
        font = ImageFont.load_default()
    box = draw.textbbox((0, 0), text, font=font)
    width, padding = box[2] - box[0], 16
    x = cx - width // 2
    fill = (255, 220, 70, 245) if active else (255, 255, 255, 200)
    draw.rounded_rectangle((x - padding, y - 8, x + width + padding, y + box[3] + 10),
                           radius=20, fill=fill, outline=INK, width=6 if active else 4)
    draw.text((x, y), text, font=font, fill=INK)


COUNTER = 165  # height of the counter inside the human cast strip


def _counter(draw, top, bottom):
    """Wooden counter in front of the human cast, whose renders stop at the shins."""
    draw.rectangle([0, top, 1080, bottom], fill=(96, 60, 42, 255))
    draw.rectangle([0, top, 1080, top + 20], fill=(150, 100, 66, 255))
    draw.rectangle([0, top + 20, 1080, top + 28], fill=(66, 40, 28, 255))


def compose_scene(items, t, dt_line, sticker, punch_dt, cam=1.0,
                  strip_h=STRIP_H, base=620, counter=False):
    """Render one or two characters in a transparent 1080x760 scene strip.

    `cam` is the camera push-in: >1 brings the cast closer to the lens, which is how
    the twist line and high-intensity reactions get their emphasis."""
    strip = Image.new("RGBA", (STRIP_W, strip_h), (0, 0, 0, 0))
    if len(items) == 1:
        item = items[0]
        size = cast_model.CAST.get(item["speaker"], cast_model.CAST["bobo"])["size"] * cam
        canvas = compose(item["img"], t, dt_line, sticker, dt_line, punch_dt,
                         speaker=item["speaker"], cast_size=size, motion=item["motion"])
        side = int(base * 1.35 * cam)
        _blit(strip, canvas.resize((side, side), Image.BILINEAR),
              (STRIP_W - side) // 2, strip_h - side)
        return strip

    positions = (280, 800)
    draw = ImageDraw.Draw(strip)
    active_x = positions[0]
    for index in sorted(range(len(items)), key=lambda i: items[i]["speaking"]):
        item = items[index]
        elapsed = t - 0.14 * index
        if elapsed < 0:
            continue
        size = cast_model.CAST.get(item["speaker"], cast_model.CAST["bobo"])["size"]
        focus_scale = 1.07 if item["speaking"] else 0.90
        pop = 1.0 + (0.09 * math.exp(-10 * dt_line) if item["speaking"] else 0.0)
        entrance = max(0.05, ease_out_back(elapsed / 0.45)) if elapsed < 0.45 else 1.0
        # Lean toward each other when speaking, plus the emotion's own body lean, so the
        # posture itself carries the feeling (proud leans back, scared recoils).
        lean = (-3.5 if index == 0 else 3.5) if item["speaking"] else (1.8 if index == 0 else -1.8)
        lean += item.get("lean", 0.0) * (0.35 if index == 0 else -0.35)
        sprite, bob = _pose_sprite(
            item["img"], t, item["motion"], index * 2.2,
            max(40, int(base * size * focus_scale * pop * entrance * cam)), lean=lean,
        )
        x = positions[index] - sprite.width // 2
        y = strip_h - 44 - sprite.height + bob
        if 0 <= punch_dt < 0.5:
            x += int(random.uniform(-9, 9) * (1 - punch_dt / 0.5))
            y += int(random.uniform(-7, 7) * (1 - punch_dt / 0.5))
        _blit(strip, sprite, x, y)
        if item["speaking"]:
            active_x = positions[index]

    if counter:
        _counter(draw, strip_h - COUNTER, strip_h)
    for index, item in enumerate(items):
        if t - 0.14 * index >= 0.3:
            label = cast_model.CAST.get(item["speaker"], cast_model.CAST["bobo"])["label"].upper()
            _label(draw, label, positions[index], strip_h - 56, 46, active=item["speaking"])
    if sticker is not None and dt_line >= 0:
        scale = max(0.05, ease_out_back(dt_line / 0.28)) * (1 + 0.04 * math.sin(t * 8))
        sticker = sticker.resize(
            (max(1, int(sticker.width * scale)), max(1, int(sticker.height * scale))),
            Image.BILINEAR,
        )
        sticker = sticker.rotate(9 * math.sin(t * 5), expand=True, resample=Image.BILINEAR)
        _blit(strip, sticker, int(active_x + 120 - sticker.width // 2), 14)
    return strip


# ------------------------------------------------------------------ captions + cuts + progress
# YouTube Shorts draws its own UI over the frame: channel row, title and buttons sit in
# roughly the bottom 330px, the top ~160px holds the back/more row. Anything we want the
# viewer to actually read has to live between those bands.
SAFE_TOP = 230
SAFE_BOTTOM = 1920 - 390


def build_captions(lines, durs, starts, total, lang, font, title=None, genre="comedy",
                   loop_seam=True, word_marks=None, caption_y=560):
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},104,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,10,3,5,70,70,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    def tm(x):
        return f"{int(x // 3600)}:{int(x % 3600 // 60):02d}:{x % 60:05.2f}"

    ev = []
    # progress bar (grows across the whole video)
    ev.append(f"Dialogue: 5,{tm(0)},{tm(total)},Default,,0,0,0,,"
              f"{{\\an7\\pos(0,0)\\p1\\bord0\\shad0\\1c&H00D5FF&\\fscx1\\t(0,{int(total * 1000)},\\fscx100)}}"
              f"m 0 0 l 1080 0 1080 16 0 16{{\\p0}}")
    # white flash on every cut
    for st in starts[1:]:
        ev.append(f"Dialogue: 4,{tm(st)},{tm(st + 0.22)},Default,,0,0,0,,"
                  f"{{\\an7\\pos(0,0)\\p1\\bord0\\shad0\\1c&HFFFFFF&\\alpha&H60&\\fad(0,200)}}"
                  f"m 0 0 l 1080 0 1080 1920 0 1920{{\\p0}}")

    # top hook banner in first ~2.5s to stop scrollers even on mute
    if title:
        hook_txt = title.replace("#Shorts", "").replace("#shorts", "").replace("{", "(").replace("}", ")").strip()
        hook_txt = "".join(ch for ch in hook_txt if ord(ch) < 0x2600).strip()  # emoji draw as boxes
        if len(hook_txt) > 44:
            hook_txt = hook_txt[:41].rstrip() + "..."
        hook_end = min(2.6, max(1.2, total * 0.35))
        ev.append(f"Dialogue: 3,{tm(0)},{tm(hook_end)},Default,,0,0,0,,"
                  f"{{\\an5\\pos(540,{SAFE_TOP})\\fs58\\1c&H00D5FF&\\3c&H000000&\\bord8\\shad2"
                  f"\\fscx85\\fscy85\\t(0,120,\\fscx100\\fscy100)\\fad(0,220)}}{hook_txt}")

    # subscribe CTA pill during the final punchline + tail
    cta_start = max(0.0, total - 1.9)
    cta_map = {
        "horror": ("❤️ LIKE & SUBSCRIBE FOR SCARY TALES", "पसंद आए तो ❤️ LIKE + SUBSCRIBE"),
        "sad": ("❤️ LIKE & SUBSCRIBE FOR MORE STORIES", "दिल छुआ तो ❤️ LIKE + SUBSCRIBE"),
        "comedy": ("❤️ LIKE & SUBSCRIBE FOR MORE", "❤️ LIKE + SUBSCRIBE"),
    }
    cta_en, cta_hi = cta_map.get(genre, cta_map["comedy"])
    cta_text = cta_en if lang == "en" else cta_hi
    ev.append(f"Dialogue: 3,{tm(cta_start)},{tm(total)},Default,,0,0,0,,"
              f"{{\\an5\\pos(540,{SAFE_TOP})\\fs52\\1c&H00FFFFFF&\\3c&H001E1EE6&\\4c&H80000000&\\bord10\\shad2"
              f"\\fscx80\\fscy80\\t(0,140,\\fscx105\\fscy105)\\t(140,240,\\fscx100\\fscy100)}}{cta_text}")

    # Loop seam: in the last beat, bring line 1 back as a small echo at the top. Shorts
    # replay automatically, so ending on the opening image makes the restart feel
    # deliberate -- that is what pushes average view percentage past 100%.
    if loop_seam and lines:
        seam = lines[0].replace("{", "(").replace("}", ")").strip()
        if len(seam) > 40:
            seam = seam[:37].rstrip() + "..."
        seam_start = max(0.0, total - 1.25)
        ev.append(f"Dialogue: 3,{tm(seam_start)},{tm(total)},Default,,0,0,0,,"
                  f"{{\\an5\\pos(540,{SAFE_TOP + 95})\\fs44\\1c&H00FFFFFF&\\3c&H00000000&\\bord7\\shad1"
                  f"\\alpha&H30&\\fad(260,0)}}{seam}")

    for idx, (line, dur, t) in enumerate(zip(lines, durs, starts)):
        text = line.replace("{", "(").replace("}", ")").replace("\n", " ")
        words = text.split()
        if not words:
            continue

        marks = (word_marks or [None] * len(lines))[idx] if word_marks else None
        if marks and len(marks) >= max(2, len(words) // 2):
            # Real timings from the speech engine: each word lights up on the frame
            # it is actually spoken, instead of being guessed from its length.
            words = [m[0] for m in marks]
            s_list = [t + m[1] for m in marks]
            e_list = [t + m[2] for m in marks]
        else:
            w = [len(x) + (4 if x[-1] in ",;:" else 7 if x[-1] in ".?!" else 0) + 2 for x in words]
            tot = sum(w)
            s_list, acc = [], 0.0
            for x in w:
                s_list.append(t + dur * acc / tot)
                acc += x
            e_list = s_list[1:] + [t + dur]
        shown = [x.upper() if lang == "en" else x for x in words]
        for ci in range(0, len(words), 3):
            chunk = range(ci, min(ci + 3, len(words)))
            for k in chunk:
                parts = [("{\\c&H00D5FF&}" + shown[j] + "{\\c&HFFFFFF&}") if j == k else shown[j] for j in chunk]
                pop = "{\\an5\\pos(540,%d)\\fscx82\\fscy82\\t(0,110,\\fscx100\\fscy100)}" % caption_y
                ev.append(f"Dialogue: 1,{tm(s_list[k])},{tm(e_list[k])},Default,,0,0,0,,{pop}{' '.join(parts)}")
    return header + "\n".join(ev)


# ------------------------------------------------------------------ render
_ENCODER = None


def video_encoder():
    """Prefer the GPU encoder when ffmpeg exposes one -- NVENC encodes a Short in
    seconds where libx264 takes a minute. Falls back to x264 everywhere else."""
    global _ENCODER
    if _ENCODER is not None:
        return _ENCODER
    x264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]
    nvenc = ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "23", "-b:v", "0"]
    _ENCODER = x264
    if os.getenv("YT_ENCODER", "auto").strip().lower() not in ("x264", "libx264", "cpu"):
        # Being listed by ffmpeg does not mean the GPU works, so encode a few real frames.
        try:
            ffmpeg_bin = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
            ok = subprocess.run(
                [ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                 "color=s=1080x1920:r=30:d=0.2", "-pix_fmt", "yuv420p", *nvenc, "-f", "null", "-"],
                capture_output=True, timeout=30).returncode == 0
            if ok:
                _ENCODER = nvenc
        except Exception:
            pass
    return _ENCODER


def _own_music():
    folder = Path(__file__).parent / "music"
    if not folder.exists():
        return None
    files = [p for p in folder.iterdir() if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg")]
    return random.choice(files) if files else None


def _blender_binary():
    candidates = [
        os.getenv("BLENDER_BIN"),
        shutil.which("blender"),
    ]
    if os.name == "nt":
        candidates.extend((
            r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender\blender.exe",
        ))
    else:
        candidates.extend((
            "/mnt/c/Program Files/Blender Foundation/Blender 5.3/blender.exe",
            "/mnt/c/Program Files/Blender Foundation/Blender/blender.exe",
        ))
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def _blender_path_arg(path, blender):
    """Translate WSL paths when launching the Windows Blender executable."""
    if os.name == "nt" or Path(blender).suffix.lower() != ".exe":
        return str(path)
    wslpath = shutil.which("wslpath")
    if not wslpath:
        raise RuntimeError("wslpath is required to pass WSL file paths to Windows Blender.")
    result = subprocess.run(
        [wslpath, "-w", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def get_3d_sprite(speaker, emotion):
    """Render closed-mouth and talking poses for one real 3D cast character."""
    cache = Path(__file__).parent / "cache" / "3d-cast-v3"
    cache.mkdir(parents=True, exist_ok=True)
    output = cache / f"{speaker}-{emotion}.png"
    talk_output = cache / f"{speaker}-{emotion}-talk.png"
    if output.is_file() and talk_output.is_file():
        try:
            return (Image.open(output).convert("RGBA"),
                    Image.open(talk_output).convert("RGBA"))
        except Exception:
            output.unlink(missing_ok=True)
            talk_output.unlink(missing_ok=True)

    blender = _blender_binary()
    if not blender:
        return None, None
    glb_script = Path(__file__).parent / "blender_glb_cast.py"
    procedural_script = Path(__file__).parent / "blender_cast.py"
    # GLB source tests are preserved for future retraining, but are not production-quality yet.
    script = procedural_script if procedural_script.is_file() else glb_script
    script_arg = _blender_path_arg(script, blender)
    output_arg = _blender_path_arg(output, blender)
    result = subprocess.run(
        [blender, "--background", "--python", script_arg, "--",
         "--character", speaker, "--emotion", emotion, "--output", output_arg,
         "--talk-output", _blender_path_arg(talk_output, blender)],
        capture_output=True,
        text=True,
    )
    if result.returncode == 0 and output.is_file() and talk_output.is_file():
        try:
            return (Image.open(output).convert("RGBA"),
                    Image.open(talk_output).convert("RGBA"))
        except Exception:
            pass
    print(f"3D sprite unavailable for {speaker}/{emotion}:",
          (result.stderr or result.stdout)[-600:])
    return None, None


HUMAN_CACHE = Path(__file__).parent / "cache" / "human-v2"


HUMAN_FRAMES = int(os.getenv("YT_HUMAN_FRAMES", "16"))   # frames in one idle loop
HUMAN_SIZE = int(os.getenv("YT_HUMAN_SIZE", "700"))
HUMAN_LOOP_SECONDS = 1.7                                # how long that loop takes


def human_frame_paths(speaker, emotion, shot="half", size=None, frames=None):
    size = size or HUMAN_SIZE
    frames = frames or HUMAN_FRAMES
    stem = HUMAN_CACHE / f"{speaker}-{emotion}-{shot}-{size}-n{frames}"
    return ([stem.with_name(f"{stem.name}-f{i:02d}.png") for i in range(frames)],
            stem.with_suffix(".json"))


def get_human_cast(needed, shot="half"):
    """{(speaker, emotion): (frames, meta)} for every pose a video needs.

    Missing poses are rendered together in one Blender launch and cached on disk.
    Poses that could not be rendered are left out of the result."""
    HUMAN_CACHE.mkdir(parents=True, exist_ok=True)
    blender = _blender_binary()
    missing = []
    for speaker, emotion in sorted(needed):
        paths, meta_path = human_frame_paths(speaker, emotion, shot)
        if not (meta_path.is_file() and all(fp.is_file() for fp in paths)):
            missing.append((speaker, emotion, meta_path.with_suffix(".png")))
    if missing and blender:
        print(f"Rendering {len(missing)} new 3D poses in Blender (cached afterwards)...")
        jobs = HUMAN_CACHE / f"jobs-{os.getpid()}.json"
        jobs.write_text(json.dumps([
            dict(character=sp, emotion=em, shot=shot, size=HUMAN_SIZE, frames=HUMAN_FRAMES,
                 output=_blender_path_arg(out, blender)) for sp, em, out in missing]), "utf-8")
        script = Path(__file__).parent / "blender_human_cast.py"
        result = subprocess.run(
            [blender, "--background", "--python", _blender_path_arg(script, blender), "--",
             "--jobs", _blender_path_arg(jobs, blender)],
            capture_output=True, text=True, errors="replace")
        jobs.unlink(missing_ok=True)
        if result.stdout.count("HUMAN_RENDER_OK") < len(missing):
            print("Some 3D poses failed:", (result.stderr or result.stdout)[-600:])
    cast = {}
    for speaker, emotion in needed:
        paths, meta_path = human_frame_paths(speaker, emotion, shot)
        try:
            cast[(speaker, emotion)] = ([Image.open(fp).convert("RGBA") for fp in paths],
                                        json.loads(meta_path.read_text("utf-8")))
        except (OSError, ValueError):
            pass
    return cast


_FRAME_FN = None


def _call_frame(i):
    return _FRAME_FN(i)


def _frame_pool(fn):
    """Workers that draw frames in parallel. Fork shares the loaded sprites between them
    instead of copying them, which matters in WSL's limited memory. Windows cannot fork,
    so it renders in one process. YT_WORKERS=1 turns this off."""
    global _FRAME_FN
    workers = int(os.getenv("YT_WORKERS", "0")) or max(1, min(8, (os.cpu_count() or 2) - 1))
    if workers < 2 or "fork" not in multiprocessing.get_all_start_methods():
        return None
    _FRAME_FN = fn
    return multiprocessing.get_context("fork").Pool(workers)


def render(d, idea, durs, total, lang, font, have_bg, visual_mode="human",
           word_marks=None):
    d = Path(d)
    n = len(durs)
    starts = [sum(durs[:i]) for i in range(n)]
    speech_end = sum(durs)

    emotions = (list(idea.get("emotions") or []) + ["neutral"] * n)[:n]
    emotions = [e if e in EMOTIONS else "neutral" for e in emotions]
    # How hard to play each emotion (0..1). Missing values default to a strong-but-not-max 0.8.
    raw_int = (list(idea.get("intensities") or []) + [0.8] * n)[:n]
    intensities = []
    for value in raw_int:
        try:
            intensities.append(max(0.15, min(1.0, float(value))))
        except (TypeError, ValueError):
            intensities.append(0.8)
    # The twist always lands at full force regardless of what the writer asked for.
    if intensities:
        intensities[-1] = max(intensities[-1], 0.95)
    emojis = (list(idea.get("emojis") or []) + [""] * n)[:n]
    stickers = [emoji_image(e, size=135) if e else None for e in emojis]

    speakers = (list(idea.get("speakers") or []) + ["bobo"] * n)[:n]
    speakers = [speaker if speaker in cast_model.CAST else "bobo" for speaker in speakers]
    slot_order = list(dict.fromkeys(speakers))[:2]
    if len(slot_order) == 1 and slot_order[0] != "bobo":
        slot_order.append("bobo")
    speakers = [speaker if speaker in slot_order else slot_order[-1] for speaker in speakers]

    genre = idea.get("genre", "comedy")

    # ---- human mode: one cached 3D body per (character, emotion); the face is
    # drawn in 2D every frame by faces.py so lip-sync costs nothing extra.
    human_cache = {}
    if visual_mode == "human":
        needed = set()
        for i, active_speaker in enumerate(speakers):
            needed.add((active_speaker, emotions[i]))
            listener_emotion = ("panic" if genre == "horror" else "happy") if i == n - 1 \
                else REACTION.get(emotions[i], "neutral")
            for listener in slot_order:
                if listener != active_speaker:
                    needed.add((listener, listener_emotion))
        human_cache = get_human_cast(needed)
        if human_cache:
            idea["visual_mode_used"] = "human"
        else:
            print("Blender unavailable -- falling back to 2D cartoon characters.")
            visual_mode = "2d"

    sprite_cache = {}
    if visual_mode == "3d":
        sprite_keys = set()
        for i, active_speaker in enumerate(speakers):
            if active_speaker not in TWO_D_CAST:
                sprite_keys.add((active_speaker, emotions[i]))
            listener_emotion = "happy" if i == n - 1 else REACTION.get(emotions[i], "neutral")
            for listener in slot_order:
                if listener not in TWO_D_CAST and listener != active_speaker:
                    sprite_keys.add((listener, listener_emotion))
        for speaker, emotion in sprite_keys:
            closed, talking = get_3d_sprite(speaker, emotion)
            sprite_cache[(speaker, emotion, False)] = closed
            sprite_cache[(speaker, emotion, True)] = talking
    available_sprites = list(sprite_cache.values())
    has_2d_cast = bool(set(slot_order) & TWO_D_CAST)
    if visual_mode == "human" and human_cache:
        idea["visual_mode_used"] = "human"
    elif available_sprites and all(sprite is not None for sprite in available_sprites) and not has_2d_cast:
        idea["visual_mode_used"] = "3d"
    elif any(sprite is not None for sprite in available_sprites):
        idea["visual_mode_used"] = "mixed"
    else:
        idea["visual_mode_used"] = "2d"
    print("Cast on screen:", ", ".join(cast_model.CAST[key]["label"] for key in slot_order),
          "| visuals:", idea["visual_mode_used"])

    (d / "captions.ass").write_text(
        build_captions(idea["lines"], durs, starts, total, lang, font,
                       title=idea.get("title"), genre=genre, word_marks=word_marks,
                       caption_y=430 if visual_mode == "human" else 560), "utf-8"
    )
    levels = audio_levels(d / "narration.m4a", d)

    body, shade, accent = random.choice(PALETTES)
    style = {"body": body, "shade": shade, "accent": accent,
             "acc": random.choice(["none", "glasses", "beanie", "glasses+beanie", "cap",
                                   "mustache", "glasses+mustache", "cap+mustache"])}

    # ---- audio: music + sound effects
    events = [(0.0, "pop", 0.18)]
    for i in range(1, n):
        events.append((max(0, starts[i] - 0.12), "whoosh", 0.12))
    for i in range(n):
        if stickers[i] is not None:
            events.append((starts[i] + 0.05, "pop", 0.16))
        if genre == "comedy" and 0 < i < n - 1 and emotions[i] in ("shocked", "panic"):
            events.append((starts[i] + 0.02, "funny_boink", 0.16))
    if genre == "horror":
        if n >= 2:
            events.append((max(0, starts[-1] - 0.9), "horror_riser", 0.30))
        events.append((speech_end + 0.02, "sting", 0.38))
    elif genre == "sad":
        if n >= 2:
            events.append((max(0, starts[-1] - 0.3), "warm_chord", 0.28))
        events.append((speech_end + 0.02, "ding", 0.22))
    else:
        end_sfx = random.choice(["rimshot", "funny_boink", "boing"])
        events.append((speech_end + 0.02, end_sfx, 0.30))
    sfx.sfx_track(d / "sfx.wav", total, events)
    own = _own_music()
    if own:
        music_in = ["-stream_loop", "-1", "-i", str(own)]
    else:
        sfx.music_track(d / "music.wav", total, mood=genre)
        music_in = ["-i", "music.wav"]

    # ---- background
    # Per-genre colour grade + vignette, done in ffmpeg because it is far cheaper there
    # than compositing a full-frame layer in Python on every frame.
    grade = {
        "horror": "eq=saturation=0.55:contrast=1.22:brightness=-0.06,vignette=PI/3.4",
        "sad": "eq=saturation=0.72:contrast=1.04,vignette=PI/4.5",
        "comedy": "eq=saturation=1.02:contrast=1.04:brightness=-0.05",
    }.get(genre, "eq=saturation=1.0:brightness=-0.04")

    if have_bg:
        bg_in = ["-stream_loop", "-1", "-i", "bg.mp4"]
        bg_filter = ("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                     f"setsar=1,eq=brightness=-0.12,{grade}")
    else:
        active_speaker = (idea.get("speakers") or ["bobo"])[0] if n else "bobo"
        c = GENRE_BACKDROPS.get(genre) or CAST_BACKDROPS.get(active_speaker, random.choice(GRADIENTS))
        bg_in = ["-f", "lavfi", "-i",
                 f"gradients=s=1080x1920:r={FPS}:c0={c[0]}:c1={c[1]}:c2={c[2]}:nb_colors=3:speed=0.04"]
        cuts = "+".join(f"gte(t,{s:.2f})" for s in starts[1:]) or "0"
        bg_filter = f"hue=h='6*sin(t)+12*mod({cuts},2)',setsar=1,{grade}"

    # The piped layer is now the whole 1080x1920 frame: the cast strip sits at y=760 and
    # the VFX (speed lines, confetti, fog, flashes) need the full canvas around it.
    inputs = [*bg_in, "-i", "narration.m4a",
              "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "1080x1920", "-r", str(FPS), "-i", "-",
              *music_in, "-i", "sfx.wav"]
    fc = (f"[0:v]{bg_filter}[bg];[2:v]format=rgba[ch];"
          f"[bg][ch]overlay=x=0:y=0:shortest=1[v1];"
          f"[v1]ass=captions.ass,format=yuv420p[v];"
          f"[1:a]asplit=2[voice][side];"
          f"[3:a]volume=0.045[m0];[m0][side]sidechaincompress=threshold=0.025:ratio=12:attack=10:release=260[md];"
          f"[4:a]volume=0.18[sx];"
          f"[voice][md][sx]amix=inputs=3:duration=longest:normalize=0,"
          f"lowpass=f=9500,loudnorm=I=-16:TP=-1.5:LRA=7,alimiter=limit=0.88,aresample=48000[a]")
    ffmpeg_bin = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [ffmpeg_bin, "-y", *inputs, "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
           "-t", f"{total:.2f}", "-r", str(FPS), *video_encoder(),
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", "video.mp4"]
    # Human figures are tall and narrow, so they need a taller stage than the blobs
    # did -- at the old size they filled under a third of the frame with dead space
    # beneath them. Feet land just above the Shorts UI band.
    human_stage = idea.get("visual_mode_used") == "human"
    if human_stage:
        strip_h, base_size = 1190, 880
    else:
        strip_h, base_size = 920, 620
    strip_y = 1920 - 376 - strip_h

    n_frames = int(total * FPS) + 1
    last_start = starts[-1]
    idle_cache = {}
    # Running total, not t * rate: multiplying would make the body jump to another
    # part of its loop every time the voice level changed.
    phases, acc = [], 0.0
    for i in range(n_frames):
        phases.append(acc)
        acc += (1.0 + 0.45 * (levels[i] if i < len(levels) else 0.0)) / FPS

    def frame_at(i):
        t = i / FPS
        li = max(k for k in range(n) if k == 0 or t >= starts[k])
        lvl = levels[i] if i < len(levels) else 0.0
        punch = t >= last_start
        speaker = speakers[li]
        emotion = emotions[li]
        strength = intensities[li]
        dt_line = t - starts[li]
        punch_dt = (t - last_start) if punch else -1
        items = []
        for idx, key in enumerate(slot_order):
            gaze_x = (12.0 if idx == 0 else -12.0) if len(slot_order) > 1 else 0.0
            if key == speaker:
                human = human_cache.get((key, emotion))
                if human is not None:
                    seq, meta = human
                    # Body cycles through its 3D loop, a little faster while the voice is loud.
                    fi = int(phases[min(i, len(phases) - 1)] / HUMAN_LOOP_SECONDS * len(seq)) % len(seq)
                    body = seq[fi]
                    image = faces.paste_face(
                        body, meta, emotion, strength, lvl, t,
                        gaze=(gaze_x / 12.0, 0.0), key=(key, emotion, fi), frame=fi)
                else:
                    sprite = sprite_cache.get((key, emotion, lvl > 0.12))
                    image = sprite if sprite is not None else draw_char(
                        t, lvl, style, EMOTIONS[emotion], punch, key, gaze_x=gaze_x,
                        intensity=strength)
                items.append(dict(img=image, speaker=key, speaking=True, motion=lvl,
                                  lean=EMOTIONS[emotion]["lean"] * strength))
                continue
            punch_react = "panic" if genre == "horror" else "happy"
            reaction = punch_react if punch else REACTION.get(emotion, "neutral")
            human = human_cache.get((key, reaction))
            if human is not None:
                seq, meta = human
                # Offset phase so the two characters never bob in lockstep.
                fi = int((t + 0.6) / HUMAN_LOOP_SECONDS * len(seq)) % len(seq)
                body = seq[fi]
                cache_key = (key, reaction, fi, i // 3)
                sprite = idle_cache.get(cache_key)
                if sprite is None:
                    if len(idle_cache) > 24:
                        idle_cache.clear()
                    sprite = faces.paste_face(
                        body, meta, reaction, strength * 0.8, 0.0, t,
                        gaze=(gaze_x / 12.0, 0.0), key=(key, reaction, fi), frame=fi)
                    idle_cache[cache_key] = sprite
                items.append(dict(img=sprite, speaker=key, speaking=False, motion=0.10,
                                  lean=EMOTIONS[reaction]["lean"] * strength * 0.6))
                continue
            sprite = sprite_cache.get((key, reaction, False))
            if sprite is None:
                # Listener art is redrawn every 3rd frame only: it has no lip sync to
                # track, so this cuts roughly a third off the render with no visible loss.
                cache_key = (key, reaction, punch, idx, li, i // 3)
                if cache_key not in idle_cache:
                    if len(idle_cache) > 24:
                        idle_cache.clear()
                    idle_cache[cache_key] = draw_char(
                        t + 0.15, 0.0, style, EMOTIONS[reaction], punch, key,
                        gaze_x=gaze_x, intensity=strength * 0.8)
                sprite = idle_cache[cache_key]
            items.append(dict(img=sprite, speaker=key, speaking=False, motion=0.12,
                              lean=EMOTIONS[reaction]["lean"] * strength * 0.6))

        # --- camera: a slow push-in across the twist line, plus a snap-in on
        # high-intensity reaction beats. This is what makes the ending feel "bigger".
        cam = 1.0
        if punch:
            cam += 0.11 * vfx.ease_out(min(1.0, punch_dt / 0.9))
        if emotion in ("shocked", "panic", "scared", "excited") and 0 <= dt_line < 0.5:
            cam += 0.07 * strength * (1 - dt_line / 0.5)

        strip = compose_scene(items, t, dt_line, stickers[li], punch_dt, cam=cam,
                              strip_h=strip_h, base=base_size, counter=human_stage)

        # --- full frame: cast strip + emotion VFX + ambience
        frame = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
        vfx.apply_ambient(frame, genre, t)
        shake_x, shake_y = vfx.shake_offset(punch_dt if punch else -1, strength)
        if human_stage:
            _counter(ImageDraw.Draw(frame), strip_y + strip_h - COUNTER + shake_y, 1920)
        _blit(frame, strip, shake_x, strip_y + shake_y)
        vfx.apply_line_fx(frame, emotion, dt_line, strength, genre=genre)
        if punch:
            vfx.apply_punch_fx(frame, genre, punch_dt, strength)
        return frame.tobytes()

    # The pool must exist before ffmpeg starts: a forked worker would otherwise inherit
    # ffmpeg's input pipe and ffmpeg would never see the end of the stream.
    if genre == "horror":
        vfx._fog_bank((1080, 1920), 1.0)  # build once, shared by every worker
    pool = _frame_pool(frame_at)
    log = open(d / "ffmpeg.log", "w")
    proc = subprocess.Popen(cmd, cwd=d, stdin=subprocess.PIPE, stdout=log, stderr=log)
    try:
        frames = pool.imap(_call_frame, range(n_frames), chunksize=6) if pool \
            else map(frame_at, range(n_frames))
        for data in frames:
            proc.stdin.write(data)
        proc.stdin.close()
    except BrokenPipeError:
        pass
    except BaseException:
        proc.kill()
        raise
    finally:
        if pool:
            pool.terminate()
            pool.join()
    proc.wait()
    log.close()
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg failed:\n" + (d / "ffmpeg.log").read_text()[-1800:])