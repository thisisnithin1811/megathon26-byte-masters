"""Turn experiments/results/runs.csv into showable results:
    experiments/figures/*.png   one chart per task (mean +/- std over seeds) + an overview of gains
    experiments/RESULTS.md      tables written from the CSV (no hand-typed numbers)
Run after run_experiments.py:  python experiments/make_report.py
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

HERE = Path(__file__).resolve().parent
FIG = HERE / "figures"
FIG.mkdir(exist_ok=True)

# primary metric per task: (column, label, lower_is_better, format)
PRIMARY = {
    "sap": ("mae", "EPC rating: MAE (SAP points)", True, "{:.3f}"),
    "value": ("mape_pct", "Property value: MAPE (%)", True, "{:.2f}"),
    "need_gas": ("mae", "Annual gas: MAE (kWh)", True, "{:,.0f}"),
    "need_elec": ("mae", "Annual electricity: MAE (kWh)", True, "{:,.0f}"),
    "glazing": ("auc", "Glazing recommendation: ROC AUC", False, "{:.4f}"),
}
SECONDARY = {"sap": ["rmse", "r2", "band_accuracy"], "value": ["mae", "rmse", "r2"], "need_gas": ["rmse", "r2", "mape_pct"],
             "need_elec": ["rmse", "r2", "mape_pct"], "glazing": ["avg_precision", "log_loss"]}
TASK_TITLE = {"sap": "EPC rating (SAP)", "value": "Property value", "need_gas": "Annual gas use",
              "need_elec": "Annual electricity use", "glazing": "Double-glazing recommendation"}
BASELINE = "LightGBM"
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e6e5e1", "#fcfcfb"
C_SINGLE, C_ENS, C_BASE = "#b9b7b0", "#2a78d6", "#52514e"   # single model / ensemble / production baseline


def style(ax):
    ax.set_facecolor(SURF)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=9, length=0)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def task_chart(df, task):
    col, label, lower, fmt = PRIMARY[task]
    g = df[df.task == task].groupby("model")[col].agg(["mean", "std", "count"]).reset_index()
    g = g.sort_values("mean", ascending=not lower)  # best at the bottom of the list -> top after invert
    fam = df[df.task == task].groupby("model").family.first()
    colors = [C_BASE if m == BASELINE else (C_ENS if fam[m] == "ensemble" else C_SINGLE) for m in g.model]
    fig, ax = plt.subplots(figsize=(8.2, 0.42 * len(g) + 1.9), dpi=150)
    fig.patch.set_facecolor(SURF)
    style(ax)
    y = np.arange(len(g))
    # dot plot (not bars): the axis is zoomed to the differences, which would mislead with bars
    ax.errorbar(g["mean"], y, xerr=g["std"].fillna(0), fmt="none", ecolor=INK2, elinewidth=1.2, capsize=4, zorder=2)
    ax.scatter(g["mean"], y, s=90, c=colors, edgecolors=SURF, linewidths=2, zorder=3)
    ax.yaxis.grid(True, color=GRID, linewidth=0.6)
    lo = g["mean"].min() - 3 * max(g["std"].max(), 1e-9)
    hi = g["mean"].max() + 3 * max(g["std"].max(), 1e-9)
    pad = (hi - lo) * 0.25
    ax.set_xlim(lo - pad, hi + pad * 2.2)
    for yi, (m, s) in enumerate(zip(g["mean"], g["std"].fillna(0))):
        ax.text(m + s + pad * 0.15, yi, fmt.format(m) + (f" ± {fmt.format(s)}" if s else ""), va="center", fontsize=8.5, color=INK)
    ax.set_yticks(y)
    ax.set_yticklabels([m + ("  (production)" if m == BASELINE else "") for m in g.model], color=INK, fontsize=9)
    ax.invert_yaxis() if not lower else None
    ax.set_xlabel(label + ("  — lower is better" if lower else "  — higher is better"), color=INK2, fontsize=9)
    ax.set_title(f"{TASK_TITLE[task]}: test split, mean ± std over {int(g['count'].max())} seeds (axis zoomed)",
                 color=INK, fontsize=11, loc="left", pad=10)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=C_BASE, label="Production model"), Patch(color=C_SINGLE, label="Other single model"),
                       Patch(color=C_ENS, label="Ensemble")], loc="upper center", bbox_to_anchor=(0.4, -0.16 - 0.6 / len(g)),
              ncol=3, frameon=False, fontsize=8, labelcolor=INK2)
    fig.tight_layout()
    out = FIG / f"{task}_{col}.png"
    fig.savefig(out, facecolor=SURF)
    plt.close(fig)
    return out.name


def paired_gains(df):
    """Per seed: relative improvement of each model over production LightGBM on the primary metric."""
    rows = []
    for task, (col, _, lower, _) in PRIMARY.items():
        d = df[df.task == task]
        if d.empty:
            continue
        base = d[d.model == BASELINE].set_index("seed")[col]
        for m, g in d.groupby("model"):
            if m == BASELINE:
                continue
            v = g.set_index("seed")[col].reindex(base.index)
            gain = (base - v) / base * 100 if lower else (v - base) / (1 - base) * 100  # AUC: % of remaining gap closed
            rows.append({"task": task, "model": m, "mean_gain_pct": gain.mean(), "std_gain_pct": gain.std(),
                         "seeds_better": int((gain > 0).sum()), "seeds": int(gain.notna().sum())})
    return pd.DataFrame(rows)


def overview_chart(gains):
    best = gains.sort_values("mean_gain_pct", ascending=False).groupby("task").head(1)
    best = best.set_index("task").reindex([t for t in PRIMARY if t in set(best.task if "task" in best else best.index)]).reset_index()
    fig, ax = plt.subplots(figsize=(8.2, 3.4), dpi=150)
    fig.patch.set_facecolor(SURF)
    style(ax)
    y = np.arange(len(best))
    ax.barh(y, best.mean_gain_pct, height=0.6, color=C_ENS, edgecolor=SURF, linewidth=2)
    ax.errorbar(best.mean_gain_pct, y, xerr=best.std_gain_pct.fillna(0), fmt="none", ecolor=INK, elinewidth=1, capsize=3)
    ax.axvline(0, color=INK2, linewidth=1)
    for yi, r in best.iterrows():
        ax.text(max(r.mean_gain_pct, 0) + (r.std_gain_pct if pd.notna(r.std_gain_pct) else 0) + 0.15, yi,
                f"{r.mean_gain_pct:+.2f}%  ({r.model}; better in {r.seeds_better}/{r.seeds} seeds)", va="center", fontsize=8, color=INK)
    ax.set_yticks(y)
    ax.set_yticklabels([TASK_TITLE[t] for t in best.task], color=INK, fontsize=9)
    ax.invert_yaxis()
    xmax = (best.mean_gain_pct + best.std_gain_pct.fillna(0)).max()
    ax.set_xlim(min(0, best.mean_gain_pct.min()) - 0.5, xmax * 2.6 + 1)
    ax.set_xlabel("Improvement over production LightGBM on the primary metric (%)  — AUC: % of remaining error closed",
                  color=INK2, fontsize=8)
    ax.set_title("Best model per task vs production LightGBM (mean ± std over seeds)", color=INK, fontsize=11, loc="left", pad=10)
    fig.tight_layout()
    fig.savefig(FIG / "overview_gain.png", facecolor=SURF)
    plt.close(fig)


def md_table(df, task):
    col, label, lower, fmt = PRIMARY[task]
    cols = [col] + [c for c in SECONDARY[task] if c in df.columns] + ["fit_seconds"]
    d = df[df.task == task]
    g = d.groupby("model", sort=False)[cols].agg(["mean", "std"])
    order = g[(col, "mean")].sort_values(ascending=lower).index
    head = "| Model | " + " | ".join(c for c in cols) + " |\n|" + "---|" * (len(cols) + 1)
    lines = [head]
    for m in order:
        cells = []
        for c in cols:
            mu, sd = g.loc[m, (c, "mean")], g.loc[m, (c, "std")]
            f = "{:,.0f}" if c in ("mae", "rmse") and task != "sap" else ("{:.1f}" if c == "fit_seconds" else "{:.4f}" if c in ("r2", "auc", "avg_precision", "log_loss", "band_accuracy") else "{:.3f}")
            cells.append(f.format(mu) + (f" ± {f.format(sd)}" if pd.notna(sd) and c != "fit_seconds" else ""))
        name = f"**{m}**" if m == order[0] else m
        lines.append(f"| {name}{' (production)' if m == BASELINE else ''} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def weights_table(df):
    d = df[df.model.str.startswith("Stack LGB+XGB+CB+ExtraTrees")]
    rows = []
    for task, g in d.groupby("task", sort=False):
        ws = [json.loads(w) for w in g.weights]
        keys = [k for k in ws[0] if k != "intercept"]
        rows.append(f"| {TASK_TITLE[task]} | " + " | ".join(f"{np.mean([w[k] for w in ws]):.2f}" for k in keys) + " |")
    return "| Task | LightGBM | XGBoost | CatBoost | ExtraTrees |\n|---|---|---|---|---|\n" + "\n".join(rows)


def main():
    df = pd.read_csv(HERE / "results" / "runs.csv")
    tasks = [t for t in PRIMARY if t in set(df.task)]
    figs = {t: task_chart(df, t) for t in tasks}
    gains = paired_gains(df)
    gains.to_csv(HERE / "results" / "gains_vs_production.csv", index=False)
    overview_chart(gains)
    n_seeds = int(df.groupby("task").seed.nunique().min())
    L = ["# M2 experiments: boosting + bagging ensembles vs the production LightGBM\n",
         "Generated by `experiments/make_report.py` from `experiments/results/runs.csv`.\n",
         "## What was tested\n",
         "**One combination:** a heterogeneous stack of three boosting models (LightGBM, XGBoost, CatBoost) and one "
         "bagging model (ExtraTrees). A meta-learner (non-negative linear regression; logistic regression for the "
         "classifier) learns the weights on the **validation split only**. Everything is scored once on the untouched "
         "**test split**.\n",
         "For a fair comparison every component is also reported alone, plus Random Forest (classic bagging), an equal-weight "
         "average, and two smaller stacks. **Stack LGB+XGB (monotone)** is the deployable variant: both members carry the "
         "production monotone constraints and its weights are non-negative, so a better home can never get a worse prediction.\n",
         f"**Protocol.** Same features, targets and property-level splits as production. {n_seeds} seeds per task; a seed "
         "changes the training sample and every model's random state, while validation and test never change. EPC tasks "
         "use a 150,000-home training sample per seed (compute budget: 2 CPU cores), so their absolute numbers are a "
         "little below the production model trained on 856,000 homes; the comparison between methods is like-for-like. "
         "Production files in `backend/models/` were not modified.\n",
         "**Finding during setup.** CatBoost's monotone constraints biased every prediction when a constrained feature "
         "had missing values: on NEED gas the mean log-prediction was 8.49 against 9.15 actual, giving R² −0.84. "
         "CatBoost therefore runs unconstrained and is not part of the deployable stack.\n",
         "## Headline\n",
         "![overview](figures/overview_gain.png)\n",
         "| Task | Primary metric | Production LightGBM | Best model | Best value | Gain vs production | Seeds better |\n|---|---|---|---|---|---|---|"]
    for t in tasks:
        col, label, lower, fmt = PRIMARY[t]
        d = df[df.task == t].groupby("model")[col].agg(["mean", "std"])
        best = d["mean"].idxmin() if lower else d["mean"].idxmax()
        gr = gains[(gains.task == t) & (gains.model == best)]
        gtxt = "–" if best == BASELINE else f"{gr.mean_gain_pct.iloc[0]:+.2f}% ± {gr.std_gain_pct.iloc[0]:.2f}"
        stxt = "–" if best == BASELINE else f"{gr.seeds_better.iloc[0]}/{gr.seeds.iloc[0]}"
        L.append(f"| {TASK_TITLE[t]} | {label.split(': ')[1]} | {fmt.format(d.loc[BASELINE, 'mean'])} ± {fmt.format(d.loc[BASELINE, 'std'])} "
                 f"| {best} | {fmt.format(d.loc[best, 'mean'])} ± {fmt.format(d.loc[best, 'std'])} | {gtxt} | {stxt} |")
    L.append("\nGain = relative reduction of the error metric (for AUC: share of the remaining gap to 1.0 that was closed), "
             "computed per seed against the production LightGBM of the same seed, then averaged.\n")
    mono = gains[gains.model == "Stack LGB+XGB (monotone)"]
    if len(mono):
        L.append("**Deployable stack (LGB+XGB, monotone) vs production:** " + "; ".join(
            f"{TASK_TITLE[r.task]} {r.mean_gain_pct:+.2f}% ({r.seeds_better}/{r.seeds} seeds)" for r in mono.itertuples()) + ".\n")
    L.append("## Per-task results (test split, mean ± std over seeds)\n")
    for t in tasks:
        L.append(f"### {TASK_TITLE[t]}\n\n![{t}](figures/{figs[t]})\n\n{md_table(df, t)}\n")
    L.append("## Learned stack weights (full stack, mean over seeds)\n\n" + weights_table(df) + "\n")
    L.append("A weight near 0 means the meta-learner found that model added nothing beyond the others.\n")
    L.append("## Files\n- `results/runs.csv`: every model × task × seed\n- `results/summary.csv`: mean/std/count per task × model\n"
             "- `results/gains_vs_production.csv`: paired gains per model\n- `figures/`: charts used above\n"
             "- reproduce: `python experiments/run_experiments.py --seeds 0 1 2 && python experiments/make_report.py`\n")
    (HERE / "RESULTS.md").write_text("\n".join(L))
    print("wrote RESULTS.md and", len(figs) + 1, "figures")


if __name__ == "__main__":
    main()
