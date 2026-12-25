#!/usr/bin/env python3
"""
ytbot: automated funny-Shorts factory with an engagement feedback loop.

Commands:
  python ytbot.py auth                 # one-time YouTube login
  python ytbot.py make --idea idea.json   # use your own script (no API credits needed)
  python ytbot.py make                 # write idea + render video (no upload) -> output/<id>/video.mp4
  python ytbot.py run [--public]       # make + upload (private unless --public)
  python ytbot.py stats                # refresh views/likes/comments and show ranking
  python ytbot.py loop --per-day 3 [--public]   # do everything forever

Environment variables:
  LLM_PROVIDER        gemini (default, free) | groq (free) | claude
  GEMINI_API_KEY      key from aistudio.google.com (free)   [for gemini]
  GROQ_API_KEY        key from console.groq.com (free)      [for groq]
  ANTHROPIC_API_KEY   only if LLM_PROVIDER=claude
  YT_LANGUAGE         en or hi    (default en)
  YT_FORMAT          pov or cast (default pov)
  YT_CAST            optional comma-separated character allowlist for generated scripts
  YT_VISUAL_MODE     2d or 3d (Blender sprites for supported cast; Bobo/Dadi stay 2d)
  YT_NICHE            your content idea / character (see default below)
  PEXELS_API_KEY      (optional)  free stock footage backgrounds; otherwise colored backgrounds
  CLAUDE_MODEL        (optional)  default claude-sonnet-5-5
  TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID (optional) post each new link to YOUR OWN Telegram channel
"""
import argparse
import asyncio
import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
import cast as cast_model
import characters
import fb
import voice as voice_mod
import shutil
import imageio_ffmpeg

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).parent
_env_file = BASE / ".env"
if _env_file.is_file():
    for _line in _env_file.read_text("utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))
OUT = BASE / "output"
OUT.mkdir(exist_ok=True)
DB_FILE = BASE / "videos.json"
CLIENT_SECRET = BASE / "client_secret.json"
TOKEN_FILE = BASE / "token.json"

LANGUAGE = os.getenv("YT_LANGUAGE", "hi")
FORMAT = os.getenv("YT_FORMAT", "auto").strip().lower()
VOICES = {"en": "en-US-GuyNeural", "hi": "hi-IN-MadhurNeural"}
FONTS = {"en": "DejaVu Sans", "hi": "Noto Sans Devanagari"}
CAST_NAMES = list(cast_model.CAST)
CAST_ALLOWED = [k.strip() for k in os.getenv("YT_CAST", "").split(",") if k.strip()]
if FORMAT not in {"pov", "cast", "auto"}:
    raise ValueError("YT_FORMAT must be 'pov', 'cast', or 'auto'.")
unknown_cast = set(CAST_ALLOWED) - set(CAST_NAMES)
if unknown_cast:
    raise ValueError(f"Unknown YT_CAST character(s): {', '.join(sorted(unknown_cast))}")
if FORMAT in {"cast", "auto"} and len(CAST_ALLOWED or CAST_NAMES) < 2:
    raise ValueError("YT_FORMAT=cast/auto requires at least two available characters.")
GENRES = ("comedy", "horror", "sad")
GENRE = os.getenv("YT_GENRE", "auto").strip().lower()
if GENRE not in (*GENRES, "auto"):
    raise ValueError("YT_GENRE must be 'comedy', 'horror', 'sad', or 'auto'.")
MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5")
NICHE = os.getenv(
    "YT_NICHE",
    "Relatable everyday-life comedy: a deadpan narrator roasting small daily problems "
    "(phones, exams, office, family, food, internet). Consistent voice, punchy, surprising punchline.",
)

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


# ---------------------------------------------------------------- database
def load_db():
    return json.loads(DB_FILE.read_text("utf-8")) if DB_FILE.exists() else []


def save_db(db):
    if DB_FILE.exists():  # rolling backup: losing this file = losing everything the bot learned
        (BASE / "videos.backup.json").write_text(DB_FILE.read_text("utf-8"), "utf-8")
    DB_FILE.write_text(json.dumps(db, ensure_ascii=False, indent=2), "utf-8")


def _login(reason=""):
    """Interactive browser login. Prints a link to paste into your own browser (WSL-friendly)."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not CLIENT_SECRET.is_file():
        raise RuntimeError(f"Missing {CLIENT_SECRET.name}: download the OAuth 'Desktop app' "
                           "client secret from console.cloud.google.com and save it there.")
    if reason:
        print(reason)
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    port = int(os.getenv("YT_AUTH_PORT", "8765"))
    # WSL/headless: no browser inside Linux, so copy the printed link into your Windows browser.
    creds = flow.run_local_server(
        port=port,
        open_browser=False,
        authorization_prompt_message=(
            "\n=============================================================\n"
            "Open this link in your browser to authorize YouTube access:\n\n{url}\n\n"
            f"Then finish in the browser; this terminal is waiting on localhost:{port}.\n"
            "=============================================================\n"
        ),
        success_message="YouTube authorization complete. You can close this tab and return to the terminal.",
    )
    TOKEN_FILE.write_text(creds.to_json())
    print("Saved new login to token.json")
    return creds


def _creds(force_login=False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if force_login:
        return _login("Starting a fresh YouTube login (--force)...")

    creds = None
    if TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
        except Exception as e:
            print(f"token.json is unreadable ({e}); starting a fresh login...")
    if creds and creds.valid:
        return creds
    if creds and creds.refresh_token:
        try:
            creds.refresh(Request())
            TOKEN_FILE.write_text(creds.to_json())
            return creds
        except Exception as e:
            # Google expires refresh tokens for apps still in "Testing" mode (7 days),
            # and revokes them when scopes or the password change. Fall back to a real login
            # instead of dying, so `ytbot.py auth` can always get you a new link.
            backup = TOKEN_FILE.with_suffix(".expired.json")
            try:
                backup.write_text(TOKEN_FILE.read_text("utf-8"), "utf-8")
            except Exception:
                pass
            return _login(f"Saved YouTube login no longer works ({str(e)[:120]}).\n"
                          "Logging in again...")
    return _login("No saved YouTube login found. Logging in...")


def youtube():
    from googleapiclient.discovery import build

    return build("youtube", "v3", credentials=_creds())


def fetch_retention(db):
    """Average % of each video people actually watch (the real quality signal). Needs Analytics API."""
    from googleapiclient.discovery import build

    ids = [v["id"] for v in db]
    start = min(v["uploaded_at"][:10] for v in db)
    ya = build("youtubeAnalytics", "v2", credentials=_creds())
    res = ya.reports().query(
        ids="channel==MINE", startDate=start, endDate=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        metrics="views,averageViewDuration,averageViewPercentage,shares",
        dimensions="video", filters="video==" + ",".join(ids), maxResults=200, sort="-views",
    ).execute()
    return res.get("rows", [])


def fetch_retention_curve(video_id):
    """Second-by-second audience retention for one video.

    Averages tell you *that* people left; this tells you WHERE. The returned list is
    (ratio_through_video, pct_of_viewers_still_watching) so we can find the first big drop.
    """
    from googleapiclient.discovery import build

    ya = build("youtubeAnalytics", "v2", credentials=_creds())
    res = ya.reports().query(
        ids="channel==MINE", startDate="2005-02-14",
        endDate=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        metrics="audienceWatchRatio", dimensions="elapsedVideoTimeRatio",
        filters=f"video=={video_id}", maxResults=200, sort="elapsedVideoTimeRatio",
    ).execute()
    return [(float(r[0]), float(r[1])) for r in res.get("rows", [])]


def first_big_drop(curve, threshold=0.70):
    """Where the audience first falls below `threshold` of the opening audience."""
    if not curve:
        return None
    opening = max((v for _, v in curve[:3]), default=0) or 1.0
    for ratio, value in curve:
        if ratio > 0.02 and value / opening < threshold:
            return round(ratio, 3)
    return None


def merge_retention_curves(db, limit=12):
    """Attach drop-off points to the most recent videos (one API call each, so capped)."""
    recent = [v for v in db if v.get("views", 0) >= 25][-limit:]
    for v in recent:
        if v.get("drop_at") is not None:
            continue
        try:
            curve = fetch_retention_curve(v["id"])
            drop = first_big_drop(curve)
            if drop is not None:
                v["drop_at"] = drop
                v["curve_points"] = len(curve)
        except Exception as e:
            print(f"(No retention curve for {v['id']}: {str(e)[:100]})")
            break  # the API is unavailable or out of quota; stop hammering it


def merge_retention(db, rows):
    by_id = {v["id"]: v for v in db}
    for vid, _views, avg_sec, avg_pct, shares in rows:
        if vid in by_id:
            by_id[vid]["avg_sec"] = round(avg_sec, 1)
            by_id[vid]["avg_pct"] = round(avg_pct, 1)
            by_id[vid]["shares"] = int(shares)


def compute_score(v):
    """Views matter, but watching to the end (or looping), likes, comments and shares matter more."""
    ret = v.get("avg_pct")
    mult = 0.5 + min(ret, 180) / 100 if ret is not None else 1.0
    return int(v["views"] * mult + 25 * v["likes"] + 50 * v["comments"] + 40 * v.get("shares", 0))


def _eb_best(groups, prior, weight=2):
    return max(groups, key=lambda k: (sum(groups[k]) + weight * prior) / (len(groups[k]) + weight))


def analyze_performance(db):
    """Learn winning format, style, visual_mode, pacing, and weak patterns from past videos."""
    scored = [v for v in db if v.get("score") is not None and v.get("age_h", 0) >= 24]
    if len(scored) < 4:
        scored = [v for v in db if v.get("score") is not None]
    scored.sort(key=lambda v: v["score"], reverse=True)
    if not scored:
        return {
            "scored": [], "best_style": "pov-skit", "avoid_styles": [],
            "best_format": "cast", "best_visual_mode": "2d", "best_genre": "comedy",
            "genre_counts": {}, "top_avg_sec": None, "top_avg_ret": None,
        }

    prior = sum(v["score"] for v in scored) / len(scored)
    by_style, style_ret = {}, {}
    by_format, by_mode, by_genre = {}, {}, {}
    for v in scored:
        st = v.get("style") or "pov-skit"
        by_style.setdefault(st, []).append(v["score"])
        if v.get("avg_pct") is not None:
            style_ret.setdefault(st, []).append(v["avg_pct"])
        fmt_key = v.get("format") or "pov"
        if fmt_key in {"pov", "cast"}:
            by_format.setdefault(fmt_key, []).append(v["score"])
        mode = v.get("visual_mode")
        if mode in {"2d", "3d", "human"}:
            by_mode.setdefault(mode, []).append(v["score"])
        gnr = v.get("genre") or "comedy"
        if gnr in GENRES:
            by_genre.setdefault(gnr, []).append(v["score"])

    best_style = _eb_best(by_style, prior)
    avoid_styles = [
        st for st, sc in by_style.items()
        if st != best_style and (
            (sum(sc) / len(sc) < prior * 0.65)
            or (st in style_ret and sum(style_ret[st]) / len(style_ret[st]) < 50)
        )
    ]
    best_format = _eb_best(by_format, prior) if by_format else "cast"
    best_visual_mode = _eb_best(by_mode, prior) if by_mode else "2d"
    best_genre = _eb_best(by_genre, prior) if by_genre else "comedy"

    top_n = scored[:max(1, len(scored) // 4)]
    top_secs = [v["avg_sec"] for v in top_n if v.get("avg_sec") is not None]
    top_rets = [v["avg_pct"] for v in top_n if v.get("avg_pct") is not None]

    # How many lines do the winners use? Pacing is a real, learnable variable.
    by_lines = {}
    for v in scored:
        count = v.get("line_count") or len(v.get("lines") or [])
        if count:
            by_lines.setdefault(count, []).append(v["score"])
    best_line_count = _eb_best(by_lines, prior) if by_lines else None

    # Which opening emotion hooks hardest -- line 1 is the whole ballgame on Shorts.
    by_hook_emotion = {}
    for v in scored:
        emotions = v.get("emotions") or []
        if emotions:
            by_hook_emotion.setdefault(emotions[0], []).append(v["score"])
    best_hook_emotion = _eb_best(by_hook_emotion, prior) if by_hook_emotion else None

    # Where viewers bail, averaged over videos we have curves for.
    drops = [v["drop_at"] for v in scored if v.get("drop_at") is not None]
    avg_drop = round(sum(drops) / len(drops), 3) if drops else None

    return {
        "scored": scored,
        "best_style": best_style,
        "avoid_styles": avoid_styles,
        "best_format": best_format,
        "best_visual_mode": best_visual_mode,
        "best_genre": best_genre,
        "genre_counts": {g: len(by_genre.get(g, [])) for g in GENRES},
        "top_avg_sec": round(sum(top_secs) / len(top_secs), 1) if top_secs else None,
        "top_avg_ret": round(sum(top_rets) / len(top_rets), 1) if top_rets else None,
        "best_line_count": best_line_count,
        "best_hook_emotion": best_hook_emotion,
        "avg_drop": avg_drop,
    }


def resolve_genre(db, explore_rate=0.35):
    """Pick 'comedy', 'horror', or 'sad': respects YT_GENRE, or automates variety + learning when 'auto'."""
    if GENRE in GENRES:
        return GENRE
    insights = analyze_performance(db)
    counts = insights["genre_counts"]
    undertested = [g for g in GENRES if counts.get(g, 0) < 3]
    if undertested and random.random() < 0.5:
        return random.choice(undertested)
    best = insights["best_genre"]
    if random.random() < explore_rate:
        return random.choice([g for g in GENRES if g != best])
    return best


def resolve_format(db, explore_rate=0.2):
    """Pick 'cast' or 'pov': respects explicit YT_FORMAT, or learns from past videos when 'auto'."""
    if FORMAT in {"pov", "cast"}:
        return FORMAT
    insights = analyze_performance(db)
    best = insights["best_format"]
    if len(insights["scored"]) >= 6 and random.random() < explore_rate:
        return "pov" if best == "cast" else "cast"
    return best


def pick_visual_mode(db, cycle):
    """The human cast is the channel's look. YT_VISUAL_MODE_LOCK overrides it."""
    forced = os.getenv("YT_VISUAL_MODE_LOCK", "").strip().lower()
    return forced if forced in {"human", "2d", "3d"} else "human"


# ---------------------------------------------------------------- LLM (free options)
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini")  # gemini | groq | claude


def _ok(r):
    if not r.ok:
        raise RuntimeError(f"LLM error {r.status_code}: {r.text[:600]}")
    return r


def groq_model():
    m = os.getenv("GROQ_MODEL")
    if m:
        return m
    r = _ok(requests.get("https://api.groq.com/openai/v1/models",
                         headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"}, timeout=30))
    bad = ("whisper", "tts", "guard", "orpheus", "embed", "compound", "safeguard")
    ids = [x["id"] for x in r.json()["data"] if x.get("active", True)
           and not any(b in x["id"] for b in bad)]
    for pref in ("llama-4", "gpt-oss", "qwen", "llama"):
        for i in ids:
            if pref in i:
                print("Using Groq model:", i)
                return i
    return ids[0]


def gemini_model(force_discover=False):
    m = os.getenv("GEMINI_MODEL")
    if m and not force_discover:
        return m
    if not force_discover:
        return "gemini-2.5-flash"
    r = _ok(requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                         params={"key": os.environ["GEMINI_API_KEY"], "pageSize": 100}, timeout=30))
    names = [x["name"].split("/")[-1] for x in r.json().get("models", [])
             if "generateContent" in x.get("supportedGenerationMethods", [])]
    for pref in ("flash-lite", "flash"):
        for n in names:
            if pref in n and "image" not in n and "tts" not in n and "live" not in n:
                print("Using Gemini model:", n)
                return n
    if not names:
        raise RuntimeError("Gemini API returned no models supporting generateContent.")
    return names[0]


def call_llm(prompt):
    if LLM_PROVIDER == "gemini":
        def go(model):
            return requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": os.environ["GEMINI_API_KEY"]},
                json={"contents": [{"parts": [{"text": prompt}]}],
                      "generationConfig": {"responseMimeType": "application/json", "temperature": 1.0}},
                timeout=90)

        primary = gemini_model()
        candidates = [primary]
        for fallback in ("gemini-flash-lite-latest", "gemini-3.8-flash", "gemini-2.5-flash-lite"):
            if fallback not in candidates:
                candidates.append(fallback)

        discovered = False
        r = None
        for idx, model in enumerate(candidates):
            for attempt in range(2):
                r = go(model)
                if r.status_code == 404:
                    if not discovered:
                        discovered = True
                        disc_model = gemini_model(force_discover=True)
                        if disc_model not in candidates:
                            candidates.append(disc_model)
                    break
                if r.status_code in (429, 503):
                    time.sleep(2 * (idx + attempt + 1))
                    continue
                return _ok(r).json()["candidates"][0]["content"]["parts"][0]["text"]

        return _ok(r).json()["candidates"][0]["content"]["parts"][0]["text"]
    if LLM_PROVIDER == "groq":
        model = groq_model()
        payload = {"model": model, "temperature": 1.0, "max_completion_tokens": 4000,
                   "messages": [{"role": "user", "content": prompt}]}
        if "gpt-oss" in model:
            payload["reasoning_effort"] = "low"  # reasoning models can burn all tokens thinking
        r = requests.post("https://api.groq.com/openai/v1/chat/completions",
                          headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},
                          json=payload, timeout=90)
        return _ok(r).json()["choices"][0]["message"]["content"] or ""
    import anthropic  # claude

    msg = anthropic.Anthropic().messages.create(
        model=MODEL, max_tokens=1200, messages=[{"role": "user", "content": prompt}])
    return "".join(b.text for b in msg.content if b.type == "text")


