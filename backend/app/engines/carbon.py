"""Deterministic carbon engine: dC = sum over fuels of dE_f x EF_f (kg CO2e/yr).
dE_f = baseline - after (positive = saving). Positive dC = emissions reduction."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

FACTORS = json.loads((Path(__file__).resolve().parent.parent / "data" / "emission_factors.json").read_text(encoding="utf-8"))["factors"]
FORMULA = "dC = dE_elec x EF_elec + dE_gas x EF_gas, with dE = baseline - after (kWh/yr)"


def carbon_reduction(savings: Optional[Dict]) -> Dict:
    factors = [{"fuel": f, "kg_co2e_per_kwh": v["kg_co2e_per_kwh"], "source": v["source"], "status": v["status"]}
               for f, v in FACTORS.items()]
    if not savings or savings.get("electricity_kwh") is None or savings.get("gas_kwh") is None:
        return {"available": False, "factors": factors, "per_fuel": [], "total_kg_co2e_yr": None,
                "total_t_co2e_yr": None, "formula": FORMULA,
                "label": "Unavailable: not enough energy data to estimate savings"}
    per_fuel, total = [], 0.0
    for fuel, key in (("electricity", "electricity_kwh"), ("gas", "gas_kwh")):
        d = savings[key]
        kg = d * FACTORS[fuel]["kg_co2e_per_kwh"]
        total += kg
        per_fuel.append({"fuel": fuel, "delta_kwh": d, "delta_kg_co2e": round(kg, 1)})
    return {"available": True, "factors": factors, "per_fuel": per_fuel,
            "total_kg_co2e_yr": round(total, 1), "total_t_co2e_yr": round(total / 1000, 2),
            "formula": FORMULA, "label": "Estimate, not a guarantee"}
