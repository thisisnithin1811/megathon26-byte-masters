"""Generate the SYNTHETIC demo properties in app/data/sample_properties.json.

Each record covers one scenario the organisers say they may test (missing data, infeasible or
interacting retrofits, heat pump raising electricity, zero baseline, large-but-efficient home).
Monthly use = annual x seasonal profile (from app/engines/energy.py) x small deterministic noise.
These records are NOT real homes. Replace with the full generator calibrated on NEED.
Run:  python scripts/make_samples.py
"""
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.engines.energy import SEASONAL_WEIGHTS  # noqa: E402

random.seed(42)
MONTHS = [f"2025-{m:02d}" for m in range(10, 13)] + [f"2026-{m:02d}" for m in range(1, 10)]  # Oct 2025 - Sep 2026


def monthly(elec_yr, gas_yr, drop=()):
    rows = []
    for mk in MONTHS:
        mo = int(mk[-2:])
        e = elec_yr * SEASONAL_WEIGHTS["electricity"][mo - 1] * random.uniform(0.95, 1.05)
        g = gas_yr * SEASONAL_WEIGHTS["gas"][mo - 1] * random.uniform(0.95, 1.05)
        rows.append({"month": mk, "electricity_kwh": round(e, 1), "gas_kwh": round(g, 1)})
    return [r for r in rows if r["month"] not in drop]


def base(pid, **kw):
    p = {"property_id": pid, "customer_id": f"C{pid[1:]}", "data_label": "synthetic demo record",
         "energy_rating": {}, "heating": {}, "insulation": {}, "glazing": {}, "renewables": {"solar_pv_kwp": 0.0, "solar_thermal": False},
         "smart_controls": "unknown", "current_value": {}, "constraints": {}, "completed_retrofits": []}
    p.update(kw)
    return p


