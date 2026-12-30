"""Auto-routing CLI wrapper around the real `claude` CLI with verified escalation.

Example:
    python3 -m claude_lp_router run "List all .py files and line counts"
    python3 -m claude_lp_router run "Fix failing unit test" --verify-cmd "python3 -m unittest"

Automatically chooses the LP-optimal Claude Code `--model` tier without manual selection.
If `--verify-cmd` returns non-zero after the cheap pass, escalates automatically to `sonnet` -> `opus`.
"""
from __future__ import annotations
import json
import subprocess
from typing import Any
from .hook import append_ledger, classify_subagent_task

ESCALATION_CHAIN = ["haiku", "sonnet", "opus"]


def run_routed_claude(
    prompt: str,
    verify_cmd: str | None = None,
    max_budget_usd: float = 0.50,
    allowed_tools: str = "Bash,Read,Glob,Grep,Edit,Write",
) -> dict[str, Any]:
    decision = classify_subagent_task(prompt)
    start_model = decision["recommended_model"]
    start_idx = ESCALATION_CHAIN.index(start_model) if start_model in ESCALATION_CHAIN else 0
    attempts: list[dict[str, Any]] = []

    for tier in ESCALATION_CHAIN[start_idx:]:
        cmd = [
            "claude", "-p",
            "--model", tier,
            "--output-format", "json",
            "--no-session-persistence",
            "--allowedTools", allowed_tools,
            "--max-budget-usd", str(max_budget_usd),
            prompt,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        raw = proc.stdout.strip() or proc.stderr.strip()
        parsed: dict[str, Any] = {}
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {"is_error": True, "result": raw[:400], "total_cost_usd": 0.0}

        if parsed.get("is_error") and "not logged in" in str(parsed.get("result", "")).lower():
            return {
                "status": "auth_required",
                "message": "Claude Code CLI is not logged in. Run `claude auth login` (or `/login`) and re-run.",
                "lp_decision": decision,
            }

        verified = True
        verify_rc = 0
        if verify_cmd and not parsed.get("is_error"):
            vproc = subprocess.run(verify_cmd, shell=True, capture_output=True, text=True)
            verify_rc = vproc.returncode
            verified = (verify_rc == 0)

        attempts.append({
            "model": tier,
            "is_error": bool(parsed.get("is_error")),
            "total_cost_usd": float(parsed.get("total_cost_usd") or 0.0),
            "duration_ms": int(parsed.get("duration_ms") or 0),
            "verified": verified,
            "verify_rc": verify_rc,
            "result_preview": str(parsed.get("result", ""))[:300],
        })
        if not parsed.get("is_error") and verified:
            break

    total_cost = round(sum(a["total_cost_usd"] for a in attempts), 6)
    append_ledger({
        "event": "cli_run",
        "task_class": decision["task_class"],
        "models_tried": [a["model"] for a in attempts],
        "actual_cost_usd": total_cost,
        "est_frontier_usd": decision["est_frontier_usd"],
        "est_saved_usd": max(0.0, round(decision["est_frontier_usd"] - total_cost, 2)),
    })
    return {
        "status": "ok",
        "lp_decision": decision,
        "attempts": attempts,
        "total_cost_usd": total_cost,
    }
