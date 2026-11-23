"""
cast.py: the characters of Bobomate.

gender m/f -> base voice for the language
pitch Hz added to the voice (kids high, grandparents low)
rate % added to speaking speed (kids fast, grandparents slow)
look None = Bobo (random colourful blob)
"""

CAST = {
    "bobo": dict(
        label="Bobo", gender="m", pitch=0, rate=8, size=1.0, color=(255, 213, 0), look=None,
        about="the channel mascot: a lazy, dramatic cartoon blob who complains about everything",
    ),
    "dadi": dict(
        label="Dadi", gender="f", pitch=-14, rate=-8, size=0.95, color=(255, 140, 200),
        about="grandmother: sweet but savage, old-school sayings, forces food on everyone",
        look=dict(skin=(232, 190, 150), outfit=(222, 90, 120), hair=(205, 205, 210),
                  acc="bun+glasses+bindi+wrinkles"),
    ),
    "dada": dict(
        label="Dada", gender="m", pitch=-20, rate=-10, size=0.95, color=(255, 150, 50),
        about="grandfather: grumpy, deaf when convenient, always says 'in my time...'",
        look=dict(skin=(222, 176, 135), outfit=(90, 140, 200), hair=(238, 238, 238),
                  acc="topi+glasses+mustache+bald_sides+wrinkles"),
    ),
    "chintu": dict(
        label="Chintu", gender="m", pitch=45, rate=16, size=0.82, color=(80, 220, 255),
        about="naughty 8-year-old boy: excuses, schemes, questions that embarrass adults",
        look=dict(skin=(255, 208, 165), outfit=(60, 170, 230), hair=(40, 30, 30),
                  acc="spiky", eye=1.15),
    ),
    "pinky": dict(
        label="Pinky", gender="f", pitch=30, rate=14, size=0.80, color=(255, 100, 200),
        about="clever 7-year-old girl: brutally honest, always wins the argument",
        look=dict(skin=(255, 214, 175), outfit=(255, 120, 170), hair=(50, 30, 30),
                  acc="pigtails", accent=(255, 70, 110), eye=1.15),
    ),
    "mummy": dict(
        label="Mummy", gender="f", pitch=0, rate=6, size=1.0, color=(120, 255, 160),
        about="mother: sees everything, knows everything, uses full names when angry",
        look=dict(skin=(240, 200, 160), outfit=(110, 190, 130), hair=(45, 30, 30),
                  acc="bun+bindi"),
    ),
    "papa": dict(
        label="Papa", gender="m", pitch=-6, rate=2, size=1.0, color=(140, 180, 255),
        about="father: dad jokes, worried about electricity bills, pretends to know everything",
        look=dict(skin=(225, 180, 140), outfit=(80, 110, 170), hair=(40, 30, 30),
                  acc="hair+mustache+glasses"),
    ),
}

VOICES = {
    "hi": {"m": "hi-IN-MadhurNeural", "f": "hi-IN-SwaraNeural"},
    "en": {"m": "en-IN-PrabhatNeural", "f": "en-IN-NeerjaNeural"},
}


def ass_color(rgb):
    r, g, b = rgb
    return f"&H{b:02X}{g:02X}{r:02X}&"


def cast_prompt(allowed=None):
    keys = [k for k in CAST if not allowed or k in allowed]
    return "\n".join(f'- "{k}": {CAST[k]["about"]}' for k in keys), keys
