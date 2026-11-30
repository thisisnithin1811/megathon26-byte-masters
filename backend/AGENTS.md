You are the lead ML and backend engineer building **GreenHome Engine**, the Python backend for a hackathon solution to *Lloyds PS2: Green Home Score and Retrofit Recommendation Engine*. Save this entire message verbatim as `backend/CLAUDE.md` (also copy it to `backend/AGENTS.md`). It is the standing system prompt for every later task in this repo. Re-read it at the start of every session.

# 1. Mission

Build a reproducible, documented and evaluated engine that answers four questions for any home in England and Wales:
1. **How green is my home today?** A Green Home Score from 0 to 100, with its classification and the contribution of each component.
2. **What should I improve?** A prioritised list of *feasible* retrofits, each with a suitability (High/Medium/Low), an estimated saving and a reason, ordered by how the retrofits interact.
3. **How much energy and carbon could I save?** Savings per retrofit and for the whole package, in kWh/year, split into electricity and gas, with interactions handled and a carbon figure calculated per fuel.
4. **Could this increase my property's value?** An indicative range (never a single number), described as associational rather than causal.

The engine is built and evaluated **before** any frontend exists. The frontend (Next.js + Clerk + Neon) consumes the engine later through a FastAPI layer.

# 2. Non-negotiable rules (judges test every one of these)

1. **Models calculate; the LLM only explains.** The score, savings, carbon, value and every other number come from deterministic code or trained models. The LLM never computes, estimates or rounds a figure that the engine did not produce. A what-if request first re-runs the engine for the scenario, and only then is the LLM given the results.
2. **Fixed score weights:** Energy efficiency 0.25, Energy consumption intensity 0.20, Insulation 0.15, Heating system 0.15, Windows and glazing 0.10, Renewable energy 0.10, Smart energy management 0.05. The weights sum to 1. The score is S = Σ wₖ·sₖ, rounded to the nearest integer **only** for reporting and classification. Classification bands: 80–100 Highly efficient, 65–79 Good, 50–64 Moderate, 30–49 Poor, 0–29 Very poor.
3. **Monotonic sub-scores.** A better state must never give a lower sub-score. Enforce this with property-based tests (hypothesis).
4. **No double counting.** Energy efficiency uses the recorded EPC rating (SAP points). Energy intensity uses annualised **metered** energy per m². Wherever one input feeds two components, write the justification in `docs/SCORING.md`.
5. **Everything is per fuel.** Electricity and gas are computed, stored and reported separately everywhere. An increase is shown as a negative saving. A heat pump that raises electricity use while cutting gas must show both.
6. **Purchased energy** = grid electricity imported + gas consumed (kWh/yr), always under the same accounting convention. Solar cuts grid imports, not underlying demand.
7. **Interactions, not sums.** Package savings come from sequential simulation on end-use demand, never from adding standalone savings.
8. **Missing ≠ zero.** Missing months or fields are handled explicitly, flagged, and propagated into a confidence level. If baseline energy is zero or unavailable, improvement potential is reported as `unavailable` with a reason.
9. **Large ≠ inefficient.** Efficiency judgements use intensity (kWh/m²) and peer context (type, age, size), never total consumption alone.
10. **No leakage.** Train/val/test splits are made at property level (and at customer level where customers own several properties). Fields that would not exist at prediction time are never used as features: EPC "potential" fields, the recommendations themselves, future sales, and post-retrofit data.
11. **No real personal data in the product.** Address fields are used only for record linkage and are dropped afterwards. Properties are keyed by salted hashes. Customers are synthetic.
12. **Honest precision.** All outputs are labelled "estimate". Savings and value are shown as ranges (P10–P90) alongside a central value. Rounding rules: kWh to the nearest 10, t CO2e to 0.01, £ to the nearest 500 for value and the nearest 10 for bills, % to 0.5. Never claim causality for value uplift.
13. **Never hardcode a factor, price or coefficient from memory.** Every constant comes from a file in `data/raw` or `configs/`, with its source URL, publication date and units recorded in the database. If an optional source is missing, use its documented fallback from §5b. If a core source is missing, or no fallback exists, stop and ask; do not guess.

# 3. Tech stack

- Python 3.12, `uv` for environment and lockfile, and a `Makefile` with one target per stage.
- Data: `polars` + `duckdb` for heavy ETL on Parquet; `pandas` only where libraries need it; `pandera` for schema validation.
- ML: `scikit-learn`, `lightgbm` (use `monotone_constraints` wherever monotonicity is expected), `statsmodels` (fixed-effects OLS for value), `shap` (explanations), `optuna` (light tuning, fixed seed).
- Database: **Neon Postgres** through `sqlalchemy 2` + `psycopg 3`, with migrations in **Alembic**. Read `DATABASE_URL` (pooled) and `DATABASE_URL_UNPOOLED` (direct; used for migrations) from `.env`. Use a Neon branch `dev` for experiments and `main` for the demo.
- API (built in a later stage): `fastapi`, `uvicorn`, `pydantic v2`, `httpx`.
- LLM: **Google Gemini** (`GEMINI_API_KEY`, default model `gemini-2.5-flash`, fallbacks via `GEMINI_FALLBACK_MODELS`) over the REST `generateContent` API through `httpx` (no extra SDK). The provider is pluggable, and a deterministic template explainer serves as the offline fallback.
- Quality: `pytest`, `hypothesis`, `ruff`, `mypy` (lenient), and `structlog` JSON logging.
- Global seed `42` everywhere. Persist artifacts with `joblib` plus a JSON model card.

# 4. Repository layout

