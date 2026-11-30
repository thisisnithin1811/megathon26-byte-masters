# Responsible AI note

**Privacy.** We use only public open data (OGL v3.0) and labelled synthetic demo homes, and no real customer data.
EPC and Price Paid addresses are used only to build a hashed property key during extraction.
The trained models, the demo portfolio and the published predictions contain the postcode district only.
The LLM receives the computed results, never raw records or customer identifiers.
Customer memory, the optional extension, stores only what the customer tells it:
- rejected upgrades;
- constraints;
- completed work;
- notes.
It is kept in a local JSON file, and it can only remove or re-rank options. It never changes a score or an estimate.

**Bias and fairness.**
- *EPC coverage.* EPCs exist mainly for homes that were sold, rented or built recently, so owner-occupied homes
  that have not moved are under-represented.
- *NEED coverage.* NEED covers homes with gas and electricity meters (no oil or LPG metering), so
  off-gas-grid homes are less well served. The API says so when the heating fuel is oil or LPG.
- *Value model.* The value model learns from 2023–2026 prices. Areas with few sales get weaker estimates,
  and districts with fewer than 5 training sales are treated as unknown, so the model relies on the region and the home's features.
- *Score.* The score is about the home, not the household. Region and district are not part of the score's mappings;
  they enter only the models: the rating estimate when no EPC is supplied, the energy fallback, and the value model.

**Explainability.**
- Every score shows each component's weight, sub-score, contribution, points lost and the input it used.
- Every recommendation shows its reason, the model's probability, its cost source and its evidence source.
- Every package shows the per-step effects and the interaction adjustment.
- `/api/methodology` and `/api/metrics` publish all mappings, factors, catalogue evidence and held-out results.

**Hallucination control.** Models calculate and the LLM explains. A number checker rejects any explanation
containing a number that is not in the computed report, with one retry and then the template. The generator
used and the grounding result are stored in every report (see `docs/LLM.md`).

**Human oversight.** Outputs are estimates for a conversation, not advice. Before any spend or valuation decision:
- a qualified assessor's survey should confirm feasibility, for example loft depth, wall type, roof
  orientation, heritage consent and heat-pump space;
- a surveyor should confirm value.

Low-suitability items explicitly ask for a survey.

**Data limitations (summary).**
- NEED features are banded, so the typical-use model is weak for individual homes; it is used only as a
  labelled fallback.
- The effects of glazing, solid wall and controls have no metered evidence and rely on the EPC model with an
  assumed calibration.
- Heat-pump figures use cited efficiencies.
- The seasonal monthly profiles are placeholders.
- The value uplift is an association, constrained non-negative in SAP, and not causal.

Full list: `docs/EVALUATION.md` and `docs/DATA.md`.
