# Accuracy check of the deployed system

This page records an independent re-check of the deployed models (11 Oct 2026). Nothing was retrained. Every saved
model file was reloaded through `app/ml.py`, as the API loads it, and scored again on the held-out test split. The
LLM layer was tested live on the hosted app against the brief's targets.

## 1. What the brief asks for

The brief sets **numeric targets only for the LLM layer**: groundedness ≥ 90%, factual accuracy ≥ 90% and
unsupported claims < 5% (section 11).

For the models, it asks for three things:
- a comparison with a simple baseline on held-out data;
- documented splits;
- reproducible results.

It says raw metrics are "not a standalone ranking criterion" (sections 11 and 12). So "up to the mark" means:
1. every deployed model beats its simple baseline on the test split;
2. the saved files reproduce the reported numbers;
3. the LLM meets its three targets.

## 2. Which models are actually deployed

| Where | Runtime (from `/api/health`) | Models |
|---|---|---|
| Hosted (Vercel) | `model_runtime: lgbm_lite`, `model_stack: lightgbm` | LightGBM only. `.vercelignore` drops `models/*.ubj`, and `app/lgbm_lite.py` walks the same `.txt` trees in pure Python. |
| Local / full install | native LightGBM + XGBoost | LightGBM + XGBoost stack (`models/stack_meta.json`) |

All three runtimes were checked. On 1,000 held-out homes, the pure-Python walker gives the same predictions as native
LightGBM: the largest SAP difference is 2.6e-13. Scores and savings are identical.

The stack and LightGBM-only also give identical scores and classifications for every home. They differ only in the
model-based estimates (rating after retrofit, value).

## 3. Models against their baselines (test split, never seen in training)

Script: `training/verify_deployed.py --part epc|need|value`. Raw output: `reports/verification/*.json`.

| Model | Metric | Hosted (LGB) | Local stack | Simple baseline | Reported before | Reproduced |
|---|---|---|---|---|---|---|
| EPC rating (SAP), 183,155 homes | MAE, SAP points | **4.03** | **4.02** | 6.55 (median by type × decade) | 4.04 / 4.02 | yes |
| | same EPC band | 70.2% | 70.1% | 56.7% | 70.2% | yes |
| | within one band | 99.1% | 99.1% | 94.9% | – | – |
| Heating demand (log cost/m²) | MAE | **0.164** | **0.163** | 0.403 | 0.164 / 0.163 | yes |
| Retrofit relevance: loft | ROC-AUC | **0.979** | – | 0.870 (rule) | 0.979 | yes |
| Retrofit relevance: cavity wall | ROC-AUC | **0.981** | – | 0.857 | 0.981 | yes |
| Retrofit relevance: solid wall | ROC-AUC | **0.987** | – | 0.945 | 0.987 | yes |
| Retrofit relevance: glazing | ROC-AUC | **0.951** | – | 0.694 | 0.951 | yes |
| Retrofit relevance: controls | ROC-AUC | **0.986** | – | 0.874 | 0.986 | yes |
| Retrofit relevance: solar PV | ROC-AUC | **0.990** | – | 0.927 | 0.990 | yes |
| Gas use fallback (NEED), 5,470 homes | MAE kWh / MdAPE | **4,110 / 30.6%** | – | 4,361 / 32.6% | 4,110 | yes |
| Electricity fallback (NEED), 6,734 homes | MAE kWh / MdAPE | **1,566 / 38.1%** | – | 1,607 / 39.5% | 1,566 | yes |
| Property value, 22,550 sales | MAPE / MdAPE | **17.4% / 11.8%** | **17.3% / 11.7%** | 26.7% / 18.8% | 17.37 / 17.24 | yes |
| | within 20% of the price | 71.8% | 72.0% | 52.8% | – | – |

**Result:**
- Every deployed model beats its baseline on every metric above.
- Every reported number is reproduced from the saved files, within rounding:
  - SAP MAE differs by at most 0.02, because the API caps SAP at 100.
  - Value MAPE differs by at most 0.02 points.

