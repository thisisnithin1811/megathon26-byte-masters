"""Train the LightGBM + XGBoost stack chosen in experiments/RESULTS.md.

For each monotone-constrained production model (SAP rating, heating demand, hedonic value) this script:
    1. Loads the SAME train/validation/test split as the production LightGBM.
    2. Trains an XGBoost companion with the SAME features and the SAME monotone constraints.
    3. Scores both LightGBM and XGBoost on the validation split.
    4. Fits a non-negative linear meta-learner that learns per-model weights.
    5. Saves XGBoost models and meta weights into backend/models/.

The backend's app/ml.py reads stack_meta.json and blends the two models at inference time.
Monotonicity is preserved: both members obey the constraints, and meta weights are non-negative.

Each task runs in a separate process (via --task) so one task's memory does not spill into the next.

Run after train_epc.py and train_value.py:
    python training/train_stack.py --task all        # fresh subprocess per task
    python training/train_stack.py --task heatcost   # just one
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.linear_model import LinearRegression

from common import MODELS, REPORTS, SEED, WORK, regression_metrics, save_json
from app.features import FEATURES, MONOTONE_SAP, to_model_frame

THREADS = 2
XGB_COMMON = dict(n_estimators=3000, learning_rate=0.08, max_depth=8, min_child_weight=20,
                  subsample=0.8, colsample_bytree=0.9, reg_lambda=1.0, tree_method="hist",
                  enable_categorical=True, max_cat_to_onehot=1, early_stopping_rounds=80,
                  n_jobs=THREADS, random_state=SEED)
STACK_FILE = MODELS / "stack_meta.json"
METRICS_FILE = REPORTS / "stack_metrics.json"


def fit_meta(pred_lgb_val, pred_xgb_val, y_val):
    """Non-negative linear regression. Returns (w_lgb, w_xgb, intercept)."""
    Z = np.column_stack([pred_lgb_val, pred_xgb_val])
    m = LinearRegression(positive=True).fit(Z, y_val)
    return float(m.coef_[0]), float(m.coef_[1]), float(m.intercept_)


def blend(pred_lgb, pred_xgb, w) -> np.ndarray:
    return w["lgb"] * np.asarray(pred_lgb) + w["xgb"] * np.asarray(pred_xgb) + w["intercept"]


def save_result(key: str, result: dict) -> None:
    """Merge this task's result into stack_meta.json and stack_metrics.json."""
    meta = json.loads(STACK_FILE.read_text()) if STACK_FILE.exists() else {
        "_doc": ("LightGBM + XGBoost stack for the monotone-constrained production models. At inference, "
                 "blended prediction = lgb * lgb_pred + xgb * xgb_pred + intercept. Monotonicity is "
                 "preserved because both members obey the constraints and both weights are non-negative. "
                 "For before/after counterfactuals (sap_delta, heating_demand_ratio) the intercept cancels, "
                 "so only the weighted model deltas are used. Produced by training/train_stack.py.")}
    meta[key] = result
    save_json(meta, STACK_FILE)
    metrics = json.loads(METRICS_FILE.read_text()) if METRICS_FILE.exists() else {}
    metrics[key] = result
    save_json(metrics, METRICS_FILE)


# ----------------------------------------------------------------------------------------------
# SAP rating (cached epc_latest.parquet already has features and the sap target)
# ----------------------------------------------------------------------------------------------
def train_sap() -> None:
    f = pd.read_parquet(WORK / "epc_latest.parquet")
    tr, va, te = (f[f.split == s] for s in ("train", "val", "test"))
    Xtr, Xva, Xte = to_model_frame(tr), to_model_frame(va), to_model_frame(te)
    lgbm = lgb.Booster(model_file=str(MODELS / "sap_model.txt"))
    pv_lgb, pt_lgb = lgbm.predict(Xva), lgbm.predict(Xte)
    mono = [MONOTONE_SAP.get(c, 0) for c in FEATURES]
    print(f"[sap] training XGBoost on {len(tr):,} rows...")
    t = time.time()
    m = xgb.XGBRegressor(monotone_constraints={c: s for c, s in zip(FEATURES, mono) if s != 0}, **XGB_COMMON)
    m.fit(Xtr, tr.sap.values, eval_set=[(Xva, va.sap.values)], verbose=False)
    print(f"[sap] XGBoost fit in {time.time() - t:.0f}s, best iteration {m.best_iteration}")
    m.save_model(str(MODELS / "sap_xgb.ubj"))
    pv_xgb, pt_xgb = m.predict(Xva), m.predict(Xte)
    w_lgb, w_xgb, b = fit_meta(pv_lgb, pv_xgb, va.sap.values)
    w = {"lgb": w_lgb, "xgb": w_xgb, "intercept": b}
    stack = blend(pt_lgb, pt_xgb, w)
    out = {"weights": w, "best_iteration": int(m.best_iteration),
           "test_lgb": regression_metrics(te.sap.values, pt_lgb),
           "test_xgb": regression_metrics(te.sap.values, pt_xgb),
           "test_stack": regression_metrics(te.sap.values, stack)}
    print(f"[sap] meta weights: {w}")
    print(f"[sap] test MAE  LGB {out['test_lgb']['mae']:.4f}  XGB {out['test_xgb']['mae']:.4f}  STACK {out['test_stack']['mae']:.4f}")
    save_result("sap", out)


