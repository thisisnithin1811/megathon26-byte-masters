"""Independent re-check of the DEPLOYED models on the held-out test split (nothing is retrained).

Why this exists
    The evaluation report (docs/EVALUATION.md) was written when each model was trained. This script
    reloads the saved model files exactly as the API does (app/ml.py) and scores the held-out test
    split again, so we can confirm that what is deployed reproduces the reported accuracy and still
    beats its simple baseline. It checks the three runtime configurations the app can run in:

      stack     native LightGBM + XGBoost stack (local / full install)
      lgb_only  native LightGBM only (the hosted Vercel build: .vercelignore drops models/*.ubj)
      lite      pure-Python LightGBM walker (app/lgbm_lite.py), used where lib_lightgbm is blocked

Parts (each runs in its own process, so a runtime configuration is fixed at import time)
    python training/verify_deployed.py --part epc        SAP, heating-demand and 6 retrofit classifiers
    python training/verify_deployed.py --part need       metered-energy fallback models (NEED)
    python training/verify_deployed.py --part value      hedonic value model (+ uplift sanity checks)
    python training/verify_deployed.py --part pipeline --config stack|lgb_only|lite --n 1000
                                                         end-to-end assess() on held-out EPC homes
    python training/verify_deployed.py --part inputs     how much SAP accuracy the API's input form loses
    python training/verify_deployed.py --part summary    writes reports/verification/summary.json

Data: the same processed parquet files the training used (GREENHOME_DATA, see training/common.py).
Outputs: reports/verification/*.json and *.csv. No model file is written or changed.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument("--part", required=True, choices=["epc", "need", "value", "pipeline", "inputs", "summary"])
ap.add_argument("--config", default="stack", choices=["stack", "lgb_only", "lite"])
ap.add_argument("--n", type=int, default=1000)
ap.add_argument("--offset", type=int, default=0)
ARGS = ap.parse_args()

# The runtime configuration must be set BEFORE app.ml is imported (it is read once, at import time).
os.environ["LLM_DISABLED"] = "1"
if ARGS.config == "lgb_only":
    os.environ["DISABLE_XGB_STACK"] = "1"
if ARGS.config == "lite":
    os.environ["DISABLE_XGB_STACK"] = "1"
    os.environ["LGBM_LITE"] = "1"

from common import REPORTS, SEED, WORK, regression_metrics, save_json  # noqa: E402

OUT = REPORTS / "verification"
OUT.mkdir(parents=True, exist_ok=True)
TOL = {"sap_mae": 0.02, "log_mae": 0.002, "auc": 0.002, "mape_pct": 0.05}  # reproduction tolerance vs reported


def _reported(name: str) -> dict:
    p = REPORTS / name
    return json.loads(p.read_text()) if p.exists() else {}


def _stack_blend(name: str, lgb_pred: np.ndarray, X: pd.DataFrame, xgb_file: str) -> np.ndarray | None:
    """Same arithmetic as app/ml.py::_blend_single, vectorised."""
    from app import ml
    sm = ml.stack_meta()
    if not sm or name not in sm or ml.xgb_model(xgb_file) is None:
        return None
    w = sm[name]["weights"]
    return w["lgb"] * lgb_pred + w["xgb"] * ml.xgb_model(xgb_file).predict(X) + w["intercept"]


# ------------------------------------------------------------------------------------------------
# EPC: SAP rating, heating demand, retrofit relevance classifiers
# ------------------------------------------------------------------------------------------------
def part_epc() -> None:
    import duckdb
    from sklearn.metrics import average_precision_score, roc_auc_score
    from app import ml
    from app.features import FEATURES, to_model_frame
    from common import PROCESSED
    from train_epc import MEASURE_IDS, RULE_TEXT, band, baseline_group_median, load_latest, rule_baseline

    t = time.time()
    f, _ = load_latest()
    keep = ["prop_key", "certificate_number", "split", "sap", "rating", "ei", "ei_potential_ref", "sap_potential_ref",
            "postcode", "heat_cost_m2"] + FEATURES
    f[keep].to_parquet(WORK / "verify_epc.parquet")  # reused by --part pipeline
    tr, te = f[f.split == "train"], f[f.split == "test"]
    Xte = to_model_frame(te)
    rep = _reported("epc_metrics.json")
    stk = _reported("stack_metrics.json")
    out = {"n_test": int(len(te)), "lightgbm_backend": ml.BACKEND}

    # ---- SAP (API clips to 1..100) ----
    lgb_p = ml.booster("sap_model.txt").predict(Xte)
    stack_p = _stack_blend("sap", lgb_p, Xte, "sap_xgb.ubj")
    base = baseline_group_median(tr.assign(age=tr.year_built.round(-1)), te.assign(age=te.year_built.round(-1)), "sap", ["ptype", "age"])
    def sap_block(p):
        p = np.clip(p, 1, 100)
        m = regression_metrics(te.sap, p)
        m["band_accuracy"] = float(np.mean([band(a) == band(b) for a, b in zip(p, te.sap)]))
        m["within_one_band"] = float(np.mean([abs("ABCDEFG".index(band(a)) - "ABCDEFG".index(band(b))) <= 1 for a, b in zip(p, te.sap)]))
        return m
    out["sap"] = {"hosted_lgb_only": sap_block(lgb_p), "local_stack": sap_block(stack_p) if stack_p is not None else None,
                  "baseline": sap_block(base), "baseline_name": "median SAP by property type x build decade (train split)",
                  "reported_lgb_mae": rep.get("sap_model", {}).get("test", {}).get("mae"),
                  "reported_stack_mae": stk.get("sap", {}).get("test_stack", {}).get("mae")}

    # ---- heating demand (log heating cost per m2) ----
    h = te[(te.heat_cost_m2 > 0.5) & (te.heat_cost_m2 < 100)].copy()
    htr = tr[(tr.heat_cost_m2 > 0.5) & (tr.heat_cost_m2 < 100)].copy()
    h["log_hc"], htr["log_hc"] = np.log(h.heat_cost_m2), np.log(htr.heat_cost_m2)
    Xh = to_model_frame(h)
    hl = ml.booster("heatcost_model.txt").predict(Xh)
    hs = _stack_blend("heatcost", hl, Xh, "heatcost_xgb.ubj")
    hb = baseline_group_median(htr, h, "log_hc", ["ptype", "heat_system"])
    out["heating_demand"] = {"hosted_lgb_only": regression_metrics(h.log_hc, hl),
                             "local_stack": regression_metrics(h.log_hc, hs) if hs is not None else None,
                             "baseline": regression_metrics(h.log_hc, hb),
                             "baseline_name": "median by property type x heating system (train split)",
                             "reported_lgb_mae": rep.get("heatcost_model", {}).get("test", {}).get("mae"),
                             "reported_stack_mae": stk.get("heatcost", {}).get("test_stack", {}).get("mae")}

    # ---- retrofit relevance classifiers (labels: EPC assessment recommended the measure) ----
    files = sorted(glob.glob(str(PROCESSED / "recs_*.parquet")))
    recs = duckdb.connect().execute(f"SELECT certificate_number, improvement_id FROM read_parquet({files})").fetchdf()
    recs = recs[recs.certificate_number.isin(set(te.certificate_number))]
    cls = {}
    for mid, ids in MEASURE_IDS.items():
        y = te.certificate_number.isin(set(recs.loc[recs.improvement_id.isin(ids), "certificate_number"])).astype(int)
        p = ml.booster(f"feasibility_{mid}.txt").predict(Xte)
        r = rule_baseline(mid, te)
        cls[mid] = {"prevalence": float(y.mean()), "auc": float(roc_auc_score(y, p)),
                    "average_precision": float(average_precision_score(y, p)),
                    "rule_auc": float(roc_auc_score(y, r)), "rule": RULE_TEXT[mid],
                    "reported_auc": rep.get("feasibility_models", {}).get(mid, {}).get("test_auc")}
    out["retrofit_classifiers"] = cls
    out["seconds"] = round(time.time() - t, 1)
    save_json(out, OUT / f"epc_{ml.BACKEND}.json")
    print(json.dumps({k: v for k, v in out.items() if k != "retrofit_classifiers"}, indent=1, default=str)[:3000])
    print({k: (round(v["auc"], 4), round(v["rule_auc"], 4)) for k, v in cls.items()})


# ------------------------------------------------------------------------------------------------
# NEED metered-energy models (used only when a home has too little meter data)
# ------------------------------------------------------------------------------------------------
def part_need() -> None:
    from app import ml
    from train_need import TARGET_YEAR, frame, load, valid

    d = load()
    d["elec_y"], d["gas_y"] = valid(d, "elec", TARGET_YEAR), valid(d, "gas", TARGET_YEAR)
    rep = _reported("need_metrics.json")
    out = {"lightgbm_backend": ml.BACKEND}
    for key, model, sub in (("electricity", "need_elec_model.txt", d[d.elec_y.notna()]),
                            ("gas", "need_gas_model.txt", d[d.gas_y.notna() & (d.gas_heated == 1)])):
        y = sub.elec_y if key == "electricity" else sub.gas_y
        tr, te = sub[sub.split == "train"], sub[sub.split == "test"]
        yt = y[te.index]
        p = np.exp(ml.booster(model).predict(frame(te)))
        med = tr.assign(_y=y[tr.index]).groupby(["ptype", "fa_band"])._y.median().rename("b").reset_index()
        b = te[["ptype", "fa_band"]].merge(med, on=["ptype", "fa_band"], how="left")["b"].fillna(y[tr.index].median()).values
        ape, bape = np.abs(p - yt) / yt, np.abs(b - yt) / yt
        m, mb = regression_metrics(yt, p), regression_metrics(yt, b)
        m["mdape_pct"], mb["mdape_pct"] = float(100 * np.median(ape)), float(100 * np.median(bape))
        rk = "elec_model" if key == "electricity" else "gas_model"
        out[key] = {"model": m, "baseline": mb, "baseline_name": "median by property type x floor-area band (train split)",
                    "reported_mae": rep.get(rk, {}).get("test", {}).get("mae")}
    save_json(out, OUT / f"need_{ml.BACKEND}.json")
    print(json.dumps(out, indent=1, default=str))


# ------------------------------------------------------------------------------------------------
# Hedonic property value (5 bootstraps; stack blends their means)
# ------------------------------------------------------------------------------------------------
def part_value() -> None:
    from app import ml
    from train_value import VFEATS, build, vframe

    vm = ml.meta("value_meta.json")
    d, _ = build()
    tr, te = d[d.split == "train"], d[d.split == "test"]
    X = vframe(te, vm["districts"])[VFEATS]
    runs = np.array([m.predict(X) for m in ml.value_models()])  # log price, one row per bootstrap
    lgb_mean = runs.mean(axis=0)
    xgbs = ml._value_xgb_models()
    stack_log = None
    if xgbs:
        w = ml.stack_meta()["value"]["weights"]
        stack_log = w["lgb"] * lgb_mean + w["xgb"] * np.mean([m.predict(X) for m in xgbs], axis=0) + w["intercept"]
    med = tr.groupby(["district", "ptype"]).price.median().rename("b").reset_index()
    base = te[["district", "ptype"]].merge(med, on=["district", "ptype"], how="left")["b"]
    base = base.fillna(te[["ptype"]].merge(tr.groupby("ptype").price.median().rename("b2").reset_index(),
                                           on="ptype", how="left")["b2"]).values

    def blk(pred):
        m = regression_metrics(te.price, pred)
        m["mdape_pct"] = float(100 * np.median(np.abs(pred - te.price) / te.price))
        m["within_10pct"] = float(np.mean(np.abs(pred - te.price) / te.price <= 0.10))
        m["within_20pct"] = float(np.mean(np.abs(pred - te.price) / te.price <= 0.20))
        return m

    # Uplift sanity on held-out homes: +12 SAP points (about one band), all else fixed. Homes already at
    # SAP >= 88 are left out, because the API caps the rating at 100 (a cap would be a decrease, not a gain).
    ok = (X.sap + 12 <= 100).values
    Xa, Xb = X[ok], X[ok].copy()
    Xb["sap"] = Xb.sap + 12
    up_runs = np.array([m.predict(Xb) - m.predict(Xa) for m in ml.value_models()])  # log-uplift per bootstrap
    up_lo, up_hi = np.exp(up_runs.min(axis=0)) - 1, np.exp(up_runs.max(axis=0)) - 1
    out = {"lightgbm_backend": ml.BACKEND, "n_test": int(len(te)),
           "hosted_lgb_only": blk(np.exp(lgb_mean)), "local_stack": blk(np.exp(stack_log)) if stack_log is not None else None,
           "baseline": blk(base), "baseline_name": "median price by postcode district x property type (train split)",
           "reported_lgb_mape_pct": _reported("value_metrics.json").get("test", {}).get("mape_pct"),
           "reported_stack_mape_pct": _reported("stack_metrics.json").get("value", {}).get("test_stack_mape_pct"),
           "uplift_plus12_sap": {"n": int(ok.sum()), "raw_model_negative_share": float(np.mean(up_lo < 0)),
                                 "raw_model_min_pct": float(100 * up_lo.min()),
                                 "median_low_pct": float(100 * np.median(up_lo)), "median_high_pct": float(100 * np.median(up_hi)),
                                 "median_range_width_pct": float(100 * np.median(up_hi - up_lo)),
                                 "note": "range = spread across the 5 bootstraps; app/engines/value.py floors the reported range at 0"}}

    # Held-out reference for the UPLIFT: homes sold twice in 2023-2026 (validation + test splits only, never
    # trained on) whose EPC rating rose by >= 10 SAP points with the same floor area. Observed change in log
    # price minus the model's market drift between the two sale dates (rating held fixed) is compared with
    # the predicted uplift range for the rating change (sale date held fixed). Controls: repeat sales whose
    # rating moved by <= 2 points, to measure how much of the residual is noise or renovation.
    two = d[d.split.isin(["val", "test"])].sort_values("sale_date").groupby("prop_key").filter(lambda g: len(g) >= 2)
    first = two.groupby("prop_key").head(1).set_index("prop_key")
    last = two.groupby("prop_key").tail(1).set_index("prop_key").loc[first.index]
    same_area = (first.floor_area - last.floor_area).abs().values <= 2
    gain = (last.sap - first.sap).values
    F0, F1 = vframe(first, vm["districts"])[VFEATS], vframe(last, vm["districts"])[VFEATS]
    Fm = F0.copy(); Fm["sale_t"] = F1.sale_t.values                      # rating fixed, date moved -> market drift
    Fs = Fm.copy(); Fs["sap"] = F1.sap.values                            # date fixed, rating moved -> uplift
    mods = ml.value_models()
    p0 = np.array([m.predict(F0) for m in mods]); pm = np.array([m.predict(Fm) for m in mods]); ps = np.array([m.predict(Fs) for m in mods])
    market = (pm - p0).mean(axis=0)
    pred_lo, pred_hi = np.exp((ps - pm).min(axis=0)) - 1, np.exp((ps - pm).max(axis=0)) - 1
    obs = np.exp(np.log(last.price.values) - np.log(first.price.values) - market) - 1
    treat, ctrl = same_area & (gain >= 10), same_area & (np.abs(gain) <= 2)
    if treat.sum() >= 10:
        out["uplift_vs_repeat_sales"] = {
            "n_treated": int(treat.sum()), "n_control": int(ctrl.sum()),
            "observed_residual_uplift_median_pct_treated": float(100 * np.median(obs[treat])),
            "observed_residual_uplift_median_pct_control": float(100 * np.median(obs[ctrl])) if ctrl.any() else None,
            "did_median_pct": float(100 * (np.median(obs[treat]) - np.median(obs[ctrl]))) if ctrl.any() else None,
            "predicted_uplift_median_low_pct": float(100 * np.median(pred_lo[treat])),
            "predicted_uplift_median_high_pct": float(100 * np.median(pred_hi[treat])),
            "note": ("Few homes, short window, and a rating rise usually comes with renovation that also adds value, "
                     "so observed residuals over-state the rating effect. Indicative check only, not a causal estimate.")}
    save_json(out, OUT / f"value_{ml.BACKEND}.json")
    print(json.dumps(out, indent=1, default=str))


# ------------------------------------------------------------------------------------------------
# End-to-end: assess() on held-out EPC homes, in one runtime configuration
# ------------------------------------------------------------------------------------------------
def part_pipeline() -> None:
    from app import ml, pipeline
    from app.features import to_model_frame
    from make_portfolio_and_eval import to_input

    f = pd.read_parquet(WORK / "verify_epc.parquet")
    te = f[(f.split == "test") & f.ei.gt(0) & f.ei_potential_ref.notna()].sample(ARGS.n + ARGS.offset, random_state=SEED)
    te = te.iloc[ARGS.offset:]
    batch_sap = np.clip(ml.booster("sap_model.txt").predict(to_model_frame(te)), 1, 100)
    sb = _stack_blend("sap", ml.booster("sap_model.txt").predict(to_model_frame(te)), to_model_frame(te), "sap_xgb.ubj")
    if sb is not None:
        batch_sap = np.clip(sb, 1, 100)
    rows, lat = [], []
    for i, r in enumerate(te.itertuples()):
        p = to_input(r, ARGS.offset + i)
        api_sap = ml.predict_sap(p)  # API feature path (input_features) vs training path (to_model_frame)
        t0 = time.perf_counter()
        rep = pipeline.assess(p)
        lat.append(time.perf_counter() - t0)
        nohp = [x["retrofit_id"] for x in rep["recommendations"] if x["retrofit_id"] != "heat_pump"]
        rep2 = pipeline.assess(p, scenario=nohp)
        pv = rep["property_value"].get("uplift_pct") or {}
        rows.append({"property_id": p["property_id"], "sap_recorded": r.sap, "sap_pred_api": api_sap,
                     "sap_pred_batch": float(batch_sap[i]), "score": rep["green_home_score"]["score"],
                     "classification": rep["green_home_score"]["classification"],
                     "improvement_potential_pct": rep["improvement_potential"]["pct"],
                     "improvement_potential_no_hp_pct": rep2["improvement_potential"]["pct"],
                     "electricity_saving_kwh": rep["package"]["savings"]["electricity_kwh"],
                     "gas_saving_kwh": rep["package"]["savings"]["gas_kwh"],
                     "carbon_t_yr": rep["carbon"]["total_t_co2e_yr"], "sap_after": rep["score_after"]["sap_after"],
                     "sap_after_no_hp": rep2["score_after"]["sap_after"],
                     "value_uplift_low_pct": pv.get("low"), "value_uplift_high_pct": pv.get("high"),
                     "ref_epc_energy_reduction_pct": 100 * (r.ei - r.ei_potential_ref) / r.ei,
                     "ref_epc_sap_potential": r.sap_potential_ref})
    d = pd.DataFrame(rows)
    tag = f"{ARGS.config}_{ARGS.offset}"
    d.to_csv(OUT / f"pipeline_{tag}.csv", index=False)
    save_json({"config": ARGS.config, "lightgbm_backend": ml.BACKEND, "stack_active": ml.stack_meta() is not None,
               "n": len(d), "latency_s": {"p50": float(np.percentile(lat, 50)), "p95": float(np.percentile(lat, 95)),
                                          "max": float(np.max(lat))},
               "api_vs_batch_sap_max_abs_diff": float(np.nanmax(np.abs(d.sap_pred_api - d.sap_pred_batch)))},
              OUT / f"pipeline_{tag}.json")
    print(f"{ARGS.config}: {len(d)} homes, p50 {np.percentile(lat, 50):.3f}s p95 {np.percentile(lat, 95):.3f}s, "
          f"api-vs-batch SAP max diff {np.nanmax(np.abs(d.sap_pred_api - d.sap_pred_batch)):.2e}")


# ------------------------------------------------------------------------------------------------
# Inputs: SAP accuracy through the API's PropertyInput form vs the full EPC feature set
# ------------------------------------------------------------------------------------------------
def part_inputs() -> None:
    """The API takes a simpler home description than the EPC record the model was trained on. This measures
    what that costs, and why: (a) the rating is predicted for today (lodgement_year fixed to 2025, by design),
    (b) wall and roof types the form cannot express (timber, system-built, 'modern' walls; room-in-roof,
    thatched, 'modern' roofs) become unknown."""
    from app import ml
    from app.features import input_features_many, to_model_frame
    from make_portfolio_and_eval import to_input

    f = pd.read_parquet(WORK / "verify_epc.parquet")
    te = f[f.split == "test"].sample(20000, random_state=1).reset_index(drop=True)
    Xb = to_model_frame(te).reset_index(drop=True)
    Xa = input_features_many([to_input(r, i) for i, r in enumerate(te.itertuples())]).reset_index(drop=True)
    b, y = ml.booster("sap_model.txt"), te.sap.values
    mae = lambda X, m=slice(None): float(np.mean(np.abs(np.clip(b.predict(X), 1, 100) - y)[m]))
    X1 = Xa.copy(); X1["lodgement_year"] = Xb.lodgement_year.values
    X2 = X1.copy()
    for c in ("wall_construction", "wall_insulated", "roof_type"):
        X2[c] = Xb[c].values
    hit = (te.wall_construction.isin(["modern", "system", "timber"]) | te.roof_type.isin(["modern", "room_in_roof", "thatched"])).values
    out = {"n": len(te), "lightgbm_backend": ml.BACKEND,
           "mae_full_epc_features": mae(Xb), "mae_api_input": mae(Xa),
           "mae_api_input_with_true_lodgement_year": mae(X1),
           "mae_api_input_with_true_year_and_full_wall_roof_types": mae(X2),
           "share_homes_with_inexpressible_wall_or_roof": float(hit.mean()),
           "mae_on_those_homes_api_input": mae(X1, hit), "mae_on_those_homes_full_types": mae(X2, hit)}
    save_json(out, OUT / "inputs_sap_accuracy.json")
    print(json.dumps(out, indent=1))


# ------------------------------------------------------------------------------------------------
# Summary: pass/fail table against the brief and against the reported numbers
# ------------------------------------------------------------------------------------------------
def part_summary() -> None:
    from scipy.stats import spearmanr

    def load(pat):
        fs = sorted(glob.glob(str(OUT / pat)))
        return json.loads(Path(fs[0]).read_text()) if fs else None

    epc, need, val = load("epc_lightgbm.json"), load("need_lightgbm.json"), load("value_lightgbm.json")
    checks = []

    def add(area, metric, ours, base, better, reproduced=None, note=""):
        beats = (ours < base) if better == "lower" else (ours > base)
        checks.append({"area": area, "metric": metric, "deployed": ours, "baseline": base,
                       "beats_baseline": bool(beats), "reproduces_report": reproduced, "note": note})

    if epc:
        s = epc["sap"]
        for cfg in ("hosted_lgb_only", "local_stack"):
            if s.get(cfg):
                rep = s["reported_lgb_mae"] if cfg == "hosted_lgb_only" else s["reported_stack_mae"]
                add("EPC rating (SAP)", f"MAE points [{cfg}]", s[cfg]["mae"], s["baseline"]["mae"], "lower",
                    None if rep is None else abs(s[cfg]["mae"] - rep) <= TOL["sap_mae"])
        add("EPC rating (SAP)", "same band [hosted]", s["hosted_lgb_only"]["band_accuracy"], s["baseline"]["band_accuracy"], "higher")
        h = epc["heating_demand"]
        for cfg in ("hosted_lgb_only", "local_stack"):
            if h.get(cfg):
                rep = h["reported_lgb_mae"] if cfg == "hosted_lgb_only" else h.get("reported_stack_mae")
                add("Heating demand", f"MAE log [{cfg}]", h[cfg]["mae"], h["baseline"]["mae"], "lower",
                    None if rep is None else abs(h[cfg]["mae"] - rep) <= TOL["log_mae"])
        for mid, c in epc["retrofit_classifiers"].items():
            add("Retrofit relevance", f"AUC {mid}", c["auc"], c["rule_auc"], "higher",
                None if c["reported_auc"] is None else abs(c["auc"] - c["reported_auc"]) <= TOL["auc"])
    if need:
        for k in ("electricity", "gas"):
            n = need[k]
            add("Metered energy fallback", f"MAE kWh {k}", n["model"]["mae"], n["baseline"]["mae"], "lower",
                None if n["reported_mae"] is None else abs(n["model"]["mae"] - n["reported_mae"]) <= 1.0)
            add("Metered energy fallback", f"MdAPE % {k}", n["model"]["mdape_pct"], n["baseline"]["mdape_pct"], "lower")
    if val:
        for cfg in ("hosted_lgb_only", "local_stack"):
            if val.get(cfg):
                rep = val["reported_lgb_mape_pct"] if cfg == "hosted_lgb_only" else val["reported_stack_mape_pct"]
                add("Property value", f"MAPE % [{cfg}]", val[cfg]["mape_pct"], val["baseline"]["mape_pct"], "lower",
                    None if rep is None else abs(val[cfg]["mape_pct"] - rep) <= TOL["mape_pct"])

    pipes = {}
    for cfg in ("stack", "lgb_only", "lite"):
        fs = sorted(glob.glob(str(OUT / f"pipeline_{cfg}_*.csv")))
        if not fs:
            continue
        d = pd.concat([pd.read_csv(x) for x in fs], ignore_index=True)
        js = [json.loads(Path(x.replace(".csv", ".json")).read_text()) for x in fs]
        ok = d.improvement_potential_no_hp_pct.notna()
        rho = spearmanr(d.improvement_potential_no_hp_pct[ok], d.ref_epc_energy_reduction_pct[ok]).statistic
        rho_b = spearmanr(-d.sap_recorded[ok], d.ref_epc_energy_reduction_pct[ok]).statistic
        ok2 = d.sap_after_no_hp.notna() & d.ref_epc_sap_potential.notna()
        mae = float(np.mean(np.abs(d.sap_after_no_hp[ok2] - d.ref_epc_sap_potential[ok2])))
        mae_b = float(np.mean(np.abs(d.sap_recorded[ok2] - d.ref_epc_sap_potential[ok2])))
        pipes[cfg] = {"n": int(len(d)), "spearman_ip_vs_epc_ref": float(rho), "spearman_baseline_worse_sap": float(rho_b),
                      "sap_after_mae_vs_epc_potential": mae, "baseline_no_change_mae": mae_b,
                      "latency_p95_s_max_over_chunks": max(j["latency_s"]["p95"] for j in js),
                      "latency_p50_s_median_over_chunks": float(np.median([j["latency_s"]["p50"] for j in js])),
                      "api_vs_batch_sap_max_abs_diff": max(j["api_vs_batch_sap_max_abs_diff"] for j in js)}
        if len(d) >= 50:
            add("End-to-end ranking", f"Spearman IP vs EPC ref [{cfg}]", float(rho), float(rho_b), "higher")
            add("End-to-end rating after plan", f"MAE vs EPC potential [{cfg}]", mae, mae_b, "lower")
    # agreement between runtime configurations on the same homes
    agree = {}
    if "lite" in pipes and "lgb_only" in pipes:
        a = pd.concat([pd.read_csv(x) for x in sorted(glob.glob(str(OUT / "pipeline_lite_*.csv")))])
        b = pd.concat([pd.read_csv(x) for x in sorted(glob.glob(str(OUT / "pipeline_lgb_only_*.csv")))])
        m = a.merge(b, on="property_id", suffixes=("_lite", "_native"))
        agree["lite_vs_native_lgb"] = {"n": int(len(m)),
                                       "score_identical_share": float(np.mean(m.score_lite == m.score_native)),
                                       "max_abs_diff_gas_saving_kwh": float(np.nanmax(np.abs(m.gas_saving_kwh_lite - m.gas_saving_kwh_native))),
                                       "max_abs_diff_sap_pred": float(np.nanmax(np.abs(m.sap_pred_api_lite - m.sap_pred_api_native)))}
    if "stack" in pipes and "lgb_only" in pipes:
        a = pd.concat([pd.read_csv(x) for x in sorted(glob.glob(str(OUT / "pipeline_stack_*.csv")))])
        b = pd.concat([pd.read_csv(x) for x in sorted(glob.glob(str(OUT / "pipeline_lgb_only_*.csv")))])
        m = a.merge(b, on="property_id", suffixes=("_stack", "_lgb"))
        agree["stack_vs_lgb_only"] = {"n": int(len(m)),
                                      "score_identical_share": float(np.mean(m.score_stack == m.score_lgb)),
                                      "classification_identical_share": float(np.mean(m.classification_stack == m.classification_lgb)),
                                      "median_abs_diff_gas_saving_kwh": float(np.nanmedian(np.abs(m.gas_saving_kwh_stack - m.gas_saving_kwh_lgb))),
                                      "median_abs_diff_ip_pct": float(np.nanmedian(np.abs(m.improvement_potential_pct_stack - m.improvement_potential_pct_lgb)))}
    summary = {"checks": checks, "pipeline": pipes, "runtime_agreement": agree,
               "all_beat_baseline": all(c["beats_baseline"] for c in checks),
               "all_reproduced": all(c["reproduces_report"] in (True, None) for c in checks)}
    save_json(summary, OUT / "summary.json")
    print(pd.DataFrame(checks).to_string(index=False))
    print(json.dumps({"pipeline": pipes, "runtime_agreement": agree}, indent=1))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    {"epc": part_epc, "need": part_need, "value": part_value, "pipeline": part_pipeline, "inputs": part_inputs,
     "summary": part_summary}[ARGS.part]()
