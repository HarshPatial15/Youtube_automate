"""
compile_longform.py: stitch rendered Shorts into one horizontal (16:9) episode.

Horizontal matters: YouTube treats vertical videos up to 3 minutes as Shorts, so a
vertical compilation of a few clips would just be another Short.

  python ytbot.py compile --count 30
  python ytbot.py compile --count 30 --upload --public
"""
import re
import subprocess
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

BASE = Path(__file__).parent
OUT = BASE / "output"
W, H = 1920, 1080
FPS = 30


def ffmpeg_bin():
    return shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()


HINDI_FONTS = ("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
               "C:/Windows/Fonts/Nirmala.ttc")
LATIN_FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
               "C:/Windows/Fonts/arialbd.ttf")


def _font(size, hindi=False):
    for path in HINDI_FONTS if hindi else LATIN_FONTS:
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def _runs(text, size):
    """Each word with a font that has its letters: neither font covers both scripts."""
    return [(word + " ", _font(size, any("\u0900" <= ch <= "\u097f" for ch in word)))
            for word in text.split()]


def _width(draw, text, size):
    return sum(draw.textlength(word, font=font) for word, font in _runs(text, size))


def _centered(draw, text, size, y, fill):
    x = (W - _width(draw, text, size)) / 2
    for word, font in _runs(text, size):
        draw.text((x, y + size), word, font=font, fill=fill, anchor="ls")
        x += draw.textlength(word, font=font)


def _wrap(draw, text, size, max_w):
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if cur and _width(draw, trial, size) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + [cur] if cur else lines


def make_card(path, title, subtitle="", number=None, bg=(18, 14, 32)):
    """A title or chapter card, rendered as a still image."""
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    for y in range(0, H, 4):      # soft vertical gradient
        k = y / H
        d.rectangle([0, y, W, y + 4],
                    fill=(int(bg[0] + 46 * k), int(bg[1] + 26 * k), int(bg[2] + 60 * k)))

    if number is not None:
        _centered(d, f"#{number}", 150, H * 0.16, (255, 213, 0))
    y = H * 0.44
    for line in _wrap(d, title, 86, W - 160)[:3]:
        _centered(d, line, 86, y, (255, 255, 255))
        y += 108
    if subtitle:
        _centered(d, subtitle, 52, y + 40, (190, 190, 210))
    img.save(path)
    return path


def probe_duration(path):
    out = subprocess.run([ffmpeg_bin(), "-hide_banner", "-i", str(path)],
                         capture_output=True, text=True).stderr
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", out)
    if not m:
        return None
    h, mi, se = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(se)


def clean_title(entry, fallback="Story"):
    title = re.sub(r"#\w+", "", entry.get("title") or fallback)
    return re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f]", "", title).strip() or fallback


def find_clips(db, count):
    """Newest uploaded videos whose rendered file is still on disk, oldest first."""
    # Entries from before folder logging are matched by their title in the captions,
    # never by date: several videos share a date and would get each other's titles.
    captions = {}
    for ass in OUT.glob("*/captions.ass"):
        captions[ass.parent] = ass.read_text("utf-8", errors="replace")
    clips = []
    for entry in reversed(db):
        folder = OUT / entry["folder"] if entry.get("folder") else None
        if folder is None:
            start = (entry.get("title") or "").replace("#Shorts", "").strip()[:41].rstrip()
            folder = next((f for f, text in captions.items() if start and "}" + start in text), None)
        if folder and (folder / "video.mp4").is_file():
            clips.append((entry, folder / "video.mp4"))
        if len(clips) >= count:
            break
    return clips[::-1]


def build(clips, out_path, episode_title, lang="hi"):
    """Join clips with title cards. Returns (path, chapters, seconds)."""
    if not clips:
        raise RuntimeError("No rendered clips found on disk to compile.")
    from animator import video_encoder

    work = Path(out_path).parent / "parts"
    work.mkdir(parents=True, exist_ok=True)
    ff = ffmpeg_bin()
    encode = [*video_encoder(), "-pix_fmt", "yuv420p", "-r", str(FPS),
              "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]
    subtitle = "एक साथ सारी कहानियाँ" if lang == "hi" else "All the stories together"

    def card(name, seconds, *args, **kwargs):
        png = make_card(work / f"{name}.png", *args, **kwargs)
        return ["-loop", "1", "-t", str(seconds), "-i", str(png), "-f", "lavfi", "-t", str(seconds),
                "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-vf", f"fps={FPS}", "-shortest"]

    jobs = [card("intro", 2.6, episode_title, subtitle)]
    for i, (entry, path) in enumerate(clips, 1):
        jobs.append(card(f"card_{i}", 1.6, clean_title(entry), number=i))
        # Vertical clip in the middle, a blurred copy of itself filling the sides.
        jobs.append(["-i", str(path), "-filter_complex",
                     f"[0:v]split[a][b];[a]scale=240:-2,crop=240:135,boxblur=6,scale={W}:{H},"
                     f"eq=brightness=-0.15,setsar=1[bg];[b]scale=-2:{H},setsar=1[fg];"
                     f"[bg][fg]overlay=(W-w)/2:0[v]", "-map", "[v]", "-map", "0:a"])

    def run(item):
        i, args = item
        seg = work / f"seg_{i:03d}.mp4"
        r = subprocess.run([ff, "-y", "-loglevel", "error", *args, *encode, str(seg)],
                           capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"ffmpeg failed on part {i}: {r.stderr[-600:]}")
        return seg

    with ThreadPoolExecutor(2) as pool:
        segments = list(pool.map(run, enumerate(jobs)))

    # YouTube needs the first chapter at 0:00 and every chapter at least 10s long, so
    # each one starts at its title card and the short intro belongs to the first.
    chapters, clock = [], 0.0
    for i, seg in enumerate(segments):
        if i % 2 == 1:
            entry = clips[i // 2][0]
            chapters.append((0.0 if i == 1 else clock, f"{i // 2 + 1}. {clean_title(entry)}"))
        clock += probe_duration(seg) or 0.0

    (work / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in segments), "utf-8")
    r = subprocess.run([ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "list.txt",
                        "-c", "copy", "-movflags", "+faststart", str(Path(out_path).resolve())],
                       cwd=work, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"Joining the episode failed: {r.stderr[-600:]}")
    return out_path, chapters, clock


def description(chapters, lang="hi"):
    """YouTube turns a 0:00-anchored list into clickable chapters."""
    if lang == "hi":
        head = ("सारी कहानियाँ एक साथ! 😂😱😢\n"
                "पसंद आए तो ❤️ Like और Subscribe ज़रूर करें 🔔\n\nTimestamps:")
        tags = "\n\n#hindicomedy #desicomedy #hindistory #compilation #bobomate"
    else:
        head = ("All the stories in one go! 😂😱😢\n"
                "Hit Like & Subscribe for more 🔔\n\nTimestamps:")
        tags = "\n\n#comedy #story #compilation #bobomate"
    lines = [f"{int(t // 60)}:{int(t % 60):02d} {label}" for t, label in chapters]
    return head + "\n" + "\n".join(lines) + tags
