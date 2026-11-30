"""Shared feature mapping, used by BOTH training and the live API.

Training reads EPC certificates; the API receives a PropertyInput. Both are turned into the same
feature columns here, so a model never sees a feature at prediction time that it was not trained on
(and never sees a field that is unavailable at prediction time).

EPC text fields (walls, roof, windows, heating, controls) are free text. The parsing rules below are
documented keyword rules; anything they cannot read becomes missing (NaN), never zero.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

FEATURES = ["ptype", "year_built", "floor_area", "region", "wall_construction", "wall_insulated",
            "roof_type", "loft_mm", "glazing_level", "glazing_coverage", "heat_system", "main_fuel",
            "controls_level", "pv_pct", "solar_thermal", "lodgement_year"]
CATEGORICAL = ["ptype", "region", "wall_construction", "roof_type", "heat_system", "main_fuel"]
# +1 = a higher value can never lower the predicted SAP (and never raise heating cost: the sign flips there)
MONOTONE_SAP = {"wall_insulated": 1, "loft_mm": 1, "glazing_level": 1, "glazing_coverage": 1,
                "controls_level": 1, "pv_pct": 1, "solar_thermal": 1}
CATEGORIES = {
    "ptype": ["detached", "semi_detached", "terraced", "flat", "bungalow"],
    "region": ["E12000001", "E12000002", "E12000003", "E12000004", "E12000005", "E12000006", "E12000007",
               "E12000008", "E12000009", "W92000004"],
    "wall_construction": ["cavity", "solid", "timber", "system", "modern"],
    "roof_type": ["pitched", "flat", "dwelling_above", "room_in_roof", "thatched", "modern"],
    "heat_system": ["heat_pump", "condensing_gas_boiler", "non_condensing_gas_boiler", "electric_storage",
                    "direct_electric", "oil_boiler", "lpg_boiler", "community", "solid_fuel", "other"],
    "main_fuel": ["gas", "electricity", "oil", "lpg", "solid", "biomass", "community", "other"],
}
REFERENCE_YEAR = 2025  # EPC fuel-price/method year assumed for live predictions (latest complete year)

REGION_NAMES = {
    "north east": "E12000001", "north west": "E12000002", "yorkshire and the humber": "E12000003",
    "yorkshire": "E12000003", "east midlands": "E12000004", "west midlands": "E12000005",
    "east": "E12000006", "east of england": "E12000006", "london": "E12000007", "south east": "E12000008",
    "south west": "E12000009", "wales": "W92000004",
}
REGION_LABELS = {v: k.title() for k, v in REGION_NAMES.items() if k not in ("yorkshire", "east of england")}


# --------------------------------------------------------------------------------------------
# Property-level split (train 70 / validation 15 / test 15). Same rule everywhere.
# --------------------------------------------------------------------------------------------
def split_of(key: str) -> str:
    h = int(hashlib.md5(key.encode("utf-8")).hexdigest()[:8], 16) % 100
    return "train" if h < 70 else ("val" if h < 85 else "test")


# --------------------------------------------------------------------------------------------
# EPC text parsers (vectorised over a pandas Series of lower-case strings)
# --------------------------------------------------------------------------------------------
def _lower(s: pd.Series) -> pd.Series:
    return s.fillna("").astype(str).str.lower()


def parse_ptype(property_type: pd.Series, built_form: pd.Series) -> pd.Series:
    pt, bf = _lower(property_type), _lower(built_form)
    out = pd.Series(np.nan, index=pt.index, dtype=object)
    out[pt.isin(["flat", "maisonette"])] = "flat"
    out[pt == "bungalow"] = "bungalow"
    house = pt == "house"
    out[house & (bf == "detached")] = "detached"
    out[house & (bf == "semi-detached")] = "semi_detached"
    out[house & bf.str.contains("terrace")] = "terraced"
    return out


def parse_year(age_band: pd.Series) -> pd.Series:
    def one(s: str) -> float:
        s = s.lower()
        yrs = [int(y) for y in re.findall(r"(1[6-9]\d\d|20[0-3]\d)", s)]
        if not yrs:
            return np.nan
        if "before" in s or "pre-" in s:
            return float(yrs[0] - 10)
        if "onwards" in s or "post-" in s:
            return float(yrs[0] + 3)
        return float(sum(yrs[:2]) / len(yrs[:2]))
    return age_band.fillna("").astype(str).map(one)


def parse_walls(desc: pd.Series):
    d = _lower(desc)
    cons = pd.Series(np.nan, index=d.index, dtype=object)
    cons[d.str.startswith("cavity")] = "cavity"
    cons[d.str.contains(r"solid brick|sandstone|limestone|granite|whin|stone|cob", regex=True)] = "solid"
    cons[d.str.startswith("timber")] = "timber"
    cons[d.str.startswith("system built")] = "system"
    u = pd.to_numeric(d.str.extract(r"thermal transmittance\s*=?\s*([0-9]*\.?[0-9]+)")[0], errors="coerce")
    cons[u.notna()] = "modern"
    ins = pd.Series(np.nan, index=d.index, dtype=float)
    ins[d.str.contains("no insulation")] = 0.0
    ins[d.str.contains("partial insulation")] = 0.5
    ins[d.str.contains(r"filled cavity|with external insulation|with internal insulation|, insulated", regex=True)] = 1.0
    ins[u.notna()] = (u[u.notna()] <= 0.6).astype(float)
    return cons, ins


def parse_roof(desc: pd.Series):
    d = _lower(desc)
    rt = pd.Series(np.nan, index=d.index, dtype=object)
    rt[d.str.startswith("pitched")] = "pitched"
    rt[d.str.startswith("flat")] = "flat"
    rt[d.str.contains("dwelling above|premises above", regex=True)] = "dwelling_above"
    rt[d.str.startswith("roof room")] = "room_in_roof"
    rt[d.str.startswith("thatched")] = "thatched"
    rt[d.str.contains("thermal transmittance")] = "modern"
    mm = d.str.extract(r"(\d+)\s*\+?\s*mm")[0].astype(float)
    mm[(rt == "pitched") & d.str.contains("no insulation")] = 0.0
    mm[(rt == "pitched") & d.str.contains("limited insulation")] = 25.0  # ASSUMPTION: "limited" ~ 25 mm
    mm[rt != "pitched"] = np.nan
    return rt, mm.clip(upper=400)


def parse_windows(desc: pd.Series, multi_glaze: pd.Series):
    d = _lower(desc)
    level = pd.Series(np.nan, index=d.index, dtype=float)
    level[d.str.contains("single glazed") & ~d.str.contains("double|secondary|multiple", regex=True)] = 0.0
    level[d.str.contains("secondary")] = 1.0
    level[d.str.contains(r"double|multiple|dwbl|lluosog", regex=True)] = 2.0
    level[d.str.contains(r"high performance|triple|perfformiad", regex=True)] = 3.0
    cov = pd.to_numeric(multi_glaze, errors="coerce")
    guess = pd.Series(np.nan, index=d.index, dtype=float)
    guess[d.str.contains(r"fully|full |throughout|high performance|llawn|ym mhobman", regex=True)] = 100.0
    guess[d.str.contains("mostly")] = 75.0
    guess[d.str.contains("partial|rhannol", regex=True)] = 50.0
    guess[d.str.contains("some ")] = 25.0
    guess[level == 0] = 0.0
    cov = cov.where(cov.notna(), guess)
    return level, cov.clip(0, 100)


def parse_heating(mainheat: pd.Series, main_fuel: pd.Series, eff: pd.Series):
    h, f, e = _lower(mainheat), _lower(main_fuel), _lower(eff)
    fuel = pd.Series("other", index=h.index, dtype=object)
    fuel[f.str.contains("gas") & ~f.str.contains("lpg")] = "gas"
    fuel[f.str.contains("electric")] = "electricity"
    fuel[f.str.contains(r"\boil\b", regex=True)] = "oil"
    fuel[f.str.contains("lpg")] = "lpg"
    fuel[f.str.contains(r"coal|anthracite|smokeless|mineral", regex=True)] = "solid"
    fuel[f.str.contains(r"wood|biomass|pellet", regex=True)] = "biomass"
    fuel[f.str.contains(r"\(community\)|community network", regex=True)] = "community"
    sysm = pd.Series("other", index=h.index, dtype=object)
    boiler = h.str.contains(r"boiler|warm air", regex=True)
    sysm[boiler & h.str.contains("mains gas")] = "non_condensing_gas_boiler"
    sysm[boiler & h.str.contains("mains gas") & e.isin(["good", "very good"])] = "condensing_gas_boiler"
    sysm[boiler & h.str.contains(r"\boil\b", regex=True)] = "oil_boiler"
    sysm[boiler & h.str.contains("lpg")] = "lpg_boiler"
    sysm[boiler & h.str.contains(r"coal|smokeless|anthracite|wood|dual fuel", regex=True)] = "solid_fuel"
    sysm[h.str.contains("storage heater")] = "electric_storage"
    sysm[h.str.contains(r"room heaters, electric|electric underfloor|electric ceiling|portable electric|electric heaters assumed|electricaire|boiler and radiators, electric|boiler and underfloor heating, electric", regex=True)] = "direct_electric"
    sysm[h.str.contains("community")] = "community"
    sysm[h.str.contains("heat pump")] = "heat_pump"
    fuel[sysm == "heat_pump"] = "electricity"
    return sysm, fuel


def parse_controls(desc: pd.Series) -> pd.Series:
    d = _lower(desc)
    lvl = pd.Series(np.nan, index=d.index, dtype=float)
    lvl[d.str.contains(r"no thermostatic|no time or thermostatic|no stat control|^none$|manual charge", regex=True)] = 0.0
    lvl[d.str.contains(r"programmer,? no room thermostat|appliance thermostat|trvs and bypass|flat rate charging, trvs|community heating, trvs", regex=True)] = 1.0
    lvl[d.str.contains(r"programmer ?and room thermostat|programmer, trvs and bypass|room thermostats? only|automatic charge|programmer and room stat|celect|trvs and flow switch", regex=True)] = 2.0
    lvl[d.str.contains(r"programmer, room ?thermostat and trvs|programmer, roomstat and trvs|at least (?:two|2) room|boiler energy manager|high heat retention|programmer and trvs|room thermostat and trvs|prog and trvs|delayed start", regex=True)] = 3.0
    lvl[d.str.contains("zone control")] = 5.0
    return lvl


def epc_features(df: pd.DataFrame) -> pd.DataFrame:
    """EPC certificate rows -> model features (training)."""
    out = pd.DataFrame(index=df.index)
    out["ptype"] = parse_ptype(df["property_type"], df["built_form"])
    out["year_built"] = parse_year(df["construction_age_band"])
    out["floor_area"] = pd.to_numeric(df["total_floor_area"], errors="coerce")
    reg = df["region"].replace({"W99999999": "W92000004"})
    out["region"] = reg.where(reg.isin(CATEGORIES["region"]))
    out["wall_construction"], out["wall_insulated"] = parse_walls(df["walls_description"])
    out["roof_type"], out["loft_mm"] = parse_roof(df["roof_description"])
    out["glazing_level"], out["glazing_coverage"] = parse_windows(df["windows_description"], df["multi_glaze_proportion"])
    out["heat_system"], out["main_fuel"] = parse_heating(df["mainheat_description"], df["main_fuel"], df["mainheat_energy_eff"])
    out["controls_level"] = parse_controls(df["mainheatcont_description"])
    out["pv_pct"] = pd.to_numeric(df["photo_supply"], errors="coerce").fillna(0.0).clip(0, 100)
    out["solar_thermal"] = (df["solar_water_heating_flag"].fillna("N") == "Y").astype(float)
    out["lodgement_year"] = pd.to_numeric(df["lodgement_date"].astype(str).str[:4], errors="coerce")
    return out


def to_model_frame(feat: pd.DataFrame) -> pd.DataFrame:
    """Fix dtypes (categoricals with a fixed category list) so training and inference match exactly."""
    X = feat[FEATURES].copy()
    for c in CATEGORICAL:
        X[c] = pd.Categorical(X[c], categories=CATEGORIES[c])
    for c in set(FEATURES) - set(CATEGORICAL):
        X[c] = pd.to_numeric(X[c], errors="coerce").astype(float)
    return X


# --------------------------------------------------------------------------------------------
# PropertyInput -> the same features (inference)
# --------------------------------------------------------------------------------------------
WALL_MAP = {"cavity_filled": ("cavity", 1.0), "cavity_unfilled": ("cavity", 0.0),
            "solid_insulated": ("solid", 1.0), "solid_uninsulated": ("solid", 0.0)}
GLAZING_MAP = {"single": 0.0, "secondary": 1.0, "partial_double": 2.0, "double": 2.0, "triple": 3.0}
CONTROLS_MAP = {"none": 0.0, "programmer": 1.0, "programmer_roomstat": 2.0, "programmer_roomstat_trvs": 3.0,
                # EPC (RdSAP) has no "smart thermostat" level: we treat it like full programmer + stat + TRVs,
                # and zoned smart control like "time and temperature zone control" (the top EPC level).
                "smart_thermostat": 3.0, "smart_zoned": 5.0}
FUEL_MAP = {"gas": "gas", "electricity": "electricity", "oil": "oil", "lpg": "lpg", "none": "other",
            "solid": "solid", "biomass": "biomass", "community": "community"}
PV_PCT_PER_KWP = 10.0  # ASSUMPTION: 4 kWp ~ 40% of roof (the median photo_supply among EPC homes with PV)


def region_code(region: Optional[str]) -> Optional[str]:
    if not region:
        return None
    r = region.strip()
    if r.upper() in CATEGORIES["region"]:
        return r.upper()
    if r.upper() == "W99999999":
        return "W92000004"
    return REGION_NAMES.get(r.lower())


def _feature_row(p: Dict) -> Dict:
    ins, gl, ren, heat = p.get("insulation") or {}, p.get("glazing") or {}, p.get("renewables") or {}, p.get("heating") or {}
    wc, wi = WALL_MAP.get(ins.get("wall_type"), (None, None))
    rt = ins.get("roof_type")
    rt = rt if rt in ("pitched", "flat", "dwelling_above") else None
    loft = ins.get("loft_mm") if rt == "pitched" else None
    gt = gl.get("type")
    level = GLAZING_MAP.get(gt)
    cov = gl.get("glazed_proportion_pct")
    if cov is None and gt is not None:
        cov = {"single": 0.0, "partial_double": 50.0}.get(gt, 100.0 if gt in GLAZING_MAP else None)
    fuel = FUEL_MAP.get(heat.get("fuel")) if heat.get("fuel") else None
    system = heat.get("system")
    if system == "heat_pump":
        fuel = "electricity"
    if system in ("none",):
        system = "other"
    kwp = ren.get("solar_pv_kwp") or 0.0
    row = {"ptype": p.get("property_type"), "year_built": p.get("year_built"), "floor_area": p.get("floor_area_m2"),
           "region": region_code(p.get("region")), "wall_construction": wc, "wall_insulated": wi,
           "roof_type": rt, "loft_mm": loft, "glazing_level": level, "glazing_coverage": cov,
           "heat_system": system, "main_fuel": fuel,
           "controls_level": CONTROLS_MAP.get(p.get("smart_controls")),
           "pv_pct": min(100.0, PV_PCT_PER_KWP * kwp), "solar_thermal": 1.0 if ren.get("solar_thermal") else 0.0,
           "lodgement_year": REFERENCE_YEAR}
    return row


def input_features(p: Dict) -> pd.DataFrame:
    return to_model_frame(pd.DataFrame([_feature_row(p)]))


def input_features_many(ps: List[Dict]) -> pd.DataFrame:
    """One model frame for many homes, so a package search predicts in one call instead of one per package."""
    return to_model_frame(pd.DataFrame([_feature_row(p) for p in ps]))


def floor_area_band(area: Optional[float]) -> Optional[int]:
    """NEED FLOOR_AREA_BAND: 1 <=50, 2 51-100, 3 101-150, 4 151-200, 5 >200."""
    if area is None or (isinstance(area, float) and math.isnan(area)):
        return None
    return 1 if area <= 50 else 2 if area <= 100 else 3 if area <= 150 else 4 if area <= 200 else 5


def age_band_need(year: Optional[float]) -> Optional[int]:
    """NEED PROP_AGE_BAND: 1 before 1930, 2 1930-1972, 3 1973-1999, 4 2000 or later."""
    if year is None or (isinstance(year, float) and math.isnan(year)):
        return None
    return 1 if year < 1930 else 2 if year <= 1972 else 3 if year <= 1999 else 4
