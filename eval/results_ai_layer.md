# LEXGUARD AI layer on LexGLUE UNFAIR-ToS

Held-out **test** split: 1607 sentences, 172 of them unfair. The threshold (-0.1816) was chosen on the validation split so that at most 5% of the fair sentences the rules leave alone get a hint.

Two language models, trained from scratch with slm on the train split, score every sentence: one learned the fair sentences, one the unfair ones. The margin is how much less surprising a sentence is to the unfair model. The AI layer only looks at sentences no rule flagged.

| Metric | Rules only | Rules + AI layer |
|---|---|---|
| Unfair sentences flagged (recall) | 74.4% | 89.0% |
| Fair sentences flagged | 6.9% | 11.6% |

| AI layer on its own | Value |
|---|---|
| How well the margin separates unfair from fair (AUC, all sentences) | 0.946 |
| Surprise to the fair model alone (AUC) | 0.482 |
| Unfair sentences the rules missed | 44 |
| ...caught by an AI hint | 25 (57%) |
| AI hints given | 93 |
| ...that were truly unfair (precision) | 27% |
| Speed | 16.3 ms per sentence (both models, one CPU thread) |

Surprise to the fair model alone does not work (AUC near 0.5): unfair clauses are ordinary legal boilerplate, not unusual text. Comparing the two models does. The models are small (about 0.45M parameters each), so the hints are shown as LOW and never change the score.
