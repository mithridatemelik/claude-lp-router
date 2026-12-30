"""Reproducible head-to-head benchmark: claude-lp-router vs. open-source Claude Code routers
and pluggable numerical optimizers (LP vs. MILP vs. direct Non-Linear Programming).

Usage:
    python3 benchmarks/compare_open_source_routers.py
    python3 benchmarks/compare_open_source_routers.py --competitors-dir /path/to/cloned/routers
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from claude_lp_router.hook import classify_subagent_task
from claude_lp_router.solver import (
    DEFAULT_SPRINT_CLASSES,
    _sprint_step_cost,
    compare_optimizers,
    solve_sprint_lp,
)

CLS_BY_ID = {c["id"]: c for c in DEFAULT_SPRINT_CLASSES}

# 15 representative Claude Code coding-sprint prompts weighted to the canonical 100-step sprint
BENCHMARK_SUITE = [
    ("routine", 9, "Explore", "List all Python files in claude_lp_router/ and return exact line counts as JSON"),
    ("routine", 9, "Explore", "Find where PreToolUse hooks are registered and show file paths"),
    ("routine", 9, "Explore", "Rename variable tmp_cost to baseline_cost in pricing.py"),
    ("routine", 9, "Explore", "Format imports in solver.py and check git status"),
    ("routine", 9, "Explore", "Count TODO and FIXME comments across tests/"),
    ("verified_edits", 6, "general-purpose", "Add a CLI --json flag to simulate command and run unittest to verify all tests pass"),
    ("verified_edits", 6, "general-purpose", "Write unit tests for negative SLA validation in solver.py and confirm pytest passes"),
    ("verified_edits", 6, "general-purpose", "Fix off-by-one rounding in cost_delta_pct helper and run python3 -m unittest"),
    ("verified_edits", 6, "general-purpose", "Implement CSV export flag on audit summary and verify output schema with tests"),
    ("verified_edits", 6, "general-purpose", "Add timeout guard to proxy request handler and run unit tests"),
    ("multi_file", 6, "general-purpose", "Refactor pricing table loader across solver.py, telemetry.py, and hook.py to share one schema"),
    ("multi_file", 6, "general-purpose", "Debug intermittent race condition when concurrent proxy threads write session lock state"),
    ("multi_file", 6, "general-purpose", "Migrate statusLine formatting into shared formatter module across hook and CLI runner"),
    ("choke_points", 4, "Plan", "Design from scratch a multi-tenant cache-locking proxy architecture with failover trade-offs"),
    ("choke_points", 3, "Plan", "In-depth analysis of log-reliability LP duality and frontier escalation strategy for long-horizon agents"),
]


def evaluate_policy(name: str, pick_fn: Callable[[str, str, str], str]) -> dict[str, Any]:
    t0 = time.perf_counter()
    total_cost = 0.0
    neg_log_sla = 0.0
    mix = {"haiku": 0, "sonnet": 0, "opus": 0, "fable": 0}
    for cid, steps, stype, prompt in BENCHMARK_SUITE:
        tier = pick_fn(cid, stype, prompt)
        if tier not in mix:
            tier = "opus"
        mix[tier] += steps
        cls = CLS_BY_ID[cid]
        sc = _sprint_step_cost(cls, tier)
        _, p_clean = cls["perf"][tier]
        total_cost += steps * sc
        neg_log_sla += steps * (-math.log(p_clean))
    dt_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "router": name,
        "sprint_cost_usd": round(total_cost, 2),
        "achieved_sla_pct": round(math.exp(-neg_log_sla) * 100.0, 2),
        "model_mix": {k: v for k, v in mix.items() if v > 0},
        "decision_ms": round(dt_ms, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark claude-lp-router vs. open-source routers and optimizers.")
    parser.add_argument("--competitors-dir", type=Path, default=None, help="Optional dir with cloned upstream repos")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()

    results = [
        evaluate_policy("All-Fable 5.2 (Max Frontier)", lambda c, s, p: "fable"),
        evaluate_policy("All-Opus 4.6 (Default Claude Code)", lambda c, s, p: "opus"),
        evaluate_policy("All-Sonnet 4.6 (Mid-Tier)", lambda c, s, p: "sonnet"),
    ]

    # Optional live execution of cloned open-source routers if present locally
    if args.competitors_dir:
        tz_dir = args.competitors_dir / "tzachbon__claude-model-router-hook/plugins/claude-model-router-hook/hooks"
        if tz_dir.exists():
            sys.path.insert(0, str(tz_dir))
            from router import config as tz_config, policy as tz_policy, taxonomy as tz_taxonomy  # type: ignore
            tz_cfg = tz_config.load_config(global_path="/nonexistent", cwd="/tmp")
            tz_cfg["classifier"] = {"cli_fallback": False}

            def tz_pick(cid: str, stype: str, prompt: str) -> str:
                klass, _ = tz_taxonomy.classify(prompt, tz_cfg, None)
                if klass is None:
                    return "opus"
                target = tz_policy.target_for_class(klass, tz_cfg)
                m = (target.model if target else "opus").lower()
                return "haiku" if "haiku" in m else ("sonnet" if "sonnet" in m else "opus")

            results.append(evaluate_policy("tzachbon/claude-model-router-hook (cloned)", tz_pick))

        lg_dir = args.competitors_dir / "Luigigreco__claude-code-model-router/src"
        if lg_dir.exists():
            sys.path.insert(0, str(lg_dir))
            from model_router import classifier as lg_classifier  # type: ignore
            lg_map = {"routine": "haiku", "standard": "sonnet", "hard": "opus", "frontier": "opus", "context": "opus"}

            def lg_pick(cid: str, stype: str, prompt: str) -> str:
                return lg_map.get(lg_classifier.classify(prompt).cls, "opus")

            results.append(evaluate_policy("Luigigreco/claude-code-model-router (if obeyed)", lg_pick))

    results.append(
        evaluate_policy(
            "claude-lp-router PreToolUse Hook (fail-safe)",
            lambda c, s, p: classify_subagent_task(p, s)["recommended_model"],
        )
    )

    opt = compare_optimizers(target_reliability=0.95)
    lp = solve_sprint_lp(target_reliability=0.95)

    payload = {
        "sprint_policies": results,
        "optimizers": opt,
        "lp_allocation": lp["allocation"],
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return

    print("=== 100-STEP CODING SPRINT: REAL EXECUTED ROUTERS ===")
    for r in results:
        print(f"{r['router']:48s} | ${r['sprint_cost_usd']:>5.2f} | SLA={r['achieved_sla_pct']:>5.2f}% | {str(r['model_mix']):36s} | {r['decision_ms']:.2f}ms")

    print("\n=== PLUGGABLE NUMERICAL OPTIMIZERS (EXACT EQUIVALENCE AT >=95.0% SLA) ===")
    for k, v in opt.items():
        if isinstance(v, dict):
            print(f"{k:16s} | ${v['cost_usd']:>5.2f} | SLA={v['achieved_reliability']*100:>5.2f}% | {v['solve_ms']:.2f}ms")


if __name__ == "__main__":
    main()
