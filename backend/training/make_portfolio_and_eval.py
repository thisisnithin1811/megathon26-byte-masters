"""Step 4: run the WHOLE pipeline on held-out EPC test homes and compare with reference labels.

* Converts EPC test-split homes (never seen in training) into PropertyInput records with NO address
  (postcode district only) and NO meter data (so the NEED model supplies a labelled typical baseline).
* Runs assess() on N homes and compares:
    - improvement-potential RANKING vs the EPC's own reference (energy_consumption_current -> _potential),
      Spearman correlation, against a simple baseline ranking (worse SAP = more potential);
    - rating after the plan vs the EPC's potential rating (reference; different measure sets, so approximate).
* Writes app/data/portfolio_epc.json (first 150 homes, for the /api/portfolio demo) and
  reports/test_predictions_pipeline.csv (held-out predictions, deliverable I), reports/pipeline_eval.json.
"""
from __future__ import annotations

import json
import os
import time

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

os.environ["LLM_DISABLED"] = "1"
from common import REPORTS, SEED, WORK, save_json  # noqa: E402
from app import pipeline  # noqa: E402
from app.engines.score import sap_to_band  # noqa: E402

N_EVAL = int(os.getenv("N_EVAL", "1500"))
N_PORTFOLIO = 150
FUEL = {"gas": "gas", "electricity": "electricity", "oil": "oil", "lpg": "lpg", "solid": "solid", "biomass": "biomass",
        "community": "community", "other": "none"}
REGION_NAME = {"E12000001": "North East", "E12000002": "North West", "E12000003": "Yorkshire and The Humber",
               "E12000004": "East Midlands", "E12000005": "West Midlands", "E12000006": "East of England",
               "E12000007": "London", "E12000008": "South East", "E12000009": "South West", "W92000004": "Wales"}
CTRL = {0.0: "none", 1.0: "programmer", 2.0: "programmer_roomstat", 3.0: "programmer_roomstat_trvs", 5.0: "smart_zoned"}


def to_input(r, i) -> dict:
    wall = "unknown"
    if r.wall_construction == "cavity":
        wall = "cavity_filled" if r.wall_insulated == 1 else ("cavity_unfilled" if r.wall_insulated in (0, 0.5) else "unknown")
    elif r.wall_construction == "solid":
        wall = "solid_insulated" if r.wall_insulated == 1 else ("solid_uninsulated" if r.wall_insulated == 0 else "unknown")
    gl = {0.0: "single", 1.0: "secondary", 3.0: "triple"}.get(r.glazing_level)
    if r.glazing_level == 2.0:
        gl = "double" if (r.glazing_coverage if pd.notna(r.glazing_coverage) else 100) >= 100 else "partial_double"
    rt = r.roof_type if r.roof_type in ("pitched", "flat", "dwelling_above") else "unknown"
    return {"property_id": f"EPC-T{i:05d}", "customer_id": None,
            "data_label": "EPC open data, held-out test split, address removed (OGL v3.0)",
            "display_name": f"{str(r.ptype).replace('_', ' ')} in {str(r.postcode).split()[0]}",
            "scenario_note": "Real EPC record (no meter data: baseline energy is modelled)",
            "property_type": r.ptype, "year_built": int(r.year_built) if pd.notna(r.year_built) else None,
            "floor_area_m2": float(r.floor_area), "region": REGION_NAME.get(r.region) if pd.notna(r.region) else None,
            "postcode_district": str(r.postcode).split()[0] if pd.notna(r.postcode) else None,
            "energy_rating": {"band": r.rating if r.rating in list("ABCDEFG") else None, "sap_score": int(min(120, max(1, r.sap)))},
            "heating": {"system": r.heat_system, "fuel": FUEL.get(r.main_fuel, "none")},
            "insulation": {"roof_type": rt, "loft_mm": int(r.loft_mm) if rt == "pitched" and pd.notna(r.loft_mm) else None,
                           "wall_type": wall},
            "glazing": {"type": gl or "unknown", "glazed_proportion_pct": float(r.glazing_coverage) if pd.notna(r.glazing_coverage) else None},
            "renewables": {"solar_pv_kwp": round(float(r.pv_pct) / 10, 1), "solar_thermal": bool(r.solar_thermal)},
            "smart_controls": CTRL.get(r.controls_level, "unknown"), "current_value": {}, "energy_usage": [],
            "constraints": {}, "completed_retrofits": []}