**Two honest caveats:**
- **The electricity fallback is weak.** R² is 0.07, and its mean APE (54.1%) is slightly *worse* than the
  baseline's (53.7%), although its MAE, RMSE and median APE are better. With only banded NEED inputs, household
  behaviour dominates. That is why it is used only when a home has no meter data, and is labelled `modelled` with a
  10–90% range.
- **Relevance AUCs are high partly because the labels come from the same RdSAP software** that reads these inputs
  (see `EVALUATION.md` §3).

## 4. The whole pipeline on held-out homes

`--part pipeline --config stack|lgb_only|lite --n 500 --offset 0|500`

This runs 1,000 EPC test homes through `pipeline.assess()` in each runtime. Reference labels are each certificate's
own "potential" figures, which the models never see.

| Check | Stack | Hosted (LGB, lite) | Baseline |
|---|---|---|---|
| Spearman: our improvement potential vs EPC reference (no heat pump, like for like) | **0.414** | **0.409** | 0.266 (rank by worse SAP) |
| Rating after plan vs EPC potential, MAE (SAP points) | **5.78** | **5.84** | 13.98 (predict no change) |
| Latency of one report, p50 / p95 (no LLM) | 0.39 s / 0.61 s | 0.26 s / 0.40 s (lite: 0.31 / 0.55 s) | – |

Both checks beat their baselines. Latency is well inside the 800 ms p95 target in `CLAUDE.md`.

## 5. Value uplift: what can and cannot be checked

**Uplift for +12 SAP points (about one band)**, on 22,075 test homes:
- the median range is +0.2% to +2.4%;
- the raw bootstrap models dip below zero for 0.05% of homes (at worst −0.2%);
- `engines/value.py` floors the reported range at 0, so customers never see a negative uplift.

**Against real repeat sales.** 33 homes in the validation and test splits were sold twice in 2023–2026 with the
rating up ≥ 10 points and the same floor area:
- after removing the model's market drift, their price rose a median **32.5%**;
- 901 control homes, sold twice with no rating change, rose 3.3%;
- that is a difference of **29 points**, while our predicted uplift for those homes is **4.8–10.5%**.

The observed jump mostly reflects renovation done alongside the rating change (new kitchens and extensions, typical
of homes bought to refurbish), so it over-states the effect of the rating itself. Our range is the conservative one,
and the API keeps calling it "indicative, not causal". Thirty-three homes is too few for more than a sanity check.

## 6. A known accuracy gap: the API's input form

`--part inputs`, on 20,000 test homes:
- the SAP model scores **MAE 4.01** with the full EPC feature set;
- it scores **MAE 4.47** with the simpler `PropertyInput` the API accepts. That is still far better than the 6.55
  baseline.

The gap has two causes:

| Cause | MAE effect | Status |
|---|---|---|
| The rating is predicted for today (`lodgement_year` fixed to 2025), not for the certificate's year | +0.25 | by design (`DATA.md` §3) |
| The form cannot describe timber, system-built or "modern" walls, or room-in-roof, thatched or "modern" roofs, so they become unknown. This affects 22% of homes. | +0.21 overall; on those homes 3.15 → 3.89 | not fixed |

The second gap would close by adding those wall and roof types to `WallType` and `RoofType` in `app/models.py`, to the
mapping in `app/features.py` and to the home-details form. It is left for after the event because it changes the
input schema shared with the frontend.

It does **not** affect the Green Home Score, which uses the recorded rating. It only affects the imputed rating when
no EPC is supplied, and the rating after retrofits.

## 7. LLM layer: live evaluation against the brief's targets

Script: `training/llm_eval.py`, with 44 held-out scenarios in 5 groups:
- 8 demo homes;
- 12 held-out EPC homes;
- 8 explicit what-ifs;
- 8 plain-English what-ifs;
- 8 homes with missing, sparse, zero or conflicting data.

