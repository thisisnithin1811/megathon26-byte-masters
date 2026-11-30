"""Step 2c: hedonic property-value model (HM Land Registry Price Paid 2023-2026 x EPC).

Each sale is joined to the EPC certificate of the same property (same prop_key, see extract_data.py)
that was lodged most recently on or before the sale date (+30 days grace for certificates lodged at
completion). That certificate gives the energy rating AT SALE, so no future information is used.

Model: LightGBM on log(price) with home size, type, age, location (postcode district), sale month,
tenure, new-build flag and SAP points. SAP gets a monotone (+) constraint: a better rating may never
LOWER the predicted price, holding everything else fixed. This is a modelling prior, documented.
Five bootstrap models (80% of training properties each) give the uplift RANGE.

The uplift is an ASSOCIATION in historical sales, not a proven causal effect of retrofits.
Outputs: models/value_model_<k>.txt, models/value_meta.json; reports/value_metrics.json,
reports/test_predictions_value.csv
"""
from __future__ import annotations

import glob

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd

from common import LGB_REG, MODELS, PROCESSED, REPORTS, SEED, regression_metrics, save_json
from app.features import CATEGORIES, epc_features, split_of

VFEATS = ["ptype", "floor_area", "year_built", "sap", "region", "district", "sale_t", "new_build", "leasehold"]
VCAT = ["ptype", "region", "district"]
T0 = pd.Timestamp("2023-01-01")


def month_index(ts: pd.Series) -> pd.Series:
    return (ts.dt.year - T0.year) * 12 + (ts.dt.month - T0.month)


def vframe(d: pd.DataFrame, districts) -> pd.DataFrame:
    X = d[VFEATS].copy()
    X["ptype"] = pd.Categorical(X.ptype, categories=CATEGORIES["ptype"])
    X["region"] = pd.Categorical(X.region, categories=CATEGORIES["region"])
    X["district"] = pd.Categorical(X.district, categories=districts)
    for c in ("floor_area", "year_built", "sap", "sale_t", "new_build", "leasehold"):
        X[c] = X[c].astype(float)
    return X


def build() -> pd.DataFrame:
    con = duckdb.connect()
    cf = sorted(glob.glob(str(PROCESSED / "certs_*.parquet")))
    pf = sorted(glob.glob(str(PROCESSED / "pp_*.parquet")))
    sales = con.execute(f"""SELECT prop_key, transaction_id, TRY_CAST(price AS DOUBLE) price,
                                   CAST(TRY_CAST(date_of_transfer AS TIMESTAMP) AS DATE) sale_date,
                                   postcode, old_new, duration, ppd_category, record_status
                            FROM read_parquet({pf}) WHERE ppd_category = 'A' AND record_status = 'A'""").fetchdf()
    certs = con.execute(f"""SELECT *, CAST(TRY_CAST(lodgement_date AS DATE) AS DATE) lod FROM read_parquet({cf}, union_by_name=true)
                            WHERE prop_key IN (SELECT DISTINCT prop_key FROM read_parquet({pf}))""").fetchdf()
    con.register("s", sales)
    con.register("c", certs[["prop_key", "certificate_number", "lod"]])
    j = con.execute("""SELECT s.*, c.certificate_number FROM s ASOF JOIN c
                       ON s.prop_key = c.prop_key AND s.sale_date + INTERVAL 30 DAY >= c.lod""").fetchdf()
    f = epc_features(certs.set_index("certificate_number", drop=False))
    f["sap"] = pd.to_numeric(certs.set_index("certificate_number")["current_energy_efficiency"], errors="coerce")
    d = j.merge(f.reset_index(drop=True).assign(certificate_number=certs.certificate_number.values),
                on="certificate_number", how="inner")
    d["district"] = d.postcode.astype(str).str.split().str[0]
    d["sale_t"] = month_index(pd.to_datetime(d.sale_date))
    d["new_build"] = (d.old_new == "Y").astype(int)
    d["leasehold"] = (d.duration == "L").astype(int)
    d["split"] = d.prop_key.map(split_of)
    d = d[d.price.between(30_000, 5_000_000) & d.floor_area.between(15, 1000) & d.sap.between(1, 120) & d.ptype.notna()]
    print(f"sales: {len(sales)} standard sales in sample, {len(d)} joined to an EPC lodged before the sale")
    return d, len(sales)


