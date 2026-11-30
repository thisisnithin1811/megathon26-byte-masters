"""Step 2a: models trained on the EPC sample (certificates + recommendations).

Outputs (backend/models/):
    sap_model.txt              LightGBM: SAP points (EPC rating) from home features
    heatcost_model.txt         LightGBM: log(space-heating cost per m2) -> relative space-heating demand
    feasibility_<measure>.txt  LightGBM classifiers: does an EPC assessment recommend this measure?
    space_heating_share.json   share of heating-fuel use that is space heating, by home group
    retrofit_costs.json        indicative installed cost per measure from EPC recommendations 2021-2026
    epc_meta.json              training metadata (rows, split sizes, feature list)
Reports (backend/reports/): epc_metrics.json, test predictions in test_predictions_epc.csv.gz

Why these labels are legitimate:
    * SAP and heating cost are the EPC's own recorded outputs (RdSAP/SAP calculation by an accredited
      assessor). We learn them from home features, so the model can (a) fill a missing rating and
      (b) estimate the rating and the space-heating demand AFTER a retrofit by changing only the
      retrofitted features (a counterfactual), holding everything else fixed.
    * Feasibility labels are the recommendations the EPC software produced for that home.
    * EPC "potential" fields are NEVER features; they are used only as held-out reference labels.
"""
from __future__ import annotations

import glob
import json
import re
import time

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score, average_precision_score

from common import LGB_REG, MODELS, PROCESSED, REPORTS, SEED, WORK, regression_metrics, save_json
from app.features import (CATEGORICAL, FEATURES, MONOTONE_SAP, age_band_need, epc_features,
                          floor_area_band, split_of, to_model_frame)

# EPC recommendation improvement_id -> our retrofit catalogue id
MEASURE_IDS = {
    "loft_insulation": ["5"],
    "cavity_wall_insulation": ["6"],
    "solid_wall_insulation": ["7"],
    "double_glazing": ["8", "9", "56"],
    "smart_heating_controls": ["11", "12", "13", "14", "15", "16", "17", "18"],
    "solar_pv": ["34"],
}
SAP_BANDS = [(92, "A"), (81, "B"), (69, "C"), (55, "D"), (39, "E"), (21, "F"), (1, "G")]


def band(s: float) -> str:
    for f, b in SAP_BANDS:
        if s >= f:
            return b
    return "G"


def load_latest() -> pd.DataFrame:
    """All sampled certificates -> latest certificate per property, with features, targets and split."""
    t = time.time()
    con = duckdb.connect()
    files = sorted(glob.glob(str(PROCESSED / "certs_*.parquet")))
    df = con.execute(f"""
        SELECT * FROM read_parquet({files}, union_by_name=true)
        QUALIFY row_number() OVER (PARTITION BY prop_key ORDER BY lodgement_date DESC, certificate_number DESC) = 1
    """).fetchdf()
    n_all = con.execute(f"SELECT count(*) FROM read_parquet({files}, union_by_name=true)").fetchone()[0]
    f = epc_features(df)
    f["prop_key"] = df["prop_key"].values
    f["certificate_number"] = df["certificate_number"].values
    f["split"] = df["prop_key"].map(split_of).values
    f["sap"] = pd.to_numeric(df["current_energy_efficiency"], errors="coerce")
    f["sap_potential_ref"] = pd.to_numeric(df["potential_energy_efficiency"], errors="coerce")
    f["ei"] = pd.to_numeric(df["energy_consumption_current"], errors="coerce")
    f["ei_potential_ref"] = pd.to_numeric(df["energy_consumption_potential"], errors="coerce")
    heat = pd.to_numeric(df["heating_cost_current"], errors="coerce")
    hw = pd.to_numeric(df["hot_water_cost_current"], errors="coerce")
    f["heat_cost_m2"] = heat / f["floor_area"]
    f["space_share"] = heat / (heat + hw)
    f["postcode"] = df["postcode"].values
    f["rating"] = df["current_energy_rating"].values
    ok = (f["floor_area"].between(15, 1000) & f["sap"].between(1, 120) & f["ptype"].notna())
    f = f[ok].copy()
    print(f"latest certificates: {len(f)} properties kept from {n_all} sampled certificates ({time.time()-t:.0f}s)")
    return f, int(n_all)