# ----------------------------------------------------------------------------------------------
# Heating demand: scan certs for heating_cost_current + the small set of columns needed
# ----------------------------------------------------------------------------------------------
def train_heatcost() -> None:
    import duckdb  # noqa: PLC0415
    import glob  # noqa: PLC0415
    from app.features import epc_features, split_of  # noqa: PLC0415
    from common import PROCESSED  # noqa: PLC0415

    print("[heatcost] loading certs (latest per property)...", flush=True)
    t = time.time()
    files = sorted(glob.glob(str(PROCESSED / "certs_*.parquet")))
    df = duckdb.connect().execute(f"""
        SELECT * FROM read_parquet({files}, union_by_name=true)
        QUALIFY row_number() OVER (PARTITION BY prop_key ORDER BY lodgement_date DESC, certificate_number DESC) = 1
    """).fetchdf()
    feats = epc_features(df)
    feats["prop_key"] = df.prop_key.values
    feats["split"] = df.prop_key.map(split_of).values
    heat = pd.to_numeric(df.heating_cost_current, errors="coerce")
    feats["heat_cost_m2"] = heat / feats.floor_area
    feats = feats[feats.heat_cost_m2.between(0.5, 100) & feats.floor_area.between(15, 1000) & feats.ptype.notna()].copy()
    feats["log_hc"] = np.log(feats.heat_cost_m2)
    print(f"[heatcost] {len(feats):,} rows ready in {time.time() - t:.0f}s", flush=True)
    del df, heat

    tr, va, te = (feats[feats.split == s] for s in ("train", "val", "test"))
    Xtr, Xva, Xte = to_model_frame(tr), to_model_frame(va), to_model_frame(te)
    lgbm = lgb.Booster(model_file=str(MODELS / "heatcost_model.txt"))
    pv_lgb, pt_lgb = lgbm.predict(Xva), lgbm.predict(Xte)
    mono = [-MONOTONE_SAP.get(c, 0) for c in FEATURES]  # sign flipped: better home -> lower cost
    print(f"[heatcost] training XGBoost on {len(tr):,} rows...", flush=True)
    t = time.time()
    m = xgb.XGBRegressor(monotone_constraints={c: s for c, s in zip(FEATURES, mono) if s != 0}, **XGB_COMMON)
    m.fit(Xtr, tr.log_hc.values, eval_set=[(Xva, va.log_hc.values)], verbose=False)
    print(f"[heatcost] XGBoost fit in {time.time() - t:.0f}s, best iteration {m.best_iteration}", flush=True)
    m.save_model(str(MODELS / "heatcost_xgb.ubj"))
    pv_xgb, pt_xgb = m.predict(Xva), m.predict(Xte)
    w_lgb, w_xgb, b = fit_meta(pv_lgb, pv_xgb, va.log_hc.values)
    w = {"lgb": w_lgb, "xgb": w_xgb, "intercept": b}
    stack = blend(pt_lgb, pt_xgb, w)
    out = {"weights": w, "best_iteration": int(m.best_iteration),
           "test_lgb": regression_metrics(te.log_hc.values, pt_lgb),
           "test_xgb": regression_metrics(te.log_hc.values, pt_xgb),
           "test_stack": regression_metrics(te.log_hc.values, stack)}
    print(f"[heatcost] meta weights: {w}", flush=True)
    print(f"[heatcost] test MAE  LGB {out['test_lgb']['mae']:.4f}  XGB {out['test_xgb']['mae']:.4f}  STACK {out['test_stack']['mae']:.4f}", flush=True)
    save_result("heatcost", out)


