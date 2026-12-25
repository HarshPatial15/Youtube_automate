"""
characters.py: persistent character development for the Bobomate cast.

The cast in cast.py is static (how they look and sound). This file is the part that
GROWS: every upload feeds back into characters.json, so each character accumulates
running gags, signature lines, relationships and an arc stage. That memory is fed
into the script prompt, so Chintu in video 80 is a developed character who has
history with Papa -- not a blank slate re-invented every time.

Nothing here talks to an API. It only reads videos.json (the performance log that
ytbot.py already keeps) and maintains characters.json beside it.
"""
import json
import random
from pathlib import Path

import cast as cast_model

BASE = Path(__file__).parent
PROFILE_FILE = BASE / "characters.json"

# How many videos a character needs before the writer is told to evolve them.
ARC_STEPS = (0, 4, 10, 20, 35)

# Voice quirks are fixed personality colour; running gags are learned at runtime.
QUIRKS = {
    "bobo": {
        "catchphrase": "ये मेरे साथ ही क्यों?",
        "quirk": "narrates his own suffering like a documentary, blames objects before people",
        "wants": "to be left alone with snacks",
        "flaw": "dramatic about tiny problems",
    },
    "dadi": {
        "catchphrase": "मेरे ज़माने में...",
        "quirk": "wraps savage insults inside sweet concern, offers food as a weapon",
        "wants": "everyone fed and married",
        "flaw": "never admits she is wrong",
    },
    "dada": {
        "catchphrase": "सुनाई नहीं दिया!",
        "quirk": "goes deaf exactly when a question is inconvenient, compares everything to 1975",
        "wants": "respect and his old chair back",
        "flaw": "stubborn, refuses new technology",
    },
    "chintu": {
        "catchphrase": "मैंने कुछ नहीं किया!",
        "quirk": "confesses accidentally while defending himself, bargains like a lawyer",
        "wants": "mobile phone time",
        "flaw": "schemes that collapse in one question",
    },
    "pinky": {
        "catchphrase": "मैंने पहले ही बोला था!",
        "quirk": "states the brutal truth adults are avoiding, keeps receipts on everyone",
        "wants": "to be taken seriously by adults",
        "flaw": "cannot resist saying I told you so",
    },
    "mummy": {
        "catchphrase": "पूरा नाम लूँ क्या?",
        "quirk": "already knows the answer before asking, escalates by using full names",
        "wants": "one day without chaos",
        "flaw": "assumes the worst and is usually right",
    },
    "papa": {
        "catchphrase": "बिजली का बिल देखा है?",
        "quirk": "pretends to know things, converts every problem into a money lecture",
        "wants": "to look competent in front of the family",
        "flaw": "bluffs expertise and gets caught",
    },
}


# ---------------------------------------------------------------- storage
def _blank(key):
    return {
        "key": key,
        "appearances": 0,
        "scored_appearances": 0,
        "total_score": 0,
        "avg_score": None,
        "best_score": 0,
        "signature_lines": [],   # their best-performing spoken lines
        "running_gags": [],      # gags the writer invented that scored well
        "relationships": {},     # co-star key -> {videos, total_score, avg_score}
        "arc_stage": 0,
    }


