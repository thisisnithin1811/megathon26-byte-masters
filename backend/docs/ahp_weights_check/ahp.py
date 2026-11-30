"""AHP consistency check of the fixed weights given in Lloyds PS2.

Treats the organiser weights as expert judgements, builds pairwise
comparison matrices, and reports lambda_max, CI and CR (Saaty).
Run:  python ahp.py   (needs numpy)
"""
import numpy as np

# Saaty random consistency index (RI) by matrix size n
RI = {1: 0, 2: 0, 3: 0.58, 4: 0.90, 5: 1.12, 6: 1.24, 7: 1.32, 8: 1.41, 9: 1.45, 10: 1.49}
SAATY = np.arange(1, 10, dtype=float)

def to_saaty(r):
    """Snap a ratio to the nearest Saaty 1-9 value (or its reciprocal).
    Ties (e.g. 2.5, 1.5) resolve to the LOWER integer (np.argmin returns first)."""
    if r >= 1:
        return SAATY[np.argmin(abs(SAATY - r))]
    return 1 / SAATY[np.argmin(abs(SAATY - 1 / r))]

def ahp(A):
    """Principal-eigenvector AHP: returns weights, lambda_max, CI, CR."""
    n = len(A)
    vals, vecs = np.linalg.eig(A)
    k = np.argmax(vals.real)
    w = np.abs(vecs[:, k].real); w /= w.sum()
    lam = vals[k].real
    ci = (lam - n) / (n - 1)
    cr = ci / RI[n] if RI[n] else 0.0
    return w, lam, ci, cr

def analyse(name, labels, weights):
    w0 = np.array(weights, float); w0 /= w0.sum(); n = len(w0)
    print(f"\n==== {name}  (n={n}, RI={RI[n]})")
    # [A] exact ratio matrix a_ij = w_i / w_j  -> consistent by construction
    w, lam, ci, cr = ahp(np.outer(w0, 1 / w0))
    print(f"[A] exact-ratio matrix : lambda_max={lam:.4f}  CI={ci:.5f}  CR={cr:.5f}")
    # [B] matrix snapped to the Saaty 1-9 scale (what a human expert would write)
    S = np.ones((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            S[i, j] = to_saaty(w0[i] / w0[j]); S[j, i] = 1 / S[i, j]
    w, lam, ci, cr = ahp(S)
    verdict = "ACCEPT" if cr < 0.10 else "REJECT"
    print(f"[B] Saaty-scale matrix : lambda_max={lam:.4f}  CI={ci:.5f}  CR={cr:.5f}  -> {verdict} (threshold 0.10)")
    print(f"{'criterion':34s} given   AHP(B)  diff")
    for lab, a, b in zip(labels, w0, w):
        print(f"{lab:34s} {a:.3f}  {b:.3f}  {b - a:+.3f}")
    return S

if __name__ == "__main__":
    analyse("Green Home Score components",
            ["Energy efficiency", "Energy consumption intensity", "Insulation",
             "Heating system", "Windows and glazing", "Renewable energy",
             "Smart energy management"],
            [25, 20, 15, 15, 10, 10, 5])
    analyse("Judging rubric",
            ["Business relevance", "Green Home Score & insight", "ML & recommendation",
             "Savings, carbon & value", "GenAI / LLM", "Technical architecture",
             "Explainability & RAI", "UX & dashboard", "Innovation"],
            [10, 15, 20, 15, 15, 10, 5, 5, 5])
