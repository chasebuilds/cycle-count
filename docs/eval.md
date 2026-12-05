# Evaluation on synthetic stores

All data is synthetic, made by `cycle-count generate`. One author wrote the generator and the tool,
so these numbers show the tool finds what this generator plants. They are not field accuracy.

## Schedule coverage (365-day plan)

| Seed | SKUs A/B/C | Target A/B/C | Coverage A | Coverage B | Coverage C | Load mean/max (cap) | Load stdev | Aisles/day | Triggers | Overflow | Rebuild = followed plan |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 82/75/143 | 12/4/1 | 1.000 | 1.000 | 1.000 | 4.92/8 (8) | 0.92 | 2.66 | 65 | 0 | yes |
| 2 | 72/76/152 | 12/4/1 | 1.000 | 1.000 | 1.000 | 4.55/8 (8) | 0.82 | 2.64 | 60 | 0 | yes |
| 3 | 59/89/152 | 12/4/1 | 1.000 | 1.000 | 1.000 | 4.22/8 (8) | 0.99 | 2.78 | 64 | 0 | yes |

## Variance flags vs planted material discrepancies

| Seed | Events | Material | Pipeline | TP | FP | FN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 372 | 124 | naive | 124 | 49 | 0 | 0.717 | 1.000 | 0.835 |
| 1 | 372 | 124 | cutoff | 124 | 13 | 0 | 0.905 | 1.000 | 0.950 |
| 1 | 372 | 124 | full | 124 | 2 | 0 | 0.984 | 1.000 | 0.992 |
| 2 | 367 | 94 | naive | 93 | 66 | 1 | 0.585 | 0.989 | 0.735 |
| 2 | 367 | 94 | cutoff | 92 | 17 | 2 | 0.844 | 0.979 | 0.906 |
| 2 | 367 | 94 | full | 92 | 1 | 2 | 0.989 | 0.979 | 0.984 |
| 3 | 343 | 91 | naive | 91 | 61 | 0 | 0.599 | 1.000 | 0.749 |
| 3 | 343 | 91 | cutoff | 91 | 13 | 0 | 0.875 | 1.000 | 0.933 |
| 3 | 343 | 91 | full | 91 | 2 | 0 | 0.978 | 1.000 | 0.989 |

## Recount rule

| Seed | Recounts | Planted first-count errors | Errors outside tolerance | Cleared by recount | False flags removed | True flags lost | Confirmed (material / not) | Inconsistent |
|---|---|---|---|---|---|---|---|---|
| 1 | 137 | 16 | 10 | 9 | 11 | 0 | 111 / 1 | 14 |
| 2 | 109 | 19 | 15 | 15 | 16 | 0 | 83 / 1 | 9 |
| 3 | 104 | 15 | 8 | 8 | 11 | 0 | 84 / 2 | 7 |

## Cut-off and mis-slots

| Seed | Events with moves in window | False flags naive | False flags with cut-off | Mis-slot events | Stray found by counter | Mis-slot flagged | Mis-slot false flags |
|---|---|---|---|---|---|---|---|
| 1 | 61 | 37 | 1 | 16 | 11 | 15 | 0 |
| 2 | 70 | 50 | 1 | 20 | 14 | 16 | 0 |
| 3 | 66 | 53 | 5 | 19 | 13 | 16 | 0 |

## Recall by planted cause (full pipeline, material events)

| Seed | Cause | Flagged / material |
|---|---|---|
| 1 | bad adjustment | 2 / 2 |
| 1 | mispick | 36 / 36 |
| 1 | putaway | 4 / 4 |
| 1 | receiving | 18 / 18 |
| 1 | shrink | 85 / 85 |
| 2 | mispick | 29 / 30 |
| 2 | putaway | 13 / 13 |
| 2 | receiving | 10 / 11 |
| 2 | shrink | 58 / 59 |
| 3 | mispick | 21 / 21 |
| 3 | putaway | 2 / 2 |
| 3 | receiving | 17 / 17 |
| 3 | shrink | 62 / 62 |

## KPIs the tool reports on the synthetic counts

| Seed | IRA | IRA A/B/C | Value accuracy | Completion | Recurring SKUs |
|---|---|---|---|---|---|
| 1 | 0.661 | 0.630/0.671/0.788 | 0.868 | 0.907 | 28 |
| 2 | 0.747 | 0.754/0.709/0.765 | 0.920 | 0.971 | 17 |
| 3 | 0.729 | 0.672/0.726/0.912 | 0.901 | 0.961 | 17 |
