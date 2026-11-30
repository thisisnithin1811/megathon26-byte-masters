"""M2 experiments: can a heterogeneous boosting + bagging stack beat our production LightGBM?

Combination tested ("GBDT+Bagging stack"):
    base models   LightGBM (production config) + XGBoost + CatBoost   [boosting]
                  + ExtraTrees                                        [bagging / randomised trees]
    meta-learner  non-negative linear regression (classification: logistic regression on logits),
                  fitted ONLY on the validation split, then scored once on the untouched test split.
Also reported, for a fair comparison: each base model alone, Random Forest (classic bagging),
a simple average of the four base models, and stacks of subsets. The LightGBM+XGBoost stack is
the deployable one: its members carry the same monotone constraints and its weights are
non-negative, so the stack stays monotone (a better home never gets a worse prediction). CatBoost had to run
unconstrained (see the note in fit_predict), so only the LightGBM+XGBoost stack is monotone.

Tasks (same features, targets and property-level splits as production; nothing in backend/models is touched):
    sap        EPC rating (SAP points)                 regression   EPC sample
    value      sale price (model on log £, scored in £) regression  Price Paid x EPC
    need_gas   annual gas kWh (log, scored in kWh)     regression   NEED
    need_elec  annual electricity kWh                  regression   NEED
    glazing    "EPC recommends double glazing"         classification (lowest AUC of the six)

Each task is run with several seeds. A seed changes the training subsample (bootstrap of training
properties) and every model's random state; validation and test splits never change.

Run:  GREENHOME_DATA=/path/to/Datasets python experiments/run_experiments.py --seeds 0 1 2
Outputs: experiments/results/runs.csv, summary.csv, summary.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "training"))
sys.path.insert(0, str(HERE.parent))
warnings.filterwarnings("ignore")

import lightgbm as lgb  # noqa: E402
import xgboost as xgb  # noqa: E402
from catboost import CatBoostClassifier, CatBoostRegressor  # noqa: E402
from scipy.special import logit  # noqa: E402
from sklearn.ensemble import (ExtraTreesClassifier, ExtraTreesRegressor,  # noqa: E402
                              RandomForestClassifier, RandomForestRegressor)
from sklearn.linear_model import LinearRegression, LogisticRegression  # noqa: E402
from sklearn.metrics import average_precision_score, log_loss, roc_auc_score  # noqa: E402

from common import LGB_REG  # noqa: E402

CACHE = HERE / ".cache"
RESULTS = HERE / "results"
CACHE.mkdir(exist_ok=True)
RESULTS.mkdir(exist_ok=True)
THREADS = 2
N_TRAIN_EPC = 150_000   # per-seed training subsample for the 1.2M-home EPC tasks (compute budget: 2 CPU cores)
N_VAL_EPC = 40_000      # validation rows used for early stopping and for fitting the meta-learner


# ----------------------------------------------------------------------------------------------
# Data: each loader returns dict(train, val, test DataFrames, features, categorical, target, kind,
#       monotone{feature: sign}, transform for scoring)
# ----------------------------------------------------------------------------------------------
def task_epc(kind: str) -> dict:
    p = CACHE / "epc.parquet"
    if not p.exists():
        import duckdb
        import glob
        from train_epc import MEASURE_IDS, PROCESSED, load_latest
        f, _ = load_latest()
        recs = duckdb.connect().execute(
            f"SELECT certificate_number, improvement_id FROM read_parquet({sorted(glob.glob(str(PROCESSED / 'recs_*.parquet')))})").fetchdf()
        pos = set(recs.loc[recs.improvement_id.isin(MEASURE_IDS["double_glazing"]), "certificate_number"])
        f["y_glazing"] = f.certificate_number.isin(pos).astype(int)
        f.drop(columns=["certificate_number"]).to_parquet(p)
    from app.features import CATEGORICAL, FEATURES, MONOTONE_SAP
    d = pd.read_parquet(p)
    if kind == "sap":
        return dict(df=d, features=FEATURES, categorical=CATEGORICAL, target="sap", kind="reg",
                    monotone=MONOTONE_SAP, unit="SAP points", inverse=None, n_train=N_TRAIN_EPC)
    return dict(df=d, features=FEATURES, categorical=CATEGORICAL, target="y_glazing", kind="clf",
                monotone={}, unit="", inverse=None, n_train=N_TRAIN_EPC)


def task_value() -> dict:
    p = CACHE / "value.parquet"
    if not p.exists():
        from train_value import build
        d, _ = build()
        d.to_parquet(p)
    from train_value import VCAT, VFEATS
    d = pd.read_parquet(p)
    counts = d[d.split == "train"].district.value_counts()
    d.loc[~d.district.isin(counts[counts >= 5].index), "district"] = None
    d["y"] = np.log(d.price)
    return dict(df=d, features=VFEATS, categorical=VCAT, target="y", kind="reg", monotone={"sap": 1},
                unit="£", inverse=np.exp, n_train=None)


def task_need(fuel: str) -> dict:
    from train_need import CAT, FEATS, TARGET_YEAR, load, valid
    d = load()
    d["y_raw"] = valid(d, "gas" if fuel == "gas" else "elec", TARGET_YEAR)
    d = d[d.y_raw.notna() & ((d.gas_heated == 1) | (fuel != "gas"))].copy()
    d["y"] = np.log(d.y_raw)
    mono = {"epc_ord": 1, "li_flag": -1, "cwi_flag": -1} if fuel == "gas" else {"epc_ord": 1, "pv_flag": -1}
    return dict(df=d, features=FEATS, categorical=CAT, target="y", kind="reg", monotone=mono,
                unit="kWh", inverse=np.exp, n_train=None)


# ----------------------------------------------------------------------------------------------
# Encodings per library
# ----------------------------------------------------------------------------------------------
def as_category(X: pd.DataFrame, cats, ref=None) -> pd.DataFrame:
    X = X.copy()
    for c in cats:
        levels = ref[c].cat.categories if ref is not None else sorted(X[c].dropna().astype(str).unique())
        X[c] = pd.Categorical(X[c].astype("object").where(X[c].notna(), None), categories=levels)
    for c in set(X.columns) - set(cats):
        X[c] = pd.to_numeric(X[c], errors="coerce").astype(float)
    return X


def as_codes(X: pd.DataFrame, cats) -> pd.DataFrame:
    """Ordinal codes for sklearn trees; missing -> -1 (trees split it off)."""
    X = X.copy()
    for c in cats:
        X[c] = X[c].cat.codes.astype(float)
    return X.fillna(-1.0)


def as_strings(X: pd.DataFrame, cats) -> pd.DataFrame:
    X = X.copy()
    for c in cats:
        X[c] = X[c].astype(object).where(X[c].notna(), "NA").astype(str)
    return X


# ----------------------------------------------------------------------------------------------
# Base models
# ----------------------------------------------------------------------------------------------
def fit_predict(name, t, Xtr, ytr, Xva, yva, Xte, seed):
    feats, cats, mono, clf = t["features"], t["categorical"], t["monotone"], t["kind"] == "clf"
    t0 = time.time()
    if name == "LightGBM":
        params = dict(LGB_REG, seed=seed, objective="binary" if clf else "regression",
                      monotone_constraints=[mono.get(c, 0) for c in feats])
        if mono:
            params["monotone_constraints_method"] = "advanced"
        dtr = lgb.Dataset(Xtr, ytr, categorical_feature=cats, free_raw_data=False)
        dva = lgb.Dataset(Xva, yva, reference=dtr)
        m = lgb.train(params, dtr, 3000, valid_sets=[dva], callbacks=[lgb.early_stopping(80, verbose=False)])
        pv, pt = m.predict(Xva, num_iteration=m.best_iteration), m.predict(Xte, num_iteration=m.best_iteration)
    elif name == "XGBoost":
        kw = dict(n_estimators=3000, learning_rate=0.08, max_depth=8, min_child_weight=20, subsample=0.8,
                  colsample_bytree=0.9, reg_lambda=1.0, tree_method="hist", enable_categorical=True,
                  max_cat_to_onehot=1, early_stopping_rounds=80, n_jobs=THREADS, random_state=seed)
        if mono:
            kw["monotone_constraints"] = {c: s for c, s in mono.items() if c in feats}
        m = (xgb.XGBClassifier(eval_metric="logloss", **kw) if clf else xgb.XGBRegressor(**kw))
        m.fit(Xtr, ytr, eval_set=[(Xva, yva)], verbose=False)
        pv = m.predict_proba(Xva)[:, 1] if clf else m.predict(Xva)
        pt = m.predict_proba(Xte)[:, 1] if clf else m.predict(Xte)
    elif name == "CatBoost":
        S = lambda X: as_strings(X, cats)  # noqa: E731
        kw = dict(iterations=2000, learning_rate=0.1, depth=8, random_seed=seed, thread_count=THREADS,
                  od_type="Iter", od_wait=80, verbose=False, cat_features=cats, allow_writing_files=False)
        # No monotone constraints for CatBoost: in our tests (NEED gas, seed 0) they biased every prediction
        # when a constrained feature had missing values (mean log prediction 8.49 vs 9.15 actual; R2 -0.84),
        # while the unconstrained model was normal (R2 0.28). So CatBoost is excluded from the deployable stack.
        m = CatBoostClassifier(**kw) if clf else CatBoostRegressor(**kw)
        m.fit(S(Xtr), ytr, eval_set=(S(Xva), yva), use_best_model=True)
        pv = m.predict_proba(S(Xva))[:, 1] if clf else m.predict(S(Xva))
        pt = m.predict_proba(S(Xte))[:, 1] if clf else m.predict(S(Xte))
    elif name in ("ExtraTrees", "RandomForest"):
        C = lambda X: as_codes(X, cats)  # noqa: E731
        Cls = {("ExtraTrees", False): ExtraTreesRegressor, ("ExtraTrees", True): ExtraTreesClassifier,
               ("RandomForest", False): RandomForestRegressor, ("RandomForest", True): RandomForestClassifier}[(name, clf)]
        m = Cls(n_estimators=150, min_samples_leaf=5 if name == "ExtraTrees" else 10,
                max_features=0.7 if name == "ExtraTrees" else 0.5, n_jobs=THREADS, random_state=seed)
        m.fit(C(Xtr), ytr)
        pv = m.predict_proba(C(Xva))[:, 1] if clf else m.predict(C(Xva))
        pt = m.predict_proba(C(Xte))[:, 1] if clf else m.predict(C(Xte))
    else:
        raise ValueError(name)
    return np.asarray(pv, float), np.asarray(pt, float), time.time() - t0


BASES = ["LightGBM", "XGBoost", "CatBoost", "ExtraTrees", "RandomForest"]
STACK_ALL = ["LightGBM", "XGBoost", "CatBoost", "ExtraTrees"]
STACK_MONO = ["LightGBM", "XGBoost"]          # both monotone-constrained -> stack stays monotone
STACK_GBDT = ["LightGBM", "XGBoost", "CatBoost"]


def stack(members, P_val, P_test, yva, clf):
    Zv = np.column_stack([P_val[m] for m in members])
    Zt = np.column_stack([P_test[m] for m in members])
    if clf:
        eps = 1e-6
        Lv, Lt = logit(np.clip(Zv, eps, 1 - eps)), logit(np.clip(Zt, eps, 1 - eps))
        meta = LogisticRegression(C=1.0, max_iter=1000).fit(Lv, yva)
        return meta.predict_proba(Lt)[:, 1], dict(zip(members, meta.coef_[0].round(3).tolist()))
    meta = LinearRegression(positive=True).fit(Zv, yva)
    return meta.predict(Zt), dict(zip(members, meta.coef_.round(3).tolist()), intercept=round(float(meta.intercept_), 3))


# ----------------------------------------------------------------------------------------------
# Metrics
# ----------------------------------------------------------------------------------------------
BANDS = [(92, "A"), (81, "B"), (69, "C"), (55, "D"), (39, "E"), (21, "F"), (1, "G")]


def band(s):
    for f, b in BANDS:
        if s >= f:
            return b
    return "G"


def score(t, y, p) -> dict:
    if t["kind"] == "clf":
        pc = np.clip(p, 1e-6, 1 - 1e-6)
        return {"auc": roc_auc_score(y, p), "avg_precision": average_precision_score(y, p), "log_loss": log_loss(y, pc)}
    if t["inverse"] is not None:
        y, p = t["inverse"](y), t["inverse"](p)
    err = p - y
    out = {"mae": float(np.mean(np.abs(err))), "rmse": float(np.sqrt(np.mean(err ** 2))),
           "r2": float(1 - np.sum(err ** 2) / np.sum((y - y.mean()) ** 2)),
           "mape_pct": float(100 * np.mean(np.abs(err) / np.maximum(np.abs(y), 1e-9)))}
    if t["target"] == "sap":
        out["band_accuracy"] = float(np.mean([band(a) == band(b) for a, b in zip(p, y)]))
    return out


# ----------------------------------------------------------------------------------------------
def run_task(task_name: str, t: dict, seed: int) -> list:
    d, feats, cats = t["df"], t["features"], t["categorical"]
    rng = np.random.default_rng(1000 + seed)
    tr, va, te = d[d.split == "train"], d[d.split == "val"], d[d.split == "test"]
    if t["n_train"]:
        tr = tr.iloc[rng.choice(len(tr), t["n_train"], replace=False)]
        va = va.iloc[np.random.default_rng(7).choice(len(va), min(N_VAL_EPC, len(va)), replace=False)]  # fixed across seeds
    else:  # bootstrap of training rows (one row per property or per sale)
        tr = tr.iloc[rng.choice(len(tr), len(tr), replace=True)]
    tr = tr[tr[t["target"]].notna()]
    Xtr = as_category(tr[feats], cats)
    Xva, Xte = as_category(va[feats], cats, Xtr), as_category(te[feats], cats, Xtr)
    ytr, yva, yte = tr[t["target"]].values, va[t["target"]].values, te[t["target"]].values
    rows, P_val, P_test = [], {}, {}
    for name in BASES:
        pv, pt, sec = fit_predict(name, t, Xtr, ytr, Xva, yva, Xte, seed)
        P_val[name], P_test[name] = pv, pt
        rows.append({"task": task_name, "seed": seed, "model": name, "family": "bagging" if name in ("ExtraTrees", "RandomForest") else "boosting",
                     "fit_seconds": round(sec, 1), "weights": "", **score(t, yte, pt)})
        print(f"  [{task_name} seed {seed}] {name:12s} {sec:6.0f}s  {rows[-1]}", flush=True)
    avg = np.mean([P_test[m] for m in STACK_ALL], axis=0)
    rows.append({"task": task_name, "seed": seed, "model": "Average (4)", "family": "ensemble", "fit_seconds": 0, "weights": "equal",
                 **score(t, yte, avg)})
    for label, members in (("Stack LGB+XGB (monotone)", STACK_MONO), ("Stack LGB+XGB+CatBoost", STACK_GBDT),
                           ("Stack LGB+XGB+CB+ExtraTrees", STACK_ALL)):
        p, w = stack(members, P_val, P_test, yva, t["kind"] == "clf")
        rows.append({"task": task_name, "seed": seed, "model": label, "family": "ensemble", "fit_seconds": 0,
                     "weights": json.dumps(w), **score(t, yte, p)})
        print(f"  [{task_name} seed {seed}] {label:24s} {rows[-1]}", flush=True)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    ap.add_argument("--tasks", nargs="+", default=["need_gas", "need_elec", "value", "sap", "glazing"])
    a = ap.parse_args()
    loaders = {"sap": lambda: task_epc("sap"), "glazing": lambda: task_epc("glazing"), "value": task_value,
               "need_gas": lambda: task_need("gas"), "need_elec": lambda: task_need("elec")}
    runs_path = RESULTS / "runs.csv"
    done = pd.read_csv(runs_path) if runs_path.exists() else pd.DataFrame()
    for name in a.tasks:
        t = loaders[name]()
        for s in a.seeds:
            if len(done) and ((done.task == name) & (done.seed == s)).any():
                print(f"skip {name} seed {s} (already in runs.csv)")
                continue
            t0 = time.time()
            rows = run_task(name, t, s)
            done = pd.concat([done, pd.DataFrame(rows)], ignore_index=True)
            done.to_csv(runs_path, index=False)
            print(f"== {name} seed {s} done in {time.time() - t0:.0f}s", flush=True)
    summarise(done)


def summarise(df: pd.DataFrame) -> None:
    metrics = ["mae", "rmse", "r2", "mape_pct", "band_accuracy", "auc", "avg_precision", "log_loss", "fit_seconds"]
    metrics = [m for m in metrics if m in df.columns]
    g = df.groupby(["task", "model"], sort=False)[metrics].agg(["mean", "std", "count"])
    g.columns = [f"{m}_{s}" for m, s in g.columns]
    g = g.reset_index()
    g.to_csv(RESULTS / "summary.csv", index=False)
    (RESULTS / "summary.json").write_text(g.to_json(orient="records", indent=1))
    print(g.to_string(max_cols=40))


if __name__ == "__main__":
    main()
