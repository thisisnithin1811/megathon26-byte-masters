# Green Home Score backend (Megathon 2026 · Lloyds PS2)

A Python API that looks at a home and answers four questions:

1. **How green is my home today?** A score from 0 to 100, with the reason for every point.
2. **What should I improve?** Only the upgrades that suit this home, in the order they work best.
3. **How much energy and carbon could I save?** Electricity and gas worked out separately.
4. **Could my property value go up?** Always a range, always labelled as indicative.

It also answers **what-if** questions ("what if I only add solar?"): the backend re-runs every
calculation for the new plan, and only then does the AI (Claude) put the new numbers into words.

> **The one rule:** trained models and documented formulas compute every number.
> The LLM only explains them, and a checker rejects any explanation containing a number
> that is not in the computed results.

---

## 1. What is inside (in plain words)

The backend learned from **four public UK datasets** that you downloaded:

| Dataset | What we learned from it |
|---|---|
| **EPC certificates + recommendations** (2008–2026, ~30 million certificates, ~113 million recommendation rows) | How a home's features (walls, loft, windows, heating, controls, solar) relate to its EPC rating and heating demand; which upgrades assessors recommend for which homes; what upgrades typically cost |
| **NEED anonymised 2025** (50,000 homes with real meter readings) | Typical gas and electricity use of similar homes, and the **measured** effect of loft insulation, cavity wall insulation and solar panels on real bills (before vs after installation) |
| **HM Land Registry Price Paid** (2023–2026, ~3.2 million sales) | How sale prices relate to EPC ratings, for the value range |
| **DESNZ greenhouse-gas conversion factors 2026** | kg CO₂e per kWh of electricity and gas |

Trained models (all in `models/`, each compared with a simple baseline on homes it never saw):

| Model | Learns | Test result |
|---|---|---|
| **EPC rating stack** (LightGBM + XGBoost, monotone) | SAP points from home features | MAE **4.02** vs 4.04 (LightGBM alone) vs 6.5 (median baseline) |
| **Heating-demand stack** (LightGBM + XGBoost, monotone) | relative space-heating demand | log MAE **0.163** vs 0.164 (LightGBM alone); R² 0.83 vs 0.13 |
| 6 retrofit-relevance classifiers (LightGBM) | would an EPC assessment recommend this upgrade? | AUC 0.95–0.99 vs 0.69–0.95 for simple rules |
| Energy-use models (NEED, LightGBM) | typical yearly kWh when meter data is missing | gas MAE 4,110 vs 4,361 kWh (weak: used only as a labelled fallback) |
| **Property-value stack** (5 LightGBM + 5 XGBoost, monotone) | sale price from size, type, location and EPC rating | MAPE **16.75%** vs 17.39% (LightGBM alone) vs 26.74% (district-median baseline) |
| Measured retrofit effects (NEED) | before/after on real meters | loft 4.8%, cavity wall 12.4% of gas; solar 12.5% of grid electricity |

The three monotone-constrained models are a **LightGBM + XGBoost stack**, chosen after the experiments in
`experiments/RESULTS.md` showed consistent gains over LightGBM alone (3/3 seeds on every task), with
monotonicity preserved. Both members obey the production constraints and the meta-learner's non-negative
weights were learned on the validation split. The feasibility and NEED models remained LightGBM-only
(experiment gain was <0.2%, not worth the extra model files). All stack weights, best-iterations and
test metrics live in `models/stack_meta.json`.

Full results, methods and limitations: **[docs/EVALUATION.md](docs/EVALUATION.md)**.

---

## 2. How the system works

```
 Frontend (Next.js in this repo, or any client)
        │  JSON over HTTP
        ▼
 app/main.py ── FastAPI endpoints (/api/assess, /api/whatif, /api/portfolio, ...)
        │
 app/pipeline.py ── runs the steps below, in order, for every report and every what-if
   1. engines/energy.py     monthly meter data → yearly totals (missing months never count as zero);
                            not enough data → NEED model "typical use", clearly labelled "modelled"
   2. engines/score.py      7 sub-scores × fixed weights (25/20/15/15/10/10/5) → score, class, range
   3. engines/retrofit.py   hard feasibility rules + trained relevance classifiers → High/Medium/Low
   4. engines/savings.py    upgrades applied one after another (fabric → controls → heat pump → solar);
                            fabric/controls effects from the EPC model, calibrated to NEED meter data
   5. engines/carbon.py     per-fuel kWh change × DESNZ 2026 factors → kg CO₂e
   6. engines/value.py      rating after (EPC model) → value range (5 hedonic models)
   7. engines/explain.py    Claude explains the numbers; number checker; template fallback
   8. engines/memory.py     customer memory (rejected upgrades, constraints, completed work)
        │
 app/ml.py ── loads the trained models from models/ once; small prediction helpers
 app/features.py ── ONE feature mapping shared by training and the API (no train/serve mismatch)
```

