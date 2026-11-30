# AHP consistency check of the PS2 weights

## Purpose
Lloyds PS2 fixes the weights of the Green Home Score (25/20/15/15/10/10/5) and
of the judging rubric. This script treats those weights as expert judgements
and runs the Analytic Hierarchy Process (AHP) on them to check that they are
internally consistent. It does **not** change the weights: the score must use
the organiser's weights exactly.

## How it works (plain language)
1. AHP compares every pair of criteria: "how many times more important is A than B?"
   The answers form a square matrix.
2. The main eigenvector of that matrix gives the weights; its largest eigenvalue
   (lambda_max) tells you how consistent the answers are.
3. Consistency Index: CI = (lambda_max - n) / (n - 1).
   Consistency Ratio: CR = CI / RI, where RI is Saaty's random index for size n.
   CR < 0.10 means the judgements are acceptably consistent.

Two versions are computed:
- **[A] Exact ratios** (a_ij = w_i / w_j). Consistent by construction, so CR = 0.
  This is a sanity check only; on its own it proves nothing.
- **[B] Saaty 1-9 scale.** Each ratio is snapped to the nearest Saaty value, as a
  human expert would write it. This is the meaningful test. Ties such as 2.5 or
  1.5 go to the lower integer.

## Setup and run
```
pip install numpy
python ahp.py            # prints the tables; results.txt holds a saved copy
```

## Results (see results.txt)
| Weight set | n | lambda_max | CI | CR | Verdict |
|---|---|---|---|---|---|
| Green Home Score components | 7 | 7.0808 | 0.0135 | 0.0102 | Consistent |
| Judging rubric | 9 | 9.0818 | 0.0102 | 0.0071 | Consistent |

Weights recovered from the Saaty-scale matrix differ from the given weights by at
most 0.017. The cause is that the 1-9 scale cannot express ratios like 1.25 or 1.5.

## Key design decisions
- The principal-eigenvector method is used (Saaty's standard).
- RI values are Saaty's published table (n = 7: 1.32, n = 9: 1.45).
- AHP serves only as validation. The scoring engine uses the fixed weights unchanged.