def baseline_group_median(train, test, target, keys):
    med = train.groupby(keys, observed=True)[target].median()
    glob_med = train[target].median()
    p = test[keys].merge(med.rename("p").reset_index(), on=keys, how="left")["p"].fillna(glob_med).values
    return p


def fit_reg(train, val, target, monotone_sign=1, rounds=2000):
    Xtr, Xva = to_model_frame(train), to_model_frame(val)
    mono = [monotone_sign * MONOTONE_SAP.get(c, 0) for c in FEATURES]
    params = dict(LGB_REG, monotone_constraints=mono, monotone_constraints_method="advanced")
    dtr = lgb.Dataset(Xtr, train[target], categorical_feature=CATEGORICAL, free_raw_data=False)
    dva = lgb.Dataset(Xva, val[target], reference=dtr)
    m = lgb.train(params, dtr, rounds, valid_sets=[dva], callbacks=[lgb.early_stopping(50, verbose=False)])
    return m


def train_sap_and_heat(f: pd.DataFrame, metrics: dict) -> None:
    tr, va, te = (f[f.split == s] for s in ("train", "val", "test"))
    # ---- SAP ------------------------------------------------------------------------------
    m = fit_reg(tr, va, "sap", +1)
    m.save_model(str(MODELS / "sap_model.txt"))
    p = m.predict(to_model_frame(te), num_iteration=m.best_iteration)
    f.loc[te.index, "sap_pred"] = p
    tes = te.assign(age=te.year_built.round(-1))
    base = baseline_group_median(tr.assign(age=tr.year_built.round(-1)), tes, "sap", ["ptype", "age"])
    band_acc = float(np.mean([band(a) == band(b) for a, b in zip(p, te.sap)]))
    band_acc_base = float(np.mean([band(a) == band(b) for a, b in zip(base, te.sap)]))
    metrics["sap_model"] = {"target": "SAP points (current_energy_efficiency)", "best_iteration": m.best_iteration,
                            "test": regression_metrics(te.sap, p), "test_band_accuracy": band_acc,
                            "baseline": "median SAP by property type x build decade (train split)",
                            "baseline_test": regression_metrics(te.sap, base), "baseline_band_accuracy": band_acc_base,
                            "n_train": len(tr), "n_val": len(va), "n_test": len(te)}
    print("SAP", metrics["sap_model"]["test"], band_acc, "baseline", metrics["sap_model"]["baseline_test"]["mae"])
    imp = dict(zip(FEATURES, m.feature_importance("gain").round(0).tolist()))
    metrics["sap_model"]["feature_importance_gain"] = imp

    # ---- log heating cost per m2 (relative space-heating demand) -----------------------------
    h = f[(f.heat_cost_m2 > 0.5) & (f.heat_cost_m2 < 100)].copy()
    h["log_hc"] = np.log(h.heat_cost_m2)
    htr, hva, hte = (h[h.split == s] for s in ("train", "val", "test"))
    mh = fit_reg(htr, hva, "log_hc", -1)
    mh.save_model(str(MODELS / "heatcost_model.txt"))
    ph = mh.predict(to_model_frame(hte), num_iteration=mh.best_iteration)
    hb = baseline_group_median(htr, hte, "log_hc", ["ptype", "heat_system"])
    metrics["heatcost_model"] = {"target": "log(heating_cost_current / floor area)", "best_iteration": mh.best_iteration,
                                 "use": "ratio after/before = relative change in space-heating demand for fabric and controls retrofits",
                                 "test": regression_metrics(hte.log_hc, ph),
                                 "baseline": "median by property type x heating system (train split)",
                                 "baseline_test": regression_metrics(hte.log_hc, hb)}
    print("heat cost", metrics["heatcost_model"]["test"]["r2"], "baseline", metrics["heatcost_model"]["baseline_test"]["r2"])

    # ---- space-heating share table (train split only) -----------------------------------------
    s = tr[tr.space_share.between(0.05, 0.99)].copy()
    s["fuel_group"] = np.where(s.main_fuel == "gas", "gas", np.where(s.main_fuel == "electricity", "electricity", "other"))
    s["age_band"] = s.year_built.map(age_band_need)
    s["fa_band"] = s.floor_area.map(floor_area_band)
    tab = s.groupby(["fuel_group", "ptype", "age_band", "fa_band"])["space_share"].agg(["median", "count"])
    tab = tab[tab["count"] >= 30]
    rows = [{"fuel_group": k[0], "ptype": k[1], "age_band": int(k[2]), "fa_band": int(k[3]),
             "share": round(float(v["median"]), 3), "n": int(v["count"])} for k, v in tab.iterrows()]
    overall = {fg: round(float(g.space_share.median()), 3) for fg, g in s.groupby("fuel_group")}
    save_json({"_doc": "Median share of (space heating + hot water) cost that is space heating, from EPC heating_cost_current "
                       "and hot_water_cost_current (same fuel and price, so the cost share equals the energy share). "
                       "Train split only. Used when monthly meter data cannot separate space heating.",
               "overall": overall, "groups": rows}, MODELS / "space_heating_share.json")