Training (run once, offline) lives in `training/`:

```
 raw CSVs (~100 GB) ──extract_data.py──► compact Parquet sample (6% of properties, all their records)
                         │
        ┌────────────────┼──────────────────┬───────────────────┐
   train_epc.py     train_need.py      train_value.py     calibrate_effects.py
   (rating, heating, (energy models,   (hedonic value     (EPC effects vs metered
    relevance, costs) measured effects)  ensemble)          NEED effects → k)
        └────────────────┴──────────────────┴───────────────────┘
                         │
   build_reference_data.py → app/data/emission_factors.json, retrofit_catalogue.json
   make_portfolio_and_eval.py → whole-pipeline test on held-out homes + demo portfolio
   write_evaluation_report.py → docs/EVALUATION.md
```

---

## 3. Setup (about 5 minutes)

You need **Python 3.10 or newer**. The trained models are already in `models/`, so you do **not**
need the big datasets to run the API.

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # then open .env and paste your ANTHROPIC_API_KEY (optional)
```

**macOS / Linux:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then add your ANTHROPIC_API_KEY (optional)
```

Without an API key everything still works; explanations then come from the deterministic template.

## 4. Run it

```bash
# load the .env values (PowerShell: run the two set lines below instead)
#   $env:ANTHROPIC_API_KEY="sk-..."; $env:ALLOWED_ORIGINS="http://localhost:3000"
uvicorn app.main:app --reload --port 8000
```
Open **http://localhost:8000/docs** to try every endpoint in the browser.

Quick checks:
```bash
curl localhost:8000/api/health
curl localhost:8000/api/properties/P10001/report
curl -X POST localhost:8000/api/whatif -H "content-type: application/json" \
     -d "{\"property_id\":\"P10001\",\"retrofits\":[\"solar_pv\"],\"question\":\"What if I only add solar?\"}"
```

Homes you can open straight away:
- `P10001`–`P10008`: **synthetic** demo homes, one per organiser test scenario (missing months, listed
  building, zero baseline, storage heaters, already efficient, ...).
- `EPC-T00000`–`EPC-T00149`: real EPC records from the held-out test split, address removed, no meter data.

The full JSON contract is in **[docs/API.md](docs/API.md)**; JSON Schemas and real example responses
are in `schemas/` (regenerate with `python scripts/export_schemas.py`).

**Connecting the Next.js frontend:** call `http://localhost:8000/api/...` from the browser and add the
frontend's address (e.g. `http://localhost:3000`) to `ALLOWED_ORIGINS`.

## 5. Test it

```bash
pytest -q
```
118 tests cover:
- fixed weights and monotonic sub-scores;
- organiser-style scenarios: heat pump raises electricity, infeasible what-ifs, missing months, zero baseline,
  large-but-efficient home, listed building, conflicting inputs;
- model monotonicity, modelled-baseline labelling and insufficient-information handling;
- LLM grounding: an invented number is rejected and the template is used;
- what-if parsing, customer memory and the API.

