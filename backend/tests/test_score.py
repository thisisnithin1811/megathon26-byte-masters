"""Monotonicity and fixed-weight tests for the Green Home Score."""
from app.engines import score as S


def test_weights_fixed_and_sum_to_one():
    assert S.WEIGHTS == {"energy_efficiency": 0.25, "consumption_intensity": 0.20, "insulation": 0.15,
                         "heating_system": 0.15, "glazing": 0.10, "renewables": 0.10, "smart_controls": 0.05}
    assert abs(sum(S.WEIGHTS.values()) - 1) < 1e-12


def _nondecreasing(xs):
    return all(a <= b + 1e-9 for a, b in zip(xs, xs[1:]))


def test_epc_monotonic():
    assert _nondecreasing([S.s_energy_efficiency({"sap_score": v})[0] for v in range(1, 101)])
    assert _nondecreasing([S.s_energy_efficiency({"band": b})[0] for b in "GFEDCBA"])


def test_intensity_monotonic_lower_is_better():
    vals = [S.s_intensity(i)[0] for i in range(600, 0, -10)]
    assert _nondecreasing(vals)


def test_loft_and_wall_monotonic():
    vals = [S.s_insulation({"roof_type": "pitched", "loft_mm": mm, "wall_type": "cavity_filled"})[0] for mm in range(0, 400, 10)]
    assert _nondecreasing(vals)
    walls = ["solid_uninsulated", "cavity_unfilled", "solid_insulated", "cavity_filled"]
    assert _nondecreasing([S.s_insulation({"roof_type": "pitched", "loft_mm": 100, "wall_type": w})[0] for w in walls])


def test_heating_monotonic_in_carbon():
    systems = sorted(S.SEASONAL_EFFICIENCY, key=lambda s: -S.delivered_heat_carbon(s))
    assert _nondecreasing([S.s_heating({"system": s})[0] for s in systems])


def test_glazing_controls_renewables_monotonic():
    assert _nondecreasing([S.s_glazing({"type": t})[0] for t in ["single", "secondary", "double", "triple"]])
    assert _nondecreasing([S.s_glazing({"type": "partial_double", "glazed_proportion_pct": p})[0] for p in range(0, 101, 5)])
    order = ["none", "programmer", "programmer_roomstat", "programmer_roomstat_trvs", "smart_thermostat", "smart_zoned"]
    assert _nondecreasing([S.s_controls(c)[0] for c in order])
    assert _nondecreasing([S.s_renewables({"solar_pv_kwp": k / 2})[0] for k in range(0, 12)])


def test_classification_bands():
    assert [S.classify(x) for x in (100, 80, 79, 65, 64, 50, 49, 30, 29, 0)] == [
        "Highly efficient", "Highly efficient", "Good", "Good", "Moderate", "Moderate", "Poor", "Poor", "Very poor", "Very poor"]


def test_missing_inputs_give_range_not_zero():
    r = S.compute_score({"energy_rating": {}, "insulation": {}, "heating": {}, "glazing": {}, "renewables": {}}, None)
    assert r["score_range"]["low"] < r["score"] < r["score_range"]["high"]
