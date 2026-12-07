"""Check the optional AI layer (engine/ai_layer.py) without the slm program.

slm is not part of this repo, so the two model calls are replaced by fixed scores. This
checks everything around them: when the layer is off, which sentences it looks at, the
threshold, the shape of its flags, that the score never changes, and failures.

Run from the lexguard folder:  python -m eval.ai_layer_test
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import ai_layer, analyze  # noqa: E402

TEXT = ("The company may terminate this agreement at any time without notice. "
        "You must keep your password secret. "
        "Any dispute will be settled by the courts of Mumbai only. "
        "We may share your usage data with partners for any purpose we choose.")

failures = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f": {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def with_fake(scores_for, threshold=0.5, available=True):
    """Run analyze with the AI layer on, slm replaced by scores_for(pack, lines)."""
    saved = (ai_layer.missing, ai_layer._scores, ai_layer.SETTINGS)
    with tempfile.TemporaryDirectory() as tmp:
        settings = Path(tmp) / "ai_layer.json"
        settings.write_text(json.dumps({"threshold": threshold, "test_precision": 0.5}), encoding="utf-8")
        ai_layer.SETTINGS = settings
        ai_layer.missing = (lambda: None) if available else (lambda: "set LEXGUARD_SLM to the path of the slm program")
        ai_layer._scores = scores_for
        try:
            return analyze(TEXT, use_ai=True)
        finally:
            ai_layer.missing, ai_layer._scores, ai_layer.SETTINGS = saved


def main():
    # Off unless the program is configured; the rules alone give the same report.
    os.environ.pop("LEXGUARD_SLM", None)
    plain = analyze(TEXT)
    check("off by default", not ai_layer.available() and plain["ai_layer"]["used"] is False)
    asked = analyze(TEXT, use_ai=True)
    check("asking without slm changes nothing", asked["flags"] == plain["flags"] and asked["ai_layer"]["used"] is False
          and "LEXGUARD_SLM" in asked["ai_layer"]["note"], asked["ai_layer"])

    # Only sentences the rules did not flag reach the models.
    seen = []

    def scores(pack, lines):
        if pack == ai_layer.FAIR:
            seen.extend(lines)
        # The "share your usage data" sentence reads unfair: fair-model surprise 2.0, unfair 1.0.
        return [2.0 if pack == ai_layer.FAIR else (1.0 if "usage data" in line else 2.5) for line in lines]

    r = with_fake(scores)
    rule_ids = {f["id"] for f in plain["flags"]}
    ai_flags = [f for f in r["flags"] if f["source"] == "ai"]
    check("rule flags are kept", [f for f in r["flags"] if f["source"] == "rules"] == plain["flags"])
    check("rule-flagged sentences are not re-checked", len(seen) == r["clause_count"] - len(rule_ids), seen)
    check("one hint above the threshold", len(ai_flags) == 1 and "usage data" in ai_flags[0]["text"], ai_flags)
    check("hints are LOW and tagged ai", all(f["level"] == "LOW" and f["rule"] == ai_layer.RULE for f in ai_flags))
    check("hints have every field a rule flag has", ai_flags and set(plain["flags"][0]) <= set(ai_flags[0]), plain["flags"][0].keys())
    check("hint points at its own text", ai_flags and r["text"][ai_flags[0]["start"]:ai_flags[0]["end"]] == ai_flags[0]["text"])
    check("the score does not change", r["overall"] == plain["overall"])
    check("the note says what happened", r["ai_layer"]["used"] and r["ai_layer"]["added"] == 1, r["ai_layer"])

    # A higher threshold adds nothing.
    r = with_fake(scores, threshold=5.0)
    check("threshold is respected", not [f for f in r["flags"] if f["source"] == "ai"])

    # A crash in slm falls back to the rules with a note, never an error page.
    def broken(pack, lines):
        raise subprocess.CalledProcessError(1, "slm")

    r = with_fake(broken)
    check("slm failure falls back to the rules", r["flags"] == plain["flags"] and r["ai_layer"]["used"] is False
          and "could not run slm" in r["ai_layer"]["note"], r["ai_layer"])

    # Text is written the way the training data is.
    check("dataset style", ai_layer.dataset_style('We’re "Acme" (the Company), it\'s final.')
          == "we 're `` acme '' ( the company ) , it 's final .", ai_layer.dataset_style('We’re "Acme" (the Company), it\'s final.'))
    sample = "academia , inc. ( `` academia.edu '' or `` we '' ) offers a service ."
    check("dataset style leaves dataset text alone", ai_layer.dataset_style(sample) == sample, ai_layer.dataset_style(sample))

    print(f"\n{'All' if not failures else len(failures)} AI layer checks {'passed' if not failures else 'failed'}.")
    return not failures


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