# ---------------------------------------------------------------- 1. idea (uses feedback)
EMOTION_NAMES = ["neutral", "happy", "smug", "angry", "shocked", "sad", "panic",
                 "confused", "excited", "scared", "crying", "proud", "sly", "disgust"]
SCHEMA = ('{"title": "max 60 chars, curiosity or funny", "description": "1-2 lines + a question that makes people comment", '
          '"tags": ["5-8 tags"], "style": "short label of the format, e.g. pov-skit, relatable-rant, fake-facts, tiny-story", '
          '"keywords": "2-3 English words to search a vertical stock video background", '
          '"lines": ["line 1 (hook)", "..."], '
          '"speakers": ["bobo|dadi|dada|chintu|pinky|mummy|papa, one per line"], '
          '"emotions": ["speaker expression per line, one of: ' + ", ".join(EMOTION_NAMES) + '"], '
          '"intensities": ["how hard to play that emotion per line, 0.3 (subtle) to 1.0 (maximum)"], '
          '"running_gag": "a short reusable character gag this script establishes or pays off", '
          '"emojis": ["one emoji per line that illustrates the joke beat, or empty string"]}')


def _parse(text):
    return json.loads(re.search(r"\{.*\}", text, re.S).group(0))


def clean_idea(x, active_format=None, active_genre=None):
    fmt = active_format or x.get("format") or (FORMAT if FORMAT != "auto" else "pov")
    gnr = active_genre or x.get("genre") or (GENRE if GENRE != "auto" else "comedy")
    lines = [str(l).strip() for l in x["lines"] if str(l).strip()]
    n = len(lines)
    assert n >= 4 and x.get("title"), "script too short"
    available = CAST_ALLOWED or CAST_NAMES
    allowed = set(available)
    fallback = "bobo" if "bobo" in allowed else available[0]
    spk = (list(x.get("speakers") or []) + ["bobo"] * n)[:n]
    spk = [s if isinstance(s, str) and s in allowed else fallback for s in spk]
    keep = list(dict.fromkeys(spk))[:2]
    spk = [s if s in keep else keep[-1] for s in spk]
    if fmt == "cast" and len(keep) != 2:
        raise ValueError("Cast-format scripts must use two distinct characters.")
    emo = (list(x.get("emotions") or []) + ["neutral"] * n)[:n]
    emo = [e if e in EMOTION_NAMES else "neutral" for e in emo]
    raw_int = (list(x.get("intensities") or []) + [0.8] * n)[:n]
    ints = []
    for value in raw_int:
        try:
            ints.append(round(max(0.3, min(1.0, float(value))), 2))
        except (TypeError, ValueError):
            ints.append(0.8)
    ints[-1] = max(ints[-1], 0.95)  # the twist always lands at full force
    emj = (list(x.get("emojis") or []) + [""] * n)[:n]
    x.update(lines=lines, speakers=spk, emotions=emo, intensities=ints,
             emojis=[str(e).strip()[:8] for e in emj], format=fmt, genre=gnr)
    x["running_gag"] = str(x.get("running_gag") or "").strip()[:120]
    x.setdefault("description", "")
    x.setdefault("tags", [])
    return x


