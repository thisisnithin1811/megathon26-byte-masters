# Green Home Score: 4-minute video pitch (Team Byte Masters)

About 560 spoken words, roughly 140 words a minute. Each segment lists what to show on screen, then the words to say. Every number below appears in the live app or the project report.

## Before you record

- Open these tabs and let each page load fully (the 3D twin takes a few seconds):
  1. `/dashboard` with the demo home **1950s semi, Leeds** (P10001)
  2. `/my-home` with your saved home
  3. `/portfolio`
- Have the deck open in Slide Show, and paste "What if I only add a heat pump?" into the what-if box but don't submit it yet.
- Record at 1440×900 with browser zoom at 100%. Hide the bookmarks bar.
- The live site uses Gemini, so the plain-words panel will show an LLM badge instead of "Template". Check that the headline numbers on the live site match this script (24, 13,500 kWh, 2.56 t, +8.2–17.4%) before you record. The deck screenshots came from the same code run locally.

## Script

| Time | On screen | Voice-over |
|---|---|---|
| 0:00–0:15 | **Slide 1** (title and twin) | Every homeowner asks the same four questions: how green is my home, what should I fix, what will I save, and is it worth it? We're Team Byte Masters, and our answer is a digital twin for every home: models calculate, AI explains, and the twin keeps score. |
| 0:15–0:30 | **Slide 2** (problem; why it matters to Lloyds) | People stall because nobody gives them a credible starting point. For Lloyds, that's a missed green-lending opportunity, and financed emissions only fall when real homes are actually upgraded. |
| 0:30–0:48 | **Slide 3** (twin lifecycle; pan across the six steps) | So we model each home as a living twin. It mirrors the home from its details and meter readings, diagnoses it, simulates every upgrade, helps you decide within a budget, tracks the work you actually do, and for the bank, aggregates many twins into a portfolio. |
| 0:48–0:56 | **Slide 4** (architecture) | Under the hood, a FastAPI engine does every calculation. Gemini only explains, and a checker sits between them. |
| 0:56–1:05 | **Slide 5** (data) | It's trained on real UK open data: 1.2 million EPC homes, 113 million recommendation rows, 50,000 metered NEED homes and 151,000 Land Registry sales, split by property so nothing leaks. |
| 1:05–1:15 | **Slide 6** (score chart) | The brief's fixed weights are applied exactly. The brief's example home scores 24, Very poor: energy use per square metre and the E rating cost it the most. Intensity is anchored on NEED percentiles, so big homes aren't punished for being big. |
| 1:15–1:25 | **LIVE `/dashboard`** (score card and plain-words panel). Fallback: Slide 7 | Here's that home on the live app: 24 out of 100, 64 percent improvement potential, and a plain-English report. |
| 1:25–1:38 | **LIVE**: scroll to "What should I improve?" and point at the "1 ruled out" badge. Fallback: Slide 8 | The retrofit engine only suggests what is feasible. Cavity wall is ruled out here, with a reason. It orders upgrades the way physics demands: insulation first, heat pump later. |
| 1:38–1:50 | **LIVE**: scroll to "Purchased energy, per fuel". Fallback: Slide 9 | Savings are per fuel and simulated in sequence. Gas falls by 16,169 kWh, electricity rises by 2,669, and we show that as a negative saving. Net: 13,500 kWh and 2.56 tonnes of CO₂e a year. |
| 1:50–2:12 | **LIVE**: submit "What if I only add a heat pump?" and show the yellow banner and the "Scenario vs full plan" table. Fallback: Slide 10 | Now a what-if. The LLM only maps my question to catalogue IDs, and every engine re-runs. Heat pump alone: score 24 to 50, electricity up 4,851 kWh. No number here came from the AI. |
| 2:12–2:30 | **LIVE**: click "Back to the full plan", then scroll to "Best upgrade packages" and hover the scatter. Fallback: Slide 11 | We simulate all 63 packages and return the best trade-offs. The honest insight: a £380 controls upgrade pays back in about three years, while the full £24,000 plan is a long-term decision, and the app says so. |
| 2:30–2:42 | **Slide 12** (value) | Value is a range, never a promise: five bootstrap hedonic models give plus 8 to 17 percent, labelled as an association, not a causal effect. |
| 2:42–3:00 | **LIVE**: point at the "numbers verified" badge, then open "Chat with Me" and click "Why is my score what it is?". Fallback: Slide 13 | The plain-English report is written by Gemini, but a checker verifies every number against the engines: one retry, then a template. In our live log, 177 AI calls, 100 percent of numbers grounded. |
| 3:00–3:20 | **LIVE `/my-home`**: click "Everything" on the twin, then "Mark as applied" on one upgrade and show the points jump. Fallback: Slide 14 | In My Home, the twin shows today versus upgraded in 3D. Mark an upgrade done and the twin, score, carbon and green points update. Memory adapts what we suggest, never how we calculate. |
| 3:20–3:35 | **LIVE `/portfolio`**. Fallback: Slide 15 | For Lloyds, the twins roll up into a ranked book: 158 homes, 53 flagged, average score 53 rising to 75, and about 67 tonnes of CO₂e a year cut if the flagged homes follow their plans. |
| 3:35–3:42 | **Slide 16** (results) | Every model beats a simple baseline on held-out data, and fabric savings are calibrated against metered homes. |
| 3:42–3:50 | **Slide 17** (business case) | The business case: qualified green-lending leads with costs and grants already known, and a measurable route to lower financed emissions. |
| 3:50–3:55 | **Slide 18** (responsible AI) | Open data, privacy by design, and limitations we state openly. |
| 3:55–4:00 | **Slide 19** (close) | Models calculate. AI explains. The twin keeps score. Thank you. |

## If you run long

Cut in this order: Slide 4 (0:48–0:56), then the chat part of 2:42–3:00 (keep only the badge), then Slide 18. That saves about 20 seconds.

## Likely judge questions

- **"Is the value uplift causal?"** No. It comes from a hedonic model on 2023–2026 sales, so it's an association, and the app labels it that way. The range is the spread across five bootstrap models.
- **"How do you stop hallucinated numbers?"** The LLM never computes anything. A regex checker matches every number in its reply to the computed report. If any number fails, it gets one retry and then a deterministic template is used, so unsupported numbers in returned text are 0% by construction.
- **"Why does electricity go up?"** The heat pump replaces gas. We report each fuel separately and show the electricity increase as a negative saving, as the brief requires.
- **"How good is the per-home energy model?"** It's weak for a single home, because behaviour dominates. It's only used as a labelled fallback when meter data is missing, and it's never used in the score.
- **"Synthetic labels?"** Labels come from real EPC assessor recommendations and the EPC's own "potential" figures, which are used only as reference labels. Fabric effects are calibrated against metered NEED before-and-after data (k = 0.86 for loft, 0.79 for cavity).