```
greenhome/
  backend/
    CLAUDE.md  AGENTS.md  Makefile  pyproject.toml  .env.example  alembic.ini
    configs/   scope.yaml  weights.yaml  subscore_mappings.yaml  retrofit_catalogue.yaml
               assumptions.yaml  splits.yaml  column_maps/epc.yaml  column_maps/need.yaml
    data/      raw/ (gitignored, user-downloaded)  interim/  processed/  cache/
    migrations/versions/            # one migration per stage group, created only when that stage starts
    src/greenhome/
      config.py  db.py  registry.py  logging.py
      ingest/      epc.py ppd.py need.py ghg.py lcl.py hpi.py geo.py apis.py
      quality/     profiling.py flags.py
      features/    epc_parse.py harmonise.py annualise.py
      synth/       energy_monthly.py customers.py retrofit_history.py
      scoring/     subscores.py green_score.py
      models/      energy_model.py sap_surrogate.py relevance_model.py value_model.py
      calibration/ need_did.py
      retrofit/    catalogue.py feasibility.py recommender.py ordering.py
      simulate/    enduse.py package.py uncertainty.py
      carbon/      carbon.py
      value/       baseline.py uplift.py linkage.py
      detector/    detector.py
      assess/      assessment.py contract.py        # the single orchestrator used by batch, API and what-if
      eval/        report.py metrics.py baselines.py
      llm/         (later)   memory/ (later)   api/ (later)
    scripts/   run_stage.py
    tests/
    reports/   eval/  data_quality/  model_cards/
    docs/      DATA.md  SCORING.md  ASSUMPTIONS.md  DECISIONS.md  RESPONSIBLE_AI.md  ARCHITECTURE.md
```

# 5. Data inputs: minimum-data mode (the default for this prototype)

### 5a. Core data (all four must exist in `data/raw/<key>/`; stop and ask if any is missing)

| key | content | role |
|---|---|---|
| `epc` | Domestic EPC certificates + recommendations + data dictionary (England & Wales) | property spine, features, relevance labels, indicative costs (heat pumps included) |
| `need_anon` | NEED anonymised data 2026: **50k-row CSV + metadata ODS only** | real metered gas/elec + measure installs: energy model, intensity benchmarks, savings calibration |
| `ghg_factors` | DESNZ GHG conversion factors 2026: **flat file only** (July 2026 update) | emissions factors per fuel |
| `ppd` | HM Land Registry Price Paid Data: **2023, 2024, 2025 and 2026 (year-to-date) yearly files only** | sales history, value model |

Fetched automatically by `ingest/apis.py` (free APIs, cached to `data/raw/<key>/`; only an internet connection is needed): `pvgis` (PVGIS PVcalc → kWh/kWp by region), `heatpumpmonitor` (HeatpumpMonitor.org yearly stats → SCOP distribution), `weather` (Open-Meteo → monthly HDD by region).

### 5b. Optional upgrade folders and their fallbacks

Detect each folder in S1. If it is present, use it. If it is absent, apply the fallback, log it in `docs/DECISIONS.md` and `ops.dataset_registry` (status `fallback`), and list it in every Stage Summary. Code every fallback behind a single switch so that adding the folder later and re-running the affected stages replaces the fallback with no other code changes.

| key (optional) | if present | fallback when absent | stages affected |
|---|---|---|---|
| `lcl_smartmeter` | LCL monthly/half-hourly load shapes; simulated PV self-consumption | documented monthly electricity seasonal profile in `configs/assumptions.yaml`; PV self-consumption as a low/central/high assumption range with its source or rationale | S2, S4, S6 |
| `need_tables` | official NEED benchmarks + impact-of-measures comparison | benchmarks derived from the NEED 50k sample; calibration compared with the brief's illustrative ranges; official comparison listed as a limitation | S5, S8 |
| `ukhpi` | HPI-indexed last sale as current value; HPI as a market feature | current value = value-model prediction at the as-of date (or the last sale if it is within 12 months); market conditions via sale year-month effects | S2, S7 |
| `geo` | LAD → Region lookup | LA → region mapping for the scope LAs written in `configs/scope.yaml` | S1 |
| `bus_costs` | BUS heat pump costs | heat pump cost range parsed from EPC recommendation indicative costs | S5 |
| `energy_prices` (`configs/energy_prices.csv`) | £/year bills, savings and payback | £ fields are `null` with status `prices_not_configured`; nothing else changes | S6 |
| `need_anon` 4M ZIP | larger training and calibration sample | 50k sample; pool strata where treated counts are small; report n in every model card | S4, S5 |
| older `ppd` years (2012–2022) | repeat-sales DiD reference for value uplift | reference reported as `unavailable (insufficient history)`; value model evaluated against its simple baseline only | S7, S8 |
| `ucl_linked`, `os_uprn`, `nhle` | linkage validation, coordinates, heritage constraints | manual 100-row linkage check; no map; no heritage gate | S2, S6 |

**Column names change between data releases.** Before you parse a file, read its header and data dictionary, then write `configs/column_maps/*.yaml` that maps raw names to canonical names. Never assume a column exists.

# 6. Database strategy: create tables incrementally, stage by stage

- Never create the whole schema up front. Each stage gets **its own Alembic migration**, created and applied only when that stage begins. It contains only the tables that stage writes. Name migrations `sNN_<stage_name>`.
- Postgres schemas: `ops` (runs, registry), `ref` (reference data), `core` (canonical entities), `ml` (models, metrics, predictions), `engine` (scores, recommendations, scenarios), `eval`, `llm`, `mem`, `app`.
- Heavy data stays in Parquet/DuckDB. Neon holds the curated modelling set, reference tables, model registry, engine outputs and app data. Load in batches with `COPY`.
- Every write is tagged with `run_id` from `ops.pipeline_runs`. Every stage is idempotent: re-running it replaces that run's rows without duplicating them.
- Ask me before any `DROP` or destructive migration on the `main` branch.

