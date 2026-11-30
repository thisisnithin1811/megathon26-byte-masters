"""Pure-Python evaluator for LightGBM text models (models/*.txt).

Why: some Windows machines (Smart App Control / WDAC) block the native lib_lightgbm.dll, and a
slim deployment should not need the compiled library just to *predict*. Training still uses real
LightGBM; this module only reads the saved text format (v4) and walks the trees exactly as
LightGBM's Tree::NumericalDecision / CategoricalDecision do, including missing-value routing and
pandas categorical remapping. It is checked against LightGBM's own held-out predictions in
tests/test_lgbm_lite.py.
"""
from __future__ import annotations

import json
import math
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

_K_ZERO = 1e-35
_CAT_MASK, _DEFAULT_LEFT_MASK = 1, 2


class _Tree:
    __slots__ = ("leaf_value", "feat", "thr", "dtype", "left", "right", "cat_sets", "single")

    def __init__(self, kv: Dict[str, str]):
        n_leaves = int(kv["num_leaves"])
        self.leaf_value = [float(x) for x in kv["leaf_value"].split()]
        self.single = n_leaves == 1
        if self.single:
            return
        self.feat = [int(x) for x in kv["split_feature"].split()]
        self.thr = [float(x) for x in kv["threshold"].split()]
        self.dtype = [int(x) for x in kv["decision_type"].split()]
        self.left = [int(x) for x in kv["left_child"].split()]
        self.right = [int(x) for x in kv["right_child"].split()]
        self.cat_sets: Dict[int, frozenset] = {}
        if int(kv.get("num_cat", "0")) > 0:
            bounds = [int(x) for x in kv["cat_boundaries"].split()]
            bits = [int(x) for x in kv["cat_threshold"].split()]
            for node, dt in enumerate(self.dtype):
                if dt & _CAT_MASK:
                    ci = int(self.thr[node])
                    words = bits[bounds[ci]:bounds[ci + 1]]
                    self.cat_sets[node] = frozenset(w * 32 + b for w, word in enumerate(words)
                                                    for b in range(32) if (word >> b) & 1)

    def predict_row(self, row: List[float]) -> float:
        if self.single:
            return self.leaf_value[0]
        node = 0
        while node >= 0:
            fval = row[self.feat[node]]
            dt = self.dtype[node]
            if dt & _CAT_MASK:
                if math.isnan(fval) or fval < 0:
                    node = self.right[node]
                else:
                    node = self.left[node] if int(fval) in self.cat_sets[node] else self.right[node]
                continue
            missing_type = (dt >> 2) & 3  # 0 none, 1 zero, 2 nan
            if math.isnan(fval) and missing_type != 2:
                fval = 0.0
            if (missing_type == 1 and abs(fval) <= _K_ZERO) or (missing_type == 2 and math.isnan(fval)):
                node = self.left[node] if dt & _DEFAULT_LEFT_MASK else self.right[node]
            else:
                node = self.left[node] if fval <= self.thr[node] else self.right[node]
        return self.leaf_value[~node]


class Booster:
    """Drop-in for lightgbm.Booster(model_file=...).predict(DataFrame) on single-output models."""

    def __init__(self, model_file: str):
        with open(model_file, encoding="utf-8") as f:
            lines = f.read().splitlines()
        header: Dict[str, str] = {}
        i = 0
        while i < len(lines) and not lines[i].startswith("Tree="):
            if "=" in lines[i]:
                k, v = lines[i].split("=", 1)
                header[k] = v
            i += 1
        if int(header.get("num_class", "1")) != 1:
            raise ValueError("lgbm_lite supports single-output models only")
        self.feature_names = header["feature_names"].split()
        objective = header.get("objective", "regression").split()
        self.objective = objective[0]
        self.sigmoid = 1.0
        for tok in objective[1:]:
            if tok.startswith("sigmoid:"):
                self.sigmoid = float(tok.split(":")[1])
        self.average_output = "average_output" in header
        self.trees: List[_Tree] = []
        kv: Optional[Dict[str, str]] = None
        for line in lines[i:]:
            if line.startswith("Tree="):
                if kv:
                    self.trees.append(_Tree(kv))
                kv = {}
            elif line.startswith("end of trees"):
                break
            elif kv is not None and "=" in line:
                k, v = line.split("=", 1)
                kv[k] = v
        if kv:
            self.trees.append(_Tree(kv))
        self.pandas_categorical: List[List] = []
        for line in reversed(lines):
            if line.startswith("pandas_categorical:"):
                parsed = json.loads(line.split(":", 1)[1])
                self.pandas_categorical = parsed or []
                break

    def _matrix(self, X: pd.DataFrame) -> List[List[float]]:
        X = X[self.feature_names] if all(c in X.columns for c in self.feature_names) else X
        cols = []
        cat_i = 0
        for c in X.columns:
            s = X[c]
            if isinstance(s.dtype, pd.CategoricalDtype):
                cats = self.pandas_categorical[cat_i] if cat_i < len(self.pandas_categorical) else list(s.cat.categories)
                cat_i += 1
                index = {v: k for k, v in enumerate(cats)}
                cols.append([float(index[v]) if v in index else math.nan for v in s.astype(object)])
            else:
                cols.append([math.nan if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)
                             for v in s.astype(object)])
        return [list(r) for r in zip(*cols)]

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        rows = self._matrix(X)
        out = np.empty(len(rows))
        for r, row in enumerate(rows):
            raw = sum(t.predict_row(row) for t in self.trees)
            if self.average_output and self.trees:
                raw /= len(self.trees)
            if self.objective in ("binary", "cross_entropy"):
                raw = 1.0 / (1.0 + math.exp(-self.sigmoid * raw))
            out[r] = raw
        return out
