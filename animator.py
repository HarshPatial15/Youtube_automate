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
import math
import os
import random
import subprocess
import wave
import shutil
import imageio_ffmpeg
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
import cast as cast_model

import sfx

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
EMOTIONS = {
    "neutral": dict(raise_=0, tilt=0, idle="flat", pupil=1.0, extra=None, asym=0),
    "happy": dict(raise_=8, tilt=0, idle="smile", pupil=1.1, extra=None, asym=0),
    "smug": dict(raise_=0, tilt=0, idle="smirk", pupil=0.9, extra=None, asym=22),
    "angry": dict(raise_=-6, tilt=16, idle="frown", pupil=0.8, extra="vein", asym=0),
    "shocked": dict(raise_=30, tilt=0, idle="o", pupil=0.55, extra="sweat", asym=0),
    "sad": dict(raise_=4, tilt=-14, idle="frown", pupil=1.15, extra="tear", asym=0),
    "panic": dict(raise_=24, tilt=-8, idle="wobble", pupil=0.6, extra="sweat", asym=0),
}
REACTION = {"neutral": "neutral", "happy": "happy", "smug": "shocked", "angry": "shocked",
            "shocked": "panic", "sad": "sad", "panic": "shocked"}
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


def draw_char(t, lvl, style, emo, punch, speaker="bobo", gaze_x=0.0):
    img = Image.new("RGBA", (CH * SS, CH * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    body, shade, accent = style["body"], style["shade"], style["accent"]
    cast_info = cast_model.CAST.get(speaker)
    look = cast_info.get("look") if cast_info else None
    if look:
        body = look["skin"]
        shade = look["outfit"]
        accent = look.get("accent", shade)
    bob = math.sin(t * 7) * 6 - lvl * 14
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
    if punch and emo["idle"] == "smile":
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


def _pose_sprite(sprite, t, motion, phase, size):
    motion = max(0.0, min(1.0, motion))
    scale = 1 + 0.04 * math.sin(t * 5 + phase) + 0.035 * motion
    angle = 4.5 * math.sin(t * 3.4 + phase) + 2.5 * motion
    w = max(1, int(size * scale))
    h = max(1, int(size * scale))
    posed = sprite.resize((w, h), Image.BICUBIC)
    posed = posed.rotate(angle, resample=Image.BICUBIC, expand=True)
    bob = int(13 * math.sin(t * 6 + phase) - 10 * motion)
    return posed, bob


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


def compose_scene(items, t, dt_line, sticker, punch_dt):
    """Render one or two characters in a transparent 1080x760 scene strip."""
    strip = Image.new("RGBA", (STRIP_W, STRIP_H), (0, 0, 0, 0))
    if len(items) == 1:
        item = items[0]
        size = cast_model.CAST.get(item["speaker"], cast_model.CAST["bobo"])["size"]
        canvas = compose(item["img"], t, dt_line, sticker, dt_line, punch_dt,
                         speaker=item["speaker"], cast_size=size, motion=item["motion"])
        strip.alpha_composite(canvas.resize((760, 760), Image.BILINEAR),
                              ((STRIP_W - 760) // 2, 0))
        return strip

    positions = (285, 795)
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
        sprite, bob = _pose_sprite(
            item["img"], t, item["motion"], index * 2.2,
            max(40, int(540 * size * focus_scale * pop * entrance)),
        )
        # Lean slightly toward each other when speaking so it feels like a real conversation
        lean = (-3.5 if index == 0 else 3.5) if item["speaking"] else (1.8 if index == 0 else -1.8)
        sprite = sprite.rotate(lean, expand=True, resample=Image.BILINEAR)
        x = positions[index] - sprite.width // 2
        y = STRIP_H - 52 - sprite.height + bob
        if 0 <= punch_dt < 0.5:
            x += int(random.uniform(-9, 9) * (1 - punch_dt / 0.5))
            y += int(random.uniform(-7, 7) * (1 - punch_dt / 0.5))
        _blit(strip, sprite, x, y)
        if item["speaking"]:
            active_x = positions[index]

    for index, item in enumerate(items):
        if t - 0.14 * index >= 0.3:
            label = cast_model.CAST.get(item["speaker"], cast_model.CAST["bobo"])["label"].upper()
            _label(draw, label, positions[index], STRIP_H - 46, 34, active=item["speaking"])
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
def build_captions(lines, durs, starts, total, lang, font, title=None, genre="comedy"):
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
        if len(hook_txt) > 44:
            hook_txt = hook_txt[:41].rstrip() + "..."
        hook_end = min(2.6, max(1.2, total * 0.35))
        ev.append(f"Dialogue: 3,{tm(0)},{tm(hook_end)},Default,,0,0,0,,"
                  f"{{\\an5\\pos(540,210)\\fs58\\1c&H00D5FF&\\3c&H000000&\\bord8\\shad2"
                  f"\\fscx85\\fscy85\\t(0,120,\\fscx100\\fscy100)\\fad(0,220)}}{hook_txt}")

    # subscribe CTA pill during the final punchline + tail
    cta_start = max(0.0, total - 1.9)
    cta_map = {
        "horror": ("❤️ LIKE & SUBSCRIBE FOR SCARY TALES 🔔", "पसंद आए तो ❤️ LIKE + SUBSCRIBE 🔔"),
        "sad": ("❤️ LIKE & SUBSCRIBE FOR MORE STORIES 🔔", "दिल छुआ तो ❤️ LIKE + SUBSCRIBE 🔔"),
        "comedy": ("❤️ LIKE & SUBSCRIBE FOR MORE 🔔", "❤️ LIKE + SUBSCRIBE 🔔"),
    }
    cta_en, cta_hi = cta_map.get(genre, cta_map["comedy"])
    cta_text = cta_en if lang == "en" else cta_hi
    ev.append(f"Dialogue: 3,{tm(cta_start)},{tm(total)},Default,,0,0,0,,"
              f"{{\\an5\\pos(540,1590)\\fs52\\1c&H00FFFFFF&\\3c&H001E1EE6&\\4c&H80000000&\\bord10\\shad2"
              f"\\fscx80\\fscy80\\t(0,140,\\fscx105\\fscy105)\\t(140,240,\\fscx100\\fscy100)}}{cta_text}")

    for line, dur, t in zip(lines, durs, starts):
        text = line.replace("{", "(").replace("}", ")").replace("\n", " ")
        words = text.split()
        if not words:
            continue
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
                pop = "{\\an5\\pos(540,560)\\fscx82\\fscy82\\t(0,110,\\fscx100\\fscy100)}"
                ev.append(f"Dialogue: 1,{tm(s_list[k])},{tm(e_list[k])},Default,,0,0,0,,{pop}{' '.join(parts)}")
    return header + "\n".join(ev)


# ------------------------------------------------------------------ render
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


def render(d, idea, durs, total, lang, font, have_bg, visual_mode="2d"):
    d = Path(d)
    n = len(durs)
    starts = [sum(durs[:i]) for i in range(n)]
    speech_end = sum(durs)

    emotions = (list(idea.get("emotions") or []) + ["neutral"] * n)[:n]
    emotions = [e if e in EMOTIONS else "neutral" for e in emotions]
    emojis = (list(idea.get("emojis") or []) + [""] * n)[:n]
    stickers = [emoji_image(e, size=135) if e else None for e in emojis]

    speakers = (list(idea.get("speakers") or []) + ["bobo"] * n)[:n]
    speakers = [speaker if speaker in cast_model.CAST else "bobo" for speaker in speakers]
    slot_order = list(dict.fromkeys(speakers))[:2]
    if len(slot_order) == 1 and slot_order[0] != "bobo":
        slot_order.append("bobo")
    speakers = [speaker if speaker in slot_order else slot_order[-1] for speaker in speakers]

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
    if available_sprites and all(sprite is not None for sprite in available_sprites) and not has_2d_cast:
        idea["visual_mode_used"] = "3d"
    elif any(sprite is not None for sprite in available_sprites):
        idea["visual_mode_used"] = "mixed"
    else:
        idea["visual_mode_used"] = "2d"
    print("Cast on screen:", ", ".join(cast_model.CAST[key]["label"] for key in slot_order),
          "| visuals:", idea["visual_mode_used"])

    genre = idea.get("genre", "comedy")
    (d / "captions.ass").write_text(
        build_captions(idea["lines"], durs, starts, total, lang, font,
                       title=idea.get("title"), genre=genre), "utf-8"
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
    if have_bg:
        bg_in = ["-stream_loop", "-1", "-i", "bg.mp4"]
        bg_filter = ("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                     "setsar=1,eq=brightness=-0.12")
    else:
        active_speaker = (idea.get("speakers") or ["bobo"])[0] if n else "bobo"
        c = GENRE_BACKDROPS.get(genre) or CAST_BACKDROPS.get(active_speaker, random.choice(GRADIENTS))
        bg_in = ["-f", "lavfi", "-i",
                 f"gradients=s=1080x1920:r={FPS}:c0={c[0]}:c1={c[1]}:c2={c[2]}:nb_colors=3:speed=0.04"]
        cuts = "+".join(f"gte(t,{s:.2f})" for s in starts[1:]) or "0"
        bg_filter = f"hue=h='4*t+20*({cuts})',setsar=1"

    inputs = [*bg_in, "-i", "narration.m4a",
              "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{STRIP_W}x{STRIP_H}", "-r", str(FPS), "-i", "-",
              *music_in, "-i", "sfx.wav"]
    fc = (f"[0:v]{bg_filter}[bg];[2:v]format=rgba[ch];"
          f"[bg][ch]overlay=x=0:y=760:shortest=1[v1];"
          f"[v1]ass=captions.ass,format=yuv420p[v];"
          f"[1:a]asplit=2[voice][side];"
          f"[3:a]volume=0.045[m0];[m0][side]sidechaincompress=threshold=0.025:ratio=12:attack=10:release=260[md];"
          f"[4:a]volume=0.18[sx];"
          f"[voice][md][sx]amix=inputs=3:duration=longest:normalize=0,"
          f"lowpass=f=9500,loudnorm=I=-16:TP=-1.5:LRA=7,alimiter=limit=0.88,aresample=48000[a]")
    ffmpeg_bin = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [ffmpeg_bin, "-y", *inputs, "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
           "-t", f"{total:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
           "-movflags", "+faststart", "video.mp4"]
    log = open(d / "ffmpeg.log", "w")
    proc = subprocess.Popen(cmd, cwd=d, stdin=subprocess.PIPE, stdout=log, stderr=log)

    n_frames = int(total * FPS) + 1
    last_start = starts[-1]
    li = 0
    idle_cache = {}
    try:
        for i in range(n_frames):
            t = i / FPS
            while li + 1 < n and t >= starts[li + 1]:
                li += 1
            lvl = levels[i] if i < len(levels) else 0.0
            punch = t >= last_start
            speaker = speakers[li]
            items = []
            for idx, key in enumerate(slot_order):
                gaze_x = (12.0 if idx == 0 else -12.0) if len(slot_order) > 1 else 0.0
                if key == speaker:
                    sprite = sprite_cache.get((key, emotions[li], lvl > 0.12))
                    image = sprite if sprite is not None else draw_char(
                        t, lvl, style, EMOTIONS[emotions[li]], punch, key, gaze_x=gaze_x)
                    items.append(dict(img=image, speaker=key, speaking=True, motion=lvl))
                    continue
                punch_react = "panic" if genre == "horror" else "happy"
                reaction = punch_react if punch else REACTION.get(emotions[li], "neutral")
                sprite = sprite_cache.get((key, reaction, False))
                if sprite is None:
                    cache_key = (key, reaction, punch, idx)
                    if i % 3 == 0 or cache_key not in idle_cache:
                        idle_cache[cache_key] = draw_char(
                            t + 0.15, 0.0, style, EMOTIONS[reaction], punch, key, gaze_x=gaze_x)
                    sprite = idle_cache[cache_key]
                items.append(dict(img=sprite, speaker=key, speaking=False, motion=0.12))
            frame = compose_scene(items, t, t - starts[li], stickers[li],
                                  (t - last_start) if punch else -1)
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
    except BrokenPipeError:
        pass
    proc.wait()
    log.close()
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg failed:\n" + (d / "ffmpeg.log").read_text()[-1800:])