def generate_idea(db):
    insights = analyze_performance(db)
    scored = insights["scored"]
    active_format = resolve_format(db)
    active_genre = resolve_genre(db)

    def fmt(vs):
        out = []
        for v in vs:
            ret = f", watched {v['avg_pct']:.0f}%" if v.get("avg_pct") is not None else ""
            shr = f", shares {v['shares']}" if v.get("shares") else ""
            vfmt = v.get("format") or "pov"
            hook = f' | hook: "{v["hook"]}"' if v.get("hook") else ""
            out.append(f"- [{vfmt}/{v.get('style')}] {v['title']}{hook} "
                       f"(views {v['views']}, likes {v['likes']}, comments {v['comments']}{shr}{ret})")
        return "\n".join(out)

    feedback = "Use a concise, relatable POV skit with one clear everyday problem."
    if len(scored) >= 2:
        k_best = min(5, len(scored) // 2)
        k_worst = min(4, len(scored) - k_best)
        best_style = insights["best_style"]
        avoid_note = (
            f" AVOID styles {', '.join(insights['avoid_styles'])} (low retention/views)."
            if insights["avoid_styles"] else ""
        )
        pacing_note = (
            f" Top videos average {insights['top_avg_ret']:.0f}% retention — keep lines ultra-tight (5-7 lines, 35-55 words) so viewers rewatch/loop."
            if insights["top_avg_ret"] is not None else ""
        )
        if insights.get("best_line_count"):
            pacing_note += (f" Scripts with exactly {insights['best_line_count']} lines perform best "
                            "on this channel — match that length.")
        if insights.get("best_hook_emotion"):
            pacing_note += (f" Openings played as \"{insights['best_hook_emotion']}\" hook hardest — "
                            "start the first line in that register.")
        if insights.get("avg_drop") is not None:
            pct = insights["avg_drop"] * 100
            pacing_note += (f" WARNING: viewers currently drop out around {pct:.0f}% of the way in. "
                            "Put a surprise, question or reversal BEFORE that point so they stay.")
        lang_note = (
            " Always write the title and hook in natural Hindi/Hinglish (Devanagari), NEVER English-only titles."
            if LANGUAGE == "hi" else ""
        )
        directive = (
            f'Use the style "{best_style}" because it is the strongest repeatable performer; '
            "choose a completely NEW situation and hook."
        )
        feedback = (
            f"BEST performing past videos (learn their hooks, family/everyday themes, and punchiness):\n{fmt(scored[:k_best])}\n\n"
            f"WORST performing past videos (avoid these weak patterns):\n{fmt(scored[-k_worst:])}\n\n"
            "Copy what the best ones do (relatable Indian household/everyday conflict, instant 1.5s hook, sharp twist). "
            f"{directive}{avoid_note}{pacing_note}{lang_note} Never repeat an old joke."
        )
    recent = "\n".join(f"- {v['title']}" for v in db[-25:]) or "none"
    lang = "Hindi (Devanagari script)" if LANGUAGE == "hi" else "English"
    cast_text, _ = cast_model.cast_prompt(CAST_ALLOWED)
    chosen_pair = None
    if active_format == "cast":
        # Who appears is now a learned decision, not a coin flip: under-used characters get
        # screen time, proven pairs get repeated, and new chemistry gets explored.
        try:
            chosen_pair = characters.pick_pair(db, CAST_ALLOWED or None)
            cast_text = characters.character_brief(chosen_pair, db)
        except Exception as e:
            print("Character casting fell back to the full cast list:", e)
    if active_format == "cast":
        pair_rule = (
            f'- Cast EXACTLY these two characters, no others: {", ".join(chosen_pair)}.\n'
            if chosen_pair else ""
        )
        format_rules = (
            "- Write a realistic, natural conversation between exactly two characters.\n"
            f"{pair_rule}"
            "- These are developed, recurring characters. Honour their established wants, "
            "flaws, quirks and shared history:\n"
            f"{cast_text}\n"
            "- Make it sound like two real people talking: include short natural reactions/interruptions (e.g. 'अरे रुको!', 'क्या?!', 'सच में?') and direct replies to what the other just said—never monologues.\n"
            "- Escalate one believable everyday Indian situation and end with a specific twist/punchline."
        )
        speaker_rule = (
            f'- Use only these character keys in "speakers": {", ".join(chosen_pair)}; alternate naturally.'
            if chosen_pair else
            '- Use only the two chosen character keys in "speakers"; alternate naturally.'
        )
    else:
        format_rules = (
            "- Write a concise POV skit about one relatable everyday problem, with clear escalation and a sharp punchline.\n"
            "- Keep Bobo as narrator; use at most one familiar supporting character only when the premise benefits."
        )
        speaker_rule = '- Use "bobo" for nearly every line; use no more than two speaker names.'
    if active_genre == "horror":
        genre_rules = (
            "- GENRE: HORROR / SUSPENSE STORYTELLING.\n"
            "- Dadi tells a creepy, suspenseful Indian horror story (late-night knock, old room, haunted peepal/banyan, shadow, or eerie warning) to the other character.\n"
            "- Dadi stays calm/mysterious (smug/neutral) while the listener reacts with growing fear (shocked/panic).\n"
            "- Build tension line-by-line and end with a chilling twist or sudden scary reversal that echoes Line 1."
        )
        voice_role = "a master Indian horror/suspense storyteller"
    elif active_genre == "sad":
        genre_rules = (
            "- GENRE: EMOTIONAL / HEARTWARMING STORY.\n"
            "- Start with a relatable everyday misunderstanding or complaint, then reveal a touching, emotional truth or family sacrifice.\n"
            "- Use 'sad', 'shocked', and 'happy' emotions naturally; end with a warm, tear-jerking line that makes viewers comment."
        )
        voice_role = "an emotional, heartfelt Indian family storyteller"
    else:
        genre_rules = (
            "- GENRE: COMEDY.\n"
            "- Escalate one believable everyday Indian situation with sharp wit and end with a surprising funny punchline/callback."
        )
        voice_role = "a sharp stand-up comedian"

    prompt = f"""You write scripts for YouTube Shorts ({active_genre}).
Channel concept: {NICHE}
Language of narration: {lang}
Format: {active_format}
Genre: {active_genre}

{feedback}

Recent titles (do not repeat):
{recent}

Write 3 DIFFERENT candidate scripts. Rules for each:
{format_rules}
{genre_rules}
- Line 1 is a concrete, instantly understandable hook that creates a gripping problem/mystery in under 2 seconds.
- Use 5 to 7 short lines and 35-55 spoken words total (roughly 13-22 seconds) for maximum retention and looping. No setup padding.
- Every line must escalate the same situation; remove filler and generic reactions.
- The final line must flip the audience's expectation with a clear, specific twist/punchline or callback to Line 1 (so viewers rewatch).
- In "description", ask a fun A-vs-B or relatable question that sparks comments (e.g. "आपके साथ भी ऐसा हुआ है? कमेंट में बताओ!").
- Use natural spoken Hindi, not translated phrasing or random wordplay.
- Emotional arc: give the story real human/family feelings (excitement -> tension/worry -> surprise/heart/twist), using varied "emotions" across lines (never flat "neutral" on every line).
- Voice: {voice_role}, with specific details and escalating tension. No generic motivation or cliches.
{speaker_rule}
- Short spoken sentences (max 12 words each), easy to say out loud.
- emotions: the active speaker's face on each line (save the strongest reaction for the punchline).
- intensities: how hard each emotion is played (0.3 = subtle, 1.0 = maximum). Vary these!
  Do NOT put 1.0 everywhere -- a quiet 0.4 line before a 1.0 twist is what makes the twist hit.
- running_gag: one short reusable gag this script establishes or pays off for these characters,
  so the channel builds continuity across videos (e.g. "Chintu blames the cat for everything").
- No hate, no real people, no copyrighted characters.

Return ONLY JSON: {{"ideas": [ {SCHEMA}, {SCHEMA}, {SCHEMA} ]}}"""

    cands, last = [], None
    for attempt in range(3):
        try:
            for x in _parse(call_llm(prompt))["ideas"]:
                try:
                    cands.append(clean_idea(x, active_format, active_genre))
                except Exception:
                    pass
            if cands:
                break
        except Exception as e:
            last = e
            print(f"Idea attempt {attempt + 1} failed ({e}); retrying...")
            time.sleep(2)
    if not cands:
        raise RuntimeError(f"Could not get a valid idea: {last}")
    if len(cands) == 1:
        return cands[0]

    # comedy editor: pick the funniest and sharpen it
    judge_rule = (
        "Reject scripts where the two characters sound alike or fail to react to each other."
        if active_format == "cast" else
        "Reject forced dialogue, more than two speakers, filler, weak endings, and unclear setups."
    )
    judge = f"""You are a ruthless YouTube Shorts {active_genre} editor. Here are {len(cands)} candidate scripts:
{json.dumps(cands, ensure_ascii=False)}

Score each 1-10 for: hook clarity, relatability, originality, escalation, twist/ending impact, and natural Hindi delivery.
{judge_rule} Pick the best one, then rewrite it
to be stronger without changing its premise: sharper hook, tighter lines (max 10 words each), stronger {active_genre} twist.
Keep the same JSON fields and the same number of emotions/emojis as lines.
Return ONLY JSON: {{"scores": [numbers], "best": index_starting_at_0, "improved": {SCHEMA}}}"""
    try:
        j = _parse(call_llm(judge))
        best = cands[int(j["best"])]
        print("Editor scores:", j.get("scores"))
        try:
            best = clean_idea(j["improved"], active_format, active_genre)
        except Exception:
            pass
        return best
    except Exception as e:
        print("Judge step skipped:", e)
        return cands[0]


# ---------------------------------------------------------------- 2. voice + video
def sh(cmd, cwd=None):
    if cmd and cmd[0] in ("ffmpeg", "ffprobe"):
        if shutil.which(cmd[0]) is None:
            ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
            ffprobe_bin = str(Path(ffmpeg_bin).with_name(
                "ffprobe.exe" if os.name == "nt" else "ffprobe"))
            cmd = [ffprobe_bin if cmd[0] == "ffprobe" else ffmpeg_bin, *cmd[1:]]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed:\n{r.stderr[-1500:]}")
    return r.stdout


def probe(path):
    ffmpeg_bin = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
    r = subprocess.run([ffmpeg_bin, "-hide_banner", "-i", str(path)],
                       capture_output=True, text=True)
    match = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", r.stderr)
    if not match:
        raise RuntimeError(f"Could not read duration for {path}")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


VOICE_STYLE = {  # (rate, pitch) per emotion = a bit of acting
    "neutral": ("+3%", "+0Hz"), "happy": ("+7%", "+2Hz"), "smug": ("+1%", "-1Hz"),
    "angry": ("+8%", "+2Hz"), "shocked": ("+6%", "+4Hz"), "sad": ("-4%", "-3Hz"),
    "panic": ("+10%", "+3Hz"),
    "confused": ("-2%", "+1Hz"), "excited": ("+13%", "+5Hz"), "scared": ("+5%", "+3Hz"),
    "crying": ("-8%", "-2Hz"), "proud": ("+2%", "-2Hz"), "sly": ("-3%", "-2Hz"),
    "disgust": ("-1%", "-1Hz"),
}


async def tts(text, voice, path, emotion="neutral", speaker="bobo", genre="comedy",
              intensity=0.8):
    import edge_tts

    rate, pitch = VOICE_STYLE.get(emotion, VOICE_STYLE["neutral"])
    cast_info = cast_model.CAST.get(speaker, cast_model.CAST["bobo"])
    # Intensity scales the acting: a 0.3 "angry" is a mutter, a 1.0 "angry" is a shout.
    scale = max(0.3, min(1.0, float(intensity)))
    emotion_rate = int(round(int(rate.replace("%", "").replace("+", "")) * scale))
    emotion_pitch = int(round(int(pitch.replace("Hz", "").replace("+", "").replace("-", "-")) * scale))
    genre_rate = -6 if (genre == "horror" and speaker == "dadi") else (-4 if genre == "sad" else 0)
    genre_pitch = -4 if (genre == "horror" and speaker == "dadi") else 0
    total_rate = emotion_rate + cast_info["rate"] + genre_rate
    total_pitch = emotion_pitch + cast_info["pitch"] + genre_pitch
    total_rate = max(-90, min(100, total_rate))
    total_pitch = max(-50, min(50, total_pitch))
    rate_arg = f"+{total_rate}%" if total_rate >= 0 else f"{total_rate}%"
    pitch_arg = f"+{total_pitch}Hz" if total_pitch >= 0 else f"{total_pitch}Hz"

    gender = cast_info["gender"]
    base_voices = cast_model.VOICES.get(LANGUAGE, cast_model.VOICES["en"])[gender]
    fallback_voice = cast_model.VOICES.get(LANGUAGE, cast_model.VOICES["en"])[gender]
    attempts = (
        (voice, rate_arg, pitch_arg),
        (base_voices, rate_arg, None),
        (fallback_voice, "+8%", None),
    )
    last_error = None
    for attempt_voice, attempt_rate, attempt_pitch in attempts:
        try:
            # Streaming (rather than .save) also gives us WordBoundary events, i.e.
            # exactly when each word is spoken -- used for caption highlighting.
            marks = await voice_mod._edge(text, attempt_voice, path,
                                          attempt_rate, attempt_pitch)
            if Path(path).stat().st_size > 0:
                return marks
        except Exception as exc:
            last_error = exc
        await asyncio.sleep(1)
    raise RuntimeError(f"TTS failed after 3 attempts for voice {voice}: {last_error}")


def kokoro_speed(emotion, cast_info, genre, intensity=0.8):
    """Map the acting direction onto Kokoro's single speed control."""
    rate, _pitch = VOICE_STYLE.get(emotion, VOICE_STYLE["neutral"])
    emotion_pct = int(rate.replace("%", "").replace("+", "")) * max(0.3, min(1.0, intensity))
    pct = emotion_pct + cast_info.get("rate", 0)
    if genre == "horror" and cast_info.get("label") == "Dadi":
        pct -= 6
    elif genre == "sad":
        pct -= 4
    return max(0.6, min(1.4, 1.0 + pct / 100.0))


def measure_silence(src, threshold=0.012):
    """Leading and trailing silence in seconds, measured exactly.

    The old pipeline let ffmpeg's silenceremove cut the head of each clip, which
    meant we could never know how much it removed -- fine when caption timings were
    guesswork, fatal now that we use real word timings. Measuring it here lets us
    trim by an exact amount and shift the word marks by the same number.
    """
    import wave as wave_mod
    import array as array_mod

    tmp = Path(src).with_suffix(".probe.wav")
    try:
        sh(["ffmpeg", "-y", "-i", str(src), "-ac", "1", "-ar", "16000", str(tmp)])
        with wave_mod.open(str(tmp)) as w:
            frames = w.readframes(w.getnframes())
            rate = w.getframerate()
        samples = array_mod.array("h")
        samples.frombytes(frames)
        if not samples:
            return 0.0, 0.0, 0.0
        peak = max(1, max(abs(x) for x in samples))
        limit = peak * threshold
        first, last = 0, len(samples) - 1
        while first < len(samples) and abs(samples[first]) < limit:
            first += 1
        while last > first and abs(samples[last]) < limit:
            last -= 1
        return first / rate, (len(samples) - 1 - last) / rate, len(samples) / rate
    except Exception:
        return 0.0, 0.0, 0.0
    finally:
        tmp.unlink(missing_ok=True)


def polish_audio(src, dst, pad, lead=0.0, tail=0.0, pitch=1.0):
    """Trim measured silence, warm the voice (tame harsh 3.5-6.5kHz sibilance), and
    add comedic/story breathing room."""
    lead = max(0.0, lead - 0.02)      # leave a hair of air so words are not clipped
    trim = f"atrim=start={lead:.3f}" + (f":end={tail:.3f}" if tail > 0 else "")
    shift = (f"aresample=44100,asetrate={int(44100 * pitch)},aresample=44100,atempo={1 / pitch:.4f},"
             if abs(pitch - 1) > 0.005 else "")  # changes pitch, keeps the length
    sh(["ffmpeg", "-y", "-i", str(src), "-af",
        f"{trim},asetpts=PTS-STARTPTS,{shift}"
        f"highpass=f=90,lowpass=f=8500,"
        f"equalizer=f=220:t=q:w=1.2:g=1.5,"
        f"equalizer=f=3500:t=q:w=1.2:g=-2.5,"
        f"equalizer=f=6500:t=q:w=1.5:g=-3.0,"
        f"dynaudnorm=f=150:g=11:p=0.9,"
        f"apad=pad_dur={pad}",
        "-ar", "44100", "-ac", "1", str(dst)])
    return lead


def fetch_background(keywords, path):
    key = os.getenv("PEXELS_API_KEY")
    if not key:
        return False
    try:
        r = requests.get(
            "https://api.pexels.com/videos/search",
            headers={"Authorization": key},
            params={"query": keywords, "orientation": "portrait", "per_page": 15},
            timeout=30,
        )
        vids = r.json().get("videos", [])
        random.shuffle(vids)
        for v in vids:
            files = [f for f in v["video_files"]
                     if f.get("file_type") == "video/mp4" and f.get("height", 0) >= 1280]
            if not files:
                continue
            f = min(files, key=lambda x: x["height"])
            with requests.get(f["link"], stream=True, timeout=60) as resp:
                with open(path, "wb") as out:
                    for chunk in resp.iter_content(1 << 16):
                        out.write(chunk)
            return True
    except Exception as e:
        print("Pexels failed, using color background:", e)
    return False


def ass_time(t):
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def make_video(idea):
    vid = datetime.now().strftime("%Y%m%d_%H%M%S")
    d = OUT / vid
    d.mkdir(parents=True)
    voice = VOICES[LANGUAGE]

    genre = idea.get("genre", "comedy")
    parts, durs = [], []
    n = len(idea["lines"])
    emos = idea.get("emotions") or ["neutral"] * n
    ints = (list(idea.get("intensities") or []) + [0.8] * n)[:n]
    speakers = (list(idea.get("speakers") or []) + ["bobo"] * n)[:n]
    emos = (list(emos) + ["neutral"] * n)[:n]
    engine = voice_mod.provider()
    print(f"Voice engine: {engine}")
    casting = [cast_model.CAST.get(sp, cast_model.CAST["bobo"]) for sp in speakers]
    local_marks = None
    if engine == "kokoro":
        try:
            local_marks = voice_mod.speak_kokoro([
                dict(text=line, path=str(d / f"l{i}.src.wav"), lang=LANGUAGE,
                     gender=casting[i]["gender"],
                     speed=kokoro_speed(emos[i], casting[i], genre, ints[i]))
                for i, line in enumerate(idea["lines"])])
        except Exception as exc:
            print(f"Kokoro failed ({exc}); using edge-tts for this video.")
    word_marks = []          # (word, start, end) per line, in that line's own clock
    for i, line in enumerate(idea["lines"]):
        speaker, cast_info = speakers[i], casting[i]
        emotion, intensity = emos[i], ints[i]
        pitch = 1.0
        if local_marks is not None:
            raw, marks = d / f"l{i}.src.wav", local_marks[i]
            # Kokoro has no pitch control, so children and grandparents are shifted later.
            pitch = 1 + 1.4 * cast_info["pitch"] / (125 if cast_info["gender"] == "m" else 210)
        else:
            raw = d / f"l{i}.mp3"
            line_voice = cast_model.VOICES.get(LANGUAGE, cast_model.VOICES["en"])[cast_info["gender"]]
            marks = asyncio.run(tts(line, line_voice, raw, emotion, speaker, genre,
                                    intensity=intensity)) or []

        out_wav = d / f"l{i}.wav"
        if i == n - 1:
            pad = 0.0
        elif i == n - 2:
            pad = 0.40  # dramatic beat before the twist/punchline
        elif len(line.split()) <= 5 or line.startswith(("अरे", "क्या", "नहीं", "हाँ", "सुनो", "रुको", "Wait", "What")):
            pad = 0.03  # snappy conversational reply
        else:
            pad = 0.07
        lead, tail_sil, raw_len = measure_silence(raw)
        end = max(0.0, raw_len - tail_sil + 0.04) if raw_len else 0.0
        cut = polish_audio(raw, out_wav, pad, lead=lead, tail=end, pitch=pitch)
        duration = probe(out_wav)
        # Word timings came from the untrimmed clip, so slide them by what we cut.
        marks = voice_mod.shift_marks(marks, -cut)
        word_marks.append(voice_mod.align_marks(marks, line, max(0.1, duration - pad)))
        parts.append(out_wav)
        durs.append(duration)
    (d / "list.txt").write_text("".join(f"file '{p.name}'\n" for p in parts))
    sh(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt",
        "-ar", "44100", "-c:a", "aac", "-b:a", "192k", "narration.m4a"], cwd=d)
    total = sum(durs) + 0.85  # tight tail for rimshot + subscribe badge before loop
    if total > 59:
        print(f"Warning: video is {total:.0f}s (over 60s)")

    # background footage (optional) + animated character + pop captions
    have_bg = fetch_background(idea.get("keywords", "funny"), d / "bg.mp4")
    import animator

    print("Rendering animation (5-10 minutes)...")
    animator.render(d, idea, durs, total, LANGUAGE, FONTS[LANGUAGE], have_bg,
                    visual_mode=os.getenv("YT_VISUAL_MODE", "human"),
                    word_marks=word_marks)
    print("Video ready:", d / "video.mp4")
    return d / "video.mp4"


