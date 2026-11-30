// Browser runner for training/llm_eval.py, for when the engine is reachable only from a web browser
// (for example a hosted app behind a network that blocks scripts). Paste into the browser console on the
// app's own origin, after `const CASES = <contents of: python -c "import llm_eval,json;print(json.dumps(llm_eval.cases()))">`.
// It returns the same compact rows as llm_eval.compact(); save them as reports/llm_eval/raw_<tag>.json and run
//   python training/llm_eval.py --score reports/llm_eval/raw_<tag>.json
// To keep the saved file small, `numbers` holds only the report numbers that match a number in the reply
// (the scorer only needs those; a reply number with no match stays unverified either way).
async function runLlmEval(CASES) {
  const NUM = /-?\d[\d,]*\.?\d*/g;
  const nums = (o, out = []) => {
    if (o === null || o === undefined || typeof o === 'boolean') return out;
    if (typeof o === 'number') { out.push(o); return out; }
    if (typeof o === 'string') { (o.match(NUM) || []).forEach(s => { const v = parseFloat(s.replace(/,/g, '')); if (!isNaN(v)) out.push(v); }); return out; }
    if (Array.isArray(o)) { o.forEach(x => nums(x, out)); return out; }
    if (typeof o === 'object') { for (const [k, v] of Object.entries(o)) if (k !== 'explanation') nums(v, out); }
    return out;
  };
  const match = (v, n) => { const tol = Math.max(0.51, Math.abs(v) * 0.01); return Math.abs(n - v) <= tol || Math.abs(n * 100 - v) <= tol || Math.abs(n / 1000 - v) <= tol; };
  const bands = [[92, 'A'], [81, 'B'], [69, 'C'], [55, 'D'], [39, 'E'], [21, 'F'], [1, 'G']];
  const rows = [];
  for (const c of CASES) {
    const t0 = performance.now();
    let resp, r;
    const url = c.path + (c.params ? '?' + new URLSearchParams(c.params) : '');
    try {
      resp = c.method === 'GET' ? await fetch(url) : await fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(c.body) });
      r = await resp.json();
    } catch (e) { rows.push({ id: c.id, cat: c.cat, q: c.q, status: 0, detail: String(e), expect_scenario: c.expect_scenario === undefined ? '__none__' : c.expect_scenario }); continue; }
    const ms = Math.round(performance.now() - t0);
    const exp = c.expect_scenario === undefined ? '__none__' : c.expect_scenario;
    if (resp.status !== 200) { rows.push({ id: c.id, cat: c.cat, q: c.q, status: resp.status, ms, detail: JSON.stringify(r).slice(0, 400), expect_scenario: exp }); continue; }
    const ex = r.explanation || {}, text = ex.text || '';
    const textNums = (text.match(NUM) || []).map(s => Math.abs(parseFloat(s.replace(/,/g, '').replace(/\.$/, '')))).filter(v => !isNaN(v));
    const all = [...new Set(nums(r).map(x => Math.round(Math.abs(x) * 1e4) / 1e4))];
    const recs = r.recommendations || [];
    let best = null;
    for (const x of recs) { const tot = (x.individual_saving || {}).total_kwh; if (tot != null && (!best || tot > best[1])) best = [x.name, tot]; }
    const sc = r.green_home_score || {}, sa = r.score_after || {};
    rows.push({ id: c.id, cat: c.cat, q: c.q, status: 200, ms, text, generator: ex.generator, model: ex.model,
      llm_latency_ms: ex.latency_ms, attempts: (ex.attempts || []).length, engine_grounding: ex.grounding,
      numbers: all.filter(n => textNums.some(v => match(v, n))),
      score: sc.score, classification: sc.classification, score_after: sa.score, classification_after: sa.classification,
      band: (r.property_summary || {}).epc_band, sap_before: (r.property_value || {}).sap_before, sap_after: sa.sap_after, baseline_gas: (r.baseline_energy || {}).gas_kwh_yr,
      largest_saving: best && best[1] > 0 ? best[0] : null, recommendation_names: recs.map(x => x.name),
      scenario_ids: (r.scenario || {}).scenario || null, plan: (r.package || {}).retrofits, feasible_ids: recs.map(x => x.retrofit_id),
      scenario_notes: (r.data_quality || {}).scenario_notes || [], warnings: (r.data_quality || {}).warnings || [],
      expect_scenario: exp, expect_conflict_warning: !!c.expect_conflict_warning });
  }
  return rows;
}
