"""End-to-end verification tests for claude-lp-router."""
import json
import tempfile
import unittest
from pathlib import Path

from claude_lp_router.hook import handle_pre_tool_use, render_statusline
from claude_lp_router.solver import solve_sprint_lp
from claude_lp_router.telemetry import audit_claude_projects


class TestClaudeLPRouter(unittest.TestCase):
    def test_sprint_lp_exact_savings_and_sla(self):
        out = solve_sprint_lp(target_reliability=0.95)
        self.assertGreaterEqual(out["achieved_reliability"], 0.9499)
        self.assertAlmostEqual(out["optimal_cost_usd"], 3.94, delta=0.05)
        self.assertGreater(out["savings_vs_fable_pct"], 70.0)
        self.assertLess(out["optimal_cost_usd"], out["baselines"]["sonnet"]["cost_usd"])

    def test_telemetry_audit_proves_cache_bust_vs_boundary_lp(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            # 1 main session with 98% hot cache on opus
            main_log = p / "session_main.jsonl"
            main_log.write_text("\n".join(json.dumps({
                "message": {
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 500, "output_tokens": 1200, "cache_read_input_tokens": 350000, "cache_creation_input_tokens": 5000},
                    "content": [{"type": "tool_use", "name": "Edit"}],
                }
            }) for _ in range(100)) + "\n")
            # 1 isolated explore subagent running on opus unnecessarily
            sub_dir = p / "session_main" / "subagents"
            sub_dir.mkdir(parents=True)
            (sub_dir / "agent-explore.jsonl").write_text("\n".join(json.dumps({
                "message": {
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 400, "output_tokens": 600, "cache_read_input_tokens": 80000, "cache_creation_input_tokens": 8000},
                    "content": [{"type": "tool_use", "name": "Grep"}],
                }
            }) for _ in range(30)) + "\n")

            rep = audit_claude_projects(projects_dir=p, target_reliability=0.95)
            lp = rep["lp_evaluation"]
            self.assertGreater(rep["summary"]["cache_hit_pct"], 95.0)
            self.assertGreater(lp["naive_mid_session_cost_usd"], lp["actual_cost_usd"])
            self.assertLess(lp["boundary_lp_cost_usd"], lp["actual_cost_usd"])
            self.assertGreater(lp["subagent_savings_pct"], 80.0)

    def test_pretooluse_hook_and_statusline(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "ledger.jsonl"
            res = handle_pre_tool_use({
                "tool_name": "Agent",
                "tool_input": {"subagent_type": "Explore", "prompt": "Search and grep all config files"},
            }, ledger_path=ledger)
            self.assertTrue(res["continue"])
            self.assertIn("haiku", res["hookSpecificOutput"]["additionalContext"].lower())
            bar = render_statusline(ledger_path=ledger)
            self.assertIn("LP-Router: 1 routed", bar)
            self.assertIn("Main Cache INTACT", bar)


if __name__ == "__main__":
    unittest.main()