# ---------------------------------------------------------------- 3. upload + share
def upload(path, idea, privacy, crosspost_fb=True):
    from googleapiclient.http import MediaFileUpload

    yt = youtube()
    title = idea["title"][:90]
    if "#shorts" not in title.lower():
        title += " #Shorts"
    genre = idea.get("genre", "comedy")
    if LANGUAGE == "hi":
        cta_map = {
            "horror": ("पसंद आया तो ❤️ Like करो और अगली डरावनी कहानी के लिए Subscribe करो! 🔔", ["horror", "horrorstory", "hindistory", "suspense", "bhoot", "bobomate"], "#horror #horrorstory #suspense #hindistory #bobomate"),
            "sad": ("दिल को छुआ तो ❤️ Like और Subscribe ज़रूर करो! 🔔", ["emotional", "hearttouching", "hindistory", "family", "bobomate"], "#emotional #hearttouching #hindistory #family #bobomate"),
            "comedy": ("मज़ा आया तो ❤️ Like करो और रोज़ कॉमेडी के लिए Subscribe करो! 🔔", ["hindicomedy", "desicomedy", "indianfamily", "relatable", "bobomate"], "#hindicomedy #desicomedy #relatable #funny #comedy #bobomate"),
        }
    else:
        cta_map = {
            "horror": ("Hit ❤️ Like & Subscribe for more scary stories! 🔔", ["horror", "scary", "suspense", "bobomate"], "#horror #scary #suspense #shorts #bobomate"),
            "sad": ("Hit ❤️ Like & Subscribe for more heartfelt stories! 🔔", ["emotional", "storytime", "family", "bobomate"], "#emotional #story #family #shorts #bobomate"),
            "comedy": ("Hit ❤️ Like & Subscribe for daily comedy! 🔔", ["relatable", "skit", "bobomate"], "#funny #comedy #relatable #skit"),
        }
    sub_cta, extra_tags, hashtags = cta_map.get(genre, cta_map["comedy"])
    desc = f"#Shorts\n{idea.get('description', '').strip()}\n\n{sub_cta}\n{hashtags}"
    body = {
        "snippet": {"title": title, "description": desc,
                    "tags": list(dict.fromkeys(["shorts", *extra_tags, *idea.get("tags", [])])), "categoryId": "23"},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(path), chunksize=-1, resumable=True, mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid = resp["id"]
    url = f"https://youtube.com/shorts/{vid}"

    fb_id, fb_url = None, None
    if privacy == "public" and crosspost_fb and fb.is_enabled():
        try:
            fb_id, fb_url = fb.upload_reel(path, idea, lang=LANGUAGE)
        except Exception as e:
            print("Facebook Reels upload failed (YouTube upload succeeded):", e, file=sys.stderr)

    db = load_db()
    used_format = idea.get("format") or (FORMAT if FORMAT != "auto" else "pov")
    entry = {"id": vid, "title": idea["title"], "style": idea.get("style"),
             "format": used_format, "genre": genre,
             "visual_mode": idea.get("visual_mode_used", os.getenv("YT_VISUAL_MODE", "human")),
             # Logged so characters.py can learn who performs, with whom, saying what.
             "speakers": idea.get("speakers") or [],
             "lines": idea.get("lines") or [],
             "emotions": idea.get("emotions") or [],
             "intensities": idea.get("intensities") or [],
             "running_gag": idea.get("running_gag") or "",
             "line_count": len(idea.get("lines") or []),
             "folder": Path(path).parent.name,
             "keywords": idea.get("keywords"), "hook": idea["lines"][0], "lang": LANGUAGE,
             "url": url, "privacy": privacy,
             "uploaded_at": datetime.now(timezone.utc).isoformat(),
             "views": 0, "likes": 0, "comments": 0, "score": None, "age_h": 0}
    if fb_id:
        entry["fb_id"] = fb_id
        entry["fb_url"] = fb_url
    db.append(entry)
    save_db(db)
    print("Uploaded:", url, f"({privacy})")
    share_telegram(idea["title"], url, privacy)
    return url


def share_telegram(title, url, privacy):
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (token and chat) or privacy != "public":
        return
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      data={"chat_id": chat, "text": f"{title}\n{url}"}, timeout=20)
    except Exception as e:
        print("Telegram failed:", e)


