"""Command-line interface for claude-lp-router."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from .hook import render_statusline, run_hook_stdin
from .proxy import serve_proxy
from .runner import run_routed_claude
from .solver import solve_sprint_lp
from .telemetry import audit_claude_projects

SETTINGS_SNIPPET = {
    "hooks": {
        "PreToolUse": [
            {
                "matcher": "Agent|Task",
                "hooks": [
                    {
                        "type": "command",
                        "command": "python3 -m claude_lp_router hook",
                    }
                ],
            }
        ]
    },
    "statusLine": {
        "type": "command",
        "command": "python3 -m claude_lp_router statusline",
    },
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="claude-lp-router", description="Cache-Aware LP Model Router for Claude Code")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_aud = sub.add_parser("audit", help="Audit local ~/.claude/projects telemetry (100% offline)")
    p_aud.add_argument("--dir", type=Path, default=None, help="Override ~/.claude/projects directory")
    p_aud.add_argument("--sla", type=float, default=0.95, help="Target 100-step SLA (default: 0.95)")
    p_aud.add_argument("--json", action="store_true", help="Output raw JSON")

    p_sim = sub.add_parser("simulate", help="Solve the canonical 100-step Claude Code sprint LP")
    p_sim.add_argument("--sla", type=float, default=0.95, help="Target sprint reliability (default: 0.95)")
    p_sim.add_argument("--json", action="store_true", help="Output raw JSON")

    p_run = sub.add_parser("run", help="Auto-route a live prompt via the real `claude` CLI + optional verification gate")
    p_run.add_argument("prompt", help="Prompt to run via Claude Code")
    p_run.add_argument("--verify-cmd", default=None, help="Deterministic test command (escalates model only on non-zero exit)")
    p_run.add_argument("--max-budget-usd", type=float, default=0.50)

    p_prx = sub.add_parser("proxy", help="Run transparent cache-preserving ANTHROPIC_BASE_URL local proxy")
    p_prx.add_argument("--host", default="127.0.0.1")
    p_prx.add_argument("--port", type=int, default=8787)

    p_hk = sub.add_parser("hook", help="Claude Code PreToolUse hook entrypoint (auto-rewrites subagent model)")
    p_hk.add_argument("--advisory-only", action="store_true", help="Advise without rewriting updatedInput.model")

    sub.add_parser("statusline", help="Render live Claude Code statusLine savings bar")

    p_ins = sub.add_parser("install-hook", help="Print Claude Code ~/.claude/settings.json hook snippet")
    p_ins.add_argument("--dry-run", action="store_true", default=True)

    args = ap.parse_args(argv)

    if args.cmd == "audit":
        rep = audit_claude_projects(projects_dir=args.dir, target_reliability=args.sla)
        if args.json:
            print(json.dumps(rep, indent=2))
            return 0
        s = rep["summary"]
        lp = rep["lp_evaluation"]
        print("=== CLAUDE CODE CACHE-AWARE LP AUDIT (100% LOCAL & ANONYMIZED) ===")
        print(f"Boundaries analyzed : {s['boundaries_total']} ({s['main_sessions']} main, {s['subagent_sessions']} subagents)")
        print(f"Assistant turns     : {s['assistant_turns']:,}")
        print(f"Total input tokens  : {s['total_input_tokens']:,}  (Prompt-cache hit rate: {s['cache_hit_pct']:.1f}%)")
        print(f"Frontier turn share : {s['frontier_turn_pct']:.1f}% Opus/Fable  |  Haiku share: {s['haiku_turn_pct']:.1f}%")
        print("-" * 66)
        print(f"All-Fable baseline        : ${lp['all_fable_cost_usd']:>10,.2f}")
        print(f"Actual historical spend   : ${lp['actual_cost_usd']:>10,.2f}")
        print(f"Naive mid-session router  : ${lp['naive_mid_session_cost_usd']:>10,.2f}  ({lp['naive_delta_vs_actual_pct']:+.1f}% -- CACHE BUST!)")
        print(f"Cache-Aware Boundary LP   : ${lp['boundary_lp_cost_usd']:>10,.2f}  (-{lp['boundary_lp_savings_vs_actual_pct']:.1f}% vs actual, -{lp['boundary_lp_savings_vs_fable_pct']:.1f}% vs Fable)")
        print(f"  -> Isolated Subagents   : ${lp['subagent_lp_cost_usd']:>10,.2f} vs ${lp['subagent_actual_cost_usd']:,.2f} (-{lp['subagent_savings_pct']:.1f}% saved, 0 main cache bust!)")
        return 0

    if args.cmd == "simulate":
        out = solve_sprint_lp(target_reliability=args.sla)
        if args.json:
            print(json.dumps(out, indent=2))
            return 0
        print(f"=== 100-STEP CLAUDE CODE SPRINT LP (TARGET SLA >= {args.sla*100:.1f}%) ===")
        print(f"Optimal LP Cost : ${out['optimal_cost_usd']:.2f}  (Achieved SLA: {out['achieved_reliability']*100:.2f}%)")
        print(f"vs All-Fable    : ${out['baselines']['fable']['cost_usd']:.2f}  (-{out['savings_vs_fable_pct']:.1f}%)")
        print(f"vs All-Opus     : ${out['baselines']['opus']['cost_usd']:.2f}  (-{out['savings_vs_opus_pct']:.1f}%)")
        print(f"vs All-Sonnet   : ${out['baselines']['sonnet']['cost_usd']:.2f}  (All-Sonnet SLA only {out['baselines']['sonnet']['reliability']*100:.1f}%)")
        for row in out["allocation"]:
            print(f"  [{row['steps']:2d} steps] {row['class']:45s} -> {row['mix']}")
        return 0

    if args.cmd == "run":
        res = run_routed_claude(args.prompt, verify_cmd=args.verify_cmd, max_budget_usd=args.max_budget_usd)
        print(json.dumps(res, indent=2))
        return 0 if res.get("status") == "ok" else 1

    if args.cmd == "proxy":
        serve_proxy(host=args.host, port=args.port)
        return 0

    if args.cmd == "hook":
        return run_hook_stdin(enforce_model=not args.advisory_only)

    if args.cmd == "statusline":
        print(render_statusline())
        return 0

    if args.cmd == "install-hook":
        print(json.dumps(SETTINGS_SNIPPET, indent=2))
        return 0

    return 0
