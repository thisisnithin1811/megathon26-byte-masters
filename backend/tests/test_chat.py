"""Home assistant chat: guardrails, user scoping, tables from tool data, grounding, MCP endpoint (Gemini mocked)."""
import json

import pytest
from fastapi.testclient import TestClient

from app import db
from app.engines import chat as chat_engine
from app.engines import gemini
from app.main import app

c = TestClient(app)
ME = {"X-User-Id": "user-a"}


@pytest.fixture(autouse=True)
def gemini_on(monkeypatch, tmp_path):
    monkeypatch.setattr(gemini, "enabled", lambda: True)
    monkeypatch.setattr(db, "LOCAL", tmp_path / "local_store.json")
    monkeypatch.setattr(db, "_SAVED_CACHE", {})
    from app import pipeline as _pl
    db.save_property('user-a', {**_pl.load_samples()[0], "property_id": "MY-TEST", "customer_id": 'user-a'}, "Test home")


def _gate(answer: bool):
    return lambda system, user, **k: (json.dumps({"in_scope": answer}), "m", 1)


def _script(*turns):
    """Fake generate_content returning the given model turns in order."""
    it = iter(turns)
    return lambda system, contents, **k: ({"role": "model", "parts": next(it)}, "gemini-test", 5)


def test_off_topic_question_is_refused_without_tools(monkeypatch):
    monkeypatch.setattr(gemini, "generate", _gate(False))
    monkeypatch.setattr(gemini, "generate_content", lambda *a, **k: pytest.fail("no model call for off-topic"))
    r = c.post("/api/chat", headers=ME, json={"message": "Write me a poem about Paris", "property_id": "P10001"}).json()
    assert r["reply"] == chat_engine.REFUSAL and r["guard"]["in_scope"] is False and r["tools_used"] == []


def test_chat_requires_a_user():
    assert c.post("/api/chat", json={"message": "hi"}).status_code == 401


def test_tool_call_returns_table_from_data_not_llm_text(monkeypatch):
    monkeypatch.setattr(gemini, "generate", _gate(True))
    monkeypatch.setattr(gemini, "generate_content", _script(
        [{"functionCall": {"name": "get_home_report", "args": {"show_table": True}}}],
        [{"text": "Here are your score components and upgrades."}]))
    r = c.post("/api/chat", headers=ME, json={"message": "Show my score breakdown as a table", "property_id": "P10001"}).json()
    assert r["tools_used"] == ["get_home_report"]
    assert r["tables"][0]["columns"] == ["Component", "Weight", "Sub-score", "Points"] and len(r["tables"][0]["rows"]) == 7
    assert r["guard"]["grounded_pct"] == 100.0


def test_cannot_open_another_users_saved_home():
    db.save_property("user-b", {"property_id": "MY-B-HOME", "property_type": "flat"}, "B's flat")
    ctx_a = chat_engine.Ctx("user-a", None, None, find=lambda pid: _find_for("user-a", pid),
                            list_homes=lambda: [])
    out = chat_engine.call_tool("get_home_report", {"property_id": "MY-B-HOME"}, ctx_a)
    assert "error" in out["data"] and out["tables"] == []


def _find_for(uid, pid):
    from app.main import _find
    return _find(pid, uid)


def test_records_are_scoped_to_the_signed_in_user():
    out = chat_engine.call_tool("query_my_records", {"table": "engine.reports"},
                                chat_engine.Ctx("user-a", None, None, find=lambda p: {}, list_homes=lambda: []))
    assert out["data"]["table"] == "engine.reports"  # local fallback store, user-a only
    bad = chat_engine.call_tool("query_my_records", {"table": "pg_catalog.pg_user"},
                                chat_engine.Ctx("user-a", None, None, find=lambda p: {}, list_homes=lambda: []))
    assert "Unknown table" in (bad["data"]["note"] or "")


def test_invented_number_never_reaches_the_user(monkeypatch):
    monkeypatch.setattr(gemini, "generate", _gate(True))
    monkeypatch.setattr(gemini, "generate_content", _script(
        [{"text": "You would save 987654 kWh."}], [{"text": "You would save 987654 kWh, honestly."}]))
    r = c.post("/api/chat", headers=ME, json={"message": "How much could I save?", "property_id": "P10001"}).json()
    assert "987654" not in r["reply"] and r["guard"]["grounded_pct"] == 100.0