def train_feasibility(f: pd.DataFrame, metrics: dict) -> None:
    con = duckdb.connect()
    files = sorted(glob.glob(str(PROCESSED / "recs_*.parquet")))
    recs = con.execute(f"SELECT certificate_number, improvement_id FROM read_parquet({files})").fetchdf()
    recs = recs[recs.certificate_number.isin(set(f.certificate_number))]
    out = {}
    for mid, ids in MEASURE_IDS.items():
        pos = set(recs.loc[recs.improvement_id.isin(ids), "certificate_number"])
        y = f.certificate_number.isin(pos).astype(int)
        tr, va, te = (f.split == s for s in ("train", "val", "test"))
        dtr = lgb.Dataset(to_model_frame(f[tr]), y[tr], categorical_feature=CATEGORICAL, free_raw_data=False)
        dva = lgb.Dataset(to_model_frame(f[va]), y[va], reference=dtr)
        params = dict(LGB_REG, objective="binary", learning_rate=0.1)
        m = lgb.train(params, dtr, 1000, valid_sets=[dva], callbacks=[lgb.early_stopping(40, verbose=False)])
        m.save_model(str(MODELS / f"feasibility_{mid}.txt"))
        p = m.predict(to_model_frame(f[te]), num_iteration=m.best_iteration)
        f.loc[te[te].index, f"p_{mid}"] = p
        rule = rule_baseline(mid, f[te])
        out[mid] = {"epc_improvement_ids": ids, "prevalence_test": float(y[te].mean()),
                    "test_auc": float(roc_auc_score(y[te], p)), "test_avg_precision": float(average_precision_score(y[te], p)),
                    "rule_baseline": RULE_TEXT[mid], "rule_baseline_auc": float(roc_auc_score(y[te], rule)),
                    "best_iteration": m.best_iteration}
        print(mid, round(out[mid]["test_auc"], 3), "rule", round(out[mid]["rule_baseline_auc"], 3), "prev", round(out[mid]["prevalence_test"], 3))
    metrics["feasibility_models"] = out


RULE_TEXT = {
    "loft_insulation": "pitched roof with recorded loft insulation below 200 mm",
    "cavity_wall_insulation": "cavity wall recorded as not insulated",
    "solid_wall_insulation": "solid wall recorded as not insulated",
    "double_glazing": "glazing level below double (single or secondary)",
    "smart_heating_controls": "controls level below programmer + room thermostat + TRVs",
    "solar_pv": "no PV and not a flat",
}


