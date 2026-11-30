# Green Home Score: Lloyds PS2 (Megathon X)

Live demo: https://megathon26-byte-masters.vercel.app/ · Report: [`deliverables/final_report.pdf`](deliverables/final_report.pdf) · Licence: [MIT](LICENSE)

## Requirements
- Python 3.10+ (engine), Node.js 20+ (web app)
- Optional keys: Google Gemini, Neon Postgres, Clerk, Vapi (everything runs without them, see the table below)

## 1. Engine (Python), port 8000
```powershell
cd backend
python -m venv C:\venvs\greenhome          # a short path avoids Windows long-path errors
C:\venvs\greenhome\Scripts\python -m pip install -r requirements.txt
C:\venvs\greenhome\Scripts\python -m pip install -r requirements-stack.txt   # optional: XGBoost stack models
copy .env.example .env
C:\venvs\greenhome\Scripts\python -m uvicorn app.main:app --port 8000
```
macOS / Linux: `python3 -m venv .venv && . .venv/bin/activate`, then the same `pip` and `uvicorn` commands.

## 2. Web app (Next.js), port 3000
```powershell
npm ci
copy .env.local.example .env.local
npm run dev
```
Open http://localhost:3000. Without Clerk keys the app runs in demo mode (one shared demo user).

## Environment variables
| Variable | File | Get it from | Without it |
|---|---|---|---|
| `GEMINI_API_KEY` | `backend/.env` | https://aistudio.google.com/apikey | template explanations, keyword what-if parser, chat off |
| `DATABASE_URL` | `backend/.env` | Neon console → Connect → pooled connection string | local JSON files |
| `INTERNAL_API_KEY` | both files, same value | any random string | engine trusts identity headers from anyone (local only) |
| `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY` | `.env.local` | https://dashboard.clerk.com | demo mode |
| `VAPI_PRIVATE_KEY` | `backend/.env` | Vapi dashboard (private key) | no voice tools |
| `NEXT_PUBLIC_VAPI_PUBLIC_KEY` | `.env.local` | Vapi dashboard (public key) | no microphone button |

`NEXT_PUBLIC_*` values are read at build time: set them before `npm run build` or a Vercel deploy.

## Tests
```powershell
cd backend; C:\venvs\greenhome\Scripts\python -m pytest -q     # no keys needed
npx tsc --noEmit; npx eslint app components lib
```

## Deploy (Vercel)
One project with two services from `vercel.json`: `app` (Next.js, repo root) and `backend` (FastAPI, `backend/`).
Set the variables above in Project → Settings → Environment Variables (`INTERNAL_API_KEY` is required), do not set
`BACKEND_URL`, then deploy. Check `https://<domain>/api/health` and `https://<domain>/api/engine/health`.

## Model weights
Trained models are in the repository: [`backend/models/`](backend/models) (LightGBM text models, plus XGBoost
`.ubj` stack files, which need `requirements-stack.txt`). Held-out test predictions are in
[`backend/reports/`](backend/reports).

## Datasets (only needed to retrain)
All UK open data under the Open Government Licence v3.0:
- EPC domestic certificates and recommendations: https://get-energy-performance-data.communities.gov.uk/
- NEED anonymised dataset (50k sample): https://www.gov.uk/government/collections/national-energy-efficiency-data-need-framework
- HM Land Registry Price Paid Data: https://www.gov.uk/government/statistical-data-sets/price-paid-data-downloads
- DESNZ GHG conversion factors 2026: https://www.gov.uk/government/collections/government-conversion-factors-for-company-reporting

Download instructions and file names: [`backend/docs/DATASETS.md`](backend/docs/DATASETS.md). Training scripts: [`backend/training/`](backend/training).

## Third-party assets
3D house model by Quaternius (CC0), see [`public/models/house/CREDITS.txt`](public/models/house/CREDITS.txt).