To re-check accuracy, run `training/verify_deployed.py` (models against baselines, all runtimes) and
`training/llm_eval.py` (live LLM against the brief's targets). The steps and the latest results are in
[`docs/VERIFICATION.md`](docs/VERIFICATION.md).

## 6. Re-train from the raw data (optional)

Put the raw downloads in one folder (yours is `MEGATHON 2026/Datasets`): `domestic-csv/` (EPC),
`pp-2023.csv` … `pp-2026.csv`, `anon2025_50k.csv`, `ghg-conversion-factors-2026-flat-format-revised.xlsx`.

```bash
pip install -r requirements-training.txt
# 1. extract (streams ~100 GB with DuckDB, one file at a time; ~25 minutes on 2 cores / 3 GB RAM)
python training/extract_data.py --datasets "PATH/TO/Datasets" --step all
#    big recommendation files can be split: --step recs --year 2014 --part agg, then --part sample
# 2. train and evaluate (~15 minutes on 2 cores)
set GREENHOME_DATA=PATH/TO/Datasets          # macOS/Linux: export GREENHOME_DATA=...
cd training
python train_epc.py
python train_need.py
python train_value.py
python calibrate_effects.py
python build_reference_data.py
python train_stack.py                   # NEW: LightGBM + XGBoost stack for the monotone models
python make_portfolio_and_eval.py
python write_evaluation_report.py
```
Everything is seeded (`SEED = 42`) and the property sample is a hash rule, so reruns give the same splits.

## 7. Deploy (DigitalOcean droplet)

```bash
# on the server (Ubuntu): copy the backend folder to /opt/greenhome/backend, then
python3 -m venv /opt/greenhome/venv && /opt/greenhome/venv/bin/pip install -r requirements.txt
cp .env.example .env   # fill ALLOWED_ORIGINS with your frontend URL and ANTHROPIC_API_KEY
sudo cp deploy/greenhome.service /etc/systemd/system/ && sudo systemctl enable --now greenhome
sudo cp deploy/nginx.conf /etc/nginx/sites-available/greenhome   # edit server_name, then enable + certbot
```
Or with Docker: `docker build -t greenhome . && docker run -p 8000:8000 --env-file .env greenhome`.
A 1 GB droplet is enough (the models use about 40 MB on disk).

## 8. Key design decisions

- **Models calculate, the LLM explains.** Claude receives only the computed report. Every number in its
  answer is matched against the report; one retry, then the deterministic template. The report records
  which generator was used and the grounding result.
- **What-if = full re-run.** A what-if request goes through the same pipeline with the proposed retrofits.
- **Fixed weights, documented monotonic mappings.** Weights are hard-coded and tested; every sub-score
  never drops when the home gets better. Energy-intensity anchors are the P5/P95 of metered NEED homes.
- **No double counting by design:** "Energy efficiency" reads only the EPC rating; "Energy use per m²"
  reads only metered energy. A modelled baseline never feeds the metered-intensity component.
- **Missing data is never zero.** Missing inputs get a documented default or a model estimate, are flagged,
  and widen the score range. Fewer than 9 months of readings means no metered baseline.
- **Effects come from evidence, per home.** Fabric and controls effects come from a counterfactual on the
  EPC heating-demand model (change only the upgraded feature), scaled by `k` so they match **metered**
  NEED results. PV uses the metered NEED effect directly. Heat pumps use cited efficiencies.
- **Interactions are modelled.** Upgrades are applied in install order, each on the home left by the
  previous one; the report shows the interaction adjustment versus the sum of single-upgrade savings.
- **Per-fuel signs follow the brief.** saving = baseline − after; a heat pump shows a negative
  electricity saving and a positive gas saving. Solar reduces imports, not demand.
- **Property-level splits everywhere.** One key per home (postcode + house number) drives sampling,
  the EPC-to-sales join and the train/validation/test split, so no home leaks across splits.
- **Value is a range with a caveat.** Five bootstrap hedonic models give the spread; never called causal.

## 9. Responsible AI, privacy and limits

See **[docs/RESPONSIBLE_AI.md](docs/RESPONSIBLE_AI.md)** (privacy, bias, explainability,
hallucination control, human oversight, data limitations), **[docs/DATA.md](docs/DATA.md)** (sources,
licences, schema, label rules) and **[docs/LLM.md](docs/LLM.md)** (prompt, model, evaluation).
All figures are estimates, not advice, guarantees or valuations.

## 10. Folder map

```
backend/
  app/            API code: main.py, pipeline.py, ml.py, features.py, models.py, engines/, data/
  models/         trained models + learned tables (JSON)
  training/       data extraction, training, calibration, evaluation scripts
  reports/        held-out metrics (JSON) and test-split predictions (CSV)
  schemas/        JSON Schemas + real example requests/responses
  docs/           API, data, evaluation, LLM, responsible-AI documentation
  tests/          pytest suite
  scripts/        export_schemas.py, make_samples.py (synthetic demo homes)
  deploy/         systemd + nginx for DigitalOcean; Dockerfile at the root
```
