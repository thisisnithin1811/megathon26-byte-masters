# LLM implementation

**Provider and model:** Google Gemini through its REST `generateContent` API (`app/engines/gemini.py`, plain
`httpx`, no extra SDK). The default model is `gemini-2.5-flash` (fast and low cost). Override it with
`GEMINI_MODEL`. If the API reports that a model does not exist, the client tries `GEMINI_FALLBACK_MODELS` and
then `gemini-flash-latest`, so a renamed model does not break the demo. The key is read from `GEMINI_API_KEY`
(free at https://aistudio.google.com/apikey), and the request timeout from `LLM_TIMEOUT_S` (default 20 s).
`LLM_DISABLED=1` forces the deterministic template. Thinking is switched off on Flash models
(`thinkingBudget: 0`), because explanations need no hidden reasoning and this keeps cost and latency low.

## What the LLM is allowed to do
It does two narrow jobs, and neither ever produces a number:

1. **Explain.** It explains a computed report. It never computes the score, savings, carbon or value.
2. **Parse a what-if question** (`app/engines/whatif_parse.py`). It turns "what if I only add solar?" into a
   scenario by **selecting** retrofit ids from a fixed enum, using constrained JSON output (`responseSchema`).
   Ids that are not in the catalogue are dropped. A deterministic keyword parser is the fallback.
   The API then re-runs every engine for that scenario, and only then is the new report explained.

The batch portfolio ranking never calls the LLM.

## Input sent to Gemini
A compact FACTS object built from the computed report (`engines/explain.py: facts()`):
- the score, class, range and the 7 components;
- the baseline energy and its source (metered or modelled);
- the recommendations (suitability, reason, own saving, cost), and the excluded upgrades with reasons;
- the plan's per-fuel savings and interaction adjustment;
- carbon per fuel, and the score after;
- the value range, source and caveat;
- data warnings, what-if notes, customer-memory effects, and the customer's question.

No raw data and no customer identifiers are sent. The what-if parser receives only the question, the
catalogue names and the current plan's ids.

## Prompts (verbatim in code: `engines/explain.py`, `engines/whatif_parse.py`; not exposed on the website)
- **Explanation:** use only numbers in FACTS (copy or round, never compute); say when something was not
  calculated; label estimates; explain negative savings; mention data warnings and infeasible items; no
  financial or legal advice; at most 170 words; plain prose. Temperature 0.2.
- **What-if parser:** return JSON only; choose ids only from the allowed list; never output numbers; mode is
  one of only / add / remove / all / none. Temperature 0.

## Guard: number checker
1. Every number in the reply is extracted with a regex.
2. Each number must match a number anywhere in the computed report. Rounding to the shown decimal places
   is allowed, as is rounding to the nearest 10 (values of 100 or more) or 100 (values of 1,000 or more).
3. If any number is unsupported, Gemini gets **one** retry listing the offending numbers.
4. If the retry still fails, or the call errors or times out, the deterministic template is used.

The report records:
- `explanation.generator` (`llm` or `template`), `explanation.provider`, `explanation.model` and `explanation.latency_ms`;
- `explanation.attempts` (the grounding result of each try);
- `explanation.grounding` (numbers found, numbers verified, unsupported list).

Every explanation and every parse is also logged to Neon in `llm.explanations` (created the first time it
is needed). `GET /api/metrics` returns live averages (`llm_live`), shown on the Methodology page.

Because only grounded text is ever returned, **unsupported numeric claims in returned text are 0% by construction**.
The checker cannot judge non-numeric claims (for example, a wrong upgrade name). For those, the prompt
restricts Gemini to FACTS, and the evaluation below samples them.

## Evaluation approach
- **Automated, in `tests/` (HTTP mocked, no key needed):** a reply with an invented number is rejected and
  the template is used; a grounded reply is accepted; thought parts are dropped; an unknown model falls back
  to the next one; the what-if parser keeps only catalogue ids; every demo report and what-if is 100% grounded.
- **Live check (done, 11 Oct 2026, hosted app):** `training/llm_eval.py` sends 44 held-out scenarios. These are demo
  homes, held-out EPC homes, explicit and plain-English what-ifs, and missing, sparse, zero or conflicting inputs. It
  scores every reply against the report the engines computed. Results before the fixes: groundedness 100% (227
  numbers), factual accuracy 97.5% (320 checked claims), unsupported claims 0%. All three targets are met. The defects
  found per reply were sign wording, "biggest saving" picks, two parser misreadings and silent input conflicts. They
  are fixed and pinned by `tests/test_llm_eval_fixes.py`. Details and the before/after table are in
  [`VERIFICATION.md`](VERIFICATION.md) §7. Re-run: `python training/llm_eval.py --base <url>`.

Cost: one short request per report (about 1–2k input tokens, at most 700 output tokens), at most two on a
retry, plus one tiny constrained request per free-text what-if.
