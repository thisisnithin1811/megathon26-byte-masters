"""Step 5: write the two reference files the engines read, from the trained outputs and official sources.

    app/data/emission_factors.json   DESNZ 2026 flat-file factors (read directly from the .xlsx)
    app/data/retrofit_catalogue.json measures, evidence, calibration factors, indicative costs

Run after train_epc.py, train_need.py and calibrate_effects.py.
"""
from __future__ import annotations

import json

import pandas as pd

from common import BACKEND, DATASETS, MODELS

DESNZ_FILE = "ghg-conversion-factors-2026-flat-format-revised.xlsx"
SRC = ("DESNZ UK Government GHG Conversion Factors for Company Reporting 2026, flat file "
       f"({DESNZ_FILE}), sheet 'Factors by Category'")
COST_SRC = "EPC recommendations 2021-2026 'indicative_cost' (count-weighted median low/high over all recommendation rows)"


def emission_factors() -> dict:
    df = pd.read_excel(DATASETS / DESNZ_FILE, sheet_name="Factors by Category", header=5)
    g = lambda i: float(df.loc[df.ID == i, "GHG Conversion Factor 2026"].iloc[0])  # noqa: E731
    gen, td = g("7_400_4000_5_1"), g("13_402_4000_5_1")
    return {"_doc": "kg CO2e per kWh, read directly from the DESNZ 2026 flat file by training/build_reference_data.py. "
                    "Electricity = 'Electricity: UK' generated (Scope 2) + T&D losses (Scope 3), because a home's meter imports "
                    "include the grid losses upstream. Fuels use the gross calorific value (Gross CV) factor, matching how UK gas "
                    "bills and meters report kWh. Direct factors only (no well-to-tank).",
            "factors": {
                "electricity": {"kg_co2e_per_kwh": round(gen + td, 5), "source": SRC, "status": "verified_official",
                                "basis": f"UK electricity generated {gen} (ID 7_400_4000_5_1) + T&D losses {td} (ID 13_402_4000_5_1)"},
                "gas": {"kg_co2e_per_kwh": g("1_100_1004_6_1"), "source": SRC, "status": "verified_official",
                        "basis": "Natural gas, kWh (Gross CV), ID 1_100_1004_6_1"},
                "oil": {"kg_co2e_per_kwh": g("1_101_1010_6_1"), "source": SRC, "status": "verified_official",
                        "basis": "Burning oil (kerosene), kWh (Gross CV), ID 1_101_1010_6_1"},
                "lpg": {"kg_co2e_per_kwh": g("1_100_1003_6_1"), "source": SRC, "status": "verified_official",
                        "basis": "LPG, kWh (Gross CV), ID 1_100_1003_6_1"}}}