Planned table groups (create each group only in its stage):

| Stage | Tables |
|---|---|
| S0 | `ops.pipeline_runs(run_id, stage, status, started_at, finished_at, git_sha, config_hash, summary jsonb)`, `ops.dataset_registry(dataset_key, file_path, source_url, licence, publisher, published_on, sha256, n_rows, downloaded_at, notes)` |
| S1 | `ref.emission_factors(fuel, factor_kg_co2e_per_kwh, scope_basis, year, source_url, table_ref, units)`, `ref.regions`, `ref.pv_yield(region, kwh_per_kwp, tilt, azimuth, source)`, `ref.hp_performance(scop_p10,p50,p90, filters, source)`, `ref.degree_days(region, month, hdd)`, `ref.need_benchmarks(source: 'need_anon_50k'|'need_tables')`, `ref.assumptions(key, value, low, high, units, source, rationale)`. Create `ref.hpi_index` and `ref.energy_prices` **only when** their upgrade data exists |
| S2 | `core.properties`, `core.property_features`, `core.energy_usage_monthly(property_id, month, electricity_kwh, gas_kwh, is_estimated_read, source)`, `core.sales_history(property_id, sale_date, price, energy_rating_at_sale, sap_at_sale, tenure, new_build)`, `core.property_value_baseline(property_id, as_of, value_estimate, method, low, high)` (kept distinct from sales history), `core.retrofit_history`, `core.customers`, `core.customer_properties`, `core.splits(property_id, customer_id, split)`, `core.data_quality_flags(property_id, flag, severity, detail)`, `core.field_availability(field, available_at_prediction bool, reason)` |
| S3 | `engine.green_scores(property_id, run_id, score_raw, score, classification, confidence)`, `engine.score_components(property_id, run_id, component, input_value, subscore, weight, contribution, points_available, imputed bool)` |
| S4 | `ml.models(model_id, name, version, task, features jsonb, params jsonb, train_rows, artifact_path, card_path, created_at)`, `ml.model_metrics(model_id, split, metric, value, baseline_name, baseline_value)`, `ml.predictions_energy`, `ml.predictions_sap` |
| S5 | `ref.retrofit_catalogue`, `ml.retrofit_effects(measure, stratum, effect_pct, ci_low, ci_high, n_treated, n_control, method)`, `engine.efficiency_flags(property_id, run_id, is_poor, issues jsonb, improvement_potential_pct, ip_status, rank)` |
| S6 | `engine.recommendations(property_id, run_id, measure, order_idx, feasible, suitability, relevance_prob, reason, elec_saving_kwh, gas_saving_kwh, standalone_* , incremental_*, p10/p90 cols, cost_low, cost_high)`, `engine.scenarios(scenario_id, property_id, measures jsonb, overrides jsonb, origin, created_by)`, `engine.scenario_results(scenario_id, fuel, baseline_kwh, after_kwh, saving_kwh, p10, p90, carbon_kg, …)` |
| S7 | `engine.value_estimates(property_id, scenario_id, baseline_value, method, sap_before, sap_after, band_before, band_after, uplift_pct_low, uplift_pct_high, value_low, value_high, status, caveat)` |
| S8 | `eval.metrics(run_id, component, metric, split, value, baseline, notes)`, `eval.test_predictions(...)` |
| S9+ | `llm.*`, `mem.*`, `app.*` (specified in later prompts) |

# 7. Staged build plan with gates

Work strictly stage by stage. After each stage: run its tests, write its section in `reports/` and `docs/`, record the run in `ops.pipeline_runs`, and print a **Stage Summary** (what was built, row counts, key metrics, open issues, decisions taken). Stop and wait for my "continue" before starting the next stage. A stage is not done until its acceptance checks pass.

### S0 – Scaffold
Repo layout, `uv` project, Makefile (`make s0 … s8`, `make all`, `make test`), config loader, structlog, a Neon connection check (print the server version and branch), Alembic setup with the S0 migration, and `.env.example` (`DATABASE_URL`, `DATABASE_URL_UNPOOLED`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `HASH_SALT`, `INTERNAL_API_KEY`, `CLERK_ISSUER`, `CLERK_JWKS_URL`).
*Accept:* `make s0` succeeds, and `ops` tables exist on the Neon `dev` branch.

