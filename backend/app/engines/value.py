"""Property-value impact: an indicative RANGE from the hedonic model (Price Paid 2023-2026 x EPC at sale).

1. Rating before = recorded SAP (or band midpoint, or the EPC model's estimate when nothing is recorded).
2. Rating after  = rating before + counterfactual SAP change from the EPC SAP model (only the
   retrofitted features change; everything else about the home is held fixed).
3. Uplift range  = min..max across 5 bootstrap hedonic models of price(after) / price(before) - 1,
   for the SAME home (size, type, age, postcode district, date held constant).
4. Baseline value = the customer's current value estimate if given; otherwise the hedonic model's
   estimate for today (labelled as a model estimate). Historical sale prices are training data only.

This is an association in past sales, not a proven causal effect of retrofits.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from .. import ml
from .savings import apply_all
from .score import BAND_MIDPOINT, sap_to_band

CAVEAT = ("Indicative estimate of potential value impact, based on relationships between EPC ratings and sale "
          "prices in HM Land Registry data (2023-2026). It is not a valuation and does not prove that retrofits "
          "cause a price rise. Location, size, type and market conditions also matter.")


def current_sap(prop: Dict) -> Tuple[Optional[float], str]:
    rating = prop.get("energy_rating") or {}
    if rating.get("sap_score") is not None:
        return float(rating["sap_score"]), "recorded"
    if rating.get("band"):
        return BAND_MIDPOINT[rating["band"]], "band midpoint"
    if ml.available():
        s = ml.predict_sap(prop)
        if s is not None:
            return s, "EPC model estimate"
    return None, "unavailable"


def sap_after(prop: Dict, retrofits: List[str]) -> Optional[float]:
    s, _ = current_sap(prop)
    if s is None:
        return None
    if not retrofits or not ml.available():
        return s
    delta = ml.sap_delta(prop, apply_all(prop, retrofits))
    return float(min(100.0, max(1.0, s + max(0.0, delta))))


def value_impact(prop: Dict, retrofits: List[str]) -> Dict:
    before, sap_src = current_sap(prop)
    after = sap_after(prop, retrofits)
    cv = prop.get("current_value") or {}
    baseline, src = cv.get("estimate_gbp"), cv.get("source")
    out = {"available": False, "baseline_gbp": baseline, "baseline_source": src,
           "rating_before": sap_to_band(before) if before is not None else None,
           "rating_after": sap_to_band(after) if after is not None else None,
           "sap_before": round(before, 1) if before is not None else None,
           "sap_after": round(after, 1) if after is not None else None,
           "uplift_pct": None, "value_range_gbp": None, "method_status": "implemented", "caveat": CAVEAT}
    if before is None:
        out["caveat"] = "Unavailable: we need an EPC rating, or enough home details to estimate one. " + CAVEAT
        return out
    if baseline is None and ml.available():
        est = ml.predict_value(prop, before)
        if est is not None and prop.get("postcode_district"):
            baseline, out["baseline_gbp"] = round(est, -3), round(est, -3)
            out["baseline_source"] = "hedonic model estimate for today (no current valuation supplied)"
    if baseline is None:
        out["caveat"] = "Unavailable: we need a current value estimate or a postcode district to estimate one. " + CAVEAT
        return out
    rng = ml.value_uplift_range(prop, before, after) if ml.available() else None
    if rng is None:
        out["caveat"] = "Unavailable: not enough home details (type and floor area) for the value model. " + CAVEAT
        return out
    lo, hi = max(0.0, rng[0]), max(0.0, rng[1])
    out.update({"available": True,
                "uplift_pct": {"low": round(100 * lo, 1), "high": round(100 * hi, 1)},
                "value_range_gbp": {"low": round(baseline * (1 + lo), -2), "high": round(baseline * (1 + hi), -2)}})
    if sap_src != "recorded":
        out["caveat"] = f"Rating before uses the {sap_src}. " + CAVEAT
    return out