def test_whatif_tool_recomputes_scenario(monkeypatch):
    monkeypatch.setattr(gemini, "generate", _gate(True))
    monkeypatch.setattr(gemini, "generate_content", _script(
        [{"functionCall": {"name": "run_whatif", "args": {"retrofit_ids": ["solar_pv"]}}}],
        [{"text": "With only solar panels, the engines recalculated the plan above."}]))
    r = c.post("/api/chat", headers=ME, json={"message": "What if I only add solar?", "property_id": "P10001"}).json()
    assert r["tools_used"] == ["run_whatif"] and r["tables"][0]["columns"] == ["Metric", "Full plan", "Scenario"]


@pytest.fixture
def fresh_memory(monkeypatch, tmp_path):
    from app.engines import memory as mem
    monkeypatch.setattr(mem, "STORE", tmp_path / "memory.json")
    monkeypatch.setattr(mem, "_CACHE", {})
    monkeypatch.setattr(mem.DB, "ensure", lambda *a, **k: False)
    return mem


def test_remember_saves_memory_and_summary_is_plain_words(monkeypatch, fresh_memory):
    monkeypatch.setattr(gemini, "generate", _gate(True))
    monkeypatch.setattr(gemini, "generate_content", _script(
        [{"functionCall": {"name": "remember", "args": {"rejected_retrofits": ["solar_pv"],
                                                        "outdoor_space_for_heat_pump": False}}}],
        [{"text": "Got it, I won't suggest solar panels."}]))
    r = c.post("/api/chat", headers=ME, json={"message": "I don't want solar and I have no garden", "property_id": "P10001"}).json()
    assert r["tools_used"] == ["remember"] and r["tables"] == []
    assert fresh_memory.get("user-a")["rejected_retrofits"] == ["solar_pv"]
    summary = chat_engine.memory_summary("user-a")
    assert any("Does not want" in s and "solar" in s.lower() for s in summary)
    assert "No outdoor space for a heat pump." in summary
    assert not any("solar_pv" in s or "{" in s for s in summary)  # no ids or raw JSON


def test_saving_a_customers_preference_keeps_the_portfolio_cache(monkeypatch, fresh_memory):
    """Rebuilding the portfolio scores every sample home (~30 s); a signed-in customer's memory cannot change
    it, so remember must not throw it away (that made the chat time out)."""
    from app import pipeline
    monkeypatch.setitem(pipeline._PORTFOLIO, "all", [{"sentinel": True}])
    ctx = chat_engine.Ctx("user-a", None, None, find=lambda p: {}, list_homes=lambda: [])
    out = chat_engine.call_tool("remember", {"outdoor_space_for_heat_pump": True}, ctx)
    assert out["data"].get("saved") is True and pipeline._PORTFOLIO.get("all") == [{"sentinel": True}]
    demo_owner = next(p["customer_id"] for p in pipeline.load_samples() if p.get("customer_id"))
    pipeline.clear_portfolio_cache(demo_owner)  # a demo customer's memory does change the portfolio
    assert "all" not in pipeline._PORTFOLIO


def test_what_have_i_told_you_is_answered_in_words_never_as_a_table(monkeypatch, fresh_memory):
    fresh_memory.update("user-a", {"rejected_retrofits": ["heat_pump"], "note": "Planning to move in 2 years"})
    seen = {}

    def fake(system, contents, **k):
        seen["system"] = system
        return ({"role": "model", "parts": [{"text": "You told me you don't want a heat pump and plan to move."}]}, "m", 5)
    monkeypatch.setattr(gemini, "generate", _gate(True))
    monkeypatch.setattr(gemini, "generate_content", fake)
    r = c.post("/api/chat", headers=ME, json={"message": "what i told you so far", "property_id": "P10001"}).json()
    assert "Said: Planning to move in 2 years" in seen["system"] and "rejected_retrofits" not in seen["system"]
    assert r["tables"] == [] and r["charts"] == []


