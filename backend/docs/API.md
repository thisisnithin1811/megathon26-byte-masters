# API contract

Base URL: wherever the backend runs, e.g. `http://localhost:8000` or `https://api.yourdomain.example`.
All bodies are JSON. The regression models behind the score, savings and value are a LightGBM + XGBoost stack with learned non-negative weights (see `models/stack_meta.json` and `../experiments/RESULTS.md`); the stack is transparent to the API consumer. Formal schemas: `schemas/*.schema.json` (generated from `app/models.py`).
Real examples (produced by the trained models): `schemas/examples/`. Interactive docs: `/docs`.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/health` | – | `{status, version, models_loaded, llm_enabled}` |
| GET | `/api/properties?source=demo\|epc` | – | homes you can open: 8 labelled synthetic demo homes + 150 held-out EPC homes (address removed) |
| GET | `/api/properties/{id}/report?question=...` | – | **PropertyReport** |
| POST | `/api/assess` | **PropertyInput** | **PropertyReport** for any home you send |
| POST | `/api/whatif` | **WhatIfRequest** `{property_id or property, retrofits[], question?}` | **PropertyReport**, every engine re-run for that plan |
| GET | `/api/portfolio?only_poor=true&limit=50` | – | **PortfolioRow[]**, ranked by improvement potential |
| GET | `/api/methodology` | – | weights, sub-score mappings, emission factors, retrofit catalogue with evidence, LLM prompt |
| GET | `/api/metrics` | – | held-out evaluation results of every model (`reports/*.json`) |
| GET / POST | `/api/memory/{customer_id}` | **MemoryUpdate** `{rejected_retrofits[], constraints?, completed_retrofits[], note?}` | stored preferences |

Retrofit ids: `loft_insulation`, `cavity_wall_insulation`, `solid_wall_insulation`, `double_glazing`,
`smart_thermostat` (heating controls upgrade), `heat_pump`, `solar_pv`.

## PropertyInput (what you send)
`property_id` (required) and any of:
`property_type` (detached, semi_detached, terraced, flat, bungalow), `year_built`, `floor_area_m2`, `bedrooms`,
`region` (name like "North West" or ONS code like "E12000002"), `postcode_district` (e.g. "LS8", used by the value model),
`energy_rating{band, sap_score, certificate_date}`, `heating{system, fuel, boiler_age_years}`,
`insulation{roof_type, loft_mm, wall_type}`, `glazing{type, glazed_proportion_pct}`,
`renewables{solar_pv_kwp, solar_thermal, pv_self_consumed_kwh}`, `smart_controls`,
`current_value{estimate_gbp, valuation_date, source}` (today's value used as the BASELINE, never a past sale price),
`energy_usage[{month: "YYYY-MM", electricity_kwh, gas_kwh}]` (monthly; gaps allowed),
`constraints{listed_building, conservation_area, outdoor_space_for_heat_pump, roof_orientation, budget_gbp}`,
`completed_retrofits[{retrofit, completion_date}]`, `customer_id` (switches on customer memory).

Anything missing is handled explicitly: it is never treated as zero. The report says what was estimated and how.

## PropertyReport (what you get back)
| Block | Customer question | Contents |
|---|---|---|
| `meta` | – | ids, timestamp, method status, disclaimer |
| `data_quality` | – | months used/missing, annualisation rule, estimated inputs, warnings, what-if notes |
| `baseline_energy` | today | yearly electricity and gas, purchased energy, kWh/m², **source** (`metered` / `modelled` / `unavailable`), 10–90% range if modelled, space-heating kWh and method |
| `green_home_score` | How green is my home today? | score, class, range, 7 components (weight, sub-score, contribution, points lost, input summary, estimated?) |
| `poor_performance` | – | Poor/Very poor flag + key issues |
| `improvement_potential` | – | `100 × (E_baseline − E_after) / E_baseline` or "unavailable" + reason |
| `recommendations` | What should I improve? | ordered feasible retrofits: suitability, reason, order rationale, saving on its own per fuel, indicative cost + source, model probability, evidence |
| `excluded_retrofits` | – | what was left out and why |
| `package` | How much energy could I save? | after-energy per fuel, savings per fuel (negative = increase), sum of individual savings, interaction adjustment, per-step effects |
| `carbon` | … and carbon? | DESNZ 2026 factors with IDs, per-fuel kWh and kg CO₂e, total kg and t, formula |
| `score_after` | – | score, class and SAP after the plan |
| `property_value` | Could my value increase? | baseline + source, rating and SAP before/after, uplift % range, value range, caveat |
| `explanation` | – | text, generator (`llm` or `template`), model, **grounding** (numbers found/verified, unsupported list), LLM attempts |
| `customer_memory` | – | rejected retrofits, notes, effect on this report |

## Example
```bash
curl -s localhost:8000/api/whatif -H 'content-type: application/json' \
  -d '{"property_id":"P10001","retrofits":["loft_insulation","heat_pump"],"question":"What if I insulate and add a heat pump?"}'
```