# ----------------------------------------------------------------------------------------------
# Property value (5 LGB bootstraps -> 5 XGB bootstraps, weighted blend of their means)
# ----------------------------------------------------------------------------------------------
def train_value() -> None:
    from train_value import VFEATS, build, month_index  # noqa: PLC0415
    vmeta = json.loads((MODELS / "value_meta.json").read_text())
    districts, n_models = vmeta["districts"], vmeta["n_models"]
    d, _ = build()
    counts = d[d.split == "train"].district.value_counts()
    d["district"] = d.district.where(d.district.isin(counts[counts >= 5].index), None)
    d["sale_t"] = month_index(pd.to_datetime(d.sale_date))
    d["new_build"] = (d.old_new == "Y").astype(int)
    d["leasehold"] = (d.duration == "L").astype(int)
    d["y"] = np.log(d.price)
    tr, va, te = (d[d.split == s] for s in ("train", "val", "test"))

    def V(df: pd.DataFrame) -> pd.DataFrame:
        X = df[VFEATS].copy()
        X["ptype"] = pd.Categorical(X.ptype, categories=["detached", "semi_detached", "terraced", "flat", "bungalow"])
        X["region"] = pd.Categorical(X.region, categories=["E12000001", "E12000002", "E12000003", "E12000004",
                                                           "E12000005", "E12000006", "E12000007", "E12000008",
                                                           "E12000009", "W92000004"])
        X["district"] = pd.Categorical(X.district, categories=districts)
        for c in ("floor_area", "year_built", "sap", "sale_t", "new_build", "leasehold"):
            X[c] = X[c].astype(float)
        return X[VFEATS]

    Xva, Xte = V(va), V(te)
    rng = np.random.default_rng(SEED)
    props = tr.prop_key.unique()
    lgb_models = [lgb.Booster(model_file=str(MODELS / f"value_model_{k}.txt")) for k in range(n_models)]
    pv_lgb_mean = np.mean([m.predict(Xva) for m in lgb_models], axis=0)
    pt_lgb_mean = np.mean([m.predict(Xte) for m in lgb_models], axis=0)
    best_iters, pv_xgb_runs, pt_xgb_runs = [], [], []
    for k in range(n_models):
        keep = set(rng.choice(props, int(0.8 * len(props)), replace=False))  # same seed path as train_value.py
        b = tr[tr.prop_key.isin(keep)]
        print(f"[value {k}] training XGBoost on {len(b):,} rows...", flush=True)
        t = time.time()
        m = xgb.XGBRegressor(monotone_constraints={"sap": 1}, **{**XGB_COMMON, "random_state": SEED + k})
        m.fit(V(b), b.y.values, eval_set=[(Xva, va.y.values)], verbose=False)
        print(f"[value {k}] fit in {time.time() - t:.0f}s, best iteration {m.best_iteration}", flush=True)
        m.save_model(str(MODELS / f"value_xgb_{k}.ubj"))
        best_iters.append(int(m.best_iteration))
        pv_xgb_runs.append(m.predict(Xva))
        pt_xgb_runs.append(m.predict(Xte))
    pv_xgb_mean = np.mean(pv_xgb_runs, axis=0)
    pt_xgb_mean = np.mean(pt_xgb_runs, axis=0)
    w_lgb, w_xgb, b = fit_meta(pv_lgb_mean, pv_xgb_mean, va.y.values)
    w = {"lgb": w_lgb, "xgb": w_xgb, "intercept": b}
    stack = blend(pt_lgb_mean, pt_xgb_mean, w)
    out = {"weights": w, "best_iterations": best_iters, "n_models": n_models,
           "test_lgb_mape_pct": float(100 * np.mean(np.abs(np.exp(pt_lgb_mean) - te.price) / te.price)),
           "test_xgb_mape_pct": float(100 * np.mean(np.abs(np.exp(pt_xgb_mean) - te.price) / te.price)),
           "test_stack_mape_pct": float(100 * np.mean(np.abs(np.exp(stack) - te.price) / te.price))}
    print(f"[value] meta weights: {w}", flush=True)
    print(f"[value] test MAPE  LGB {out['test_lgb_mape_pct']:.3f}%  XGB {out['test_xgb_mape_pct']:.3f}%  STACK {out['test_stack_mape_pct']:.3f}%", flush=True)
    save_result("value", out)


TASKS = {"sap": train_sap, "heatcost": train_heatcost, "value": train_value}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=list(TASKS) + ["all"], default="all")
    a = ap.parse_args()
    if a.task == "all":
        for t in TASKS:
            print(f"\n=== {t} ===\n", flush=True)
            subprocess.run([sys.executable, __file__, "--task", t], check=True)
    else:
        TASKS[a.task]()


if __name__ == "__main__":
    main()