def test_memory_tables_and_facts_never_reach_the_model():
    ctx = chat_engine.Ctx("user-a", None, "P10001", find=lambda pid: _find_for("user-a", pid), list_homes=lambda: [])
    for t in ("mem.customer_memory", "mem.events"):
        out = chat_engine.call_tool("query_my_records", {"table": t}, ctx)
        assert "error" in out["data"] and out["tables"] == []
    enum = next(t for t in chat_engine.TOOLS if t["name"] == "query_my_records")["inputSchema"]["properties"]["table"]["enum"]
    assert not any(t.startswith("mem.") for t in enum)
    assert "customer_memory_effect" not in chat_engine._context(ctx)["my_home"]["report"]
    assert "customer_memory_effect" not in chat_engine.call_tool("get_home_report", {}, ctx)["data"]


def test_show_chart_tool_returns_clean_charts(monkeypatch):
    monkeypatch.setattr(gemini, "generate", _gate(True))
    monkeypatch.setattr(gemini, "generate_content", _script(
        [{"functionCall": {"name": "show_chart", "args": {"charts": ["score_components", "energy_now_vs_after"]}}}],
        [{"text": "Here is how your score breaks down."}]))
    r = c.post("/api/chat", headers=ME, json={"message": "Why is my score what it is?", "property_id": "P10001"}).json()
    ids = [ch["id"] for ch in r["charts"]]
    assert ids == ["score_components", "energy_now_vs_after"]
    comp = r["charts"][0]
    assert comp["type"] == "hbar" and len(comp["data"]) == 7
    assert all(isinstance(d["earned"], (int, float)) for d in comp["data"])


def test_charts_are_added_when_model_skips_show_chart(monkeypatch):
    monkeypatch.setattr(gemini, "generate", _gate(True))
    monkeypatch.setattr(gemini, "generate_content", _script([{"text": "Your carbon cut is an estimate."}]))
    r = c.post("/api/chat", headers=ME, json={"message": "What about carbon emissions?", "property_id": "P10001"}).json()
    assert [ch["id"] for ch in r["charts"]] == ["carbon"]


MD_REPLY = """Here are your saved reports:

| Date | Home ID | Score |
| :--- | :--- | :--- |
| 10 Oct 2026 | P10001 | 24 |

Please note:
- All figures are estimates, not guarantees."""


def test_markdown_table_in_reply_becomes_a_real_table(monkeypatch):
    monkeypatch.setattr(gemini, "generate", _gate(True))
    monkeypatch.setattr(gemini, "generate_content", _script(
        [{"functionCall": {"name": "query_my_records", "args": {"table": "engine.reports", "show_table": False}}}],
        [{"text": MD_REPLY}]))
    r = c.post("/api/chat", headers=ME, json={"message": "Show my saved reports", "property_id": "P10001"}).json()
    assert "|" not in r["reply"] and "Here are your saved reports" in r["reply"] and "estimates" in r["reply"]
    assert r["tables"] and r["tables"][0]["title"].startswith("Your saved reports")  # the tool's table, not the model's
    assert "created_at" not in r["tables"][0]["columns"] and "Date" in r["tables"][0]["columns"]


def test_split_markdown_tables_without_tool_table():
    text, tables = chat_engine.split_markdown_tables(MD_REPLY)
    assert "|" not in text and tables == [{"columns": ["Date", "Home ID", "Score"], "rows": [["10 Oct 2026", "P10001", "24"]]}]


def test_saved_reports_table_has_friendly_columns():
    shown = chat_engine._display_table(
        "engine.reports", ["created_at", "property_id", "is_whatif", "question", "score", "value_low_gbp", "value_high_gbp"],
        [["2026-10-10T19:37:52+00:00", "P10001", False, None, 24, 378600.0, 410800.0]])
    assert shown["columns"] == ["Date", "Home", "What-if", "Score", "Value range"]
    assert shown["rows"] == [["10 Oct 2026, 19:37", "P10001", "No", 24, "£378,600 – £410,800"]]


def test_mcp_endpoint_lists_and_calls_tools_with_internal_key(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_KEY", "secret")
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    assert c.post("/api/mcp", headers=ME, json=rpc).status_code == 403
    h = {**ME, "X-Internal-Key": "secret"}
    tools = c.post("/api/mcp", headers=h, json=rpc).json()["result"]["tools"]
    assert {t["name"] for t in tools} == {"get_home_report", "run_whatif", "rank_packages", "list_my_homes", "query_my_records", "show_chart", "remember"}
    call = c.post("/api/mcp", headers=h, json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                              "params": {"name": "list_my_homes", "arguments": {}}}).json()
    assert call["result"]["isError"] is False and call["result"]["structuredContent"]["tables"]
