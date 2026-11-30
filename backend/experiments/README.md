# Experiments (M2): can ensembles beat the production LightGBM?

This folder is a **sandbox**. It reads the same data as the production training but writes only inside
`experiments/`. Nothing in `backend/models/`, `backend/app/` or `backend/reports/` is changed, so the running
API is unaffected.

## Purpose
To test whether combining several model types gives better accuracy than the single LightGBM model the backend uses.
The test is repeated with several random seeds, so a gain can be told apart from luck.

## The combination tested (in plain words)
- **Boosting** builds many small decision trees one after another, each fixing the previous ones' mistakes.
  We use three implementations of it: **LightGBM** (what production uses), **XGBoost** and **CatBoost**.
- **Bagging** builds many trees independently on random variations of the data and averages them.
  We use **ExtraTrees** in the stack and also report **Random Forest** on its own.
- **Stacking** works in three steps:
  1. Every model makes predictions on the *validation* homes.
  2. A tiny "meta" model learns how much to trust each one. Its weights are non-negative.
  3. That weighted mix is scored once on the *test* homes, which no model ever saw.

**Deployable variant:** "Stack LGB+XGB (monotone)". Both members obey the rule that a better home can never
get a worse prediction, and non-negative weights keep that rule true for the mix. The backend needs that
rule for its before/after calculations.

## Tasks
| Task | Predicts | Data | Primary metric |
|---|---|---|---|
| `sap` | EPC rating (SAP points) | EPC sample, 150k training homes per seed | MAE |
| `value` | sale price | Price Paid × EPC | MAPE |
| `need_gas` | annual gas kWh | NEED | MAE |
| `need_elec` | annual electricity kWh | NEED | MAE |
| `glazing` | "EPC recommends double glazing" | EPC + recommendations | ROC AUC |

## How to run
```bash
cd backend
pip install -r requirements-training.txt xgboost catboost matplotlib
# Windows: set GREENHOME_DATA=C:\...\Datasets   (macOS/Linux: export GREENHOME_DATA=...)
python experiments/run_experiments.py --seeds 0 1 2              # all tasks; resumes if interrupted
python experiments/run_experiments.py --tasks need_gas --seeds 0  # quick check (a few seconds)
python experiments/make_report.py                                 # charts + RESULTS.md
```
The run needs the training workspace (`.work/` and `Datasets/processed/`) produced by the production training scripts.
It caches its own tables in `experiments/.cache/`, which git ignores.
Runtime on 2 CPU cores is about 1 hour for 3 seeds; the NEED tasks take seconds.

## Outputs
- `RESULTS.md`: the write-up, with tables and charts.
- `figures/`: one chart per task (mean ± standard deviation across seeds) plus an overview of the gains.
- `results/runs.csv`: every model, task and seed.
- `results/summary.csv`, `results/gains_vs_production.csv`: the aggregates.

## Key design decisions
- **Fair comparison:** the same features, targets and property-level splits as production; validation is used
  only for early stopping and for the meta-learner, and test is used once.
- **Paired seeds:** each model is compared with production LightGBM *on the same seed*. "Better in 3/3 seeds"
  is the evidence that a gain is real.
- **Compute budget:** EPC tasks train on 150k homes per seed instead of 856k, so their absolute errors are slightly
  worse than production's. The method comparison is still like-for-like.
- **CatBoost runs without monotone constraints:** with them it gave biased predictions whenever a constrained
  feature was missing (documented in `run_experiments.py`).
