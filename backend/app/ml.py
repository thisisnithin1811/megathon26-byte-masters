"""Trained-model registry: loads every model once and exposes small, documented prediction helpers.

All models live in backend/models/ and were produced by the scripts in backend/training/.
The LLM never calls these; only the engines do.

## LightGBM + XGBoost stack
For the three monotone-constrained models (SAP rating, heating demand, hedonic value) the API
blends LightGBM (production baseline) with an XGBoost companion using weights learned on the
validation split by a non-negative linear meta-learner. The experiments in experiments/RESULTS.md
showed this stack beats production LightGBM alone on every task, with monotonicity preserved
(both members obey the constraints, both weights are non-negative).

For before/after counterfactuals (sap_delta, heating_demand_ratio) the intercept cancels, so only
the weighted model deltas are summed. If models/stack_meta.json is missing (e.g. the training
script was not re-run), every function falls back to LightGBM-only and the API behaves exactly as
before. The feasibility classifiers and the NEED energy fallback remain LightGBM-only: the gains
for those tasks in the experiments were <0.2% and <1.1%, not worth the extra model files.
"""
from __future__ import annotations

import json
import logging
import math
import os
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .features import CATEGORIES, age_band_need, floor_area_band, input_features, input_features_many, region_code

try:  # native LightGBM when its DLL loads; otherwise the pure-Python tree walker over the same text models
    if os.getenv("LGBM_LITE", "0") == "1":
        raise ImportError("LGBM_LITE=1")
    import lightgbm as lgb
    _Booster = lgb.Booster
    BACKEND = "lightgbm"
except (ImportError, OSError):
    from .lgbm_lite import Booster as _Booster
    BACKEND = "lgbm_lite"

MODELS = Path(__file__).resolve().parents[1] / "models"


