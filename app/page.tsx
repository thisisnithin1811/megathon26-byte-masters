import Link from "next/link";

const RATINGS: [string, string][] = [
  ["Highly efficient", "80–100"],
  ["Good", "65–79"],
  ["Moderate", "50–64"],
  ["Poor", "30–49"],
  ["Very poor", "0–29"],
];

const QUESTIONS = [
  ["How green is my home today?", "A 0–100 Green Home Score from seven fixed-weight components, with every point explained."],
  ["What should I improve?", "Only retrofits that suit this home, ranked High/Medium/Low and ordered so insulation comes before a heat pump."],
  ["How much could I save?", "Electricity and gas worked out separately, with interactions between upgrades, then carbon from DESNZ factors."],
  ["Could it add value?", "An indicative value range from five hedonic models trained on Land Registry sales, never a single number."],
];

const PIPELINE = [
  "Property, energy and sales data",
  "Feature engineering",
  "Green Home Score",
  "Efficiency detector",
  "Retrofit engine",
  "Savings, carbon and value models",
  "AI explanation",
  "Customer dashboard",
];

export default function Home() {
  return (
    <main id="main">
      <section className="hero">
        <div>
          <span className="eyebrow">Lloyds Green Home Score &amp; Retrofit Engine</span>
          <h1>
            Know how <em>green</em> your home is, and what to do next.
          </h1>
          <p className="lead">
            Trained models calculate every number. The AI only explains them, and every number it writes is checked.
          </p>
          <div className="hero-cta">
            <Link className="btn" href="/dashboard">
              Open the dashboard
            </Link>
            <Link className="btn ghost" href="/assess">
              Assess your own home
            </Link>
            <Link className="btn ghost" href="/methodology">
              How it works
            </Link>
          </div>
        </div>
        <figure className="ladder">
          <figcaption className="sr-only">Green Home Score classification bands</figcaption>
          <ol className="ladder-rows">
            {RATINGS.map(([rating, range], i) => (
              <li key={rating} className="rung" data-i={i}>
                <span className="rung-bar">
                  {rating} <small>{range}</small>
                </span>
              </li>
            ))}
          </ol>
          <div className="ladder-cap">
            <span>S = Σ wₖsₖ over seven components</span>
            <span>Weights sum to 1</span>
          </div>
        </figure>
      </section>

      <section className="qgrid" aria-label="The four questions">
        {QUESTIONS.map(([q, a], i) => (
          <article key={q} className="qcard">
            <span className="qn">0{i + 1}</span>
            <h3>{q}</h3>
            <p>{a}</p>
          </article>
        ))}
      </section>

      <section className="section">
        <span className="eyebrow">The core rule</span>
        <h2 className="section-h">Models calculate. The LLM explains.</h2>
        <div className="rule">
          <div className="card flat">
            <h3 style={{ fontSize: "1.1rem", marginBottom: ".4rem" }}>Models and calculations</h3>
            <p className="small">
              Gradient-boosted models trained on 30M EPC certificates, 50k metered NEED homes and 3.2M Land Registry sales, plus a
              sequential per-fuel savings simulator and DESNZ 2026 emission factors.
            </p>
          </div>
          <div className="card flat">
            <h3 style={{ fontSize: "1.1rem", marginBottom: ".4rem" }}>Grounded explanations</h3>
            <p className="small">
              The AI sees only the computed report. Every number in its answer is matched against that report. If one is
              unsupported it gets one retry, and after that the deterministic template is used.
            </p>
          </div>
          <div className="card flat">
            <h3 style={{ fontSize: "1.1rem", marginBottom: ".4rem" }}>What-if = full re-run</h3>
            <p className="small">
              Ask “what if I only add solar?” the AI picks the scenario from a fixed list, the engines recompute everything,
              and only then are the new numbers explained.
            </p>
          </div>
        </div>
      </section>

      <section className="section">
        <span className="eyebrow">Pipeline</span>
        <h2 className="section-h">From open data to your dashboard</h2>
        <ol className="pipeline">
          {PIPELINE.map((p) => (
            <li key={p} className={p.startsWith("LLM") ? "llm" : undefined}>
              {p}
            </li>
          ))}
        </ol>
      </section>
    </main>
  );
}