def main() -> None:
    f = pd.read_parquet(WORK / "epc_latest.parquet")
    te = f[(f.split == "test") & f.ei.gt(0) & f.ei_potential_ref.notna()].sample(N_EVAL, random_state=SEED)
    rows, recs, t = [], [], time.time()
    for i, r in enumerate(te.itertuples()):
        p = to_input(r, i)
        rep = pipeline.assess(p)
        # like-for-like with the EPC reference, whose recommended set never includes heat pumps
        nohp = [x["retrofit_id"] for x in rep["recommendations"] if x["retrofit_id"] != "heat_pump"]
        rep2 = pipeline.assess(p, scenario=nohp)
        recs.append(p)
        rows.append({"property_id": p["property_id"], "postcode_district": p["postcode_district"], "ptype": p["property_type"],
                     "sap_recorded": r.sap, "score": rep["green_home_score"]["score"],
                     "classification": rep["green_home_score"]["classification"], "is_poor": rep["poor_performance"]["is_poor"],
                     "improvement_potential_pct": rep["improvement_potential"]["pct"],
                     "electricity_saving_kwh": rep["package"]["savings"]["electricity_kwh"],
                     "gas_saving_kwh": rep["package"]["savings"]["gas_kwh"],
                     "carbon_t_yr": rep["carbon"]["total_t_co2e_yr"], "n_recommendations": len(rep["recommendations"]),
                     "sap_after": rep["score_after"]["sap_after"],
                     "improvement_potential_no_hp_pct": rep2["improvement_potential"]["pct"],
                     "sap_after_no_hp": rep2["score_after"]["sap_after"],
                     "value_uplift_low_pct": (rep["property_value"]["uplift_pct"] or {}).get("low"),
                     "value_uplift_high_pct": (rep["property_value"]["uplift_pct"] or {}).get("high"),
                     "ref_epc_energy_reduction_pct": 100 * (r.ei - r.ei_potential_ref) / r.ei,
                     "ref_epc_sap_potential": r.sap_potential_ref})
    d = pd.DataFrame(rows)
    print(f"{len(d)} homes in {time.time() - t:.0f}s")
    ok = d.improvement_potential_pct.notna()
    rho = spearmanr(d.improvement_potential_pct[ok], d.ref_epc_energy_reduction_pct[ok]).statistic
    rho_base = spearmanr(-d.sap_recorded[ok], d.ref_epc_energy_reduction_pct[ok]).statistic
    ok2 = d.sap_after.notna() & d.ref_epc_sap_potential.notna()
    sap_mae = float(np.mean(np.abs(d.sap_after[ok2] - d.ref_epc_sap_potential[ok2])))
    band_agree = float(np.mean([sap_to_band(a) == sap_to_band(b) for a, b in zip(d.sap_after[ok2], d.ref_epc_sap_potential[ok2])]))
    ok3 = d.improvement_potential_no_hp_pct.notna()
    rho_nohp = spearmanr(d.improvement_potential_no_hp_pct[ok3], d.ref_epc_energy_reduction_pct[ok3]).statistic
    ok4 = d.sap_after_no_hp.notna() & d.ref_epc_sap_potential.notna()
    sap_mae_nohp = float(np.mean(np.abs(d.sap_after_no_hp[ok4] - d.ref_epc_sap_potential[ok4])))
    sap_mae_base = float(np.mean(np.abs(d.sap_recorded[ok4] - d.ref_epc_sap_potential[ok4])))
    band_nohp = float(np.mean([sap_to_band(a) == sap_to_band(b) for a, b in zip(d.sap_after_no_hp[ok4], d.ref_epc_sap_potential[ok4])]))
    top = d[ok].nlargest(int(0.2 * ok.sum()), "improvement_potential_pct")
    ref_top = set(d[ok].nlargest(int(0.2 * ok.sum()), "ref_epc_energy_reduction_pct").property_id)
    ev = {"n_homes": int(len(d)), "split": "test (held out from every model)",
          "improvement_potential_ranking": {
              "reference": "EPC energy_consumption_current -> energy_consumption_potential reduction (RdSAP recommended measures)",
              "spearman_ours_full_plan_incl_heat_pump": float(rho),
              "spearman_ours_like_for_like_no_heat_pump": float(rho_nohp),
              "spearman_baseline_rank_by_worse_sap": float(rho_base),
              "top20pct_overlap_with_reference": float(len(set(top.property_id) & ref_top) / max(1, len(ref_top)))},
          "rating_after_vs_epc_potential": {"mae_sap_points_full_plan": sap_mae, "same_band_share_full_plan": band_agree,
                                            "mae_sap_points_no_heat_pump": sap_mae_nohp, "same_band_share_no_heat_pump": band_nohp,
                                            "baseline_mae_no_change_predicted": sap_mae_base,
                                            "note": "Our plan and the EPC's recommended set differ (we add heat pumps, they add e.g. floor insulation)."},
          "share_flagged_poor": float(d.is_poor.mean()),
          "classification_counts": d.classification.value_counts().to_dict()}
    print(json.dumps(ev, indent=1))
    save_json(ev, REPORTS / "pipeline_eval.json")
    d.to_csv(REPORTS / "test_predictions_pipeline.csv", index=False, float_format="%.2f")
    out = pipeline.DATA / "portfolio_epc.json"
    out.write_text(json.dumps({"_doc": "Held-out EPC test-split homes, address removed (postcode district only), no meter data. "
                                       "Public EPC open data under the Open Government Licence v3.0. Built by training/make_portfolio_and_eval.py.",
                               "properties": recs[:N_PORTFOLIO]}, indent=1))


if __name__ == "__main__":
    main()
