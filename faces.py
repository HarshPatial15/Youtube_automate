"""
faces.py: expressive 2D faces drawn onto the rendered 3D human heads.

The Quaternius rigs have no facial blend shapes, so posing the body in Blender can
only carry half the performance. This module draws the other half -- eyes, brows,
mouth, tears, blush -- in PIL, registered to the head position that
blender_human_cast.py reports in its sidecar JSON.

Why this split rather than modelling faces in 3D:
  * lip-sync is per-frame; a 3D re-render per mouth position would be unaffordable
  * one cached body render serves every mouth shape and blink
  * emotions stay tunable without touching Blender

Proportions here are human (small eyes, low brow line), not the cartoon blob's.
"""
import math

from PIL import Image, ImageDraw

SS = 2  # supersample, matched to animator.py

INK = (28, 22, 26)
SCLERA = (252, 250, 248)


# Per emotion: brow angle/height, lid closure, mouth shape, extras.
FACE = {
    "neutral":  dict(brow_y=0.00, brow_a=0,   lid=0.06, mouth="line",   open_bias=0.0, iris=1.00),
    "happy":    dict(brow_y=-0.05, brow_a=-4, lid=0.20, mouth="smile",  open_bias=0.1, iris=1.03),
    "smug":     dict(brow_y=-0.03, brow_a=10, lid=0.34, mouth="smirk",  open_bias=0.0, iris=0.95),
    "sly":      dict(brow_y=-0.02, brow_a=14, lid=0.46, mouth="smirk",  open_bias=0.0, iris=0.90),
    "proud":    dict(brow_y=-0.06, brow_a=-6, lid=0.24, mouth="smile",  open_bias=0.0, iris=1.00),
    "angry":    dict(brow_y=0.08,  brow_a=26, lid=0.10, mouth="frown",  open_bias=0.2, iris=0.88),
    "disgust":  dict(brow_y=0.05,  brow_a=18, lid=0.30, mouth="grimace", open_bias=0.0, iris=0.92),
    "shocked":  dict(brow_y=-0.16, brow_a=-8, lid=0.00, mouth="o",      open_bias=0.5, iris=0.72),
    "panic":    dict(brow_y=-0.14, brow_a=-14, lid=0.00, mouth="o",     open_bias=0.6, iris=0.66),
    "scared":   dict(brow_y=-0.12, brow_a=-18, lid=0.02, mouth="wobble", open_bias=0.3, iris=0.70),
    "confused": dict(brow_y=-0.06, brow_a=-16, lid=0.14, mouth="squiggle", open_bias=0.1, iris=1.02),
    "excited":  dict(brow_y=-0.11, brow_a=-6, lid=0.00, mouth="grin",   open_bias=0.4, iris=1.08),
    "sad":      dict(brow_y=-0.03, brow_a=-20, lid=0.26, mouth="frown", open_bias=0.0, iris=1.10),
    "crying":   dict(brow_y=-0.02, brow_a=-24, lid=0.40, mouth="sob",   open_bias=0.4, iris=1.12),
}

ASYM = {"smug": 1.0, "sly": 1.0, "confused": 1.0, "disgust": 0.7}


def _lerp(a, b, k):
    return a + (b - a) * k


