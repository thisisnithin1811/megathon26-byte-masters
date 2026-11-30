"""Vapi voice: signed tool tokens, assistant config (context, no secrets), tool webhook scoping."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import db
from app.engines import voice
from app.main import app

c = TestClient(app)
ME = {"X-User-Id": "voice-user"}
PRIVATE = "test-private-key-123"


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("VAPI_PRIVATE_KEY", PRIVATE)
    monkeypatch.delenv("VAPI_TOOLS_BASE_URL", raising=False)
    monkeypatch.delenv("VERCEL_PROJECT_PRODUCTION_URL", raising=False)
    monkeypatch.setattr(db, "LOCAL", tmp_path / "local_store.json")
    monkeypatch.setattr(db, "_SAVED_CACHE", {})
    from app import pipeline as _pl
    db.save_property('voice-user', {**_pl.load_samples()[0], "property_id": "MY-TEST", "customer_id": 'voice-user'}, "Test home")


def test_assistant_knows_the_home_today_after_upgrades_done():
    """Chat and voice see the home as the My home page shows it: upgrades done, score now, points, ranks."""
    from app.engines import chat, myhome
    rid = c.get("/api/me/homes/MY-TEST", headers=ME).json()["options"][0]["retrofit_id"]
    dash = c.post("/api/me/homes/MY-TEST/retrofits", headers=ME, json={"retrofit_id": rid}).json()
    ctx = chat.Ctx("voice-user", None, "MY-TEST", find=lambda p: db.my_home("voice-user"), list_homes=lambda: [])
    home = chat._context(ctx)["my_home"]
    name = myhome.CATALOGUE[rid]["name"]
    assert [u["name"] for u in home["upgrades_done"]] == [name]
    assert home["score_now"]["score"] == dash["game"]["score_now"]  # same number the My home page shows
    assert home["score_as_entered"]["score"] == dash["game"]["score_baseline"]
    assert home["green_points"]["points"] == dash["game"]["points"] > 0
    assert name not in [u["name"] for u in home["upgrades_still_to_do"]]
    assert {"district", "region", "all"} == set(home["leaderboard"])
    assert len(home["score_now"]["components"]) == 7 and home["details_as_entered"]["property_type"]
    cfg = c.get("/api/me/voice/config?property_id=MY-TEST", headers=ME).json()
    assert f"{home['score_now']['score']} out of 100" in cfg["assistant"]["firstMessage"]
    assert '"upgrades_done"' in cfg["assistant"]["model"]["messages"][0]["content"]


def test_token_roundtrip_tamper_and_expiry():
    t = voice.sign_token("u1", "P10001")
    assert voice.verify_token(t) == {"u": "u1", "p": "P10001", "exp": voice.verify_token(t)["exp"]}
    body, sig = t.split(".")
    forged = voice._b64(json.dumps({"u": "someone-else", "p": "P10001", "exp": int(time.time()) + 999}).encode())
    with pytest.raises(PermissionError):
        voice.verify_token(f"{forged}.{sig}")
    with pytest.raises(PermissionError):
        voice.verify_token(voice.sign_token("u1", "P10001", ttl=-5))


def test_config_has_context_and_no_secret():
    r = c.get("/api/me/voice/config?property_id=P10001", headers=ME)
    assert r.status_code == 200
    cfg = r.json()
    system = cfg["assistant"]["model"]["messages"][0]["content"]
    assert "LIVE VOICE CALL" in system and "my_home" in system and "MY-TEST" in system  # own home, not the example sent
    assert PRIVATE not in json.dumps(cfg)
    assert cfg["tools_enabled"] is False and "tools" not in cfg["assistant"]["model"]  # no public URL locally
    assert cfg["fallback_assistant"]["model"]["provider"] == "openai"
    assert c.get("/api/me/voice/config").status_code == 401


def test_tools_declared_with_signed_url_when_public(monkeypatch):
    monkeypatch.setenv("VAPI_TOOLS_BASE_URL", "https://example.vercel.app")
    cfg = c.get("/api/me/voice/config?property_id=P10001", headers=ME).json()
    tools = cfg["assistant"]["model"]["tools"]
    assert {t["function"]["name"] for t in tools} == set(voice.VOICE_TOOLS)
    url = tools[0]["server"]["url"]
    assert url.startswith("https://example.vercel.app/api/voice/tools?t=")
    assert voice.verify_token(url.split("t=", 1)[1])["u"] == "voice-user"


def test_tool_webhook_runs_scoped_tools_and_rejects_bad_tokens():
    t = voice.sign_token("voice-user", "P10001")
    payload = {"message": {"type": "tool-calls", "toolCallList": [
        {"id": "call_1", "function": {"name": "get_home_report", "arguments": "{}"}},
        {"id": "call_2", "name": "show_chart", "arguments": {}}]}}
    out = c.post(f"/api/voice/tools?t={t}", json=payload).json()
    assert [r["toolCallId"] for r in out["results"]] == ["call_1", "call_2"]
    assert "green_home_score" in out["results"][0]["result"]
    assert "not available in voice" in out["results"][1]["result"]
    assert c.post("/api/voice/tools?t=garbage", json=payload).status_code == 401
