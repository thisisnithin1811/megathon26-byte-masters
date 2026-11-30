"""Green Home Score: S = sum_k w_k * s_k with the FIXED weights from the PS2 brief.

Every sub-score mapping below is monotonic (a better state never scores lower) and is
unit-tested in tests/test_score.py. Anchors come from the TRAINING split only (no leakage):
the energy-intensity anchors are the 5th/95th percentiles of metered NEED homes.

When an input is missing we do NOT treat it as zero. We use a documented default (or a model
estimate, e.g. SAP from the EPC model) for the point score and report a score range.

Double counting (brief, section 2): "Energy efficiency" uses ONLY the recorded EPC rating;
"Energy use per m2" uses ONLY metered (annualised) purchased energy + PV self-use per m2.
Insulation, heating, glazing, renewables and controls each read their own input. The EPC rating
itself reflects fabric and heating, so those inputs influence two components; we accept this
because the brief fixes the weights and asks for both the rating and the physical features.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

WEIGHTS = {  # fixed by the brief, must sum to 1
    "energy_efficiency": 0.25,
    "consumption_intensity": 0.20,
    "insulation": 0.15,
    "heating_system": 0.15,
    "glazing": 0.10,
    "renewables": 0.10,
    "smart_controls": 0.05,
}
LABELS = {
    "energy_efficiency": "Energy efficiency (EPC rating)",
    "consumption_intensity": "Energy use per m²",
    "insulation": "Insulation",
    "heating_system": "Heating system",
    "glazing": "Windows and glazing",
    "renewables": "Renewable energy",
    "smart_controls": "Smart energy management",
}
assert abs(sum(WEIGHTS.values()) - 1.0) < 1e-9

CLASS_BANDS = [(80, "Highly efficient"), (65, "Good"), (50, "Moderate"), (30, "Poor"), (0, "Very poor")]

# --- s1: EPC rating -------------------------------------------------------------
# SAP band boundaries (A 92+, B 81-91, C 69-80, D 55-68, E 39-54, F 21-38, G 1-20); midpoint if only band known.
BAND_MIDPOINT = {"A": 96.0, "B": 86.0, "C": 74.5, "D": 61.5, "E": 46.5, "F": 29.5, "G": 10.5}
BAND_FLOOR = [(92, "A"), (81, "B"), (69, "C"), (55, "D"), (39, "E"), (21, "F"), (1, "G")]

# --- s2: intensity anchors = P5 / P95 of metered NEED homes (train split) ----------------
_NEED_META = Path(__file__).resolve().parents[2] / "models" / "need_meta.json"
INTENSITY_BEST, INTENSITY_WORST = (tuple(json.loads(_NEED_META.read_text(encoding="utf-8"))["intensity_anchors_kwh_m2"])
                                   if _NEED_META.exists() else (62.0, 303.0))  # kWh per m2 per year

# --- s3: insulation ----------------------------------------------------------------
LOFT_POINTS = [(0, 0.0), (100, 50.0), (200, 80.0), (270, 100.0)]  # mm -> sub-score
WALL_POINTS = {"cavity_filled": 100.0, "solid_insulated": 90.0, "cavity_unfilled": 25.0, "solid_uninsulated": 10.0}
ROOF_SHARE, WALL_SHARE = 0.4, 0.6  # ASSUMPTION: share of fabric heat loss

# --- s4: heating = carbon per kWh of delivered heat (lower is better) -----------------
SEASONAL_EFFICIENCY = {
    "heat_pump": 2.80,                  # median ASHP SPF (H4), Electrification of Heat interim data (ES Catapult)
    "condensing_gas_boiler": 0.84,      # typical fossil heating efficiency quoted from EoH by the Heat Pump Association
    "non_condensing_gas_boiler": 0.75,  # ASSUMPTION (no cited source): older non-condensing boiler
    "oil_boiler": 0.84, "lpg_boiler": 0.84,  # ASSUMPTION: same as the cited fossil-boiler figure
    "electric_storage": 1.0, "direct_electric": 1.0,  # physics: resistive heat, 1 kWh in = 1 kWh heat
}
SYSTEM_FUEL = {"heat_pump": "electricity", "condensing_gas_boiler": "gas", "non_condensing_gas_boiler": "gas",
               "electric_storage": "electricity", "direct_electric": "electricity", "oil_boiler": "oil",
               "lpg_boiler": "lpg"}
CARBON_WORST = 0.30  # ANCHOR, kg CO2e per kWh delivered heat -> sub-score 0

# --- s5: glazing ---------------------------------------------------------------------
GLAZING_POINTS = {"single": 0.0, "secondary": 50.0, "double": 80.0, "triple": 100.0}

# --- s7: controls ----------------------------------------------------------------------
CONTROL_POINTS = {"none": 0.0, "programmer": 25.0, "programmer_roomstat": 50.0,
                  "programmer_roomstat_trvs": 70.0, "smart_thermostat": 90.0, "smart_zoned": 100.0}

# Defaults used for MISSING inputs: (point default, worst, best)
MISSING = {k: (50.0, 0.0, 100.0) for k in WEIGHTS}

_EF = json.loads((Path(__file__).resolve().parent.parent / "data" / "emission_factors.json").read_text(encoding="utf-8"))["factors"]


def _interp(x: float, pts: List[Tuple[float, float]]) -> float:
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return pts[-1][1]


def sap_to_band(sap: float) -> str:
    for floor, band in BAND_FLOOR:
        if sap >= floor:
            return band
    return "G"


def classify(score: int) -> str:
    for floor, name in CLASS_BANDS:
        if score >= floor:
            return name
    return "Very poor"


# ---- individual sub-score functions: return (score or None if missing, summary) ----
def s_energy_efficiency(rating: dict) -> Tuple[Optional[float], str]:
    if rating.get("sap_score") is not None:
        return float(min(100, max(0, rating["sap_score"]))), f"SAP {rating['sap_score']} (band {sap_to_band(rating['sap_score'])})"
    if rating.get("band"):
        return BAND_MIDPOINT[rating["band"]], f"EPC band {rating['band']} (band midpoint used)"
    return None, "EPC rating missing"


def s_intensity(intensity: Optional[float]) -> Tuple[Optional[float], str]:
    if intensity is None:
        return None, "Energy use per m² unavailable"
    s = 100.0 * (INTENSITY_WORST - intensity) / (INTENSITY_WORST - INTENSITY_BEST)
    return float(min(100, max(0, s))), f"{intensity:.0f} kWh/m²/yr"


def s_insulation(ins: dict) -> Tuple[Optional[float], str]:
    roof_type, loft, wall = ins.get("roof_type", "unknown"), ins.get("loft_mm"), ins.get("wall_type", "unknown")
    wall_s = WALL_POINTS.get(wall)
    if roof_type == "dwelling_above":
        roof_s, roof_txt = None, "home above (no roof)"
    elif roof_type == "pitched" and loft is not None:
        roof_s, roof_txt = _interp(loft, LOFT_POINTS), f"loft {loft} mm"
    else:
        roof_s, roof_txt = None, "roof insulation unknown"
    if wall_s is None and roof_s is None:
        return None, "Insulation unknown"
    if roof_type == "dwelling_above":
        if wall_s is None:
            return None, "Wall insulation unknown"
        return wall_s, f"{wall.replace('_', ' ')}; {roof_txt}"
    if wall_s is None or roof_s is None:
        return None, f"{roof_txt}; wall {wall.replace('_', ' ')} (partly unknown)"
    return ROOF_SHARE * roof_s + WALL_SHARE * wall_s, f"{roof_txt}; {wall.replace('_', ' ')}"


def delivered_heat_carbon(system: str) -> Optional[float]:
    if system not in SEASONAL_EFFICIENCY:
        return None
    return _EF[SYSTEM_FUEL[system]]["kg_co2e_per_kwh"] / SEASONAL_EFFICIENCY[system]


def s_heating(heating: dict) -> Tuple[Optional[float], str]:
    system = heating.get("system")
    if system == "none":
        return 0.0, "No heating system recorded"
    c = delivered_heat_carbon(system) if system else None
    if c is None:
        return None, f"Heating system {system or 'unknown'} (no factor loaded)"
    c_best = delivered_heat_carbon("heat_pump")
    s = 100.0 * (CARBON_WORST - c) / (CARBON_WORST - c_best)
    return float(min(100, max(0, s))), f"{system.replace('_', ' ')} ({c:.3f} kg CO₂e per kWh of heat)"


def s_glazing(gl: dict) -> Tuple[Optional[float], str]:
    t, p = gl.get("type", "unknown"), gl.get("glazed_proportion_pct")
    if t == "partial_double":
        if p is None:
            return None, "Partly double glazed (share unknown)"
        return GLAZING_POINTS["double"] * p / 100.0, f"{p:.0f}% double glazed"
    if t not in GLAZING_POINTS:
        return None, "Glazing unknown"
    s = GLAZING_POINTS[t]
    if t in ("double", "triple") and p is not None and p < 100:
        s = s * p / 100.0
    return s, f"{t} glazing" + (f" ({p:.0f}% of windows)" if p is not None and p < 100 else "")


def s_renewables(ren: dict) -> Tuple[Optional[float], str]:
    kwp, thermal = ren.get("solar_pv_kwp", 0) or 0, ren.get("solar_thermal", False)
    s = min(100.0, 25.0 * kwp + (15.0 if thermal else 0.0))  # ASSUMPTION: 4 kWp PV = full marks
    txt = f"{kwp:g} kWp solar PV" if kwp else "No solar PV"
    return s, txt + ("; solar hot water" if thermal else "")


def s_controls(ctrl: str) -> Tuple[Optional[float], str]:
    if ctrl not in CONTROL_POINTS:
        return None, "Heating controls unknown"
    return CONTROL_POINTS[ctrl], ctrl.replace("_", " ").replace("trvs", "TRVs").replace("roomstat", "room thermostat")


def compute_score(prop: dict, intensity: Optional[float], estimates: Optional[Dict] = None) -> Dict:
    """estimates: optional {component: (value, low, high, summary)} model estimates for missing inputs."""
    estimates = estimates or {}
    raw = {
        "energy_efficiency": s_energy_efficiency(prop.get("energy_rating", {})),
        "consumption_intensity": s_intensity(intensity),
        "insulation": s_insulation(prop.get("insulation", {})),
        "heating_system": s_heating(prop.get("heating", {})),
        "glazing": s_glazing(prop.get("glazing", {})),
        "renewables": s_renewables(prop.get("renewables", {})),
        "smart_controls": s_controls(prop.get("smart_controls", "unknown")),
    }
    comps, total, low, high, imputed = [], 0.0, 0.0, 0.0, []
    for k, (s, summary) in raw.items():
        w = WEIGHTS[k]
        is_imp = s is None
        if is_imp and k in estimates:
            imputed.append(k)
            s_used, lo, hi, summary = estimates[k]
        elif is_imp:
            point, worst, best = MISSING[k]
            imputed.append(k)
            s_used, lo, hi = point, worst, best
            summary += " - default used"
        else:
            s_used = lo = hi = s
        total += w * s_used
        low += w * lo
        high += w * hi
        comps.append({"key": k, "label": LABELS[k], "weight": w, "sub_score": round(s_used, 1),
                      "contribution": round(w * s_used, 2), "points_lost": round(w * (100 - s_used), 2),
                      "input_summary": summary, "imputed": is_imp})
    score = int(round(total))
    return {"score": score, "score_unrounded": round(total, 2), "classification": classify(score),
            "score_range": {"low": int(round(low)), "high": int(round(high))},
            "components": comps, "imputed_components": imputed}
