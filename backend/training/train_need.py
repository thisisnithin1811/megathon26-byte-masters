"""Step 2b: models and estimates from NEED (metered annual gas and electricity, 50,000 homes).

Outputs (backend/models/):
    need_elec_model.txt, need_gas_model.txt   LightGBM: annual kWh from home features (log target)
    need_meta.json                            features, mappings, intensity anchors for the score
    retrofit_effects_need.json                measured before/after effects of loft insulation,
                                              cavity wall insulation and solar PV (difference-in-differences)
Reports: need_metrics.json, test_predictions_need.csv

Data rules (from the NEED 2025 metadata workbook):
    * use a year only when its validity flag is 'V' (valid meter reading); E/L/G/O and blanks are dropped
    * gas is weather corrected; electricity is not; years run Feb-Jan for electricity
    * LI_DATE / CWI_DATE / PV_DATE = latest install year under a government scheme
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import lightgbm as lgb

from common import DATASETS, LGB_REG, MODELS, REPORTS, SEED, regression_metrics, save_json
from app.features import split_of

TYPE_MAP = {"Detached": "detached", "Semi detached": "semi_detached", "Mid terrace": "terraced",
            "End terrace": "terraced", "Flat": "flat", "Bungalow": "bungalow"}
EPC_ORD = {"A/B": 1, "C": 2, "D": 3, "E": 4, "F/G": 5}
FEATS = ["ptype", "age_band", "fa_band", "region", "epc_ord", "li_flag", "cwi_flag", "pv_flag", "gas_heated"]
CAT = ["ptype", "region"]
CATS = {"ptype": ["detached", "semi_detached", "terraced", "flat", "bungalow"],
        "region": ["E12000001", "E12000002", "E12000003", "E12000004", "E12000005", "E12000006", "E12000007",
                   "E12000008", "E12000009", "W92000004"]}
FA_MID = {1: 40, 2: 75, 3: 125, 4: 175, 5: 250}  # ASSUMPTION: band midpoints (band 5 "over 200" -> 250 m2)
TARGET_YEAR = 2023


def frame(d: pd.DataFrame) -> pd.DataFrame:
    X = d[FEATS].copy()
    for c in CAT:
        X[c] = pd.Categorical(X[c], categories=CATS[c])
    for c in set(FEATS) - set(CAT):
        X[c] = X[c].astype(float)
    return X


def load() -> pd.DataFrame:
    d = pd.read_csv(DATASETS / "anon2025_50k.csv", low_memory=False)
    d["row_id"] = np.arange(len(d))
    d["split"] = d.row_id.map(lambda i: split_of(f"NEED-{i}"))
    d["ptype"] = d.PROP_TYPE.map(TYPE_MAP)
    d["age_band"] = d.PROP_AGE_BAND
    d["fa_band"] = d.FLOOR_AREA_BAND
    d["region"] = d.REGION
    d["epc_ord"] = d.EPC.map(EPC_ORD)  # "No EPC" -> missing
    d["li_flag"] = ((d.LI_FLAG == 1) & (d.LI_DATE.fillna(0) <= TARGET_YEAR)).astype(int)
    d["cwi_flag"] = ((d.CWI_FLAG == 1) & (d.CWI_DATE.fillna(0) <= TARGET_YEAR)).astype(int)
    d["pv_flag"] = ((d.PV_FLAG == 1) & (d.PV_DATE.fillna(0) <= TARGET_YEAR)).astype(int)
    d["gas_heated"] = (d.MAIN_HEAT_FUEL == 1).astype(int)
    return d


def valid(d, kind, y):
    col, flag = (f"Gcons{y}", f"GasValFlag{y}") if kind == "gas" else (f"Econs{y}", f"ElecValFlag{y}")
    return d[col].where(d[flag] == "V")


def fit(d, target_col, mono):
    tr, va, te = (d[d.split == s] for s in ("train", "val", "test"))
    params = dict(LGB_REG, num_leaves=31, min_data_in_leaf=50, monotone_constraints=[mono.get(c, 0) for c in FEATS])
    dtr = lgb.Dataset(frame(tr), np.log(tr[target_col]), categorical_feature=CAT, free_raw_data=False)
    dva = lgb.Dataset(frame(va), np.log(va[target_col]), reference=dtr)
    m = lgb.train(params, dtr, 3000, valid_sets=[dva], callbacks=[lgb.early_stopping(80, verbose=False)])
    p = np.exp(m.predict(frame(te), num_iteration=m.best_iteration))
    med = tr.groupby(["ptype", "fa_band"])[target_col].median().rename("b").reset_index()
    b = te[["ptype", "fa_band"]].merge(med, on=["ptype", "fa_band"], how="left")["b"].fillna(tr[target_col].median()).values
    return m, te, p, b


def did(d: pd.DataFrame, measure: str, kind: str, years, window=2) -> dict:
    """Difference-in-differences on log annual consumption.
    Treated: install year T in `years`. Pre = mean of valid years T-window..T-1, post = T+1..T+window.
    Control: homes never treated with this measure (and no other scheme measure in the window), same years,
    same stratum (property type x age band x floor-area band x region). Effect = exp(mean(dlog_treated - dlog_control)) - 1.
    """
    flag, date = {"li": ("LI_FLAG", "LI_DATE"), "cwi": ("CWI_FLAG", "CWI_DATE"), "pv": ("PV_FLAG", "PV_DATE")}[measure]
    others = [m for m in ("li", "cwi", "pv") if m != measure]
    base = d if kind == "elec" else d[d.gas_heated == 1]
    strat = ["ptype", "age_band", "fa_band", "region"]
    effects, n_by_year = [], {}
    for T in years:
        pre_y, post_y = range(T - window, T), range(T + 1, T + window + 1)
        if min(pre_y) < 2005 or max(post_y) > 2023:
            continue
        pre = pd.concat([valid(base, kind, y) for y in pre_y], axis=1).mean(axis=1, skipna=False)
        post = pd.concat([valid(base, kind, y) for y in post_y], axis=1).mean(axis=1, skipna=False)
        dl = np.log(post) - np.log(pre)
        clean = pd.Series(True, index=base.index)
        for o in others:
            of, od = {"li": ("LI_FLAG", "LI_DATE"), "cwi": ("CWI_FLAG", "CWI_DATE"), "pv": ("PV_FLAG", "PV_DATE")}[o]
            clean &= ~((base[of] == 1) & base[od].between(T - window, T + window))
        treated = (base[flag] == 1) & (base[date] == T) & clean & dl.notna()
        control = (base[flag] == 0) & clean & dl.notna()
        cdl = dl[control].groupby([base.loc[control, s] for s in strat]).median().rename("cdl")
        t = base.loc[treated, strat].assign(dl=dl[treated]).merge(cdl.reset_index(), on=strat, how="inner")
        if len(t):
            effects.append(t.dl - t.cdl)
            n_by_year[int(T)] = int(len(t))
    if not effects:
        return {"available": False}
    e = pd.concat(effects).values
    rng = np.random.default_rng(SEED)
    boots = [np.mean(rng.choice(e, len(e))) for _ in range(2000)]
    est = float(np.exp(np.mean(e)) - 1)
    lo, hi = (float(np.exp(q) - 1) for q in np.percentile(boots, [2.5, 97.5]))
    return {"available": True, "fuel": kind, "n_treated": int(len(e)), "treated_by_install_year": n_by_year,
            "change_frac": round(est, 4), "ci95_frac": [round(lo, 4), round(hi, 4)],
            "reduction_frac": round(-est, 4), "reduction_ci95_frac": [round(-hi, 4), round(-lo, 4)]}


def main() -> None:
    d = load()
    metrics = {"data": {"rows": int(len(d)), "split_counts": d.split.value_counts().to_dict(), "target_year": TARGET_YEAR}}
    d["elec_y"] = valid(d, "elec", TARGET_YEAR)
    d["gas_y"] = valid(d, "gas", TARGET_YEAR)
    de = d[d.elec_y.notna()].copy()
    dg = d[d.gas_y.notna() & (d.gas_heated == 1)].copy()
    me, te_e, pe, be = fit(de, "elec_y", {"epc_ord": 1, "pv_flag": -1})
    mg, te_g, pg, bg = fit(dg, "gas_y", {"epc_ord": 1, "li_flag": -1, "cwi_flag": -1})
    me.save_model(str(MODELS / "need_elec_model.txt"))
    mg.save_model(str(MODELS / "need_gas_model.txt"))
    metrics["elec_model"] = {"target": f"Econs{TARGET_YEAR} (valid readings), kWh/yr", "test": regression_metrics(te_e.elec_y, pe),
                             "baseline": "median by property type x floor-area band (train split)",
                             "baseline_test": regression_metrics(te_e.elec_y, be), "best_iteration": me.best_iteration}
    metrics["gas_model"] = {"target": f"Gcons{TARGET_YEAR} (valid, weather corrected), gas-heated homes, kWh/yr",
                            "test": regression_metrics(te_g.gas_y, pg), "baseline": "median by property type x floor-area band (train split)",
                            "baseline_test": regression_metrics(te_g.gas_y, bg), "best_iteration": mg.best_iteration}
    for k in ("elec_model", "gas_model"):
        print(k, {x: round(v, 3) for x, v in metrics[k]["test"].items()}, "baseline mae", round(metrics[k]["baseline_test"]["mae"]))
    # residual spread (for prediction intervals): quantiles of actual/predicted on the validation split
    va_e, va_g = de[de.split == "val"], dg[dg.split == "val"]
    re_ = va_e.elec_y / np.exp(me.predict(frame(va_e), num_iteration=me.best_iteration))
    rg_ = va_g.gas_y / np.exp(mg.predict(frame(va_g), num_iteration=mg.best_iteration))
    pd.DataFrame({"actual_kwh": te_e.elec_y, "predicted_kwh": pe, "baseline_kwh": be}).to_csv(REPORTS / "test_predictions_need_elec.csv", index=False, float_format="%.0f")
    pd.DataFrame({"actual_kwh": te_g.gas_y, "predicted_kwh": pg, "baseline_kwh": bg}).to_csv(REPORTS / "test_predictions_need_gas.csv", index=False, float_format="%.0f")

    # intensity anchors for the Green Home Score (train split, gas-heated homes with both fuels valid)
    tr = d[(d.split == "train") & d.elec_y.notna() & d.gas_y.notna() & (d.gas_heated == 1)]
    inten = (tr.elec_y + tr.gas_y) / tr.fa_band.map(FA_MID)
    anchors = [round(float(np.percentile(inten, 5)), 0), round(float(np.percentile(inten, 95)), 0)]
    metrics["intensity_anchors"] = {"p5": anchors[0], "p95": anchors[1], "n": int(len(inten)),
                                    "method": "purchased kWh / floor-area band midpoint, gas-heated homes, train split"}
    print("intensity anchors", anchors)

    effects = {"loft_insulation": did(d, "li", "gas", range(2007, 2015)),
               "cavity_wall_insulation": did(d, "cwi", "gas", range(2007, 2016)),
               "solar_pv": did(d, "pv", "elec", list(range(2011, 2017)) + list(range(2017, 2022)))}
    for k, v in effects.items():
        print(k, v.get("n_treated"), v.get("reduction_frac"), v.get("reduction_ci95_frac"))
    save_json({"_doc": "Measured effect of scheme-installed measures on metered annual consumption in NEED (difference-in-"
                       "differences vs never-treated homes in the same property type x age x floor-area x region stratum, "
                       "2 years before vs 2 years after the install year, valid readings only). reduction_frac is the share of "
                       "ANNUAL gas (loft, cavity) or ANNUAL grid electricity (PV) removed. Observational: not a randomised trial.",
               "effects": effects}, MODELS / "retrofit_effects_need.json")
    metrics["retrofit_effects_did"] = effects
    save_json({"features": FEATS, "categorical": CAT, "categories": CATS, "epc_ordinal": EPC_ORD,
               "floor_area_band_midpoints": FA_MID, "intensity_anchors_kwh_m2": anchors,
               "residual_ratio_quantiles_val": {
                   "electricity": [float(np.percentile(re_, q)) for q in (10, 50, 90)],
                   "gas": [float(np.percentile(rg_, q)) for q in (10, 50, 90)]},
               "target_year": TARGET_YEAR}, MODELS / "need_meta.json")
    save_json(metrics, REPORTS / "need_metrics.json")


if __name__ == "__main__":
    main()
