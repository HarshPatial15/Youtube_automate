"""
voice.py: text-to-speech with word timings for the captions.

YT_TTS=edge    Microsoft edge-tts, online (default)
YT_TTS=kokoro  Kokoro-82M, runs locally in its own environment (see KOKORO_PYTHON)
"""
import asyncio
import json
import os
import subprocess
from pathlib import Path

KOKORO_PYTHON = os.getenv("KOKORO_PYTHON", str(Path.home() / ".venvs" / "kokoro" / "bin" / "python"))


def provider():
    if os.getenv("YT_TTS", "edge").strip().lower() != "kokoro":
        return "edge"
    if not Path(KOKORO_PYTHON).is_file():
        print(f"Kokoro is not installed at {KOKORO_PYTHON}; using edge-tts.")
        return "edge"
    return "kokoro"


def speak_kokoro(jobs):
    """Speak every line in one process, so the model loads once. Returns marks per line."""
    r = subprocess.run([KOKORO_PYTHON, str(Path(__file__).with_name("kokoro_worker.py"))],
                       input=json.dumps(jobs), capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise RuntimeError(r.stderr[-500:])
    return json.loads(r.stdout.strip().splitlines()[-1])


def _even_marks(text, duration):
    """Fallback timings: split the clip across words weighted by length."""
    words = text.split()
    if not words or duration <= 0:
        return []
    weights = [len(w) + 2 for w in words]
    total = sum(weights)
    marks, acc = [], 0.0
    for w, weight in zip(words, weights):
        start = duration * acc / total
        acc += weight
        marks.append((w, round(start, 3), round(duration * acc / total, 3)))
    return marks


# ------------------------------------------------------------------ edge-tts
async def _edge(text, voice, path, rate, pitch):
    import edge_tts

    kwargs = {"rate": rate}
    if pitch is not None:
        kwargs["pitch"] = pitch
    try:
        # edge-tts 7+ only reports sentences unless word timings are requested.
        communicate = edge_tts.Communicate(text, voice, boundary="WordBoundary", **kwargs)
    except TypeError:  # older versions always send word timings
        communicate = edge_tts.Communicate(text, voice, **kwargs)
    marks = []
    with open(path, "wb") as fh:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                fh.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                # offsets/durations arrive in 100-nanosecond ticks
                start = chunk["offset"] / 1e7
                end = start + chunk["duration"] / 1e7
                marks.append((chunk["text"], round(start, 3), round(end, 3)))
    return marks


def speak_edge(text, path, voice, rate="+0%", pitch=None):
    """edge-tts with real WordBoundary marks instead of guessed timings."""
    return asyncio.run(_edge(text, voice, path, rate, pitch))


# ------------------------------------------------------------------ marks
def shift_marks(marks, offset, scale=1.0):
    return [(w, round(s * scale + offset, 3), round(e * scale + offset, 3))
            for w, s, e in marks]


def align_marks(marks, text, duration):
    """Keep only sane marks, and fall back to even spacing if a provider gave none."""
    cleaned = [(w, s, e) for w, s, e in marks
               if w.strip() and e > s and s >= 0 and s < duration * 1.5]
    if not cleaned:
        return _even_marks(text, duration)
    # Clamp anything that overruns the real clip length.
    out = []
    for w, s, e in cleaned:
        s = min(s, duration)
        e = min(max(e, s + 0.04), duration)
        out.append((w, round(s, 3), round(e, 3)))
    return out
