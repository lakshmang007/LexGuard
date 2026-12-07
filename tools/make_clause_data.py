"""Write the training text for the two clause models used by the AI layer.

Both are small language models trained from scratch with slm, one sentence per line:

- models/fair_lm: every sentence in the UNFAIR-ToS *train* split with no unfair label.
- models/unfair_lm: every sentence in the same split with at least one unfair label.

The AI layer compares how surprising a sentence is to each model (eval/ai_layer_eval.py).
The validation split picks the threshold and the test split is held out, so neither
is used here.

    python tools/make_clause_data.py
    slm train models/fair_lm
    slm train models/unfair_lm
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "datasets" / "lexglue_unfair_tos" / "train.jsonl"


def write(sentences, pack):
    out = ROOT / "models" / pack / "data" / "sentences.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(sentences) + "\n", encoding="utf-8")
    print(f"{pack}: {len(sentences)} sentences, {sum(map(len, sentences)):,} characters -> {out.relative_to(ROOT).as_posix()}")


def main():
    rows = [json.loads(line) for line in SOURCE.open(encoding="utf-8")]
    write([" ".join(r["text"].split()) for r in rows if not r["labels"]], "fair_lm")
    write([" ".join(r["text"].split()) for r in rows if r["labels"]], "unfair_lm")


if __name__ == "__main__":
    main()
