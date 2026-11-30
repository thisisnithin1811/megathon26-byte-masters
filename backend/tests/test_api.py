from fastapi.testclient import TestClient

from app.main import app

c = TestClient(app)


def test_health_and_report():
    assert c.get("/api/health").json()["status"] == "ok"
    props = c.get("/api/properties").json()
    assert len(props) >= 8
    r = c.get(f"/api/properties/{props[0]['property_id']}/report")
    assert r.status_code == 200 and "green_home_score" in r.json()


def test_whatif_and_portfolio():
    r = c.post("/api/whatif", json={"property_id": "P10001", "retrofits": ["solar_pv"], "question": "What if I add solar?"})
    assert r.status_code == 200 and r.json()["package"]["retrofits"] == ["solar_pv"]
    rows = c.get("/api/portfolio?only_poor=true").json()
    assert all(x["classification"] in ("Poor", "Very poor") for x in rows)


def test_assess_custom_property():
    body = {"property_id": "X1", "property_type": "terraced", "floor_area_m2": 70,
            "energy_rating": {"band": "D"}, "heating": {"system": "condensing_gas_boiler", "fuel": "gas"},
            "energy_usage": [{"month": f"2026-{m:02d}", "electricity_kwh": 250, "gas_kwh": 900} for m in range(1, 13)]}
    assert c.post("/api/assess", json=body).status_code == 200
