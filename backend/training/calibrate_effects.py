"""Step 3: compare EPC-learned retrofit effects with METERED effects from NEED, and calibrate.

The heating-cost model (trained on EPC/RdSAP outputs) predicts how much space-heating demand a home
would need before and after a fabric or controls upgrade. Building-physics models are known to
over-predict real savings (the "performance gap"), so we check them against NEED's metered
difference-in-differences estimates for the two measures where NEED has install dates:

    modelled share of annual gas removed = mean over test homes of (1 - after/before) x space-heating share
    calibration factor k = NEED measured reduction / modelled share

k for loft and cavity comes from their own comparison. Measures without metered evidence (solid wall,
glazing, controls) use the mean of the two k values (ASSUMPTION: a similar performance gap).
Output: models/retrofit_calibration.json, reports/calibration_report.json
"""
from __future__ import annotations

import json

import lightgbm as lgb
import numpy as np
import pandas as pd

from common import MODELS, REPORTS, WORK, save_json
from app.features import to_model_frame


def modelled_reduction(m, d: pd.DataFrame, change: dict) -> np.ndarray:
    X0 = to_model_frame(d)
    d1 = d.copy()
    for k, v in change.items():
        d1[k] = v
    X1 = to_model_frame(d1)
    return 1 - np.exp(m.predict(X1) - m.predict(X0))


def main() -> None:
    f = pd.read_parquet(WORK / "epc_latest.parquet")
    te = f[(f.split == "test") & (f.main_fuel == "gas") & f.heat_system.isin(["condensing_gas_boiler", "non_condensing_gas_boiler"])]
    m = lgb.Booster(model_file=str(MODELS / "heatcost_model.txt"))
    share = json.load(open(MODELS / "space_heating_share.json"))["overall"]["gas"]
    need = json.load(open(MODELS / "retrofit_effects_need.json"))["effects"]
    rep = {"space_heating_share_gas_used": share}
    cases = {
        # NEED loft installs under schemes were mostly top-ups of thin existing insulation; we model 25-100 mm -> 270 mm.
        "loft_insulation": (te[(te.roof_type == "pitched") & te.loft_mm.between(25, 100)], {"loft_mm": 270.0}),
        "cavity_wall_insulation": (te[(te.wall_construction == "cavity") & (te.wall_insulated == 0)], {"wall_insulated": 1.0}),
    }
    ks = {}
    for mid, (d, ch) in cases.items():
        r = modelled_reduction(m, d, ch)
        modelled_share = float(np.mean(r) * share)
        meas = need[mid]["reduction_frac"]
        ks[mid] = meas / modelled_share
        rep[mid] = {"n_test_homes": int(len(d)), "modelled_space_heating_reduction_mean": float(np.mean(r)),
                    "modelled_reduction_of_annual_gas": modelled_share, "need_measured_reduction_of_annual_gas": meas,
                    "need_ci95": need[mid]["reduction_ci95_frac"], "calibration_factor_k": ks[mid]}
        print(mid, rep[mid])
    k_mean = float(np.mean(list(ks.values())))
    cal = {"_doc": "Multiply EPC-model space-heating reductions by k to match metered NEED evidence (performance gap). "
                   "Loft and cavity: own NEED comparison. Others: mean of the two (assumption).",
           "k": {"loft_insulation": ks["loft_insulation"], "cavity_wall_insulation": ks["cavity_wall_insulation"],
                 "solid_wall_insulation": k_mean, "double_glazing": k_mean, "smart_heating_controls": k_mean},
           "k_mean_of_measured": k_mean}
    save_json(cal, MODELS / "retrofit_calibration.json")
    save_json(rep, REPORTS / "calibration_report.json")
    print(cal["k"])


if __name__ == "__main__":
    main()