Every reply is scored automatically against the report the engines computed for it:
- **Numbers:** every number in the reply must match a number in the report.
- **Checkable statements:** score, class, band, the sign of a change, "gas falls to zero", "the biggest saving is X"
  and "uplift" wording.
- **Reviewer labels:** each reply was also read against its report. Two errors that the automatic checks cannot see
  were labelled in `reports/llm_eval/manual_labels_hosted-before.json`. The reviewer was Claude (an AI), not a person.

The hosted app has the Gemini key, so it was run there through a browser (`training/llm_eval_browser.js`).

**Before the fixes below** (hosted app, `gemini-3.5-flash-lite`, 11 Oct 2026):

| Metric | Result | Target |
|---|---|---|
| Groundedness (227 numbers) | **100%** | ≥ 90% ✔ |
| Factual accuracy (320 checked claims) | **97.5%** | ≥ 90% ✔ |
| Unsupported claims | **0%** | < 5% ✔ |
| Replies with no error at all | 81.0% (34 of 42) | – |
| What-if ran the scenario the question asked for | 72.2% | – |
| Conflicting inputs flagged | 0 of 3 | – |
| Template fallback | 2.4% (1 timeout) | – |
| Latency per report incl. LLM, p50 / p95 | 2.4 s / 4.7 s | – |

The three brief targets were already met. The per-reply view found real defects, all fixed in the engine:

| Defect seen (example) | Fix |
|---|---|
| "electricity use goes up by -4558.9 kWh" (4 replies) | The facts now carry `change_in_words` ("rises by 4558.9 kWh a year") and the prompt forbids "up by -X". `engines/explain.py` |
| "The upgrade that saves the most is loft insulation" when the heat pump saves more (2 replies) | The facts carry `largest_total_saving_on_its_own`, and the LLM is told not to rank numbers itself |
| "Gas use falls to zero" for an electrically heated home | The heat-pump reason depends on the fuel. `engines/retrofit.py` |
| "Heating fuel is outside our energy model" when no fuel was given | New reason: "Heating fuel unknown; we need it…" |
| "Should I insulate the loft before a heat pump? What if I do both?" ran the whole plan; "add solar and double glazing" ran the whole plan | Deterministic guards on the parser's choice: "all" without an all-cue becomes "only"; "add" of upgrades already in the plan becomes "only". `engines/whatif_parse.py` |
| "Can I get a heat pump for my flat?" and "triple glazing and a wind turbine" were refused as "not a what-if" | Named upgrade plus a change cue counts as a what-if. Upgrades outside the catalogue are named in a scenario note, with the nearest catalogue measure modelled when there is one. |
| Band A entered with SAP 25, a heat pump with gas fuel, or a gas boiler with zero gas readings were accepted silently | `pipeline._conflict_warnings`: each is reported as a data warning, and the LLM is told to mention warnings |

`tests/test_llm_eval_fixes.py` (12 tests) pins every fix. The full suite passes: 118 tests.

**After the fixes:** re-run once the fixed code is deployed (`python training/llm_eval.py --base <url> --tag hosted-after`).
The results go in `reports/llm_eval/summary_hosted-after.json`.

## 8. How to reproduce

```bash
cd backend/training
export GREENHOME_DATA=/path/to/Datasets      # Windows: set GREENHOME_DATA=...
python verify_deployed.py --part epc          # ~1.5 min; also caches the test split for the pipeline part
python verify_deployed.py --part need
python verify_deployed.py --part value
python verify_deployed.py --part inputs
python verify_deployed.py --part pipeline --config lite --n 500 --offset 0     # hosted runtime; repeat --offset 500
python verify_deployed.py --part summary      # pass/fail table -> reports/verification/summary.json
python llm_eval.py --base https://<your-app>.vercel.app --tag hosted-after   # needs the deployed app + Gemini key
python llm_eval.py --score ../reports/llm_eval/raw_hosted-before.json       # re-score the saved run offline
```
