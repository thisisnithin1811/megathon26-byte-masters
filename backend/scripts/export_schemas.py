"""Export JSON Schemas (from app/models.py) and example payloads (real pipeline runs) into backend/schemas/.
The frontend team can build against these files without running the API.
Run from backend/:  python scripts/export_schemas.py
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("LLM_DISABLED", "1")  # examples use the deterministic template (reproducible)
from app import pipeline  # noqa: E402
from app.main import methodology  # noqa: E402
from app.models import PortfolioRow, PropertyInput, PropertyReport, WhatIfRequest  # noqa: E402

SCH = ROOT / "schemas"
EX = SCH / "examples"
(EX / "reports").mkdir(parents=True, exist_ok=True)


def dump(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False))


for name, model in [("property_input", PropertyInput), ("whatif_request", WhatIfRequest),
                    ("report_output", PropertyReport), ("portfolio_row", PortfolioRow)]:
    dump(SCH / f"{name}.schema.json", model.model_json_schema())

demo = [p for p in pipeline.load_samples() if not p["property_id"].startswith("EPC-")]
first = demo[0]
dump(EX / "property_input.example.json", PropertyInput(**first).model_dump())
wi = {"property_id": first["property_id"], "retrofits": ["loft_insulation", "solar_pv"],
      "question": "What if I only do the loft and solar?"}
dump(EX / "whatif_request.example.json", wi)
dump(EX / "whatif_response.example.json", pipeline.assess(first, scenario=wi["retrofits"], question=wi["question"]))
dump(EX / "report_output.example.json", pipeline.assess(first))
for p in demo:
    dump(EX / "reports" / f"report_{p['property_id']}.json", pipeline.assess(p))
dump(EX / "portfolio.example.json", pipeline.portfolio(limit=25))
dump(EX / "methodology.example.json", methodology())
print("schemas and examples written to", SCH)