### S1 – Ingest, profile, register
- Check the four core folders (§5a); stop if one is missing. Detect each optional folder (§5b) and set its mode (`real` or `fallback`). Hash each file, count rows, and insert it into `ops.dataset_registry` with its licence, source URL and mode. Print a table of core files found and of optional folders with the fallback in use.
- Convert raw CSV, XLSX and ZIP files to Parquet in `data/interim`. Filter EPC and PPD (2023–2026) to the LAs in `configs/scope.yaml` early. Write the LA → region mapping into `scope.yaml` when `geo` is absent.
- Parse the GHG flat file: extract **UK electricity** (generation; also record T&D separately, and document which consumption basis you use in `DECISIONS.md`) and **natural gas, kWh (gross CV)**, both in kg CO2e/kWh. Load them into `ref.emission_factors` with table references.
- Run the API fetchers with caching and polite rate limiting: PVGIS `PVcalc` for each region centroid (1 kWp, loss 14%, optimal angle, plus south/east/west variants); HeatpumpMonitor.org yearly stats (filter on data completeness and quality flags, then derive SCOP P10/P50/P90 overall and by heat-emitter or flow-temperature group where available); Open-Meteo daily temperatures for each region centroid, converted to monthly HDD (base 15.5 °C) for 2012 onwards.
- Load the regions, and build `ref.need_benchmarks` from the NEED 50k sample: intensity and consumption percentiles by type × age × floor-area band. Use `need_tables` instead if that folder exists. Write every fallback assumption (electricity seasonal profile, PV self-consumption range, boiler efficiency, hot-water share defaults) into `configs/assumptions.yaml` and `ref.assumptions`, each with a source or rationale. Create an empty `configs/energy_prices.csv` template (`fuel, unit_rate_p_per_kwh, standing_charge_p_per_day, period, source_url`) and carry on without it: £ outputs stay hidden until it is filled.
- Write a profiling report (`reports/data_quality/s1_profile.md`): missingness per column, value ranges, category cardinalities, duplicate certificates per property, NEED validity flags, and the treated-household counts per measure in the NEED 50k sample (this sets how far S5 must pool strata).
*Accept:* the four core datasets are registered, every optional folder shows its mode, the emission factors are loaded with sources, the profile report exists, and S1 tables exist.

### S2 – Canonical dataset, linkage, semi-synthetic usage, splits
- **EPC spine.** Keep the latest certificate per property (UPRN where present, otherwise a normalised address key). Map fields into canonical features: `property_type`, `built_form`, `age_band` (plus a numeric midpoint year), `floor_area_m2`, `habitable_rooms`, `bedrooms_est` (rooms-based, flagged as estimated), `sap_score`, `energy_rating`, `walls_type` / `walls_insulated` / `walls_eff`, `roof_type` / `loft_insulation_mm` / `roof_eff` / `has_dwelling_above`, `floor_eff`, `glazing_type` (single / secondary / double_pre2002 / double / triple) / `multi_glaze_pct`, `main_heating` (gas_condensing_boiler / gas_noncondensing / oil / lpg / electric_storage / direct_electric / ashp / gshp / solid / community / other) / `main_fuel` / `heating_eff`, `hot_water_type`, `controls_level` (0–5), `has_pv` / `pv_pct_roof` / `pv_kwp_est`, `solar_thermal`, `mains_gas`, `tenure`, `local_authority`, `region`, `lodgement_date`. Parse free-text descriptions with tested regexes in `features/epc_parse.py`, with unit tests drawn from real examples. Keep the modelled EPC fields (`energy_consumption_current`, `heating/hot_water/lighting_cost_current`) as **features**. Keep the `*_potential` fields **only** as evaluation references (`core.field_availability` marks them unavailable at prediction time).
- **NEED preparation.** Harmonise the NEED attributes to the same canonical categories (property type, age band, floor-area band, EPC band, region, heating fuel, LI/CWI/PV/condensing-boiler flags with install year). Build the target-year consumption with validity flags.
- **PPD↔EPC linkage.** Use deterministic normalised-address matching within postcode (PAON/SAON/street against the EPC address lines). Take `energy_rating_at_sale` from the EPC lodged closest *before* the sale date. Report the match rate, and check precision by hand on a 100-row random sample (or against `ucl_linked` if present). Keep only standard residential transactions (PPD category A; types D/S/T/F). Then drop all address fields and replace them with `property_id = sha256(HASH_SALT + uprn_or_addresskey)`.
- **Current value baseline** (`core.property_value_baseline`). In minimum-data mode: use the last sale if it falls within 12 months of the as-of date (`method='recent_sale'`); otherwise fill the value in S7 from the value model (`method='model'`). When `ukhpi` exists, index the last sale to the as-of date by LA × property type instead (`method='indexed_last_sale'`). This table must stay separate from `core.sales_history`.
- **Semi-synthetic metered energy** (`synth/energy_monthly.py`). For EPC homes, generate 24 months of `electricity_kwh` and `gas_kwh`:
  1. The annual baseline per fuel = the S4 energy model's prediction from the harmonised features × a lognormal residual sampled from NEED test-set residuals for the same stratum. Until S4 exists, use NEED stratum medians and regenerate after S4.
  2. Split gas monthly by regional HDD (Open-Meteo) with a hot-water and cooking base load. Shape electricity with the documented seasonal profile from `configs/assumptions.yaml` (or with Low Carbon London household profiles when `lcl_smartmeter` exists).
  3. Solar homes get imports reduced by simulated self-consumption. Heat-pump or electric-heated homes put heating demand in electricity and have no gas. Off-gas homes have `gas_kwh = NULL` (not 0).
  4. Inject documented realistic gaps: about 10% of homes miss 1–4 months, about 3% have fewer than 6 months, about 1% contradict their EPC (for example, gas use despite a heat pump), and about 1% have zero-read months.
  Write every rule and parameter into `docs/DATA.md`, and state plainly that **agreement with synthetic targets does not prove real-world accuracy**.
