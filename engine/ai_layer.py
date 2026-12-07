"""Optional AI layer (off by default): two small language models, run on this computer.

The rules find the risks they were written for. This layer reads the sentences that no
rule flagged and the Defender did not clear, and asks two language models how
surprising each sentence is to them:

- models/fair_lm learned the fair sentences of the UNFAIR-ToS train split,
- models/unfair_lm learned the unfair ones.

Both were trained from scratch with slm, the author's small-language-model engine
(written in Rust with no ML libraries; its source is private, so the program itself is
not in this repo). A sentence that is much less surprising to the unfair model than to
the fair one reads like the unfair clauses it learned, so it gets a LOW "read this one
carefully" flag with source="ai". AI flags never change the score, and nothing leaves
the computer: slm runs as a local program.

Switch it on: set LEXGUARD_SLM to the path of the slm program and tick "AI layer".
How well it works and how the threshold was chosen: eval/results_ai_layer.md.
"""
import json
import os
import re
import subprocess
from pathlib import Path

from .defender import label

MODELS = Path(__file__).resolve().parent.parent / "models"
FAIR, UNFAIR = MODELS / "fair_lm", MODELS / "unfair_lm"
SETTINGS = MODELS / "ai_layer.json"  # the threshold, chosen on the validation split
TIMEOUT = 120  # seconds per model call
RULE = "ai_unfair_like"


def _slm():
    path = os.environ.get("LEXGUARD_SLM", "").strip()
    return path if path and Path(path).is_file() else None


def missing():
    """What is missing for the layer to run, in plain words, or None when it can run."""
    if not _slm():
        return "set LEXGUARD_SLM to the path of the slm program"
    for pack in (FAIR, UNFAIR):
        if not (pack / "model.slm").is_file():
            return f"models/{pack.name}/model.slm is missing; run tools/make_clause_data.py, then slm train models/{pack.name}"
    if not SETTINGS.is_file():
        return "models/ai_layer.json is missing; run python -m eval.ai_layer_eval --split validation --choose"
    return None


def available():
    return missing() is None


def dataset_style(text):
    """Write a sentence the way the training data is written: lower case, with punctuation
    split off ("the service ( `` app '' ) ."), on one line. Text already in that style is
    left as it is."""
    t = " ".join(text.split()).lower()
    t = t.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    t = re.sub(r'(^|[\s(\[])"', r"\1 `` ", t)  # an opening double quote
    t = t.replace('"', " '' ")  # every other one closes
    t = re.sub(r"(\w)('s|'re|'ll|'ve|'d|'m|n't)\b", r"\1 \2", t)
    t = re.sub(r"([,;:!?()\[\]])", r" \1 ", t)
    t = re.sub(r"\.$", " .", t)  # the sentence's full stop; "inc." and "x.com" inside it stay as they are
    return " ".join(t.split())


def _scores(pack, lines):
    done = subprocess.run(
        [_slm(), "score", str(pack)], input="\n".join(lines) + "\n", capture_output=True,
        text=True, encoding="utf-8", timeout=TIMEOUT, check=True,
    )
    values = [float(x) for x in done.stdout.split()]
    if len(values) != len(lines):
        raise ValueError(f"slm returned {len(values)} scores for {len(lines)} sentences")
    return values


def margins(sentences):
    """For each sentence: surprise to the fair model minus surprise to the unfair model, in
    nats per character. Higher means it reads more like an unfair clause."""
    lines = [dataset_style(s) for s in sentences]
    return [f - u for f, u in zip(_scores(FAIR, lines), _scores(UNFAIR, lines))]


def _flag(clause, margin, settings):
    precision = settings.get("test_precision")
    track = f" In testing, {precision:.0%} of these hints were truly unfair clauses." if precision else ""
    return {
        "id": clause["id"],
        "section": clause.get("section"),
        "label": label(clause).capitalize(),
        "text": clause["text"],
        "start": clause["start"],
        "end": clause["end"],
        "level": "LOW",
        "weight": 0.1,
        "rule": RULE,
        "risk_name": "Reads like an unfair clause (AI hint)",
        "matched": "",
        "reason": ("No rule matched this sentence, but the on-device language model found that it reads like "
                   "the unfair Terms of Service clauses it learned from. Read it carefully. This is a hint from "
                   "a small model, not a finding, and it does not change the score." + track),
        "defender": "Not checked: the Defender reviews rule matches only.",
        "defended": False,
        "question": "Can you explain what this sentence means for me, in plain words?",
        "safer_wording": "None suggested: no rule covers this sentence yet.",
        "jurisdiction": None,
        "also": [],
        "impact": "you",
        "source": "ai",
        "ai_margin": round(margin, 3),
    }


def enhance(text, clauses, flags):
    why = missing()
    if why:
        return flags, {"used": False, "note": f"AI layer not set up: {why}. Results come from the offline rule library only."}
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    flagged = {f["id"] for f in flags}
    # The Defender's "this is a right or a promise to you" decisions stand.
    todo = [c for c in clauses if c["id"] not in flagged and not c.get("skipped")]
    info = {"used": True, "model": "slm: fair_lm vs unfair_lm, on this computer", "threshold": settings["threshold"],
            "checked": len(todo), "added": 0}
    if not todo:
        return flags, {**info, "note": "AI layer on: every sentence was already covered by the rules."}
    try:
        scores = margins([c["text"] for c in todo])
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        return flags, {"used": False, "note": f"AI layer could not run slm ({e}). Results come from the offline rule library only."}
    added = [_flag(c, m, settings) for c, m in zip(todo, scores) if m >= settings["threshold"]]
    note = (f"AI layer on: checked {len(todo)} sentences no rule flagged and added {len(added)} "
            f"LOW hint{'' if len(added) == 1 else 's'}. Hints do not change the score.")
    return flags + added, {**info, "added": len(added), "note": note}
