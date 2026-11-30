"""History keeps actual records only: identical reports are refreshed, not repeated."""
import pytest

from app import db, pipeline


@pytest.fixture(autouse=True)
def store(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "LOCAL", tmp_path / "local_store.json")


def test_identical_reports_are_saved_once_and_whatifs_stay_separate():
    p = pipeline.load_samples()[0]
    r1 = pipeline.assess(p, use_llm=False)
    for _ in range(3):
        db.save_report(pipeline.assess(p, use_llm=False), "u", None, None)
    w = pipeline.assess(p, scenario=["solar_pv"], use_llm=False)
    db.save_report(w, "u", ["solar_pv"], "only solar?")
    rows = db.list_reports("u")
    assert len(rows) == 2 and {r["is_whatif"] for r in rows} == {True, False}
    assert rows[0]["is_whatif"] is True  # newest first
    assert r1["meta"]["property_id"] == rows[1]["property_id"]


def test_dedupe_helper_keeps_newest_of_each():
    rows = [{"report_id": "b", "property_id": "X", "is_whatif": False, "scenario": None, "score": 40, "score_after": 60,
             "elec_saving_kwh": 10, "gas_saving_kwh": 5, "carbon_t_co2e": 1.0},
            {"report_id": "a", "property_id": "X", "is_whatif": False, "scenario": None, "score": 40, "score_after": 60,
             "elec_saving_kwh": 10, "gas_saving_kwh": 5, "carbon_t_co2e": 1.0}]
    assert [r["report_id"] for r in db._dedupe(rows)] == ["b"]