- **Synthetic customers.** Assign 1–3 properties per customer within the same LA. Generate a small `core.retrofit_history` drawn from EPC evidence (for example, a later certificate showing a measure that an earlier one lacked) and NEED install rates.
- **Splits.** Group by `customer_id`, stratify by LA × rating band: 70/15/15 train/val/test. Add a separate temporal holdout for the value model: sales from the last 6 months of the available PPD data (the window is shorter than usual because only 2023–2026 is loaded; record this in DECISIONS.md). Write unit tests asserting that no property or customer appears in more than one split.
- **Data quality flags.** Implement the flags `MISSING_FLOOR_AREA`, `MISSING_RATING`, `INSUFFICIENT_METER_DATA` (<6 months), `PARTIAL_METER_DATA` (6–11), `CONFLICT_HEATING_FUEL`, `CONFLICT_RATING_INTENSITY` (A/B rating with intensity above the stratum P90, or F/G below P10), `CONFLICT_SOLAR`, `ZERO_GAS_WITH_GAS_HEATING`, and `STALE_EPC` (>10 years). Each has a severity and a documented effect on confidence.
*Accept:* row counts are reported, the linkage match rate and checked precision are reported, the leakage tests pass, `docs/DATA.md` is written (sources, licences, schema, field availability, synthetic rules, limitations), and S2 tables are loaded.

### S3 – Green Home Score
Put every mapping in `configs/subscore_mappings.yaml` and document it in `docs/SCORING.md`. Default mappings follow; tune only with a written reason.
- **Energy efficiency (0.25):** s = clip(SAP, 0, 100). If SAP is missing but the band is known, use the band midpoint (A 96, B 85.5, C 74.5, D 61.5, E 46, F 29.5, G 10) with `imputed=true`. If both are missing, use the S4 SAP-surrogate prediction with `imputed=true` and lower confidence.
- **Energy intensity (0.20):** I = annualised (grid import + gas + estimated PV self-consumption) / floor area. Self-consumption is included so that solar is not double-counted with the Renewable component; justify this in SCORING.md. s = 100 when I ≤ I₀ and 0 when I ≥ I₁, log-linear in between, where I₀ and I₁ are the P5 and P95 of NEED-derived intensity across all homes. The mapping is absolute and monotone decreasing, with no peer adjustment. Peer context is applied in the detector instead.
- **Insulation (0.15):** a weighted mean of walls, roof and floor efficiency (Very Poor 0, Poor 25, Average 50, Good 75, Very Good 100), with heat-loss weights walls 0.45, roof 0.35, floor 0.20. Elements that don't apply (a dwelling above or below) are dropped and the weights renormalised. Loft depth refines the roof element when available (0 mm → 0, 270+ mm → 100, linear between).
- **Heating system (0.15):** a base score by type (gshp 100, ashp 95, gas_condensing 60, community 55, lpg/oil condensing 40, gas_noncondensing 35, electric_storage 30, oil/lpg noncondensing 25, direct_electric 20, solid 10), averaged 70/30 with the EPC heating efficiency rating score. Document it.
- **Windows and glazing (0.10):** type score (single 0, secondary 40, double_pre2002 60, double 80, triple 100) × multi_glaze_pct, plus single × (1 − pct).
- **Renewable (0.10):** s = min(100, 100 × estimated PV generation / annual electricity demand) + 25 if solar thermal, capped at 100. A heat pump is not counted here (it is already counted in Heating); write down the justification.
- **Smart energy management (0.05):** controls level 0 none, 1 programmer, 2 programmer + room thermostat, 3 + TRVs, 4 time-and-temperature zone control, 5 smart/learning thermostat → 0/20/40/60/80/100.
- Output each component's `contribution = w·s` and `points_available = w·(100 − s)`. Store the raw (unrounded) score.
- **Tests:** hypothesis monotonicity for every sub-score, weights summing to 1, an all-best home scoring 100 and an all-worst home scoring 0, and a reference fixture shaped like the brief's P10001 (rating E, high use, no solar, poor insulation, gas boiler, single glazing) landing in **Poor (30–49)**.
- **Report:** the score distribution, the cross-tab of score against EPC band, Spearman ρ between score and SAP (expected to be high but not 1 because of the other components), and the share in each classification by LA.
*Accept:* tests pass, every property is scored, and SCORING.md is complete.

### S4 – Core ML models (train on train, tune on val, report on test)
1. **Energy model** (`models/energy_model.py`). Train on **NEED real metered data** (the 50k sample in minimum-data mode; it is enough for LightGBM, but report n per stratum). There are two targets, annual gas and annual electricity for a fixed target year, each as `log1p(kWh)`. Use only harmonised features available for EPC homes. Use LightGBM with monotone constraints (floor-area band +; insulation flags −). Gas is modelled only for gas-heated homes, and the gas/no-gas split comes from the fuel field.
   *Baselines:* (a) the NEED stratum median (type × floor-area band) and (b) linear regression.
   *Metrics:* MAE, MdAPE and R² in kWh space on val and test, per fuel, plus P10–P90 interval coverage from quantile models. Keep a NEED holdout untouched.
2. **SAP surrogate** (`models/sap_surrogate.py`). Train on EPC: target `sap_score`, features from component descriptions, heating, glazing, PV, controls, type, age and area. Monotone constraints apply on the component efficiency ordinals.
   *Baselines:* linear regression, and band from the mean of the element ratings.
   *Metrics:* MAE in SAP points, exact band accuracy, and within-one-band accuracy.
   This model powers post-retrofit rating prediction (what-if and value) and imputation of missing ratings.
3. **Annualisation** (`features/annualise.py`). annual_f = Σ observed / Σ expected monthly share of the observed months, where the expected shares come from regional HDD (gas) or the electricity seasonal profile (assumptions file, or LCL when present). If coverage < 6 months, the baseline comes from the energy model with `source='modelled'` and a confidence downgrade. Test this on synthetic homes with known annual totals by artificially deleting months, and report the error against the number of missing months.
Register every model in `ml.models` with a model card (`reports/model_cards/*.md`: data, features, excluded fields and why, metrics against baselines, limitations).
*Accept:* every model beats its simple baseline on val (or the reason is explained), and the cards are written.

