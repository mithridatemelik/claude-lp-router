"""End-to-end verification tests for claude-lp-router."""
import json
import tempfile
import unittest
from pathlib import Path

from claude_lp_router.hook import classify_subagent_task, handle_pre_tool_use, render_statusline
from claude_lp_router.proxy import route_api_request_body
from claude_lp_router.solver import compare_optimizers, solve_sprint_lp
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
            main_log = p / "session_main.jsonl"
            main_log.write_text("\n".join(json.dumps({
                "message": {
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 500, "output_tokens": 1200, "cache_read_input_tokens": 350000, "cache_creation_input_tokens": 5000},
                    "content": [{"type": "tool_use", "name": "Edit"}],
                }
            }) for _ in range(100)) + "\n")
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

    def test_pretooluse_hook_auto_rewrites_updated_input_model(self):
        with tempfile.TemporaryDirectory() as td:
            ledger = Path(td) / "ledger.jsonl"
            res = handle_pre_tool_use({
                "tool_name": "Agent",
                "tool_input": {"subagent_type": "Explore", "prompt": "Search and grep all config files"},
            }, ledger_path=ledger, enforce_model=True)
            self.assertTrue(res["continue"])
            hso = res["hookSpecificOutput"]
            self.assertEqual(hso["permissionDecision"], "allow")
            self.assertEqual(hso["updatedInput"]["model"], "haiku")
            bar = render_statusline(ledger_path=ledger)
            self.assertIn("LP-Router: 1 routed", bar)
            self.assertIn("Main Cache INTACT", bar)

    def test_proxy_locks_hot_cache_and_routes_fresh_boundary(self):
        # Active mid-session thread (4 messages) -> MUST stay locked to opus!
        active_req = {"model": "claude-opus-4-6", "messages": [{"role": "user", "content": "grep files"}] * 4}
        out_active, meta_active = route_api_request_body(active_req)
        self.assertEqual(meta_active["action"], "cache_lock")
        self.assertEqual(out_active["model"], "claude-opus-4-6")

        # Fresh isolated boundary (1 message lookup) -> MUST route to haiku automatically!
        fresh_req = {"model": "claude-opus-4-6", "messages": [{"role": "user", "content": "Search and grep config files"}]}
        out_fresh, meta_fresh = route_api_request_body(fresh_req)
        self.assertEqual(meta_fresh["action"], "boundary_route")
        self.assertIn("haiku", out_fresh["model"])

    def test_hook_fails_safe_on_architecture_refactor_and_ambiguous(self):
        self.assertEqual(
            classify_subagent_task("Design from scratch a distributed cache architecture with trade-offs", "Plan")["recommended_model"],
            "opus",
        )
        self.assertEqual(
            classify_subagent_task("Refactor pricing loader across solver.py, telemetry.py, and hook.py", "general-purpose")["recommended_model"],
            "opus",
        )
        self.assertEqual(
            classify_subagent_task("Help me think through this tricky customer request", "general-purpose")["recommended_model"],
            "sonnet",
        )

    def test_lp_milp_and_direct_nlp_converge_to_same_optimum(self):
        cmp = compare_optimizers(target_reliability=0.95)
        self.assertAlmostEqual(cmp["lp_highs"]["cost_usd"], cmp["nlp_slsqp"]["cost_usd"], delta=0.02)
        self.assertAlmostEqual(cmp["lp_highs"]["cost_usd"], cmp["milp_integer"]["cost_usd"], delta=0.03)
        self.assertGreaterEqual(cmp["lp_highs"]["achieved_reliability"], 0.9499)
        self.assertGreaterEqual(cmp["milp_integer"]["achieved_reliability"], 0.9499)
        self.assertGreaterEqual(cmp["nlp_slsqp"]["achieved_reliability"], 0.9499)


if __name__ == "__main__":
    unittest.main()