props = [
    base("P10001", display_name="1950s semi, Leeds", scenario_note="Brief example: rating E, poor insulation, gas boiler, single glazing",
         property_type="semi_detached", year_built=1954, floor_area_m2=88, bedrooms=3, region="Yorkshire and The Humber",
         postcode_district="LS8", energy_rating={"band": "E", "sap_score": 47, "certificate_date": "2024-03-12"},
         heating={"system": "non_condensing_gas_boiler", "fuel": "gas", "boiler_age_years": 19},
         insulation={"roof_type": "pitched", "loft_mm": 50, "wall_type": "solid_uninsulated"},
         glazing={"type": "single", "glazed_proportion_pct": 0}, smart_controls="programmer",
         current_value={"estimate_gbp": 350000, "valuation_date": "2026-09-30", "source": "placeholder baseline (synthetic)"},
         constraints={"outdoor_space_for_heat_pump": True, "roof_orientation": "south"},
         energy_usage=monthly(4800, 16500)),
    base("P10002", display_name="New-build flat, Manchester", scenario_note="Efficient flat: few feasible upgrades",
         property_type="flat", year_built=2019, floor_area_m2=62, bedrooms=2, region="North West", postcode_district="M4",
         energy_rating={"band": "B", "sap_score": 84}, heating={"system": "condensing_gas_boiler", "fuel": "gas", "boiler_age_years": 6},
         insulation={"roof_type": "dwelling_above", "wall_type": "cavity_filled"}, glazing={"type": "double", "glazed_proportion_pct": 100},
         smart_controls="programmer_roomstat_trvs", current_value={"estimate_gbp": 215000, "source": "placeholder baseline (synthetic)"},
         constraints={"outdoor_space_for_heat_pump": False}, energy_usage=monthly(2300, 4200)),
    base("P10003", display_name="Large detached, Surrey", scenario_note="Large home: high total use but moderate intensity",
         property_type="detached", year_built=2005, floor_area_m2=240, bedrooms=5, region="South East", postcode_district="GU1",
         energy_rating={"band": "C", "sap_score": 72}, heating={"system": "condensing_gas_boiler", "fuel": "gas", "boiler_age_years": 9},
         insulation={"roof_type": "pitched", "loft_mm": 250, "wall_type": "cavity_filled"}, glazing={"type": "double", "glazed_proportion_pct": 100},
         smart_controls="programmer_roomstat", current_value={"estimate_gbp": 920000, "source": "placeholder baseline (synthetic)"},
         constraints={"outdoor_space_for_heat_pump": True, "roof_orientation": "east_west"}, energy_usage=monthly(6200, 21000)),
    base("P10004", display_name="Terrace with gaps in data, Bristol", scenario_note="Missing months and missing fields",
         property_type="terraced", year_built=1905, floor_area_m2=None, bedrooms=2, region="South West", postcode_district="BS5",
         energy_rating={"band": "D"}, heating={"system": "condensing_gas_boiler", "fuel": "gas"},
         insulation={"roof_type": "pitched", "loft_mm": None, "wall_type": "unknown"}, glazing={"type": "partial_double", "glazed_proportion_pct": 60},
         smart_controls="unknown", current_value={}, constraints={"roof_orientation": "unknown"},
         energy_usage=monthly(3100, 11800, drop=("2025-11", "2026-02", "2026-07"))),
    base("P10005", display_name="Listed cottage, York", scenario_note="Listed building: heritage limits",
         property_type="detached", year_built=1820, floor_area_m2=110, bedrooms=3, region="Yorkshire and The Humber", postcode_district="YO1",
         energy_rating={"band": "F", "sap_score": 33}, heating={"system": "non_condensing_gas_boiler", "fuel": "gas", "boiler_age_years": 22},
         insulation={"roof_type": "pitched", "loft_mm": 100, "wall_type": "solid_uninsulated"}, glazing={"type": "single"},
         smart_controls="none", current_value={"estimate_gbp": 410000, "source": "placeholder baseline (synthetic)"},
         constraints={"listed_building": True, "conservation_area": True, "outdoor_space_for_heat_pump": True, "roof_orientation": "south"},
         energy_usage=monthly(3900, 19500)),
    base("P10006", display_name="Retrofitted semi, Cambridge", scenario_note="Already has heat pump and solar: highly efficient",
         property_type="semi_detached", year_built=1985, floor_area_m2=95, bedrooms=3, region="East of England", postcode_district="CB4",
         energy_rating={"band": "A", "sap_score": 93}, heating={"system": "heat_pump", "fuel": "electricity"},
         insulation={"roof_type": "pitched", "loft_mm": 300, "wall_type": "cavity_filled"}, glazing={"type": "triple", "glazed_proportion_pct": 100},
         renewables={"solar_pv_kwp": 4.2, "solar_thermal": False, "pv_self_consumed_kwh": 1500}, smart_controls="smart_zoned",
         current_value={"estimate_gbp": 480000, "source": "placeholder baseline (synthetic)"},
         constraints={"outdoor_space_for_heat_pump": True, "roof_orientation": "south"}, energy_usage=monthly(4400, 0)),
    base("P10007", display_name="Empty flat, London", scenario_note="Zero baseline energy: improvement potential unavailable",
         property_type="flat", year_built=1972, floor_area_m2=55, bedrooms=1, region="London", postcode_district="E8",
         energy_rating={"band": "D", "sap_score": 60}, heating={"system": "direct_electric", "fuel": "electricity"},
         insulation={"roof_type": "dwelling_above", "wall_type": "cavity_unfilled"}, glazing={"type": "double", "glazed_proportion_pct": 100},
         smart_controls="programmer", current_value={"estimate_gbp": 390000, "source": "placeholder baseline (synthetic)"},
         energy_usage=[{"month": m, "electricity_kwh": 0.0, "gas_kwh": 0.0} for m in MONTHS]),
    base("P10008", display_name="Storage-heated bungalow, Norfolk", scenario_note="Electric heating: heat pump cuts electricity",
         property_type="bungalow", year_built=1968, floor_area_m2=78, bedrooms=2, region="East of England", postcode_district="NR12",
         energy_rating={"band": "E", "sap_score": 44}, heating={"system": "electric_storage", "fuel": "electricity"},
         insulation={"roof_type": "pitched", "loft_mm": 150, "wall_type": "cavity_filled"}, glazing={"type": "double", "glazed_proportion_pct": 100},
         smart_controls="none", current_value={"estimate_gbp": 265000, "source": "placeholder baseline (synthetic)"},
         constraints={"outdoor_space_for_heat_pump": True, "roof_orientation": "south"}, energy_usage=monthly(9800, 0)),
]

out = ROOT / "app" / "data" / "sample_properties.json"
out.write_text(json.dumps({"_doc": "SYNTHETIC demo records generated by scripts/make_samples.py. Not real homes.",
                           "properties": props}, indent=2))
print(f"wrote {len(props)} properties -> {out}")