# ---------------------------------------------------------------- 4. engagement feedback
def refresh_stats(show=True):
    db = load_db()
    ids = [v["id"] for v in db]
    if not ids:
        print("No videos yet.")
        return
    yt = youtube()
    now = datetime.now(timezone.utc)
    by_id = {v["id"]: v for v in db}
    for i in range(0, len(ids), 50):
        res = yt.videos().list(part="statistics,snippet", id=",".join(ids[i:i + 50])).execute()
        for it in res.get("items", []):
            v, st = by_id[it["id"]], it["statistics"]
            v["views"] = int(st.get("viewCount", 0))
            v["likes"] = int(st.get("likeCount", 0))
            v["comments"] = int(st.get("commentCount", 0))
            pub = datetime.fromisoformat(it["snippet"]["publishedAt"].replace("Z", "+00:00"))
            v["age_h"] = (now - pub).total_seconds() / 3600
    try:
        merge_retention(db, fetch_retention(db))
    except Exception as e:
        print("(Retention data not available yet:", str(e)[:160], ")")
    for v in db:
        if "views" in v:
            v["score"] = compute_score(v)
    try:
        merge_retention_curves(db)   # needs scores first: it only looks at watched videos
    except Exception as e:
        print("(Retention curves unavailable:", str(e)[:120], ")")
    save_db(db)
    # Characters grow from the refreshed numbers, so rebuild their profiles here.
    try:
        characters.rebuild_profiles(db)
    except Exception as e:
        print("(Character profiles not updated:", str(e)[:160], ")")
    if show:
        eligible = [v for v in db if v.get("age_h", 0) >= 24 and v.get("views", 0) >= 50]
        formats = {}
        for v in eligible:
            script_format = v.get("format", "pov")
            formats.setdefault(script_format, []).append(v)
        if len(formats) >= 2:
            print("\nScript-format comparison (videos at least 24h old, 50+ views):")
            for script_format, videos in sorted(formats.items()):
                avg_views = sum(v.get("views", 0) for v in videos) / len(videos)
                retained = [v["avg_pct"] for v in videos if v.get("avg_pct") is not None]
                avg_retention = sum(retained) / len(retained) if retained else None
                ret_text = f"{avg_retention:.1f}%" if avg_retention is not None else "-"
                print(f"{script_format}: {len(videos)} videos | avg views {avg_views:.0f} | avg retention {ret_text}")
        modes = {}
        for v in eligible:
            mode = v.get("visual_mode", "2d")
            modes.setdefault(mode, []).append(v)
        if len(modes) >= 2:
            print("\nVisual-mode A/B comparison:")
            for mode, videos in sorted(modes.items()):
                avg_views = sum(v.get("views", 0) for v in videos) / len(videos)
                avg_likes = sum(v.get("likes", 0) for v in videos) / len(videos)
                retained = [v["avg_pct"] for v in videos if v.get("avg_pct") is not None]
                avg_retention = sum(retained) / len(retained) if retained else None
                ret_text = f"{avg_retention:.1f}%" if avg_retention is not None else "-"
                print(f"{mode}: {len(videos)} videos | avg views {avg_views:.0f} | avg likes {avg_likes:.1f} | avg retention {ret_text}")
        rows = []
        try:
            rows = characters.summary_rows(db)
        except Exception:
            pass
        if any(r["appearances"] for r in rows):
            print("\nCharacter development (who is carrying the channel):")
            print(f"{'character':>9} {'vids':>5} {'avg score':>10} {'arc':>4} {'gags':>5}  best partner")
            for r in rows:
                if not r["appearances"]:
                    continue
                avg = r["avg_score"] if r["avg_score"] is not None else "-"
                partner = r["best_partner"]
                if r["best_partner_score"] is not None:
                    partner += f" ({r['best_partner_score']})"
                print(f"{r['label']:>9} {r['appearances']:>5} {str(avg):>10} "
                      f"{r['arc_stage']:>4} {r['gags']:>5}  {partner}")

        insights = analyze_performance(db)
        if insights["scored"]:
            ret_info = f" | top-25% avg retention {insights['top_avg_ret']}%" if insights["top_avg_ret"] is not None else ""
            avoid_info = f" | avoiding {', '.join(insights['avoid_styles'])}" if insights["avoid_styles"] else ""
            extra = ""
            if insights.get("best_line_count"):
                extra += f" | best length={insights['best_line_count']} lines"
            if insights.get("best_hook_emotion"):
                extra += f" | best hook emotion={insights['best_hook_emotion']}"
            if insights.get("avg_drop") is not None:
                extra += f" | viewers drop at {insights['avg_drop'] * 100:.0f}%"
            print(f"\nLearned from past videos: format={insights['best_format']} | style={insights['best_style']} "
                  f"| genre={insights['best_genre']} | visual={insights['best_visual_mode']}{ret_info}{avoid_info}{extra}")
        print(f"{'score':>7} {'views':>6} {'likes':>5} {'cmts':>4} {'shr':>4} "
              f"{'watch%':>7} {'format':>6}  style / title")
        for v in sorted(db, key=lambda x: x.get("score") or 0, reverse=True):
            ret = f"{v['avg_pct']:.0f}%" if v.get("avg_pct") is not None else "-"
            print(f"{v['score'] or 0:>7} {v['views']:>6} {v['likes']:>5} {v['comments']:>4} "
                  f"{v.get('shares', 0):>4} {ret:>7} {v.get('format', 'pov'):>6}  "
                  f"[{v.get('style')}] {v['title']}")


