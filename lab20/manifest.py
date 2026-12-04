"""Block 3.4 — build, validate and freeze baseline_manifest.yaml (Gate 4)."""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from .common import BENCH_DIR, CONFIG, HARNESS_DIR, ROOT, SLICES, load_yaml
from agent_harness.profiles import HARNESSES

from .preflight import check_lockfile, sha256_file, tree_sha256, verify_harness_pin, verify_pin

SHA1_RE = re.compile(r"^[0-9a-f]{40}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ICT = timezone(timedelta(hours=7))


def harness_commit_sha(path: Path = HARNESS_DIR) -> dict:
    """Commit SHA of the team harness.
    * inside a git work tree whose top level is this lab folder: ``git rev-parse HEAD`` + ``dirty`` =
      (``git status --porcelain -- <path>`` non-empty), source "git";
    * otherwise (e.g. a zip hand-out, or the lab unpacked inside some unrelated outer repository whose HEAD says
      nothing about this harness): sha1 of the tree_sha256 string of the harness folder, source "content-sha1",
      dirty False.
    Return {"sha": 40-hex, "source": ..., "dirty": bool}."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=path, capture_output=True, text=True,
                             check=True).stdout.strip()
        if Path(top).resolve() != ROOT.resolve():
            raise subprocess.CalledProcessError(1, "git")
        sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True,
                             check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "."], cwd=path, capture_output=True,
                               text=True, check=True).stdout.strip() != ""
        if SHA1_RE.match(sha):
            return {"sha": sha, "source": "git", "dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        pass
    return {"sha": hashlib.sha1(tree_sha256(path).encode()).hexdigest(), "source": "content-sha1", "dirty": False}


def compute_budget_cap(full_run_cost_usd: float, sprint_plan: dict) -> float:
    """Hard budget cap for N21-N23 = full_run_cost x (sum of sprint full_runs + regression_runs) x (1 + safety_margin),
    rounded UP to the next cent (beware float noise: round to 6 decimals before the ceiling)."""
    runs = sum(v["full_runs"] for v in sprint_plan["sprints"].values()) + sprint_plan["regression_runs"]
    raw = full_run_cost_usd * runs * (1 + sprint_plan["safety_margin"])
    return math.ceil(round(raw * 100, 6)) / 100


def build_manifest(team_name: str, baseline: dict, exclusions: list[dict], k: int, n_trials: int,
                   harness: str = "team", simulator: str = "ref", model: str = "team",
                   frozen_at: str | None = None) -> dict:
    """Assemble the manifest following the template in the lab guide (same keys, same order).

    * benchmark.repo_commit_sha  <- PIN.json commit_sha (only if the tree hash still matches PIN.json, else raise)
    * benchmark.task_ids_sha256  <- sha256 of the ORIGINAL slices/retail_dev_task_ids.json (must match SHA256SUMS)
    * benchmark.total_tasks      <- number of ids in that file; also add evaluated_tasks (after exclusions)
    * harness.git_commit_sha     <- harness_commit_sha() (the team's own commit) + sha_source + dirty
    * harness.release_sha / release_tree_match <- agent_harness/PIN.json and verify_harness_pin(HARNESS_DIR)
    * harness.system_prompt_sha256 <- sha256 of the prompt file of the harness used for the baseline
    * models.*                   <- SNAPSHOT ids (never aliases) + params from config/models.yaml
    * protocol.hard_budget_cap_usd_n21_n23 <- compute_budget_cap(baseline full_run_cost_usd, sprint_plan)
    * baseline_metrics           <- rounded: rates 4 d.p., USD 4 d.p., seconds 2 d.p.
    * environment                <- python version, requirements.lock sha256 and the INSTALLED versions
                                    (check_lockfile); refuse to build if the lockfile check fails
    """
    registry = load_yaml(CONFIG / "models.yaml")
    guard = load_yaml(CONFIG / "eval_config.yaml")["guardrails"]
    pin = json.loads((BENCH_DIR / "PIN.json").read_text())
    rel = baseline["reliability"]
    econ = baseline["economics"]
    if not verify_pin(BENCH_DIR)["ok"]:
        raise ValueError("benchmark tree hash does not match PIN.json - refusing to freeze an unpinned benchmark")
    lock = check_lockfile(ROOT / "requirements.lock")
    if not lock["ok"]:
        raise ValueError("installed packages do not match requirements.lock: " + "; ".join(lock["mismatches"]))
    ids_file = SLICES / "retail_dev_task_ids.json"
    sums = {ln.split()[1].lstrip("*"): ln.split()[0] for ln in (SLICES / "SHA256SUMS").read_text().splitlines()
            if ln.strip() and not ln.startswith("#")}
    ids_sha = sha256_file(ids_file)
    if sums.get(ids_file.name) != ids_sha:
        raise ValueError("slices/retail_dev_task_ids.json does not match SHA256SUMS")
    ids = json.loads(ids_file.read_text())
    ids = ids["task_ids"] if isinstance(ids, dict) else ids
    hc = harness_commit_sha()
    hpin = verify_harness_pin(HARNESS_DIR)
    hprofile = HARNESSES[harness]
    tgt, sim = registry["targets"][model], registry["simulators"][simulator]
    sprint_plan = load_yaml(CONFIG / "sprint_plan.yaml")
    now = frozen_at or datetime.now(ICT).replace(microsecond=0).isoformat()
    return {
        "team_name": team_name,
        "frozen_at": now,
        "benchmark": {
            "name": "tau2-bench-retail",
            "version": pin["version"],
            "repo_commit_sha": pin["commit_sha"],
            "tree_sha256": pin["tree_sha256"],
            "task_ids_file": "slices/retail_dev_task_ids.json",
            "task_ids_sha256": ids_sha,
            "total_tasks": len(ids),
            "evaluated_tasks": len([t for t in ids if t not in {e["id"] for e in exclusions}]),
            "audit_exclusions": [{"id": e["id"], "reason": e["reason"]} for e in exclusions],
        },
        "harness": {
            "git_commit_sha": hc["sha"],
            "sha_source": hc["source"],
            "dirty": hc["dirty"],
            "release": json.loads((HARNESS_DIR / "PIN.json").read_text())["release"],
            "release_sha": hpin["release_sha"],
            "release_tree_match": hpin["ok"],
            "name": harness,
            "system_prompt_file": f"agent_harness/prompts/{hprofile.system_prompt_file}",
            "system_prompt_sha256": sha256_file(hprofile.system_prompt_path),
        },
        "models": {
            "target_model": tgt["snapshot"],
            "target_params": tgt["params"],
            "user_simulator": sim["snapshot"],
            "user_simulator_params": sim["params"],
        },
        "protocol": {
            "k": k,
            "n_trials": n_trials,
            "max_turns": guard["max_turns"],
            "request_timeout_sec": guard["request_timeout_sec"],
            "max_retries": guard["max_retries"],
            "seed": load_yaml(CONFIG / "eval_config.yaml")["seed"],
            "hard_budget_cap_usd_n21_n23": compute_budget_cap(econ["full_run_cost_usd"], sprint_plan),
        },
        "baseline_metrics": {
            "N_tasks": rel["N_tasks"],
            "pass_1": round(rel["pass_1"], 4),
            "ci_95_pass_1": [round(x, 4) for x in rel["pass_1_wilson_ci"]],
            "pass_k": round(rel["pass_k"], 4),
            "ci_95_pass_k": [round(x, 4) for x in rel["pass_k_bootstrap_ci"]],
            "cost_per_solved_task_usd": round(econ["cost_per_solved_task_usd"], 4),
            "latency_per_solved_task_sec": round(econ["latency_per_solved_task_sec"], 2),
            "p50_latency_sec": round(econ["p50_latency_sec"], 2),
            "p95_latency_sec": round(econ["p95_latency_sec"], 2),
            "eval_overhead_usd": round(econ["eval_overhead_usd"], 4),
            "full_run_cost_usd": round(econ["full_run_cost_usd"], 4),
        },
        "environment": {
            "python": lock["python"],
            "requirements_lock_sha256": sha256_file(ROOT / "requirements.lock"),
            "installed_packages": lock["packages"],
        },
    }


def validate_manifest(m: dict) -> list[str]:
    """Gate 4 checks. Return problems (empty == OK):
      * team_name set and not a template placeholder (contains '<' or '>');
      * frozen_at parses as ISO-8601 WITH a timezone offset;
      * benchmark.repo_commit_sha and harness.git_commit_sha are 40 lowercase hex;
        benchmark.task_ids_sha256 and harness.system_prompt_sha256 are 64 lowercase hex;
      * models.target_model / models.user_simulator present and contain neither 'latest' nor 'preview';
      * protocol: 1 <= k <= n_trials (ints) and hard_budget_cap_usd_n21_n23 > 0;
      * baseline_metrics: pass_1, pass_k in [0, 1]; ci_95_pass_k = [lo, hi] with lo <= pass_k <= hi;
        cost/latency/overhead values >= 0;
      * every audit_exclusions entry has id and reason in {Ambiguous-Instruction, Checker-Bug}.
      * harness.dirty is not True: a manifest frozen from uncommitted harness changes is not reproducible.
    """
    problems: list[str] = []

    def get(*path):
        cur = m
        for p in path:
            if not isinstance(cur, dict) or p not in cur:
                return None
            cur = cur[p]
        return cur

    def is_num(x):
        return isinstance(x, (int, float)) and not isinstance(x, bool)

    def is_int(x):
        return isinstance(x, int) and not isinstance(x, bool)

    team = get("team_name")
    if not isinstance(team, str) or not team.strip() or "<" in team or ">" in team:
        problems.append("team_name missing or still a template placeholder")
    fa = get("frozen_at")
    try:
        dt = datetime.fromisoformat(fa) if isinstance(fa, str) else None
        if dt is None or dt.tzinfo is None:
            raise ValueError
    except ValueError:
        problems.append("frozen_at must be ISO-8601 with a timezone offset")
    for path, rx in [(("benchmark", "repo_commit_sha"), SHA1_RE), (("harness", "git_commit_sha"), SHA1_RE),
                     (("benchmark", "task_ids_sha256"), SHA256_RE), (("harness", "system_prompt_sha256"), SHA256_RE)]:
        v = get(*path)
        if not isinstance(v, str) or not rx.match(v):
            problems.append(f"{'.'.join(path)} is not a valid lowercase hex digest")
    for key in ("target_model", "user_simulator"):
        v = get("models", key)
        if not isinstance(v, str) or not v:
            problems.append(f"models.{key} missing")
        elif "latest" in v.lower() or "preview" in v.lower():
            problems.append(f"models.{key} is a moving target ({v!r}): use a snapshot id")
    k, n, cap = get("protocol", "k"), get("protocol", "n_trials"), get("protocol", "hard_budget_cap_usd_n21_n23")
    if not (is_int(k) and is_int(n) and 1 <= k <= n):
        problems.append("protocol: need integers 1 <= k <= n_trials")
    if not (is_num(cap) and cap > 0):
        problems.append("protocol.hard_budget_cap_usd_n21_n23 must be > 0")
    bm = get("baseline_metrics")
    if not isinstance(bm, dict):
        problems.append("baseline_metrics missing")
    else:
        p1, pk, ci = bm.get("pass_1"), bm.get("pass_k"), bm.get("ci_95_pass_k")
        for name, v in (("pass_1", p1), ("pass_k", pk)):
            if not (is_num(v) and 0 <= v <= 1):
                problems.append(f"baseline_metrics.{name} must be in [0, 1]")
        if not (isinstance(ci, (list, tuple)) and len(ci) == 2 and all(is_num(x) for x in ci)
                and is_num(pk) and ci[0] <= pk <= ci[1]):
            problems.append("baseline_metrics.ci_95_pass_k must be [lo, hi] with lo <= pass_k <= hi")
        for name in ("cost_per_solved_task_usd", "latency_per_solved_task_sec", "p95_latency_sec", "eval_overhead_usd"):
            v = bm.get(name)
            if not (is_num(v) and v >= 0 and math.isfinite(v)):
                problems.append(f"baseline_metrics.{name} must be a non-negative number")
    ex = get("benchmark", "audit_exclusions")
    if not isinstance(ex, list):
        problems.append("benchmark.audit_exclusions must be a list")
    else:
        for e in ex:
            if not (isinstance(e, dict) and e.get("id") and e.get("reason") in {"Ambiguous-Instruction", "Checker-Bug"}):
                problems.append(f"invalid audit_exclusions entry: {e!r}")
    if get("harness", "dirty") is True:
        problems.append("harness.dirty is True: manifest frozen from uncommitted harness changes is not reproducible")
    return problems


def write_manifest(m: dict, path: Path) -> None:
    problems = validate_manifest(m)
    if problems:
        raise ValueError("manifest invalid:\n - " + "\n - ".join(problems))
    path.write_text("# Frozen baseline contract — Milestone C-M1. Do NOT edit by hand after the freeze.\n"
                    + yaml.safe_dump(m, sort_keys=False, allow_unicode=True), encoding="utf-8")
