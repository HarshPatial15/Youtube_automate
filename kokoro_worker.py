"""Speaks lines with Kokoro. Run by voice.py using Kokoro's own Python environment, so
PyTorch stays out of the bot's venv and its memory is freed before video rendering.

stdin:  [{"text", "path", "lang", "gender", "speed"}, ...]
stdout: last line is JSON, one list of [word, start, end] per job
"""
import json
import sys

import numpy as np
import soundfile
from kokoro import KPipeline

VOICES = {("hi", "m"): "hm_omega", ("hi", "f"): "hf_alpha",
          ("en", "m"): "am_michael", ("en", "f"): "af_heart"}
LANGS = {"hi": "h", "en": "a"}
FRAME = 1 / 40  # seconds per unit of the model's predicted durations


def word_times(result, vocab):
    """Word timings from the durations the model itself used for each sound."""
    durations = getattr(result, "pred_dur", None)
    if durations is None:
        return []
    durations = [int(x) for x in durations]
    sounds = [c for c in result.phonemes if c in vocab]
    if len(durations) != len(sounds) + 2:  # plus start and end markers
        return []
    times, clock, start = [], durations[0] * FRAME, None
    for sound, length in zip(sounds, durations[1:]):
        if sound == " ":
            if start is not None:
                times.append((start, clock))
            start = None
        elif start is None:
            start = clock
        clock += length * FRAME
    if start is not None:
        times.append((start, clock))
    return times


def main():
    pipelines, answer = {}, []
    for job in json.load(sys.stdin):
        lang = job["lang"] if job["lang"] in LANGS else "en"
        if lang not in pipelines:
            pipelines[lang] = KPipeline(lang_code=LANGS[lang], repo_id="hexgrad/Kokoro-82M")
        pipe = pipelines[lang]
        audio, times, offset = [], [], 0.0
        for result in pipe(job["text"], voice=VOICES[(lang, job["gender"])], speed=job["speed"]):
            chunk = np.asarray(result.audio, dtype="float32")
            times += [(offset + a, offset + b) for a, b in word_times(result, pipe.model.vocab)]
            audio.append(chunk)
            offset += len(chunk) / 24000
        soundfile.write(job["path"], np.concatenate(audio), 24000, format="WAV")
        words = job["text"].split()
        # Only trust the timings when they line up with the written words.
        answer.append([[w, a, b] for w, (a, b) in zip(words, times)] if len(words) == len(times) else [])
    print(json.dumps(answer))


if __name__ == "__main__":
    main()