# ---------------------------------------------------------------- commands
def cmd_make(idea_file=None):
    if idea_file:
        idea = clean_idea(json.loads(Path(idea_file).read_text("utf-8")))
    else:
        idea = generate_idea(load_db())
    print("Title:", idea["title"])
    print("\n".join("  - " + l for l in idea["lines"]))
    return idea, make_video(idea)


def cmd_run(public, idea_file=None, crosspost_fb=True):
    _creds()
    idea, path = cmd_make(idea_file)
    upload(path, idea, "public" if public else "private", crosspost_fb=crosspost_fb)


def cmd_compile(count, upload_it=False, public=False):
    """Stitch the newest Shorts into one long-form episode (and optionally upload it)."""
    import compile_longform

    db = load_db()
    clips = compile_longform.find_clips(db, count)
    if not clips:
        print("No rendered clips found in output/. Nothing to compile.")
        return None
    print(f"Compiling {len(clips)} clips into one long-form episode...")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    title = ("सबसे मज़ेदार कहानियाँ | Bobomate Compilation"
             if LANGUAGE == "hi" else "Best Stories | Bobomate Compilation")
    out_dir = OUT / f"longform_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "episode.mp4"
    out_path, chapters, seconds = compile_longform.build(clips, out_path, title, lang=LANGUAGE)
    desc = compile_longform.description(chapters, lang=LANGUAGE)
    (out_dir / "description.txt").write_text(desc, "utf-8")
    print("Episode ready:", out_path)
    print(f"{seconds / 60:.1f} minutes, {len(chapters)} chapters | description saved beside it")

    if upload_it:
        from googleapiclient.http import MediaFileUpload

        yt = youtube()
        body = {
            "snippet": {"title": title[:95], "description": desc,
                        "tags": ["compilation", "hindi", "comedy", "stories", "bobomate"],
                        "categoryId": "23"},
            "status": {"privacyStatus": "public" if public else "private",
                       "selfDeclaredMadeForKids": False},
        }
        media = MediaFileUpload(str(out_path), chunksize=-1, resumable=True,
                                mimetype="video/mp4")
        req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
        resp = None
        while resp is None:
            _, resp = req.next_chunk()
        url = f"https://youtu.be/{resp['id']}"
        print("Uploaded long-form:", url)
        # Logged separately so it never pollutes the Shorts learning loop.
        log = BASE / "longform.json"
        entries = json.loads(log.read_text("utf-8")) if log.exists() else []
        entries.append({"id": resp["id"], "url": url, "title": title,
                        "clips": [c[0].get("id") for c in clips],
                        "uploaded_at": datetime.now(timezone.utc).isoformat()})
        log.write_text(json.dumps(entries, ensure_ascii=False, indent=2), "utf-8")
    return out_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command",
                    choices=["auth", "fb-check", "make", "run", "stats", "loop", "compile"])
    ap.add_argument("--public", action="store_true")
    ap.add_argument("--per-day", type=int, default=3)
    ap.add_argument("--idea", help="path to an idea.json (skips the AI, no credits needed)")
    ap.add_argument("--no-fb", action="store_true", help="skip Facebook Reels cross-posting")
    ap.add_argument("--force", action="store_true",
                    help="auth: ignore the saved token.json and log in from scratch")
    ap.add_argument("--count", type=int, default=30,
                    help="compile: how many recent Shorts to stitch together")
    ap.add_argument("--upload", action="store_true",
                    help="compile: also upload the finished episode to YouTube")
    ap.add_argument("--visual-mode", choices=["human", "2d", "3d"], default="human",
                    help="human (default) renders the real 3D human cast in Blender; "
                         "2d is the old cartoon look; 3d is the legacy blob renderer")
    a = ap.parse_args()
    os.environ["YT_VISUAL_MODE"] = a.visual_mode

    if a.command == "auth":
        _creds(force_login=a.force)
        print("Logged in. token.json saved.")
    elif a.command == "fb-check":
        fb.check_auth()
    elif a.command == "make":
        cmd_make(a.idea)
    elif a.command == "run":
        cmd_run(a.public, a.idea, crosspost_fb=not a.no_fb)
    elif a.command == "stats":
        refresh_stats()
    elif a.command == "compile":
        cmd_compile(a.count, upload_it=a.upload, public=a.public)
    elif a.command == "loop":
        gap = 86400 / max(1, min(a.per_day, 6))  # default API quota allows ~6 uploads/day
        cycle = 0
        while True:
            try:
                refresh_stats(show=False)
                os.environ["YT_VISUAL_MODE"] = pick_visual_mode(load_db(), cycle)
                cmd_run(a.public, crosspost_fb=not a.no_fb)
            except Exception as e:
                print("Cycle error:", e, file=sys.stderr)
                if "invalid_grant" in str(e) or type(e).__name__ == "RefreshError":
                    print("YouTube login expired and could not be renewed automatically. "
                          "Run 'python ytbot.py auth --force', then restart the loop.",
                          file=sys.stderr)
                    break
            cycle += 1
            print(f"Sleeping {gap / 3600:.1f}h ...")
            time.sleep(gap)


if __name__ == "__main__":
    main()