"""Step 1 of training: read the raw public datasets and write compact Parquet files.

Run this on the computer that holds the raw downloads (it streams ~100 GB of CSV with DuckDB,
one file at a time, so it works with 2 CPU cores and 3 GB of RAM).

    python training/extract_data.py --datasets "<path to Datasets>" --step certs --year 2024
    python training/extract_data.py --datasets "<path to Datasets>" --step recs  --year 2024
    python training/extract_data.py --datasets "<path to Datasets>" --step pp    --year 2024
    python training/extract_data.py --datasets "<path to Datasets>" --step all          # everything

What it writes (into <Datasets>/processed/):
    certs_<year>.parquet   EPC certificates of the SAMPLED properties (all their certificates)
    recs_<year>.parquet    EPC recommendations belonging to those sampled certificates
    recs_stats_<year>.json measure counts and indicative-cost statistics over ALL recommendations
    certs_stats_<year>.json row counts over ALL certificates of that year
    pp_<year>.parquet      Price Paid sales of the SAMPLED properties

Sampling rule (property level, reproducible):
    prop_key = postcode without spaces + "|" + house identifier
    house identifier = the first two number tokens of the address ("Flat 3, 12 High St" -> "3-12"),
                       or the first two words of the house name when there is no number.
    A property is in the sample when hash(prop_key) % 1000 < SAMPLE_PER_MILLE.
Because the same key is built from EPC addresses and from Price Paid addresses, a sampled home
keeps ALL its certificates and ALL its sales, which is what makes the property-level
train/validation/test split and the EPC-to-sales join possible.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import duckdb

SAMPLE_PER_MILLE = 60  # 6% of properties
YEARS_EPC = list(range(2008, 2027))
YEARS_PP = [2023, 2024, 2025, 2026]

CERT_COLS = [
    "certificate_number", "uprn", "postcode", "local_authority", "region", "property_type", "built_form",
    "construction_age_band", "total_floor_area", "current_energy_efficiency", "current_energy_rating",
    "potential_energy_efficiency", "energy_consumption_current", "energy_consumption_potential",
    "co2_emissions_current", "co2_emiss_curr_per_floor_area", "main_fuel", "mainheat_description",
    "mainheat_energy_eff", "mainheatcont_description", "mainheatc_energy_eff", "hotwater_description",
    "hot_water_energy_eff", "roof_description", "roof_energy_eff", "walls_description", "walls_energy_eff",
    "windows_description", "windows_energy_eff", "glazed_type", "multi_glaze_proportion", "floor_description",
    "floor_energy_eff", "photo_supply", "solar_water_heating_flag", "mains_gas_flag", "number_habitable_rooms",
    "number_heated_rooms", "floor_level", "flat_top_storey", "extension_count", "low_energy_lighting",
    "heating_cost_current", "hot_water_cost_current", "lighting_cost_current", "tenure", "transaction_type",
    "lodgement_date", "inspection_date", "report_type", "secondheat_description", "wind_turbine_count",
    "number_open_fireplaces",
]


def house_id_sql(addr_expr: str, name_expr: str) -> str:
    """SQL for the house identifier (see module docstring)."""
    nums = f"regexp_extract_all(upper({addr_expr}), '[0-9]+[A-Z]?')"
    words = f"regexp_extract_all(regexp_replace(upper({name_expr}), '[^A-Z ]', '', 'g'), '[A-Z]+')"
    return (f"CASE WHEN len({nums}) > 0 THEN array_to_string(list_slice({nums}, 1, 2), '-') "
            f"ELSE array_to_string(list_slice({words}, 1, 2), ' ') END")


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET memory_limit='2GB'; SET threads=2; SET preserve_insertion_order=false;")
    return con


def step_certs(ds: Path, out: Path, year: int) -> None:
    con = connect()
    src = ds / "domestic-csv" / f"certificates-{year}.csv"
    key = ("replace(upper(coalesce(postcode,'')), ' ', '') || '|' || " +
           house_id_sql("coalesce(address1,'') || ' ' || coalesce(address2,'')", "coalesce(address1,'')"))
    cols = ", ".join(CERT_COLS)
    con.execute(f"""CREATE TEMP VIEW c AS SELECT {key} AS prop_key, {cols}
                    FROM read_csv('{src.as_posix()}', header=true, all_varchar=true, ignore_errors=true)""")
    total = con.execute("SELECT count(*) FROM c").fetchone()[0]
    con.execute(f"""COPY (SELECT * FROM c WHERE hash(prop_key) % 1000 < {SAMPLE_PER_MILLE})
                    TO '{(out / f'certs_{year}.parquet').as_posix()}' (FORMAT parquet, COMPRESSION zstd)""")
    kept = con.execute(f"SELECT count(*) FROM '{(out / f'certs_{year}.parquet').as_posix()}'").fetchone()[0]
    (out / f"certs_stats_{year}.json").write_text(json.dumps({"year": year, "rows_total": total, "rows_sampled": kept}))
    print(f"certs {year}: {total} rows scanned, {kept} kept")


def step_recs(ds: Path, out: Path, year: int, part: str = "both") -> None:
    con = connect()
    src = ds / "domestic-csv" / f"recommendations-{year}.csv"
    certs = out / f"certs_{year}.parquet"
    con.execute(f"""CREATE TEMP TABLE s AS SELECT DISTINCT certificate_number FROM '{certs.as_posix()}'""")
    con.execute(f"""CREATE TEMP VIEW r AS SELECT certificate_number, improvement_item, improvement_id,
                        improvement_summary_text, indicative_cost,
                        regexp_extract_all(replace(indicative_cost, ',', ''), '[0-9]+') AS nums
                    FROM read_csv('{src.as_posix()}', header=true, all_varchar=true, ignore_errors=true)""")
    if part in ("both", "agg"):
        _recs_agg(con, out, year)
    if part in ("both", "sample"):
        _recs_sample(con, out, year)


def _recs_agg(con, out: Path, year: int) -> None:
    con.execute("""CREATE TEMP TABLE agg AS SELECT improvement_id,
                        mode(improvement_summary_text) AS summary_text, count(*) AS n,
                        count(*) FILTER (WHERE len(nums) > 0) AS n_cost,
                        quantile_cont(TRY_CAST(nums[1] AS DOUBLE), 0.5) AS median_low,
                        quantile_cont(TRY_CAST(nums[len(nums)] AS DOUBLE), 0.5) AS median_high,
                        quantile_cont(TRY_CAST(nums[1] AS DOUBLE), 0.25) AS p25_low,
                        quantile_cont(TRY_CAST(nums[len(nums)] AS DOUBLE), 0.75) AS p75_high
                    FROM r GROUP BY improvement_id""")
    rows = con.execute("SELECT * FROM agg").fetchdf().to_dict(orient="records")
    (out / f"recs_stats_{year}.json").write_text(json.dumps({"year": year, "measures": rows}, default=str))
    print(f"recs {year}: {sum(r['n'] for r in rows)} rows scanned for statistics")


def _recs_sample(con, out: Path, year: int) -> None:
    con.execute(f"""COPY (SELECT r.certificate_number, improvement_item, improvement_id, improvement_summary_text,
                             indicative_cost FROM r SEMI JOIN s USING (certificate_number))
                    TO '{(out / f'recs_{year}.parquet').as_posix()}' (FORMAT parquet, COMPRESSION zstd)""")
    kept = con.execute(f"SELECT count(*) FROM '{(out / f'recs_{year}.parquet').as_posix()}'").fetchone()[0]
    print(f"recs {year}: {kept} recommendation rows kept for sampled certificates")


def step_pp(ds: Path, out: Path, year: int) -> None:
    con = connect()
    src = ds / f"pp-{year}.csv"
    names = ["transaction_id", "price", "date_of_transfer", "postcode", "pp_property_type", "old_new",
             "duration", "paon", "saon", "street", "locality", "town_city", "district", "county",
             "ppd_category", "record_status"]
    cols = "{" + ", ".join(f"'{n}': 'VARCHAR'" for n in names) + "}"
    key = ("replace(upper(coalesce(postcode,'')), ' ', '') || '|' || " +
           house_id_sql("coalesce(saon,'') || ' ' || coalesce(paon,'')",
                        "CASE WHEN coalesce(saon,'') <> '' THEN saon ELSE paon END"))
    con.execute(f"""CREATE TEMP VIEW p AS SELECT {key} AS prop_key, *
                    FROM read_csv('{src.as_posix()}', header=false, columns={cols}, ignore_errors=true)""")
    total = con.execute("SELECT count(*) FROM p").fetchone()[0]
    con.execute(f"""COPY (SELECT prop_key, transaction_id, price, date_of_transfer, postcode, pp_property_type,
                             old_new, duration, district, county, ppd_category, record_status
                          FROM p WHERE hash(prop_key) % 1000 < {SAMPLE_PER_MILLE})
                    TO '{(out / f'pp_{year}.parquet').as_posix()}' (FORMAT parquet, COMPRESSION zstd)""")
    kept = con.execute(f"SELECT count(*) FROM '{(out / f'pp_{year}.parquet').as_posix()}'").fetchone()[0]
    (out / f"pp_stats_{year}.json").write_text(json.dumps({"year": year, "rows_total": total, "rows_sampled": kept}))
    print(f"pp {year}: {total} rows scanned, {kept} kept")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--datasets", required=True, help="Folder with domestic-csv/, pp-*.csv, anon2025_50k.csv")
    ap.add_argument("--step", choices=["certs", "recs", "pp", "all"], required=True)
    ap.add_argument("--year", type=int)
    ap.add_argument("--part", choices=["both", "agg", "sample"], default="both",
                    help="recs only: run the statistics scan, the sample scan, or both (large files: run separately)")
    a = ap.parse_args()
    ds = Path(a.datasets)
    out = ds / "processed"
    out.mkdir(exist_ok=True)
    jobs = []
    if a.step in ("certs", "all"):
        jobs += [(step_certs, y) for y in ([a.year] if a.year else YEARS_EPC)]
    if a.step in ("recs", "all"):
        jobs += [(step_recs, y) for y in ([a.year] if a.year else YEARS_EPC)]
    if a.step in ("pp", "all"):
        jobs += [(step_pp, y) for y in ([a.year] if a.year else YEARS_PP)]
    for fn, y in jobs:
        t = time.time()
        if fn is step_recs:
            fn(ds, out, y, a.part)
        else:
            fn(ds, out, y)
        print(f"  ({time.time() - t:.0f} s)")


if __name__ == "__main__":
    main()
