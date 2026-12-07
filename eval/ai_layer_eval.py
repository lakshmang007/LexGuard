"""How much the optional AI layer (engine/ai_layer.py) adds to the rules, on UNFAIR-ToS.

Needs the slm program (LEXGUARD_SLM) and the two trained models; see engine/ai_layer.py.

    python -m eval.ai_layer_eval --split validation --choose   # pick the threshold, write models/ai_layer.json
    python -m eval.ai_layer_eval --split test                  # held-out run, writes eval/results_ai_layer.*

The threshold is the lowest margin at which the AI layer flags at most FAIR_BUDGET of the
fair sentences that the rules leave alone, measured on the validation split. The test
split is only scored with that fixed threshold, so the published numbers are not tuned
on the sentences they report.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import ai_layer  # noqa: E402
from eval.public_datasets import load_unfair, rules_hit  # noqa: E402

FAIR_BUDGET = 0.05  # at most 5% of rule-clean fair sentences may get an AI hint


def auc(scores, labels):
    """Chance that a random unfair sentence scores above a random fair one (ties count half)."""
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):  # average rank for tied scores
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    pos = sum(labels)
    neg = len(labels) - pos
    return (sum(r for r, y in zip(ranks, labels) if y) - pos * (pos + 1) / 2) / max(1, pos * neg)


def measure(rows, rule_flagged, margin, threshold):
    unfair = [bool(labels) for _, labels in rows]
    ai = [not rf and m >= threshold for rf, m in zip(rule_flagged, margin)]
    rules_tp = sum(u and r for u, r in zip(unfair, rule_flagged))
    ai_tp = sum(u and a for u, a in zip(unfair, ai))
    missed = sum(u and not r for u, r in zip(unfair, rule_flagged))
    fair = unfair.count(False)
    fair_clean = sum(not u and not r for u, r in zip(unfair, rule_flagged))
    total_unfair = unfair.count(True)
    return {
        "threshold": round(threshold, 4),
        "ai_hints": sum(ai),
        "ai_hints_truly_unfair": ai_tp,
        "ai_precision": round(ai_tp / max(1, sum(ai)), 3),
        "rule_misses": missed,
        "rule_misses_caught_by_ai": ai_tp,
        "share_of_rule_misses_caught": round(ai_tp / max(1, missed), 3),
        "recall_rules": round(rules_tp / max(1, total_unfair), 3),
        "recall_rules_plus_ai": round((rules_tp + ai_tp) / max(1, total_unfair), 3),
        "fair_flagged_rules": round(sum(not u and r for u, r in zip(unfair, rule_flagged)) / max(1, fair), 3),
        "fair_flagged_rules_plus_ai": round(sum(not u and (r or a) for u, r, a in zip(unfair, rule_flagged, ai)) / max(1, fair), 3),
        "rule_clean_fair_given_hint": round(sum(not u and a for u, a in zip(unfair, ai)) / max(1, fair_clean), 3),
    }


def choose_threshold(rows, rule_flagged, margin):
    clean_fair = sorted(m for (_, labels), rf, m in zip(rows, rule_flagged, margin) if not labels and not rf)
    allowed = int(FAIR_BUDGET * len(clean_fair))
    # The (allowed+1)-th highest margin: everything strictly above it stays within the budget.
    return clean_fair[-(allowed + 1)] + 1e-4


def to_markdown(r, settings):
    m = r["at_threshold"]
    return "\n".join([
        "# LEXGUARD AI layer on LexGLUE UNFAIR-ToS",
        "",
        f"Held-out **{r['split']}** split: {r['sentences']} sentences, {r['unfair_sentences']} of them unfair. "
        f"The threshold ({settings['threshold']:.4f}) was chosen on the validation split so that at most "
        f"{FAIR_BUDGET:.0%} of the fair sentences the rules leave alone get a hint.",
        "",
        "Two language models, trained from scratch with slm on the train split, score every sentence: one learned "
        "the fair sentences, one the unfair ones. The margin is how much less surprising a sentence is to the unfair "
        "model. The AI layer only looks at sentences no rule flagged.",
        "",
        "| Metric | Rules only | Rules + AI layer |",
        "|---|---|---|",
        f"| Unfair sentences flagged (recall) | {m['recall_rules']:.1%} | {m['recall_rules_plus_ai']:.1%} |",
        f"| Fair sentences flagged | {m['fair_flagged_rules']:.1%} | {m['fair_flagged_rules_plus_ai']:.1%} |",
        "",
        "| AI layer on its own | Value |",
        "|---|---|",
        f"| How well the margin separates unfair from fair (AUC, all sentences) | {r['auc_margin']:.3f} |",
        f"| Surprise to the fair model alone (AUC) | {r['auc_fair_surprise_only']:.3f} |",
        f"| Unfair sentences the rules missed | {m['rule_misses']} |",
        f"| ...caught by an AI hint | {m['rule_misses_caught_by_ai']} ({m['share_of_rule_misses_caught']:.0%}) |",
        f"| AI hints given | {m['ai_hints']} |",
        f"| ...that were truly unfair (precision) | {m['ai_precision']:.0%} |",
        f"| Speed | {r['ms_per_sentence']} ms per sentence (both models, one CPU thread) |",
        "",
        "Surprise to the fair model alone does not work (AUC near 0.5): unfair clauses are ordinary legal boilerplate, "
        "not unusual text. Comparing the two models does. The models are small (about 0.45M parameters each), so the "
        "hints are shown as LOW and never change the score.",
        "",
    ])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["validation", "test"])
    ap.add_argument("--choose", action="store_true", help="choose the threshold (validation only) and save it")
    args = ap.parse_args()
    if args.choose and args.split != "validation":
        ap.error("--choose only works on the validation split")
    if not args.choose and not ai_layer.SETTINGS.is_file():
        ap.error("no threshold yet: run with --split validation --choose first")
    why = ai_layer.missing()
    if why and not (args.choose and "ai_layer.json" in why):
        sys.exit(f"The AI layer cannot run: {why}.")

    rows = load_unfair(args.split)
    texts = [t for t, _ in rows]
    rule_flagged = [bool(rules_hit(t)[0]) for t in texts]
    t0 = time.perf_counter()
    lines = [ai_layer.dataset_style(t) for t in texts]
    fair = ai_layer._scores(ai_layer.FAIR, lines)
    unfair = ai_layer._scores(ai_layer.UNFAIR, lines)
    secs = time.perf_counter() - t0
    margin = [f - u for f, u in zip(fair, unfair)]
    labels = [bool(lab) for _, lab in rows]

    if args.choose:
        threshold = choose_threshold(rows, rule_flagged, margin)
        settings = {"threshold": round(threshold, 4), "chosen_on": "validation", "fair_budget": FAIR_BUDGET}
    else:
        settings = json.loads(ai_layer.SETTINGS.read_text(encoding="utf-8"))
    result = {
        "dataset": "LexGLUE UNFAIR-ToS",
        "split": args.split,
        "sentences": len(rows),
        "unfair_sentences": sum(labels),
        "auc_margin": round(auc(margin, labels), 3),
        "auc_fair_surprise_only": round(auc(fair, labels), 3),
        "at_threshold": measure(rows, rule_flagged, margin, settings["threshold"]),
        "ms_per_sentence": round(1000 * secs / max(1, len(rows)), 2),
    }
    print(json.dumps(result, indent=2))

    if args.choose:
        settings["validation_ai_precision"] = result["at_threshold"]["ai_precision"]
        ai_layer.SETTINGS.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        print("saved", ai_layer.SETTINGS.relative_to(ROOT).as_posix())
    else:
        settings["test_precision"] = result["at_threshold"]["ai_precision"]
        ai_layer.SETTINGS.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        (ROOT / "eval" / "results_ai_layer.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        (ROOT / "eval" / "results_ai_layer.md").write_text(to_markdown(result, settings), encoding="utf-8")
        print("wrote eval/results_ai_layer.json and eval/results_ai_layer.md")


if __name__ == "__main__":
    main()