### S5 – Retrofit catalogue, effect calibration, efficiency detector
- **Catalogue** (`configs/retrofit_catalogue.yaml` → `ref.retrofit_catalogue`). Measures: `loft_insulation`, `cavity_wall_insulation`, `solid_wall_insulation`, `floor_insulation`, `double_glazing`, `smart_thermostat` (smart controls), `heat_pump_ashp`, `solar_pv`, and `led_lighting` (optional). Each entry carries: applicability conditions (machine-readable), the end-use affected, an effect distribution (low/central/high), cost low/high, sources and assumptions. Start from the brief's illustrative priors (loft 12–18% of space heating, glazing 8–12% of space heating, smart thermostat 5–10% of heating, heat pump 15–25% of purchased energy as a sanity bound, solar 20–35% of imports as a sanity bound). Then **override them with calibrated values**. Costs come from EPC recommendation `indicative_cost` text (parsed), including heat pump recommendations; use BUS heat pump costs instead when `bus_costs` exists.
- **NEED difference-in-differences calibration** (`calibration/need_did.py`). For loft insulation, cavity wall, condensing boiler and PV installed in year Y (both Y−1 and Y+1 valid): effect = median(post/pre)_treated ÷ median(post/pre)_control − 1, where controls come from the same stratum with no installs in Y−1…Y+1. Bootstrap 95% CI. Use **train-split households only**. The 50k sample has few treated homes per fine stratum, so start with property type × age band and pool coarser (down to property type, then all homes) until each cell has at least 30 treated homes. Record the pooling level per estimate. Compare the estimates with the brief's illustrative ranges, and with the official NEED impact-of-measures tables when `need_tables` exists; otherwise list that comparison as a limitation. Store the results in `ml.retrofit_effects` and feed the central values and ranges into the catalogue.
- **Efficiency detector** (`detector/detector.py`). `is_poor` = classification ∈ {Poor, Very poor}. Key issues are rule-based with thresholds documented: intensity above the stratum P75 for peers (type × age × floor-area band); insulation sub-score < 40 (with which element); a non-condensing, old or high-carbon heating type; single or partial glazing; no renewables while the roof is suitable; no heating controls. Each issue has evidence values.
- **Improvement potential** = 100 × (E_base − E_after)/E_base on purchased energy, where E_after is the full feasible package from the S6 simulator. Report the per-fuel deltas too. `ip_status` ∈ {ok, unavailable_zero_baseline, unavailable_missing_baseline}. Rank properties by IP within the portfolio and by LA.
*Accept:* calibrated effects fall inside or near the brief's illustrative ranges (and the official NEED figures when available), any gaps are explained, and the detector is evaluated in S8.

### S6 – Retrofit engine, savings simulator, carbon
- **Feasibility** (hard gates, `retrofit/feasibility.py`). Loft only with a pitched roof and no dwelling above, and loft < 200 mm. Cavity only if the walls are cavity and unfilled. Solid wall only if the walls are solid and uninsulated. Glazing only if single, secondary or partial. Smart thermostat only with a wet central-heating system and controls level < 5. ASHP only if no heat pump is present and the property is not a flat without outdoor space; it is never infeasible because of poor insulation, but suitability drops. PV only for houses and bungalows (or flats with a dwelling-free roof) without existing PV ≥ 2 kWp. Each infeasible measure returns a machine-readable reason (`already_installed`, `not_applicable_wall_type`, `no_roof_access`, `heritage_constraint`, …).
- **Relevance model** (`models/relevance_model.py`). A multi-label LightGBM. Labels: whether the EPC assessor recommended each measure (from the recommendations file, mapped to your measure keys). Features: certificate fields only (no potential fields, no recommendation text).
  *Baseline:* feasibility rules alone.
  *Metrics:* per-measure ROC-AUC, PR-AUC and F1@threshold; NDCG@5 and Kendall τ between your ordering and the assessor's improvement order.
- **Suitability.** High / Medium / Low comes from feasibility (gate) + relevance probability + expected saving share + pre-requisites. For example, a heat pump is High only if the insulation sub-score after any recommended fabric measures is ≥ 60; otherwise it is Medium with the reason "insulate first". Document the thresholds.
- **Ordering** (`retrofit/ordering.py`). Use a dependency DAG: fabric (loft → cavity/solid wall → floor → glazing) → controls → heat pump → solar PV (sized after the heat pump, because heat-pump electricity demand changes self-consumption). Ties are broken by kWh saved per £ (central). Return the ordered list and an order rationale string per item.
- **End-use simulator** (`simulate/enduse.py`, `simulate/package.py`). Decompose the baseline per fuel into end uses: space heating, hot water, cooking, lights and appliances, and electric heating where relevant. Use shares from EPC modelled cost splits (heating/hot water/lighting) with documented fallbacks. Apply measures **in order** to the remaining demand:
  - Fabric measures multiply the remaining space-heating *heat* demand by (1 − effect). The smart thermostat multiplies the remaining heating demand.
  - The heat pump converts the remaining space heating + hot water heat demand (gas kWh × the boiler efficiency assumption) to electricity / SCOP. SCOP is drawn from `ref.hp_performance`, shifted down for low insulation scores. Gas for space heating and hot water goes to 0; gas cooking remains.
  - PV generation = kWp × regional PVGIS yield. Grid-import reduction = generation × self-consumption fraction, capped at demand. Exports are not purchased energy. In minimum-data mode the fraction is the low/central/high range from `ref.assumptions` (scaled by the ratio of generation to post-measure electricity demand, documented). When `lcl_smartmeter` exists, derive it instead by simulating LCL half-hourly profiles against a PVGIS-shaped generation profile.
  - Outputs, per measure and per fuel: **standalone** saving (measure alone on the baseline), **incremental** saving (in package order), and **package** total. Assert Σ incremental = package total (within 1 kWh).
  - Uncertainty: 500 Monte Carlo draws over effect ranges, SCOP, self-consumption and baseline uncertainty give P10/P50/P90 per fuel. The seed is fixed, giving deterministic outputs.
  - £/year: only when `configs/energy_prices.csv` is filled. Otherwise every £ field is `null` with status `prices_not_configured`. When filled: standing charges change only if gas is disconnected (keep the gas standing charge by default and document this), and payback is labelled indicative.