def load_profiles():
    if PROFILE_FILE.exists():
        try:
            data = json.loads(PROFILE_FILE.read_text("utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_profiles(profiles):
    PROFILE_FILE.write_text(json.dumps(profiles, ensure_ascii=False, indent=2), "utf-8")


def _arc_stage(appearances):
    stage = 0
    for i, need in enumerate(ARC_STEPS):
        if appearances >= need:
            stage = i
    return stage


# ---------------------------------------------------------------- learning
def rebuild_profiles(db):
    """Recompute every character profile from the whole upload history.

    Idempotent on purpose: videos.json is the source of truth, so a rebuild after
    `stats` always reflects the newest view/retention numbers.
    """
    profiles = load_profiles()
    fresh = {}
    for key in cast_model.CAST:
        old = profiles.get(key, {})
        blank = _blank(key)
        # Running gags are authored data, not derived -- carry them across rebuilds.
        blank["running_gags"] = list(old.get("running_gags", []))
        fresh[key] = blank

    for v in db:
        speakers = [s for s in (v.get("speakers") or []) if s in fresh]
        if not speakers:
            # Older entries predate per-video speaker logging; fall back to the hook speaker.
            speakers = [v["cast"]] if v.get("cast") in fresh else []
        cast_keys = list(dict.fromkeys(speakers))
        score = v.get("score")
        for key in cast_keys:
            p = fresh[key]
            p["appearances"] += 1
            if score is not None:
                p["scored_appearances"] += 1
                p["total_score"] += score
                p["best_score"] = max(p["best_score"], score)
            for other in cast_keys:
                if other == key:
                    continue
                rel = p["relationships"].setdefault(
                    other, {"videos": 0, "total_score": 0, "avg_score": None})
                rel["videos"] += 1
                if score is not None:
                    rel["total_score"] += score

        gag = (v.get("running_gag") or "").strip()
        if gag and score is not None:
            for key in cast_keys:
                gags = fresh[key]["running_gags"]
                entry = next((g for g in gags if g["gag"] == gag), None)
                if entry:
                    entry["uses"] += 1
                    entry["best_score"] = max(entry["best_score"], score)
                else:
                    gags.append({"gag": gag, "uses": 1, "best_score": score})

        # Signature lines: a character's own best-scoring lines become their canon.
        lines = v.get("lines") or []
        line_speakers = v.get("speakers") or []
        if score is not None and lines and len(line_speakers) == len(lines):
            for line, key in zip(lines, line_speakers):
                if key in fresh and len(line.split()) >= 3:
                    fresh[key]["signature_lines"].append({"line": line, "score": score})

    for p in fresh.values():
        if p["scored_appearances"]:
            p["avg_score"] = round(p["total_score"] / p["scored_appearances"])
        for rel in p["relationships"].values():
            if rel["videos"]:
                rel["avg_score"] = round(rel["total_score"] / rel["videos"])
        p["signature_lines"] = sorted(
            p["signature_lines"], key=lambda x: x["score"], reverse=True)[:3]
        p["running_gags"] = sorted(
            p["running_gags"], key=lambda g: g["best_score"], reverse=True)[:5]
        p["arc_stage"] = _arc_stage(p["appearances"])

    save_profiles(fresh)
    return fresh


def _eb(total, count, prior, weight=2):
    return (total + weight * prior) / (count + weight)


def rank_characters(db, allowed=None):
    """Empirical-Bayes ranking of characters by the score of videos they appear in."""
    profiles = load_profiles() or rebuild_profiles(db)
    keys = [k for k in cast_model.CAST if not allowed or k in allowed]
    scored = [v["score"] for v in db if v.get("score") is not None]
    prior = sum(scored) / len(scored) if scored else 0
    ranked = []
    for k in keys:
        p = profiles.get(k) or _blank(k)
        ranked.append((k, _eb(p["total_score"], p["scored_appearances"], prior), p))
    ranked.sort(key=lambda x: x[1], reverse=True)
    return ranked, prior


def pick_pair(db, allowed=None, explore_rate=0.3):
    """Choose the two characters for the next cast video.

    Under-exposed characters get screen time first (you cannot learn from a character
    you never use), then the best-performing pair wins, with an explore slice so the
    channel keeps discovering new chemistry.
    """
    ranked, prior = rank_characters(db, allowed)
    keys = [k for k, _, _ in ranked]
    if len(keys) < 2:
        raise ValueError("Need at least two available characters for a cast video.")
    profiles = {k: p for k, _, p in ranked}

    # 1. Give every character a baseline sample size.
    untested = [k for k in keys if profiles[k]["appearances"] < 3]
    if untested and random.random() < 0.6:
        lead = random.choice(untested)
        partner = max((k for k in keys if k != lead),
                      key=lambda k: profiles[k]["avg_score"] or prior)
        pair = [lead, partner]
        random.shuffle(pair)
        return pair

    # 2. Explore: try a pair that has never shared a scene.
    if random.random() < explore_rate:
        fresh_pairs = [(a, b) for i, a in enumerate(keys) for b in keys[i + 1:]
                       if b not in profiles[a]["relationships"]]
        if fresh_pairs:
            pair = list(random.choice(fresh_pairs))
            random.shuffle(pair)
            return pair

    # 3. Exploit: the highest empirical-Bayes pair we have evidence for.
    best, best_val = None, None
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            rel = profiles[a]["relationships"].get(b, {})
            val = _eb(rel.get("total_score", 0), rel.get("videos", 0), prior)
            if best_val is None or val > best_val:
                best, best_val = (a, b), val
    pair = list(best) if best else keys[:2]
    random.shuffle(pair)
    return pair


# ---------------------------------------------------------------- prompt text
def _arc_note(key, profile):
    """Tell the writer how far along this character's development is."""
    stage = profile.get("arc_stage", 0)
    label = cast_model.CAST[key]["label"]
    notes = [
        f"{label} is new to the channel -- establish their core trait clearly.",
        f"{label} is known to regulars -- lean on their trait instead of explaining it.",
        f"{label} is established -- subvert their trait once for a surprise.",
        f"{label} is a fan favourite -- show a new side without breaking character.",
        f"{label} is channel canon -- callbacks to their habits land on their own.",
    ]
    return notes[min(stage, len(notes) - 1)]


def character_brief(keys, db=None):
    """Full character bible for the chosen cast, including learned history."""
    profiles = load_profiles()
    out = []
    for key in keys:
        info = cast_model.CAST[key]
        q = QUIRKS.get(key, {})
        p = profiles.get(key) or _blank(key)
        block = [f'- "{key}" ({info["label"]}): {info["about"]}']
        if q:
            block.append(f'  wants: {q["wants"]} | flaw: {q["flaw"]} | quirk: {q["quirk"]}')
            block.append(f'  catchphrase (use at most once, only if it fits): "{q["catchphrase"]}"')
        block.append(f"  {_arc_note(key, p)}")
        gags = [g["gag"] for g in p.get("running_gags", [])[:2]]
        if gags:
            block.append(f'  running gags that worked: {"; ".join(gags)}')
        best_lines = [s["line"] for s in p.get("signature_lines", [])[:2]]
        if best_lines:
            block.append(f'  their best past lines (match this energy, do not reuse): {" | ".join(best_lines)}')
        out.append("\n".join(block))

    if len(keys) == 2:
        a, b = keys
        rel = (profiles.get(a) or {}).get("relationships", {}).get(b, {})
        if rel.get("videos"):
            out.append(f'- Shared history: {cast_model.CAST[a]["label"]} and '
                       f'{cast_model.CAST[b]["label"]} have {rel["videos"]} videos together. '
                       "Write them like people who already know each other's tricks.")
        else:
            out.append(f'- {cast_model.CAST[a]["label"]} and {cast_model.CAST[b]["label"]} '
                       "have never shared a scene -- let their clash be the fresh angle.")
    return "\n".join(out)


def summary_rows(db):
    """Rows for the `stats` table: who is actually carrying the channel."""
    ranked, _ = rank_characters(db)
    rows = []
    for key, value, p in ranked:
        best_partner, best_val = "-", None
        for other, rel in p["relationships"].items():
            if rel.get("avg_score") is not None and (best_val is None or rel["avg_score"] > best_val):
                best_partner, best_val = cast_model.CAST[other]["label"], rel["avg_score"]
        rows.append({
            "label": cast_model.CAST[key]["label"],
            "appearances": p["appearances"],
            "avg_score": p["avg_score"],
            "rank_value": round(value),
            "arc_stage": p["arc_stage"],
            "best_partner": best_partner,
            "best_partner_score": best_val,
            "gags": len(p.get("running_gags", [])),
        })
    return rows