def catalogue() -> dict:
    costs = json.load(open(MODELS / "retrofit_costs.json"))["measures"]
    need = json.load(open(MODELS / "retrofit_effects_need.json"))["effects"]
    k = json.load(open(MODELS / "retrofit_calibration.json"))["k"]
    c = lambda m: None if m not in costs else {"low": costs[m]["low_gbp"], "high": costs[m]["high_gbp"]}  # noqa: E731

    def metered(m):
        e = need[m]
        return (f"{100 * e['reduction_frac']:.1f}% of annual {'gas' if e['fuel'] == 'gas' else 'grid electricity'}, 95% CI "
                f"{100 * e['reduction_ci95_frac'][0]:.1f}-{100 * e['reduction_ci95_frac'][1]:.1f}%, n={e['n_treated']}")

    def fabric(rid, name, order, change, target, kk, src):
        return {"id": rid, "name": name, "install_order": order,
                "impact": {"quantity": "space_heating_demand", "method": "epc_counterfactual", "change": change,
                           "calibration_k": round(k[kk], 3)},
                "target_state": target, "indicative_cost_gbp": c(kk), "cost_source": COST_SRC, "impact_source": src,
                "status": "implemented"}
    pv = need["solar_pv"]
    return {"_doc": "Retrofit catalogue. Effects are computed per home by the savings engine; this file says HOW and FROM WHAT "
                    "EVIDENCE. Built by training/build_reference_data.py. 'install_order' encodes interaction sequencing "
                    "(fabric -> controls -> heating system -> generation).",
            "retrofits": [
                fabric("loft_insulation", "Roof or loft insulation (to 270 mm)", 1, {"loft_mm": 270}, {"loft_mm": 270}, "loft_insulation",
                       f"Home-specific: EPC heating-demand model (1.22M homes) with loft 270 mm vs today, scaled by k={k['loft_insulation']:.2f} "
                       f"so the average matches the METERED NEED before/after effect ({metered('loft_insulation')})"),
                fabric("cavity_wall_insulation", "Cavity wall insulation", 1, {"wall_type": "cavity_filled"}, {"wall_type": "cavity_filled"},
                       "cavity_wall_insulation",
                       f"Home-specific: EPC heating-demand model, filled vs unfilled cavity, scaled by k={k['cavity_wall_insulation']:.2f} "
                       f"to the METERED NEED effect ({metered('cavity_wall_insulation')})"),
                fabric("solid_wall_insulation", "Solid wall insulation (internal or external)", 1, {"wall_type": "solid_insulated"},
                       {"wall_type": "solid_insulated"}, "solid_wall_insulation",
                       f"Home-specific: EPC heating-demand model, insulated vs uninsulated solid wall, scaled by k={k['solid_wall_insulation']:.2f} "
                       "(mean of the loft and cavity metered calibrations; no metered evidence for this measure in NEED)"),
                fabric("double_glazing", "Double glazing", 2, {"glazing_type": "double", "glazed_proportion_pct": 100},
                       {"glazing_type": "double", "glazed_proportion_pct": 100}, "double_glazing",
                       f"Home-specific: EPC heating-demand model, full double glazing vs today, scaled by k={k['double_glazing']:.2f} "
                       "(mean metered calibration; no metered evidence for glazing in NEED)"),
                {**fabric("smart_thermostat", "Heating controls upgrade (smart thermostat, room thermostat and TRVs)", 3,
                          {"smart_controls": "smart_thermostat"}, {"smart_controls": "smart_thermostat"}, "smart_heating_controls",
                          f"Home-specific: EPC heating-demand model, today's controls vs full standard controls (programmer, room thermostat "
                          f"and TRVs; RdSAP's level for a smart thermostat), scaled by k={k['smart_heating_controls']:.2f}. The EPC top level "
                          "'time and temperature zone control' is NOT used as the target: it occurs mostly in new builds, so its learned "
                          "effect is confounded. Extra savings from smart features (learning, occupancy) are not measurable in our data."),
                 "indicative_cost_gbp": c("smart_heating_controls")},
                {"id": "heat_pump", "name": "Air source heat pump", "install_order": 4,
                 "impact": {"quantity": "heating_fuel_switch", "boiler_efficiency": 0.84, "scop": 2.80},
                 "target_state": {"heating_system": "heat_pump", "heating_fuel": "electricity"},
                 "indicative_cost_gbp": {"median": 13041},
                 "cost_source": "Median installed cost of an air source heat pump under the Boiler Upgrade Scheme, before grant (Nesta "
                                "analysis of DESNZ BUS statistics, 'Four years of the Boiler Upgrade Scheme in four charts'). Not from our datasets.",
                 "impact_source": "Per-fuel physics: heat delivered = gas x 0.84 (typical fossil heating efficiency quoted by the Heat Pump "
                                  "Association from the DESNZ Electrification of Heat demonstration); added electricity = heat / 2.80 (median "
                                  "air-source heat pump SPF, H4 boundary, Electrification of Heat interim data, Energy Systems Catapult). "
                                  "Not measured in our datasets.",
                 "status": "implemented"},
                {"id": "solar_pv", "name": "Solar panels (PV)", "install_order": 5,
                 "impact": {"quantity": "grid_electricity_imports", "reduction_frac": pv["reduction_frac"], "range": pv["reduction_ci95_frac"]},
                 "target_state": {"solar_pv_kwp": 4.0}, "indicative_cost_gbp": c("solar_pv"),
                 "cost_source": COST_SRC + " (EPC recommendation is typically a 2.5 kWp system)",
                 "impact_source": f"METERED: NEED before/after effect of PV installs on annual grid electricity ({metered('solar_pv')}). "
                                  "System size is not recorded in NEED; the 4 kWp target is used only for the score and rating.",
                 "status": "implemented"}]}


def main() -> None:
    data = BACKEND / "app" / "data"
    (data / "emission_factors.json").write_text(json.dumps(emission_factors(), indent=2))
    (data / "retrofit_catalogue.json").write_text(json.dumps(catalogue(), indent=2))
    print("wrote", data / "emission_factors.json", "and", data / "retrofit_catalogue.json")


if __name__ == "__main__":
    main()
