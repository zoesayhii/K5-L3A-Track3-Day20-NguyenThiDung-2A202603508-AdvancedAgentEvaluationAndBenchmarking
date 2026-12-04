"""Block 2 — Replicate & OFAT gap attribution.

Run 0 (Local) team harness / local sim / team model
Run 1         REF harness  / local sim / team model     Δ_Harness   = Run1 - Run0
Run 2         ref harness  / REF sim   / team model     Δ_Simulator = Run2 - Run1
Run 3 (Ref)   ref harness  / ref sim   / REF model      Δ_Model     = Run3 - Run2

All four runs MUST use the same task-id file, the same n_trials and finish without hitting the budget cap,
otherwise the attribution is not causal. Scores are computed on integer PASS COUNTS (final attempt of every
(task, trial)), so that Δs add up EXACTLY to the gap — never on rounded floats.
"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from eval_runner import run as run_eval  # noqa: E402

from .common import REPORTS, RUNS, SLICES, read_jsonl, write_csv  # noqa: E402

FACTORS = ("harness", "simulator", "model")
DELTA_NAMES = {"harness": "Δ_Harness", "simulator": "Δ_Simulator", "model": "Δ_Model"}
OFAT_COLUMNS = ["run", "harness", "simulator", "model", "changed_factor", "task_set_sha256", "trials", "passes",
                "pass_1", "delta_passes", "delta_pass_1", "attribution"]


def build_ofat_plan(local: dict | None = None, ref: dict | None = None) -> list[dict]:
    """Return the 4 run configs. Each item: {"run": str, "harness", "simulator", "model", "changed_factor"}.
    Run names: "Run 0 (Local)", "Run 1", "Run 2", "Run 3 (Ref)". ``changed_factor`` is None for Run 0, then the
    factor switched from local to ref, in FACTORS order."""
    local = local or {"harness": "team", "simulator": "local", "model": "team"}
    ref = ref or {"harness": "ref", "simulator": "ref", "model": "ref"}
    names = ["Run 0 (Local)", "Run 1", "Run 2", "Run 3 (Ref)"]
    cur = dict(local)
    plan = [{"run": names[0], **cur, "changed_factor": None}]
    for name, f in zip(names[1:], FACTORS):
        cur = {**cur, f: ref[f]}
        plan.append({"run": name, "harness": cur["harness"], "simulator": cur["simulator"],
                     "model": cur["model"], "changed_factor": f})
    return plan


def validate_ofat_plan(plan: list[dict]) -> list[str]:
    """Return problems (empty == valid OFAT). A valid plan:
      * has len(FACTORS) + 1 runs and Run 0 has changed_factor None;
      * between run i-1 and run i EXACTLY one of FACTORS differs, and it equals plan[i]["changed_factor"];
      * every factor is changed exactly once (so the last run differs from Run 0 in every factor)."""
    problems = []
    if len(plan) != len(FACTORS) + 1:
        problems.append(f"expected {len(FACTORS) + 1} runs, got {len(plan)}")
    if plan and plan[0].get("changed_factor") is not None:
        problems.append("Run 0 must have changed_factor None")
    changed = []
    for i in range(1, len(plan)):
        diff = [f for f in FACTORS if plan[i].get(f) != plan[i - 1].get(f)]
        if len(diff) != 1:
            problems.append(f"{plan[i].get('run')}: {len(diff)} factors differ from the previous run {diff} (need exactly 1)")
        elif diff[0] != plan[i].get("changed_factor"):
            problems.append(f"{plan[i].get('run')}: declared changed_factor {plan[i].get('changed_factor')!r} but {diff[0]!r} differs")
        if diff:
            changed.extend(diff)
    if len(plan) == len(FACTORS) + 1 and sorted(changed) != sorted(FACTORS):
        problems.append(f"every factor must change exactly once, got {changed}")
    if len(plan) > 1 and any(plan[-1].get(f) == plan[0].get(f) for f in FACTORS):
        problems.append("last run must differ from Run 0 in every factor")
    return problems


def final_attempts(records: list[dict]) -> dict[tuple[str, int], dict]:
    """{(task_id, trial): record of the LAST attempt (highest attempt index)} — earlier attempts are retries."""
    fin: dict[tuple[str, int], dict] = {}
    for r in records:
        key = (r["task_id"], r["trial"])
        if key not in fin or r["attempt"] > fin[key]["attempt"]:
            fin[key] = r
    return fin


def score(records: list[dict]) -> tuple[int, int]:
    """(passes, trials) over final attempts; a trial whose final attempt is 'error' counts as a failure."""
    fin = final_attempts(records)
    return sum(r["status"] == "pass" for r in fin.values()), len(fin)


def run_ofat(task_ids_file: Path, n_trials: int, budget_per_run: float, out_root: Path,
             plan: list[dict] | None = None) -> list[dict]:
    """Execute the plan with eval_runner.run (benchmark tau2-bench-retail) — one sub-directory per run named
    ``run{i}_h-<harness>_s-<sim>_m-<model>`` — and return
    [{**plan_item, "summary": summary_dict, "records": records}, ...].

    Raise ValueError if the plan is invalid, if any run stopped early (budget), or if the runs do not cover the
    IDENTICAL set of (task_id, trial) pairs (compare the sets from the logs, not only the summaries)."""
    plan = plan or build_ofat_plan()
    problems = validate_ofat_plan(plan)
    if problems:
        raise ValueError("invalid OFAT plan: " + "; ".join(problems))
    out_root = Path(out_root)
    results = []
    for i, item in enumerate(plan):
        out_dir = out_root / f"run{i}_h-{item['harness']}_s-{item['simulator']}_m-{item['model']}"
        summary = run_eval("tau2-bench-retail", task_ids_file, n_trials, budget_per_run, out_dir,
                           harness=item["harness"], simulator=item["simulator"], model=item["model"],
                           run_id=f"ofat_run{i}")
        if summary["stopped_early"]:
            raise ValueError(f"{item['run']} stopped early (budget cap) - attribution would not be causal")
        results.append({**item, "summary": summary, "records": read_jsonl(out_dir / "results.jsonl")})
    pairs = [set(final_attempts(r["records"])) for r in results]
    if any(p != pairs[0] for p in pairs[1:]):
        raise ValueError("OFAT runs do not cover the identical set of (task_id, trial) pairs")
    return results


def attribution_table(results: list[dict], reference: dict) -> list[dict]:
    """Rows (keys = OFAT_COLUMNS) for the 4 runs, then 3 summary rows whose ``run`` is
    "Gap (Run 3 - Run 0)", "Reference (GV)" and "Replication residual (Ref - Run 3)".

    Per run: trials, passes, pass_1 = passes / trials (round 4); for Run i>0 delta_passes = passes_i - passes_{i-1},
    delta_pass_1 = delta_passes / trials (round 4) and attribution = DELTA_NAMES[changed_factor]; Run 0 leaves the
    delta columns empty. The Gap row carries delta_passes = passes_3 - passes_0 (+ delta_pass_1).
    The Reference row carries reference["passes"], reference["trials"], reference["pass_1"].
    The residual row carries delta_passes = reference passes - passes_3 (+ delta_pass_1).
    Raise AssertionError if sum(run deltas) != gap (integers!) or if the trials/task_set differ from the reference.
    """
    rows, passes = [], []
    for i, res in enumerate(results):
        p, t = score(res["records"])
        passes.append(p)
        row = {"run": res["run"], "harness": res["harness"], "simulator": res["simulator"], "model": res["model"],
               "changed_factor": res["changed_factor"] or "", "task_set_sha256": res["summary"]["task_set_sha256"],
               "trials": t, "passes": p, "pass_1": round(p / t, 4), "delta_passes": "", "delta_pass_1": "",
               "attribution": ""}
        if i > 0:
            d = p - passes[i - 1]
            row.update(delta_passes=d, delta_pass_1=round(d / t, 4), attribution=DELTA_NAMES[res["changed_factor"]])
        rows.append(row)
    trials = rows[0]["trials"]
    gap = passes[-1] - passes[0]
    assert sum(r["delta_passes"] for r in rows[1:]) == gap, "deltas do not add up to the gap"
    for r in rows:
        assert r["trials"] == reference["trials"], f"{r['run']}: trials {r['trials']} != reference {reference['trials']}"
        assert r["task_set_sha256"] == reference["task_set_sha256"], f"{r['run']}: task set differs from reference"
    rows.append({"run": "Gap (Run 3 - Run 0)", "trials": trials, "delta_passes": gap,
                 "delta_pass_1": round(gap / trials, 4)})
    rows.append({"run": "Reference (GV)", "trials": reference["trials"], "passes": reference["passes"],
                 "pass_1": reference["pass_1"], "task_set_sha256": reference["task_set_sha256"]})
    resid = reference["passes"] - passes[-1]
    rows.append({"run": "Replication residual (Ref - Run 3)", "trials": trials, "delta_passes": resid,
                 "delta_pass_1": round(resid / trials, 4)})
    return rows


def plot_waterfall(rows: list[dict], path: Path) -> None:
    """Waterfall: Run 0 total bar, one floating bar per Δ (blue = gain, red = loss), Run 3 total bar,
    dashed line at the reference score. Values are pass^1 in [0, 1]."""
    runs = [r for r in rows if r["run"].startswith("Run")]
    ref = next(r for r in rows if r["run"] == "Reference (GV)")
    ink, ink2, grid, gain, loss, total = "#191919", "#666666", "#e6e6e6", "#257de0", "#ec4647", "#8a8a8a"
    labels, bottoms, heights, colors, texts = [], [], [], [], []
    labels.append("Run 0\n(Local)")
    bottoms.append(0)
    heights.append(runs[0]["pass_1"])
    colors.append(total)
    texts.append(f"{runs[0]['pass_1']:.2f}")
    level = runs[0]["passes"]
    trials = runs[0]["trials"]
    for r in runs[1:]:
        d = r["delta_passes"]
        start = level / trials
        level += d
        labels.append(r["attribution"].replace("Δ_", "Δ "))
        bottoms.append(min(start, level / trials))
        heights.append(abs(d) / trials)
        colors.append(gain if d >= 0 else loss)
        texts.append(f"{d / trials:+.2f}")
    labels.append("Run 3\n(Ref)")
    bottoms.append(0)
    heights.append(runs[-1]["pass_1"])
    colors.append(total)
    texts.append(f"{runs[-1]['pass_1']:.2f}")

    fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=150)
    x = range(len(labels))
    ax.bar(x, heights, bottom=bottoms, color=colors, width=0.55, edgecolor="white", linewidth=2)
    for i, (b, h, t) in enumerate(zip(bottoms, heights, texts)):
        ax.text(i, b + h + 0.015, t, ha="center", va="bottom", fontsize=9, color=ink)
    lv = runs[0]["pass_1"]
    for i, r in enumerate(runs[1:], start=1):
        ax.plot([i - 1 + 0.275, i - 0.275], [lv, lv], color=ink2, linewidth=0.8)
        lv = r["pass_1"]
    ax.plot([len(runs) - 1 + 0.275, len(runs) - 0.275], [lv, lv], color=ink2, linewidth=0.8)
    ax.axhline(ref["pass_1"], color=ink2, linestyle="--", linewidth=1)
    ax.text(-0.4, ref["pass_1"] + 0.012, f"GV reference {ref['pass_1']:.2f}", ha="left", va="bottom",
            fontsize=8, color=ink2)
    ax.set_xticks(list(x), labels, fontsize=9, color=ink)
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("pass^1 (same task ids, final attempts)", fontsize=9, color=ink2)
    ax.set_title("OFAT gap attribution — tau2-bench-lite retail", fontsize=11, color=ink, loc="left")
    ax.yaxis.grid(True, color=grid, linewidth=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(grid)
    from matplotlib.patches import Patch
    handles = [Patch(color=total, label="absolute score"), Patch(color=gain, label="gain (Δ > 0)")]
    if any(r["delta_passes"] < 0 for r in runs[1:]):
        handles.append(Patch(color=loss, label="loss (Δ < 0)"))
    ax.legend(handles=handles, frameon=False, fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.14),
              ncol=len(handles))
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path)
    plt.close(fig)


def commentary(rows: list[dict]) -> str:
    """One technical paragraph (English or Vietnamese) that MUST state:
      * Run 0 and Run 3 pass^1 and the total gap in percentage points;
      * every Δ with its sign and its share of the gap (in %);
      * the LARGEST layer (by |Δ|) and that fixing it is priority #1;
      * the replication residual vs the GV reference.
    The grader checks that the largest layer's name (Harness / Simulator / Model) appears in the sentence that
    contains "priority #1"."""
    runs = [r for r in rows if r["run"].startswith("Run")]
    gap = next(r for r in rows if r["run"].startswith("Gap"))
    resid = next(r for r in rows if r["run"].startswith("Replication"))
    ref = next(r for r in rows if r["run"].startswith("Reference"))
    g = gap["delta_passes"]
    deltas = runs[1:]
    names = {"Δ_Harness": "Harness", "Δ_Simulator": "Simulator", "Δ_Model": "Model"}
    parts = []
    for r in deltas:
        share = f"{100 * r['delta_passes'] / g:.1f}%" if g else "n/a"
        parts.append(f"{r['attribution']} {r['delta_pass_1'] * 100:+.1f} pp ({share} of the gap)")
    top = max(deltas, key=lambda r: abs(r["delta_passes"]))
    layer = names[top["attribution"]]
    return (f"Run 0 (local) scores pass^1 = {runs[0]['pass_1']:.4f} and Run 3 (reference stack) scores "
            f"{runs[-1]['pass_1']:.4f}, a total gap of {gap['delta_pass_1'] * 100:+.1f} percentage points "
            f"({g:+d} passes out of {gap['trials']} trials). The one-factor-at-a-time attribution is "
            + "; ".join(parts) + ". "
            f"The largest layer is {layer} (|{top['delta_pass_1'] * 100:.1f}| pp), so fixing the {layer} layer "
            f"is priority #1 for the next sprint. "
            f"Replication residual versus the GV reference ({ref['pass_1']:.4f}): "
            f"{resid['delta_pass_1'] * 100:+.1f} pp ({resid['delta_passes']:+d} passes).")


def run_block2(n_trials: int = 2, budget_per_run: float = 15.0) -> dict:
    task_file = SLICES / "retail_dev_task_ids.json"
    reference = json.loads((SLICES / "reference_score.json").read_text())
    results = run_ofat(task_file, n_trials, budget_per_run, RUNS / "ofat")
    rows = attribution_table(results, reference)
    write_csv(REPORTS / "ofat_attribution.csv", rows, OFAT_COLUMNS)
    plot_waterfall(rows, REPORTS / "waterfall_gap.png")
    text = commentary(rows)
    (REPORTS / "ofat_commentary.md").write_text(text + "\n", encoding="utf-8")
    return {"rows": rows, "commentary": text}
