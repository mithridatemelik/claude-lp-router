"""Privacy-preserving local Claude Code telemetry auditor.

Reads ONLY structural usage metadata (model tier, token counts, cache hit ratio, tool names)
from ~/.claude/projects/**/*.jsonl. Zero prompt text, zero code, zero file paths are ever read or stored.
"""
from __future__ import annotations
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from .pricing import normalize_tier, token_cost_usd
from .solver import solve_boundary_lp

READ_ONLY_TOOLS = {
    "Read", "Glob", "Grep", "LS", "WebSearch", "WebFetch",
    "ToolSearch", "TodoWrite", "TodoRead", "TaskList", "TaskGet", "TaskUpdate",
}
EXEC_VERIFY_TOOLS = {"Bash", "Edit", "MultiEdit", "Write", "NotebookEdit"}


def audit_claude_projects(
    projects_dir: Path | None = None,
    target_reliability: float = 0.95,
) -> dict[str, Any]:
    root = projects_dir or (Path.home() / ".claude" / "projects")
    if not root.exists():
        raise FileNotFoundError(f"Claude Code projects directory not found: {root}")

    files = sorted(root.rglob("*.jsonl"))
    model_counts: Counter[str] = Counter()
    tier_counts: Counter[str] = Counter()
    tool_counts: Counter[str] = Counter()
    total_tok: Counter[str] = Counter()
    by_class: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"boundaries": 0, "turns": 0, "actual_cost_usd": 0.0, "tokens": Counter()}
    )

    total_turns = 0
    subagent_boundaries = 0
    main_boundaries = 0

    for fp in files:
        is_sub = "subagents" in fp.parts
        f_turns = 0
        f_tok: Counter[str] = Counter()
        f_tools: Counter[str] = Counter()
        f_actual = 0.0

        try:
            with fp.open("r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    msg = obj.get("message")
                    if not isinstance(msg, dict):
                        continue
                    usage = msg.get("usage")
                    if not isinstance(usage, dict):
                        continue
                    model = msg.get("model", "")
                    if model == "<synthetic>":
                        continue
                    tier = normalize_tier(model)
                    ti = int(usage.get("input_tokens", 0) or 0)
                    to = int(usage.get("output_tokens", 0) or 0)
                    tcr = int(usage.get("cache_read_input_tokens", 0) or 0)
                    tcc = int(usage.get("cache_creation_input_tokens", 0) or 0)
                    turn_tok = {"in": ti, "out": to, "cr": tcr, "cc": tcc}

                    f_turns += 1
                    total_turns += 1
                    model_counts[model] += 1
                    tier_counts[tier] += 1
                    for k, v in turn_tok.items():
                        f_tok[k] += v
                        total_tok[k] += v
                    f_actual += token_cost_usd(turn_tok, tier)

                    content = msg.get("content", [])
                    if isinstance(content, list):
                        for blk in content:
                            if isinstance(blk, dict) and blk.get("type") == "tool_use":
                                tn = blk.get("name", "other")
                                f_tools[tn] += 1
                                tool_counts[tn] += 1
        except Exception:
            continue

        if f_turns == 0:
            continue

        if is_sub:
            subagent_boundaries += 1
        else:
            main_boundaries += 1

        exec_n = sum(f_tools[t] for t in EXEC_VERIFY_TOOLS)
        if is_sub and exec_n == 0:
            bclass = "subagent_lookup_explore"
        elif is_sub and exec_n > 0:
            bclass = "subagent_verified_exec"
        elif not is_sub and exec_n > 0 and f_turns <= 80:
            bclass = "short_scoped_sprint"
        else:
            bclass = "deep_main_architecture"

        rec = by_class[bclass]
        rec["boundaries"] += 1
        rec["turns"] += f_turns
        rec["actual_cost_usd"] += f_actual
        for k, v in f_tok.items():
            rec["tokens"][k] += v

    total_in_all = total_tok["in"] + total_tok["cr"] + total_tok["cc"]
    cache_hit_pct = round((total_tok["cr"] / total_in_all * 100.0), 2) if total_in_all else 0.0
    frontier_turns = tier_counts["opus"] + tier_counts["fable"]
    frontier_pct = round((frontier_turns / total_turns * 100.0), 2) if total_turns else 0.0
    haiku_pct = round((tier_counts["haiku"] / total_turns * 100.0), 2) if total_turns else 0.0

    clean_classes = {
        k: {
            "boundaries": v["boundaries"],
            "turns": v["turns"],
            "actual_cost_usd": round(v["actual_cost_usd"], 2),
            "tokens": {tk: int(v["tokens"][tk]) for tk in ("in", "out", "cr", "cc")},
        }
        for k, v in by_class.items()
    }
    lp_eval = solve_boundary_lp(clean_classes, target_reliability=target_reliability)

    return {
        "summary": {
            "boundaries_total": main_boundaries + subagent_boundaries,
            "main_sessions": main_boundaries,
            "subagent_sessions": subagent_boundaries,
            "assistant_turns": total_turns,
            "total_input_tokens": int(total_in_all),
            "total_output_tokens": int(total_tok["out"]),
            "cache_read_tokens": int(total_tok["cr"]),
            "cache_create_tokens": int(total_tok["cc"]),
            "cache_hit_pct": cache_hit_pct,
            "frontier_turn_pct": frontier_pct,
            "haiku_turn_pct": haiku_pct,
            "tier_turn_counts": dict(tier_counts),
        },
        "lp_evaluation": lp_eval,
    }