def draw_face(radius, emotion="neutral", intensity=1.0, level=0.0, t=0.0,
              gaze=(0.0, 0.0), skin=(214, 160, 120)):
    """Return an RGBA face patch sized to the head.

    radius  head radius in output pixels (from the Blender sidecar JSON)
    level   0..1 current voice loudness -> how open the mouth is
    gaze    (-1..1, -1..1) pupil offset
    """
    cfg = FACE.get(emotion, FACE["neutral"])
    k = max(0.15, min(1.3, intensity))

    R = max(14.0, float(radius))
    size = int(R * 3.2)
    img = Image.new("RGBA", (size * SS, size * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = cy = size / 2

    def E(x, y, rx, ry, **kw):
        d.ellipse([(x - rx) * SS, (y - ry) * SS, (x + rx) * SS, (y + ry) * SS], **kw)

    def L(p0, p1, w, fill=INK):
        d.line([p0[0] * SS, p0[1] * SS, p1[0] * SS, p1[1] * SS], fill=fill, width=max(1, int(w * SS)))

    # --- geometry in head-radius units (human proportions, not cartoon) -------
    eye_dx = R * 0.40          # eyes sit ~0.4R either side of centre
    eye_y = cy - R * 0.12      # eye line slightly above middle
    eye_rx = R * 0.21
    eye_ry = R * 0.15
    mouth_y = cy + R * 0.40

    # --- blink ---------------------------------------------------------------
    phase = t % 3.9
    blink = 1 - abs(phase - 0.09) / 0.09 if phase < 0.18 else 0.0
    lid = min(0.92, cfg["lid"] * k + blink)

    # --- eyes ----------------------------------------------------------------
    gx = gaze[0] * eye_rx * 0.34
    gy = gaze[1] * eye_ry * 0.34
    for side in (-1, 1):
        ex = cx + side * eye_dx
        ry = eye_ry * (1 - lid)
        if ry < eye_ry * 0.10:
            # closed: a simple curved lash line reads better than a flat slit
            d.arc([(ex - eye_rx) * SS, (eye_y - eye_ry * 0.7) * SS,
                   (ex + eye_rx) * SS, (eye_y + eye_ry * 0.9) * SS],
                  200, 340, fill=INK, width=max(1, int(R * 0.045 * SS)))
        else:
            E(ex, eye_y, eye_rx, ry, fill=SCLERA, outline=INK, width=max(1, int(R * 0.030 * SS)))
            ir = eye_rx * 0.52 * cfg["iris"]
            ix, iy = ex + gx, eye_y + gy * 0.5
            E(ix, iy, ir, min(ir, ry * 0.92), fill=(74, 52, 40))      # iris
            E(ix, iy, ir * 0.52, min(ir * 0.52, ry * 0.6), fill=(22, 16, 14))  # pupil
            E(ix - ir * 0.34, iy - ir * 0.36, ir * 0.26, ir * 0.22, fill=(255, 255, 255, 230))

    # --- brows ---------------------------------------------------------------
    asym = ASYM.get(emotion, 0.0) * k
    brow_w = eye_rx * 1.22
    for side in (-1, 1):
        ex = cx + side * eye_dx
        by = eye_y - R * 0.40 + cfg["brow_y"] * R * k
        if side > 0:
            by -= R * 0.09 * asym
        ang = math.radians(cfg["brow_a"] * k) * side
        dy = math.sin(ang) * brow_w
        L((ex - brow_w, by + dy), (ex + brow_w, by - dy), R * 0.085)

    # --- mouth ---------------------------------------------------------------
    shape = cfg["mouth"]
    openness = max(0.0, min(1.0, level * 1.05 + cfg["open_bias"] * k * 0.5))
    mw = R * 0.29

    if openness > 0.10:
        mh = R * (0.05 + 0.25 * openness)
        E(cx, mouth_y + mh * 0.2, mw * (1.08 - 0.12 * openness), mh,
          fill=(104, 36, 44), outline=INK, width=max(1, int(R * 0.030 * SS)))
        if mh > R * 0.20:
            E(cx, mouth_y + mh * 0.62, mw * 0.46, mh * 0.26, fill=(206, 96, 104))
        if shape in ("grin", "smile") and openness > 0.3:
            d.rectangle([(cx - mw * 0.88) * SS, (mouth_y - mh * 0.72) * SS,
                         (cx + mw * 0.88) * SS, (mouth_y - mh * 0.28) * SS],
                        fill=(250, 248, 245))
    else:
        bw = max(1, int(R * 0.075))
        if shape == "smile":
            d.arc([(cx - mw) * SS, (mouth_y - R * 0.26) * SS,
                   (cx + mw) * SS, (mouth_y + R * 0.20) * SS], 12, 168, fill=INK, width=bw * SS)
        elif shape == "grin":
            d.arc([(cx - mw * 1.12) * SS, (mouth_y - R * 0.30) * SS,
                   (cx + mw * 1.12) * SS, (mouth_y + R * 0.26) * SS], 8, 172, fill=INK, width=bw * SS)
        elif shape == "frown":
            d.arc([(cx - mw) * SS, (mouth_y + R * 0.02) * SS,
                   (cx + mw) * SS, (mouth_y + R * 0.46) * SS], 196, 344, fill=INK, width=bw * SS)
        elif shape == "smirk":
            d.arc([(cx - mw * 0.6) * SS, (mouth_y - R * 0.20) * SS,
                   (cx + mw * 1.05) * SS, (mouth_y + R * 0.16) * SS], 16, 120, fill=INK, width=bw * SS)
        elif shape == "o":
            E(cx, mouth_y + R * 0.04, mw * 0.46, R * 0.21,
              fill=(104, 36, 44), outline=INK, width=max(1, int(R * 0.030 * SS)))
        elif shape == "wobble":
            pts = [(cx - mw + i * (2 * mw / 4), mouth_y + (R * 0.05 if i % 2 else -R * 0.05))
                   for i in range(5)]
            d.line([(x * SS, y * SS) for x, y in pts], fill=INK, width=bw * SS, joint="curve")
        elif shape == "squiggle":
            pts = [(cx - mw + i * (2 * mw / 4),
                    mouth_y + (R * 0.06 if i % 2 else -R * 0.06) + i * R * 0.012)
                   for i in range(5)]
            d.line([(x * SS, y * SS) for x, y in pts], fill=INK, width=bw * SS, joint="curve")
        elif shape == "grimace":
            pts = [(cx - mw + i * (2 * mw / 5), mouth_y + (R * 0.07 if i % 2 else -R * 0.07))
                   for i in range(6)]
            d.line([(x * SS, y * SS) for x, y in pts], fill=INK, width=bw * SS)
        elif shape == "sob":
            E(cx, mouth_y + R * 0.08, mw * 0.58, R * 0.20 + R * 0.04 * math.sin(t * 7),
              fill=(104, 36, 44), outline=INK, width=max(1, int(R * 0.030 * SS)))
        else:
            L((cx - mw * 0.8, mouth_y), (cx + mw * 0.8, mouth_y), R * 0.075)

    # --- extras --------------------------------------------------------------
    if emotion in ("crying",):
        for side in (-1, 1):
            for n in range(2):
                drop = (t * 1.5 + n * 0.5) % 1.0
                E(cx + side * eye_dx, eye_y + eye_ry + drop * R * 0.95,
                  R * 0.055, R * 0.085, fill=(140, 205, 255, 235), outline=(90, 150, 210), width=1)
    elif emotion == "sad":
        drop = (t * 0.8) % 1.0
        E(cx - eye_dx, eye_y + eye_ry + drop * R * 0.8, R * 0.05, R * 0.075,
          fill=(140, 205, 255, 225), outline=(90, 150, 210), width=1)
    elif emotion in ("scared", "panic", "shocked"):
        sx = cx + eye_dx + R * 0.52
        sy = eye_y - R * 0.34 + math.sin(t * 4) * R * 0.05
        E(sx, sy, R * 0.07, R * 0.10, fill=(150, 212, 255, 230), outline=(90, 150, 210), width=1)
    elif emotion == "angry":
        vx, vy = cx + eye_dx + R * 0.46, eye_y - R * 0.46
        for a0, b0 in (((-0.10, -0.03), (-0.02, -0.03)), ((-0.02, -0.03), (-0.02, -0.12)),
                       ((0.10, 0.03), (0.02, 0.03)), ((0.02, 0.03), (0.02, 0.12))):
            L((vx + a0[0] * R, vy + a0[1] * R), (vx + b0[0] * R, vy + b0[1] * R),
              R * 0.035, fill=(214, 48, 48))

    if emotion in ("happy", "excited", "proud", "crying", "angry"):
        blush = (236, 128, 128, 90)
        for side in (-1, 1):
            E(cx + side * eye_dx * 1.28, eye_y + R * 0.30, R * 0.17, R * 0.10, fill=blush)

    return img.reduce(SS)


_HEAD_BOX = {}


def locate_head(sprite, key=None):
    """Find the visible head in a rendered sprite from its alpha channel.

    The Blender sidecar reports the *bone* position, which sits well below the
    visible face and ignores hair and hats. Measuring the silhouette instead keeps
    the eyes and mouth on the face for every character, however tall their hair.
    Result is cached per sprite key because it never changes for a cached render.
    """
    if key is not None and key in _HEAD_BOX:
        return _HEAD_BOX[key]

    alpha = sprite.split()[3]
    w, h = alpha.size
    px = alpha.load()
    rows = []
    for y in range(h):
        x0, x1 = None, None
        for x in range(0, w, 2):          # step 2: plenty for a silhouette
            if px[x, y] > 8:
                if x0 is None:
                    x0 = x
                x1 = x
        rows.append((x0, x1) if x0 is not None else None)

    content = [i for i, r in enumerate(rows) if r]
    if not content:
        return None
    top = content[0]
    widths = [((r[1] - r[0]) if r else 0) for r in rows]

    # The head is the blob above the neck. Walk down from the crown: the silhouette
    # widens across the skull, then pinches IN at the neck before flaring out to the
    # shoulders. That pinch is the boundary -- not the first time it gets wide.
    head_max = 0
    neck = None
    for y in range(top, h):
        wy = widths[y]
        if wy == 0:
            break
        if wy > head_max:
            head_max = wy
        elif head_max > 12 and y > top + 10 and wy < head_max * 0.74:
            # require the narrowing to persist, so one stray row cannot fool us
            ahead = [widths[j] for j in range(y, min(h, y + 6))]
            if all(a < head_max * 0.86 for a in ahead):
                neck = y
                break
    bottom = neck if neck is not None else min(h - 1, top + int(h * 0.3))

    head_rows = [rows[y] for y in range(top, bottom + 1) if rows[y]]
    cx = sum((r[0] + r[1]) / 2 for r in head_rows) / max(1, len(head_rows))
    box = {"cx": cx, "cy": (top + bottom) / 2.0, "r": max(6.0, (bottom - top) / 2.0)}
    if key is not None:
        _HEAD_BOX[key] = box
    return box


def paste_face(sprite, meta, emotion, intensity, level, t, gaze=(0.0, 0.0), scale=1.0,
               key=None, frame=0):
    """Composite a face onto a rendered body sprite.

    Prefers the exact anchor Blender measured from the model's own Face material
    (hair- and hat-proof, and tracked per animation frame). Falls back to detecting
    the head from the silhouette only when that anchor is unavailable.
    """
    box = None
    # Only trust the exact anchor; older caches stored a Head-BONE position, which
    # sits low in the skull and would drop the face onto the neck.
    if meta and meta.get("head_r") and meta.get("source") == "face-material":
        per = meta.get("per_frame") or []
        m = per[frame % len(per)] if per else meta
        base = meta.get("size") or sprite.width
        k = sprite.width / float(base)
        box = {"cx": m.get("head_x", meta["head_x"]) * k,
               "cy": m.get("head_y", meta["head_y"]) * k,
               "r": m.get("head_r", meta["head_r"]) * k,
               "exact": True}
    if box is None:
        box = locate_head(sprite, key=key)
        if box is None:
            return sprite
        box["exact"] = False

    # The face-material anchor already describes the facial plate, so it needs far
    # less shrinking than a silhouette-derived head box.
    radius = box["r"] * (0.92 if box.get("exact") else 0.70) * scale
    face = draw_face(radius, emotion, intensity, level, t, gaze)
    x = int(box["cx"] - face.width / 2)
    y = int(box["cy"] + box["r"] * (0.0 if box.get("exact") else 0.04) - face.height / 2)
    out = sprite.copy()
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(out.width, x + face.width), min(out.height, y + face.height)
    if x1 > x0 and y1 > y0:
        out.alpha_composite(face.crop((x0 - x, y0 - y, x1 - x, y1 - y)), (x0, y0))
    return out