def _json(name: str) -> Dict:
    return json.loads((MODELS / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def booster(name: str):
    return _Booster(model_file=str(MODELS / name))


@lru_cache(maxsize=None)
def meta(name: str) -> Dict:
    return _json(name)


@lru_cache(maxsize=1)
def stack_meta() -> Optional[Dict]:
    """Weights for the LGB+XGB stack, or None if the stack training was not run or xgboost cannot load
    (then every prediction is LightGBM-only, exactly as before the stack)."""
    p = MODELS / "stack_meta.json"
    if not p.exists() or os.getenv("DISABLE_XGB_STACK", "0") == "1":
        return None
    try:
        import xgboost  # noqa: F401, PLC0415
    except (ImportError, OSError):
        return None
    return _json("stack_meta.json")


BROKEN_XGB: Dict[str, str] = {}  # model file -> load error (reported by /api/health)


@lru_cache(maxsize=None)
def xgb_model(name: str):
    """Lazy XGBoost loader: xgboost is only imported when the stack is actually used, so a backend
    installed without xgboost (e.g. legacy deployments) still runs on LightGBM alone.
    Returns None when the file cannot be loaded (missing or truncated); callers then use LightGBM only."""
    import xgboost as xgb  # noqa: PLC0415
    m = xgb.XGBRegressor()
    try:
        m.load_model(str(MODELS / name))
    except Exception as e:  # e.g. a truncated .ubj raises OSError (access violation) inside XGBoost
        BROKEN_XGB[name] = f"{type(e).__name__}: {str(e)[:120]}"
        logging.getLogger("greenhome.ml").warning("XGBoost model %s failed to load (%s); using LightGBM only", name, e)
        return None
    return m


def available() -> bool:
    return (MODELS / "sap_model.txt").exists()


def _blend_single(name: str, lgb_name: str, xgb_name: str, X: pd.DataFrame) -> float:
    """lgb_weight * lgb(X) + xgb_weight * xgb(X) + intercept.  Falls back to LightGBM-only."""
    sm = stack_meta()
    lgb_pred = float(booster(lgb_name).predict(X)[0])
    if not sm or name not in sm or xgb_model(xgb_name) is None:
        return lgb_pred
    w = sm[name]["weights"]
    return float(w["lgb"] * lgb_pred + w["xgb"] * xgb_model(xgb_name).predict(X)[0] + w["intercept"])


def _blend_delta(name: str, lgb_name: str, xgb_name: str, X0: pd.DataFrame, X1: pd.DataFrame) -> float:
    """Weighted difference. The meta-learner's intercept cancels in a difference, so only the model
    deltas are weighted. Both weights are non-negative, so a monotone change in X stays monotone."""
    sm = stack_meta()
    lgb_delta = float(booster(lgb_name).predict(X1)[0] - booster(lgb_name).predict(X0)[0])
    if not sm or name not in sm or xgb_model(xgb_name) is None:
        return lgb_delta
    w = sm[name]["weights"]
    xm = xgb_model(xgb_name)
    xgb_delta = float(xm.predict(X1)[0] - xm.predict(X0)[0])
    return w["lgb"] * lgb_delta + w["xgb"] * xgb_delta


# --------------------------------------------------------------------------------------------
# EPC models (SAP + heating demand)
# --------------------------------------------------------------------------------------------
def predict_sap(prop: Dict) -> Optional[float]:
    X = input_features(prop)
    if X[["ptype", "floor_area"]].isna().any(axis=None):
        return None
    return float(np.clip(_blend_single("sap", "sap_model.txt", "sap_xgb.ubj", X), 1, 100))


def sap_delta(before: Dict, after: Dict) -> float:
    """Counterfactual change in SAP points when only the retrofitted features change."""
    return _blend_delta("sap", "sap_model.txt", "sap_xgb.ubj", input_features(before), input_features(after))


def _blend_deltas(name: str, lgb_name: str, xgb_name: str, X0: pd.DataFrame, X1: pd.DataFrame) -> np.ndarray:
    """Row-wise _blend_delta for many (before, after) pairs in one predict call per model."""
    lgb_d = booster(lgb_name).predict(X1) - booster(lgb_name).predict(X0)
    sm = stack_meta()
    if not sm or name not in sm or xgb_model(xgb_name) is None:
        return np.asarray(lgb_d, dtype=float)
    w, xm = sm[name]["weights"], xgb_model(xgb_name)
    return w["lgb"] * lgb_d + w["xgb"] * (xm.predict(X1) - xm.predict(X0))


def sap_deltas(before: Dict, afters: List[Dict]) -> List[float]:
    """sap_delta for one home against many retrofitted versions of it (package search)."""
    if not afters:
        return []
    X0 = input_features_many([before] * len(afters))
    return [float(v) for v in _blend_deltas("sap", "sap_model.txt", "sap_xgb.ubj", X0, input_features_many(afters))]


def heating_demand_ratios(pairs: List[Tuple[Dict, Dict]]) -> List[float]:
    """heating_demand_ratio for many (before, after) pairs in one batch."""
    if not pairs:
        return []
    d = _blend_deltas("heatcost", "heatcost_model.txt", "heatcost_xgb.ubj",
                      input_features_many([b for b, _ in pairs]), input_features_many([a for _, a in pairs]))
    return [float(math.exp(v)) for v in d]


def heating_demand_ratio(before: Dict, after: Dict) -> float:
    """after / before space-heating demand (heating-cost model; same fuel and prices, so cost ratio = energy ratio)."""
    return float(math.exp(_blend_delta("heatcost", "heatcost_model.txt", "heatcost_xgb.ubj",
                                       input_features(before), input_features(after))))


FEAS_MODEL = {"loft_insulation": "loft_insulation", "cavity_wall_insulation": "cavity_wall_insulation",
              "solid_wall_insulation": "solid_wall_insulation", "double_glazing": "double_glazing",
              "smart_thermostat": "smart_heating_controls", "solar_pv": "solar_pv"}


def recommendation_probability(prop: Dict, retrofit_id: str) -> Optional[float]:
    """Share of similar homes for which the EPC assessment recommended this measure (classifier output)."""
    mid = FEAS_MODEL.get(retrofit_id)
    if mid is None:
        return None
    X = input_features(prop)
    if X[["ptype"]].isna().any(axis=None):
        return None
    return float(booster(f"feasibility_{mid}.txt").predict(X)[0])


def space_heating_share(prop: Dict, fuel_group: str) -> Tuple[float, str]:
    tab = meta("space_heating_share.json")
    ptype = prop.get("property_type")
    ab, fb = age_band_need(prop.get("year_built")), floor_area_band(prop.get("floor_area_m2"))
    for g in tab["groups"]:
        if g["fuel_group"] == fuel_group and g["ptype"] == ptype and g["age_band"] == ab and g["fa_band"] == fb:
            return g["share"], f"EPC median for {ptype} homes of this age and size (n={g['n']})"
    return tab["overall"].get(fuel_group, tab["overall"]["other"]), f"EPC median for all {fuel_group}-heated homes"


# --------------------------------------------------------------------------------------------
# NEED metered-energy models (LightGBM only; experiments showed <0.2% gain from stacking)
# --------------------------------------------------------------------------------------------
EPC_ORD_FROM_BAND = {"A": 1, "B": 1, "C": 2, "D": 3, "E": 4, "F": 5, "G": 5}


def need_frame(prop: Dict, gas_heated: Optional[bool] = None) -> Optional[pd.DataFrame]:
    nm = meta("need_meta.json")
    ins, ren, heat = prop.get("insulation") or {}, prop.get("renewables") or {}, prop.get("heating") or {}
    band = (prop.get("energy_rating") or {}).get("band")
    row = {"ptype": prop.get("property_type"), "age_band": age_band_need(prop.get("year_built")),
           "fa_band": floor_area_band(prop.get("floor_area_m2")), "region": region_code(prop.get("region")),
           "epc_ord": EPC_ORD_FROM_BAND.get(band) if band else None,
           # ASSUMPTION: NEED's LI_FLAG (scheme loft top-up) ~ at least 150 mm of loft insulation today
           "li_flag": 1.0 if ins.get("roof_type") == "pitched" and (ins.get("loft_mm") or 0) >= 150 else 0.0,
           "cwi_flag": 1.0 if ins.get("wall_type") == "cavity_filled" else 0.0,
           "pv_flag": 1.0 if (ren.get("solar_pv_kwp") or 0) > 0 else 0.0,
           "gas_heated": (1.0 if heat.get("fuel") == "gas" else 0.0) if gas_heated is None else float(gas_heated)}
    if row["ptype"] is None or row["fa_band"] is None:
        return None
    X = pd.DataFrame([row])
    for c in nm["categorical"]:
        X[c] = pd.Categorical(X[c], categories=nm["categories"][c])
    for c in set(nm["features"]) - set(nm["categorical"]):
        X[c] = X[c].astype(float)
    return X[nm["features"]]


def predict_annual_energy(prop: Dict) -> Optional[Dict]:
    """Typical metered annual use for a home like this (NEED), with a 10-90% range from validation residuals."""
    X = need_frame(prop)
    if X is None:
        return None
    q = meta("need_meta.json")["residual_ratio_quantiles_val"]
    e = float(math.exp(booster("need_elec_model.txt").predict(X)[0]))
    gas_heated = (prop.get("heating") or {}).get("fuel") == "gas"
    g = float(math.exp(booster("need_gas_model.txt").predict(X)[0])) if gas_heated else 0.0
    return {"electricity_kwh_yr": round(e, -1), "gas_kwh_yr": round(g, -1),
            "electricity_range": [round(e * q["electricity"][0], -1), round(e * q["electricity"][2], -1)],
            "gas_range": [round(g * q["gas"][0], -1), round(g * q["gas"][2], -1)] if gas_heated else [0.0, 0.0]}


def predict_non_heating_electricity(prop: Dict) -> Optional[float]:
    """Electricity a similar GAS-heated home uses (lights, appliances): proxy for non-heating electricity."""
    X = need_frame(prop, gas_heated=True)
    if X is None:
        return None
    return float(math.exp(booster("need_elec_model.txt").predict(X)[0]))


# --------------------------------------------------------------------------------------------
# Hedonic value models (5 LGB bootstraps + 5 XGB bootstraps, blended by learned weights)
# --------------------------------------------------------------------------------------------
def value_frame(prop: Dict, sap: float) -> Optional[pd.DataFrame]:
    vm = meta("value_meta.json")
    district = (prop.get("postcode_district") or "").strip().upper() or None
    row = {"ptype": prop.get("property_type"), "floor_area": prop.get("floor_area_m2"), "year_built": prop.get("year_built"),
           "sap": sap, "region": region_code(prop.get("region")), "district": district,
           "sale_t": vm["latest_sale_t"], "new_build": 0.0, "leasehold": 1.0 if prop.get("property_type") == "flat" else 0.0}
    if row["ptype"] is None or row["floor_area"] is None:
        return None
    X = pd.DataFrame([row])
    X["ptype"] = pd.Categorical(X.ptype, categories=CATEGORIES["ptype"])
    X["region"] = pd.Categorical(X.region, categories=CATEGORIES["region"])
    X["district"] = pd.Categorical(X.district, categories=vm["districts"])
    for c in ("floor_area", "year_built", "sap", "sale_t", "new_build", "leasehold"):
        X[c] = X[c].astype(float)
    return X[vm["features"]]


def value_models():
    return [booster(f"value_model_{k}.txt") for k in range(meta("value_meta.json")["n_models"])]


def _value_xgb_models():
    sm = stack_meta()
    if not sm or "value" not in sm:
        return []
    models = [xgb_model(f"value_xgb_{k}.ubj") for k in range(sm["value"]["n_models"])]
    # the stack weights were fitted on the mean of ALL bootstrap models: if any is unusable, use LightGBM only
    return [] if any(m is None for m in models) else models


def _value_blended_log(X):
    """Blended log-price for one home: w_lgb * mean(5 LGB) + w_xgb * mean(5 XGB) + intercept."""
    lgb_pred = float(np.mean([m.predict(X)[0] for m in value_models()]))
    xgbs = _value_xgb_models()
    if not xgbs:
        return lgb_pred
    w = stack_meta()["value"]["weights"]
    xgb_pred = float(np.mean([m.predict(X)[0] for m in xgbs]))
    return w["lgb"] * lgb_pred + w["xgb"] * xgb_pred + w["intercept"]


def predict_value(prop: Dict, sap: float) -> Optional[float]:
    X = value_frame(prop, sap)
    if X is None:
        return None
    return float(math.exp(_value_blended_log(X)))


def value_uplift_range(prop: Dict, sap_before: float, sap_after: float) -> Optional[Tuple[float, float]]:
    """(low, high) fractional uplift across the bootstrap models, same home, only SAP changed.

    Range is built from the per-bootstrap LGB deltas and the per-bootstrap XGB deltas, blended by the
    learned weights (intercept cancels in a delta). The range therefore widens with disagreement among
    the 5 LGB bootstraps AND the 5 XGB bootstraps - a stronger uncertainty signal than LGB alone."""
    X0, X1 = value_frame(prop, sap_before), value_frame(prop, sap_after)
    if X0 is None:
        return None
    lgbs = value_models()
    xgbs = _value_xgb_models()
    if not xgbs:
        ups = [math.exp(m.predict(X1)[0] - m.predict(X0)[0]) - 1 for m in lgbs]
        return min(ups), max(ups)
    w = stack_meta()["value"]["weights"]
    lgb_deltas = [float(m.predict(X1)[0] - m.predict(X0)[0]) for m in lgbs]
    xgb_deltas = [float(m.predict(X1)[0] - m.predict(X0)[0]) for m in xgbs]
    ups = [math.exp(w["lgb"] * ld + w["xgb"] * xd) - 1 for ld in lgb_deltas for xd in xgb_deltas]
    return min(ups), max(ups)
