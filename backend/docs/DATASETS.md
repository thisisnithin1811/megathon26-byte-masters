# Datasets to download (all free, all open licence)

You only need these to **retrain** the models. The API and dashboard run from the trained models already in
`backend/models/`. Put the files in one folder (this project uses `MEGATHON 2026/Datasets/`) and point the
training scripts at it with `--datasets` / `GREENHOME_DATA` (see README §6).

All four core sources are UK government open data under the **Open Government Licence v3.0**: free to
use, including commercially, with attribution. None contain customer data. Address fields are used only to
link EPC and Price Paid records, and are then dropped.

## Core (required to retrain)

| # | Dataset | Where to get it | Files we use (as named in our folder) | Size | Used for |
|---|---|---|---|---|---|
| 1 | **Domestic Energy Performance Certificates + recommendations** (England & Wales, MHCLG) | [Get energy performance of buildings data](https://get-energy-performance-data.communities.gov.uk/). Choose domestic, all certificates and recommendations (one file per type, or by year). Free; the service may ask you to register an email. | `domestic-csv/certificates-*.csv`, `domestic-csv/recommendations-*.csv` | ~3 GB zipped, ~25 GB+ unzipped | home features, SAP rating, heating-demand target, retrofit relevance labels, indicative costs |
| 2 | **NEED anonymised dataset 2025, 50k sample** (DESNZ) | [gov.uk: National Energy Efficiency Data-Framework (NEED)](https://www.gov.uk/government/collections/national-energy-efficiency-data-need-framework). Open the latest "NEED: anonymised data" release and download the **50k-record CSV** and its metadata spreadsheet. | `anon2025_50k.csv`, `NEED-2025-anonymised-dataset-metadata.ods` | ~10 MB | real metered gas and electricity, measure install years (energy models, intensity anchors, before/after retrofit effects) |
| 3 | **HM Land Registry Price Paid Data**, yearly files | [gov.uk: Price Paid Data downloads](https://www.gov.uk/government/statistical-data-sets/price-paid-data-downloads). Download the yearly CSVs for 2023, 2024, 2025 and 2026 (year to date). | `pp-2023.csv` … `pp-2026.csv` | ~150 MB per year | sale prices for the hedonic value models (contains HM Land Registry, Royal Mail and ONS data) |
| 4 | **DESNZ greenhouse gas conversion factors 2026** | [gov.uk: Government conversion factors for company reporting](https://www.gov.uk/government/collections/government-conversion-factors-for-company-reporting). Open the 2026 release and download the **flat file** (`.xlsx`). | `ghg-conversion-factors-2026-flat-format-revised.xlsx` | ~1 MB | kg CO₂e per kWh for UK electricity and natural gas (IDs recorded in `app/data/emission_factors.json`) |

## Fetched automatically (free APIs, no key)

| Source | Endpoint | Used for |
|---|---|---|
| **PVGIS** (EU JRC) | `https://re.jrc.ec.europa.eu/api/v5_3/PVcalc` | kWh per kWp of solar by region |
| **Open-Meteo** historical weather | `https://archive-api.open-meteo.com/v1/archive` | monthly heating degree days by region |
| **HeatpumpMonitor.org** | `https://heatpumpmonitor.org/system/list/public.json` | measured heat-pump SCOP distribution |

## Optional upgrades (each has a documented fallback; see `CLAUDE.md` §5b)

| Dataset | Where | Replaces |
|---|---|---|
| **SmartMeter Energy Use in London Households** (Low Carbon London, UK Power Networks) | [London Datastore](https://data.london.gov.uk/dataset/smartmeter-energy-use-data-in-london-households) | the assumed monthly electricity profile and PV self-consumption range |
| **NEED published tables** (consumption benchmarks, impact of measures) | the same [NEED collection](https://www.gov.uk/government/collections/national-energy-efficiency-data-need-framework) | benchmarks derived from the 50k sample; enables the official comparison of retrofit effects |
| **UK House Price Index** | [gov.uk: UK HPI data downloads](https://www.gov.uk/government/statistical-data-sets/uk-house-price-index-data-downloads-december-2023) (pick the latest month) | value model's own estimate of today's value; HPI-indexed last sale |
| **Older Price Paid years (2012–2022)** | the same [Price Paid downloads](https://www.gov.uk/government/statistical-data-sets/price-paid-data-downloads) | enables a repeat-sales reference for value uplift |
| **ONS geography lookups** (LAD → region) | [ONS Open Geography Portal](https://geoportal.statistics.gov.uk/) | the region mapping in `configs/scope.yaml` |

## What stays out of the repository
Raw files are large and are not committed (`data/raw/`, `Datasets/` are git-ignored). The extraction script
(`training/extract_data.py`) reproduces every derived file from the raw downloads with fixed seeds, and
`docs/DATA.md` documents schema, sampling, splits, label rules and limitations.

## Sources checked for this page
- [Get energy performance of buildings data (MHCLG)](https://get-energy-performance-data.communities.gov.uk/)
- [MHCLG blog: changes to the EPC open data service](https://mhclgdigital.blog.gov.uk/2024/01/29/changes-to-the-energy-performance-certificates-open-data-service)