def main() -> None:
    d, n_sales = build()
    tr, va, te = (d[d.split == s] for s in ("train", "val", "test"))
    counts = tr.district.value_counts()
    districts = sorted(counts[counts >= 5].index.tolist())
    mono = [1 if c == "sap" else 0 for c in VFEATS]
    params = dict(LGB_REG, num_leaves=63, min_data_in_leaf=40, cat_smooth=20, min_data_per_group=20,
                  monotone_constraints=mono, monotone_constraints_method="advanced")
    rng = np.random.default_rng(SEED)
    props = tr.prop_key.unique()
    models, preds = [], []
    for k in range(5):
        keep = set(rng.choice(props, int(0.8 * len(props)), replace=False))
        b = tr[tr.prop_key.isin(keep)]
        dtr = lgb.Dataset(vframe(b, districts), np.log(b.price), categorical_feature=VCAT, free_raw_data=False)
        dva = lgb.Dataset(vframe(va, districts), np.log(va.price), reference=dtr)
        m = lgb.train(dict(params, seed=SEED + k), dtr, 3000, valid_sets=[dva], callbacks=[lgb.early_stopping(80, verbose=False)])
        m.save_model(str(MODELS / f"value_model_{k}.txt"))
        models.append(m)
        preds.append(m.predict(vframe(te, districts), num_iteration=m.best_iteration))
    p = np.exp(np.mean(preds, axis=0))
    med = tr.groupby(["district", "ptype"]).price.median().rename("b").reset_index()
    base = te[["district", "ptype"]].merge(med, on=["district", "ptype"], how="left")["b"]
    base = base.fillna(te[["ptype"]].merge(tr.groupby("ptype").price.median().rename("b2").reset_index(), on="ptype", how="left")["b2"]).values

    # Uplift check on the test split: +1 EPC band step (~ +12 SAP points), everything else fixed
    up = []
    for m in models:
        X0 = vframe(te, districts)
        X1 = X0.copy()
        X1["sap"] = np.minimum(X1.sap + 12, 100)
        up.append(np.exp(m.predict(X1, num_iteration=m.best_iteration) - m.predict(X0, num_iteration=m.best_iteration)) - 1)
    up = np.array(up)
    metrics = {"data": {"standard_sales_in_sample": int(n_sales), "sales_joined_to_epc": int(len(d)),
                        "split_counts": d.split.value_counts().to_dict(), "districts_in_model": len(districts),
                        "sale_dates": [str(d.sale_date.min()), str(d.sale_date.max())]},
               "test": regression_metrics(te.price, p), "baseline": "median price by postcode district x property type (train split)",
               "baseline_test": regression_metrics(te.price, base),
               "uplift_plus_12_sap_points_pct": {"median": float(100 * np.median(up)), "p10": float(100 * np.percentile(up, 10)),
                                                 "p90": float(100 * np.percentile(up, 90)),
                                                 "spread_between_bootstrap_models_median": float(100 * np.median(up.max(0) - up.min(0)))},
               "best_iterations": [m.best_iteration for m in models]}
    print({k: round(v, 3) for k, v in metrics["test"].items()}, "baseline", round(metrics["baseline_test"]["mape_pct"], 2))
    print("uplift +12 SAP", metrics["uplift_plus_12_sap_points_pct"])
    pd.DataFrame({"district": te.district.values, "ptype": te.ptype.values, "sale_date": te.sale_date.values,
                  "sap_at_sale": te.sap.values, "actual_price": te.price.values, "predicted_price": p.round(-2),
                  "baseline_price": base}).to_csv(REPORTS / "test_predictions_value.csv", index=False)
    save_json({"features": VFEATS, "categorical": VCAT, "districts": districts, "n_models": len(models),
               "t0": str(T0.date()), "latest_sale_t": int(d.sale_t.max()), "monotone": {"sap": 1}}, MODELS / "value_meta.json")
    save_json(metrics, REPORTS / "value_metrics.json")


if __name__ == "__main__":
    main()