- **Carbon** (`carbon/carbon.py`). ΔC = Σ_f ΔE_f × EF_f over f ∈ {elec, gas}, in kg CO2e/yr and t CO2e/yr, with each factor's ID and source attached to the result. Positive ΔC = reduction. Also report baseline and after emissions.
- **The single orchestrator `assess/assessment.py::assess(property_input, scenario=None) -> Assessment`** runs data-quality flags → features → score → detector → recommendations → simulation → carbon → value (S7) → **after-scenario score** (re-score with the post-retrofit features and intensity). Batch, API and what-if all call this one function.
*Accept:* the end-to-end `assess()` works on 20 fixtures covering the brief's scenario tests (missing data, conflicting data, infeasible measure requested, interacting measures, electricity rising after a heat pump, insufficient information). The numeric invariants are tested.

### S7 – Property value impact
- **Hedonic models** on linked 2023–2026 sales (train/val/test by property group, plus the temporal holdout). The target is `log(price)`. Features: floor area, type, built form, age band, rooms, rating/SAP at sale, LA, out-of-fold target-encoded postcode sector, sale year-month (this carries market conditions in minimum-data mode), tenure, new-build. Add the HPI level (LA × type) as a feature only when `ukhpi` exists.
  - Model A is a fixed-effects OLS (statsmodels) with band dummies (D as the reference) plus controls, LA × quarter fixed effects and clustered SEs. It gives an interpretable band premium with CI.
  - Model B is LightGBM with monotone constraints (+SAP, +area), with 20 bootstrap refits.
  - *Baseline:* LA × type median £/m² from the most recent 12 months of sales × floor area (HPI-indexed when `ukhpi` exists).
  - *Metrics:* MAE, MdAPE, R² (log) on test and temporal holdout, and P10–P90 coverage.
- **Uplift range** (`value/uplift.py`). Predict the post-retrofit SAP with the surrogate, then hold every other feature constant and compute the ratio predicted_after / predicted_before for each bootstrap model, alongside the OLS band-premium difference with its CI. The reported range is P10–P90 of the pooled distribution, clipped to the empirically observed band-premium range. Apply it to the current value baseline. Round to £500 and 0.5%. If the band doesn't change, report "little or no expected change". If there are no location, size, type or baseline value, return `status='insufficient_information'`.
- **Held-out reference.** With only 2023–2026 sales, repeat sales with a band change are rare. Count them first. If there are at least 30 pairs where the EPC band improved between sales and the floor area is unchanged, compute the DiD reference (observed change minus the change in matched same-band repeat sales) and report range coverage, the median error and n. Otherwise report the reference as `unavailable (insufficient history)` and say that older PPD years would enable it. In both cases, also compare the OLS band premia with the LightGBM-implied premia as an internal consistency check, and state the limits plainly (renovation confounding, selection).
- The caveat text is fixed in code: "Indicative estimate based on historical market associations in our dataset; not a valuation and not proof that retrofits cause price changes."
*Accept:* the models beat the baseline, the uplift is evaluated against the reference, and the value section is written in `docs/`.

### S8 – Batch run, full evaluation, STOP gate
- Run `assess()` for every test-split property (and the full portfolio) and write it to `engine.*`. Export `eval.test_predictions` and `reports/eval/test_predictions.parquet` with the schema documented.
- **Evaluation report** (`reports/eval/EVALUATION.md` + `metrics.json` + PNG charts), covering:
  - **Data quality:** missingness, linkage quality, leakage tests, label-generation rules.
  - **Score:** monotonicity tests, distribution, agreement with EPC band.
  - **Energy model** against its baselines.
  - **SAP surrogate** against its baselines.
  - **Relevance model** against the rule baseline, with ranking metrics.
  - **Improvement potential:** Spearman ρ and NDCG@50 of your IP ranking against the EPC-assessor reference ((consumption_current − consumption_potential)/consumption_current). Note that the definitions differ.
  - **Savings:** apply the simulator to held-out NEED installer households' pre-install consumption and compare with their observed DiD change (MAE in kWh and %, bias), against a baseline of the brief's illustrative midpoints.
  - **Carbon** reproducibility (rerun hash equality).
  - **Value:** price metrics against the baseline, and the uplift reference comparison (or the reason it is unavailable).
  - **Performance:** p50/p95 latency of `assess()`.
  - **Data mode:** a table of every optional folder, whether it ran as `real` or `fallback`, and which metrics each fallback weakens.
  - **Limitations.**
- Print a final metrics table, then **STOP**. The LLM, memory, API and frontend come only after I review the metrics.

# 8. The Assessment contract (`assess/contract.py`, pydantic)