def rule_baseline(mid: str, d: pd.DataFrame) -> np.ndarray:
    if mid == "loft_insulation":
        r = (d.roof_type == "pitched") & (d.loft_mm.fillna(999) < 200)
    elif mid == "cavity_wall_insulation":
        r = (d.wall_construction == "cavity") & (d.wall_insulated == 0)
    elif mid == "solid_wall_insulation":
        r = (d.wall_construction == "solid") & (d.wall_insulated == 0)
    elif mid == "double_glazing":
        r = d.glazing_level.fillna(2) < 2
    elif mid == "smart_heating_controls":
        r = d.controls_level.fillna(3) < 3
    else:
        r = (d.pv_pct == 0) & (d.ptype != "flat")
    return r.astype(float).values


def costs_from_stats(metrics: dict) -> None:
    """Count-weighted average of yearly median low/high indicative costs, lodgements 2021-2026."""
    rows = []
    for fpath in sorted(glob.glob(str(PROCESSED / "recs_stats_*.json"))):
        d = json.load(open(fpath))
        for m in d["measures"]:
            rows.append({"year": d["year"], **m})
    st = pd.DataFrame(rows)
    st["improvement_id"] = st["improvement_id"].astype(str)
    n_scanned = int(st.n.sum())
    recent = st[(st.year >= 2021) & st.median_low.notna()]
    out = {}
    for mid, ids in MEASURE_IDS.items():
        r = recent[recent.improvement_id.isin(ids)]
        if r.empty or r.n_cost.sum() == 0:
            continue
        w = r.n_cost / r.n_cost.sum()
        out[mid] = {"low_gbp": round(float((w * r.median_low).sum()), -1), "high_gbp": round(float((w * r.median_high).sum()), -1),
                    "n_recommendations": int(r.n_cost.sum()), "epc_improvement_ids": ids,
                    "example_text": str(r.sort_values("n", ascending=False).summary_text.iloc[0])}
    save_json({"_doc": "Indicative installed cost per measure: count-weighted mean of yearly median low/high values of the "
                       "EPC recommendations 'indicative_cost' field, lodgements 2021-2026, over ALL recommendation rows "
                       f"(not only the sample). {n_scanned} recommendation rows were scanned (2008-2026). "
                       "Costs are the EPC software's indicative ranges, not quotes.",
               "measures": out}, MODELS / "retrofit_costs.json")
    metrics["costs"] = {"recommendation_rows_scanned": n_scanned, "measures": out}
    print("costs", {k: (v["low_gbp"], v["high_gbp"]) for k, v in out.items()})


def main() -> None:
    metrics = {}
    f, n_all = load_latest()
    metrics["data"] = {"certificates_sampled": n_all, "properties": int(len(f)),
                       "split_counts": f.split.value_counts().to_dict(), "features": FEATURES}
    train_sap_and_heat(f, metrics)
    train_feasibility(f, metrics)
    costs_from_stats(metrics)
    keep = ["prop_key", "split", "sap", "rating", "ei", "ei_potential_ref", "sap_potential_ref", "postcode"] + FEATURES
    f[keep].to_parquet(WORK / "epc_latest.parquet")
    te = f[f.split == "test"]
    cols = ["sap", "sap_pred"] + [c for c in f.columns if c.startswith("p_")] + FEATURES
    te.assign(postcode_district=te.postcode.astype(str).str.split().str[0])[["postcode_district"] + cols].to_csv(
        REPORTS / "test_predictions_epc.csv.gz", index=False, float_format="%.4g", compression="gzip")
    save_json(metrics, REPORTS / "epc_metrics.json")
    save_json({"features": FEATURES, "categorical": CATEGORICAL, "monotone_sap": MONOTONE_SAP,
               "measures": MEASURE_IDS, "seed": SEED}, MODELS / "epc_meta.json")


if __name__ == "__main__":
    main()
