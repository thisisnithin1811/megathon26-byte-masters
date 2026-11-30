"""Shared helpers for the training scripts (paths, metrics, LightGBM settings)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

# Folder with the outputs of extract_data.py and the two small raw files (NEED csv, DESNZ xlsx).
# Default: <Datasets>/processed next to this repo; override with GREENHOME_DATA=/path/to/Datasets
DATASETS = Path(os.getenv("GREENHOME_DATA", BACKEND.parents[2] / "Datasets"))
PROCESSED = DATASETS / "processed"
MODELS = BACKEND / "models"
REPORTS = BACKEND / "reports"
WORK = Path(os.getenv("GREENHOME_WORK", BACKEND / ".work"))  # intermediate tables (git-ignored)
for d in (MODELS, REPORTS, WORK):
    d.mkdir(parents=True, exist_ok=True)

SEED = 42
LGB_REG = dict(objective="regression", learning_rate=0.08, num_leaves=63, min_data_in_leaf=100,
               feature_fraction=0.9, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0,
               verbose=-1, seed=SEED, num_threads=2)


def regression_metrics(y, p) -> dict:
    y, p = np.asarray(y, float), np.asarray(p, float)
    err = p - y
    ss_res, ss_tot = float(np.sum(err ** 2)), float(np.sum((y - y.mean()) ** 2))
    return {"n": int(len(y)), "mae": float(np.mean(np.abs(err))), "rmse": float(np.sqrt(np.mean(err ** 2))),
            "r2": 1 - ss_res / ss_tot if ss_tot else float("nan"),
            "mape_pct": float(100 * np.mean(np.abs(err) / np.maximum(np.abs(y), 1e-9)))}


def save_json(obj, path: Path) -> None:
    path.write_text(json.dumps(obj, indent=2, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