Everything downstream (API, LLM, frontend) consumes this object and nothing else:
```
Assessment {
  property_id, run_id, as_of, engine_version, scenario_id|null,
  inputs: {canonical features…, provenance per field: "epc"|"user"|"imputed"|"synthetic"},
  data_quality: {flags:[{code, severity, message}], confidence: "high"|"medium"|"low"},
  score: {value:int, raw:float, classification, components:[{key, label, weight, input_summary, subscore, contribution, points_available, imputed}]},
  efficiency: {is_poor, issues:[{code, label, evidence}], improvement_potential:{status, pct, elec_delta_kwh, gas_delta_kwh}, peer_intensity_percentile},
  baseline_energy: {electricity_kwh, gas_kwh, purchased_kwh, source:"metered"|"modelled", months_observed, intensity_kwh_m2},
  recommendations:[{measure, label, order, suitability, reason, order_rationale, feasible:true,
                    standalone:{elec_kwh, gas_kwh}, incremental:{elec_kwh, gas_kwh, p10, p90}, cost_low, cost_high, bill_saving_gbp}],
  infeasible:[{measure, reason_code, explanation}],
  package: {electricity:{baseline, after, saving, p10, p90}, gas:{…}, purchased:{baseline, after, saving, saving_pct}, bill_saving_gbp},
  carbon: {baseline_t, after_t, reduction_t, p10, p90, factors:[{fuel, value, units, source}]},
  value: {status, baseline_value, baseline_method, band_before, band_after, uplift_pct_low, uplift_pct_high, value_low, value_high, caveat},
  score_after_package: {value, classification},
  facts: [{id:"F1", path:"package.gas.saving", value, unit, display}]   # flattened, numbered, used for LLM grounding
}
```

# 9. Engineering standards

- Every function that produces a number has a unit test. Every model has a model card. Every assumption has an entry in `docs/ASSUMPTIONS.md` with a source or rationale. Every non-obvious choice gets a dated entry in `docs/DECISIONS.md`.
- Reproducibility: `make all` rebuilds S0–S8 from `data/raw` and gives identical metrics (seeded). Config and data hashes are stored in each run.
- Performance target: a single `assess()` p95 < 800 ms (excluding the LLM). Cache model loading. Run Monte Carlo vectorised with numpy.
- Never silently drop rows. Log the counts at each filter with reasons.
- When in doubt about the problem statement, quote the relevant line from the brief in `DECISIONS.md` and choose the conservative interpretation.

# 10. Runtime application (API, LLM, memory, persistence, frontend)

The live app reuses the trained artefacts in `models/` and never retrains at request time.

- **API** (`app/main.py`, FastAPI). One pipeline (`app/pipeline.py::assess`) serves reports, custom homes, what-ifs and the portfolio. Endpoints: `/api/health`, `/api/properties[/{id}[/report]]`, `/api/assess`, `/api/whatif`, `/api/whatif/suggestions/{id}`, `/api/portfolio`, `/api/retrofits`, `/api/methodology`, `/api/metrics`, `/api/me/memory`, `/api/me/history`, `/api/db/status`.
- **Model runtime.** Use native LightGBM when its library loads; otherwise `app/lgbm_lite.py` walks the same text models in pure Python (needed where Windows Smart App Control blocks `lib_lightgbm.dll`). Keep `tests/test_runtime.py` proving both give the same outputs as `reports/test_predictions_pipeline.csv`.
- **LLM rules (Gemini).** (a) Explanations: the model receives only the FACTS built from the computed report. Every number in its reply is checked against the report; one retry listing the unsupported numbers, then the deterministic template. Record generator, model, latency and grounding in the report and in `llm.explanations`. (b) What-if parsing: Gemini may only *select* retrofit ids from a fixed enum through constrained JSON output (`responseSchema`). It never sees or outputs numbers. A keyword parser is the fallback. The engines then re-run for that scenario and only then is the new report explained. (c) The portfolio (batch) never calls the LLM. (d) Explanation temperature is 0.2 and parsing temperature is 0, and thinking is switched off on Flash models to keep cost and latency low.
- **Persistence (Neon, lazy table groups).** `app/db.py` uses `pg8000` (pure Python). No table exists until a feature first needs it: `ensure(group)` creates that group's schema and tables with idempotent DDL and records it in `ops.table_groups`. The groups are `app` (users, saved_properties), `engine` (reports), `mem` (customer_memory, events) and `llm` (explanations). Writes run on a background thread so they never slow a report. Without `DATABASE_URL`, the same functions use local JSON files, so the app always runs. Never drop or truncate these tables without asking.
- **Identity.** The Next.js server resolves the Clerk user and calls the API with `X-User-Id`, `X-User-Email` and `X-Internal-Key`. The API trusts identity headers only when `INTERNAL_API_KEY` matches. Memory, saved homes and history are keyed by that user id.
- **Customer memory.** Memory holds rejected and restored retrofits, completed retrofits, constraints and notes, with an append-only event log. It can only remove or re-rank options and must never change how a number is computed. The UI shows how recommendations change as memory builds up.
- **Frontend** (Next.js 16 App Router + Clerk + Tailwind 4; fonts Bricolage Grotesque for display and Inter for body). The browser talks only to `app/api/engine/[...path]` (a backend-for-frontend with an allow-list of paths). Pages: `/` (landing), `/dashboard` (score, components, plan, per-fuel energy, carbon, value, grounded explanation, what-if, memory), `/assess` (custom home; blank meter months are sent as missing, never zero), `/portfolio` (poor homes ranked by improvement potential), `/history` (memory timeline and saved reports), and `/methodology` (weights, mappings, held-out metrics vs baselines, prompts, emission factors, table-group status). Without Clerk keys the app runs in a labelled demo mode.

