# claude-lp-router

**Cache-Aware Linear Programming Model Router & Live Cost Monitor for Claude Code.**

> **Interactive Observatory & Live LP Simulator:** [mithridatemelik.github.io/books/smallest-model-first/](https://mithridatemelik.github.io/books/smallest-model-first/)

---

## Why Naive LLM Routing Raises Claude Code Bills (Empirical Audit of 65,118 Real Turns)

Most model routers guess prompt difficulty mid-conversation using a black-box classifier. Inside real Claude Code sessions, that **backfires** because Claude Code runs with a **~98.7% prompt prefix cache hit rate** — switching models mid-thread shatters the prefix cache and turns `0.10×` cache-read tokens into `1.25×` cache-write tokens (**12.5× input penalty**).

Auditing **65,118 real Claude Code assistant turns** (`208` boundaries: `34` main sessions, `174` isolated subagents, `26.97B` input tokens, **`98.7%` cache hit rate**, `98.8%` Opus/Fable default vs `0.4%` Haiku):

| Strategy | API-Equiv. Cost | Delta vs Actual | Notes |
|---|---:|---:|---|
| All-Fable 5.2 Baseline | `$28,489.52` | `+69.4%` | Max frontier baseline |
| **Actual Historical (`98.8%` Frontier)** | **`$16,822.69`** | `0.0%` | Only `0.4%` of turns ever touched Haiku |
| **Naive Mid-Session Switching** | **`$30,021.33`** | **`+78.5%` (1.78× WORSE!)** | Shatters `98.7%` prompt prefix cache |
| **Cache-Aware Boundary LP (`claude-lp-router`)** | **`$9,924.38`** | **`-41.0%` (`$6,898` saved) / `-65.2%` vs Fable** | Preserves main prefix cache + exact `≥95.0%` SLA (`-53.6%` on isolated subagents) |

On a **100-step Claude Code sprint** with clean task-boundary subagents (`python3 -m claude_lp_router simulate`):
- **Optimal LP Mix:** **`$3.94` at `95.0%` SLA** — beats All-Sonnet (`$4.56` @ `90.4%` SLA), saves **71.7%** vs All-Fable (`$13.92`) and **47.3%** vs All-Opus (`$7.48`).

---

## The Exact 12-Line Math (Zero Classifier Training)

Instead of training a black-box router model, convert multiplicative multi-step reliability (`∏ P(i,m) ≥ 0.95`) into an exact linear log-failure budget solved in `<1 ms` by SciPy:

```text
Minimize total spend:    min  Σ c(i,m) · x(i,m)
Subject to SLA floor:         Σ x(i,m) · (−ln P(i,m)) ≤ −ln(0.95)
Simplex & boundary lock:      Σ_m x(i,m) = 1,  x(i,m) ≥ 0   (route ONLY at task/subagent boundaries!)
```

---

## 60-Second Quickstart (100% Local — Zero Data Leaves Your Machine)

```bash
git clone https://github.com/mithridatemelik/claude-lp-router.git
cd claude-lp-router
pip install -e .

# 1. Audit YOUR OWN real ~/.claude/projects/ logs (reads only token counts & tool names)
python3 -m claude_lp_router audit

# 2. Solve the canonical 100-step Claude Code sprint LP
python3 -m claude_lp_router simulate --sla 0.95

# 3. Print the drop-in Claude Code PreToolUse hook & live statusLine snippet
python3 -m claude_lp_router install-hook --dry-run
```

### Live Claude Code Hook & Statusline Integration

Merge `examples/claude_settings_snippet.json` into `~/.claude/settings.json`:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Agent|Task",
        "hooks": [{ "type": "command", "command": "python3 -m claude_lp_router hook" }]
      }
    ]
  },
  "statusLine": {
    "type": "command",
    "command": "python3 -m claude_lp_router statusline"
  }
}
```

- **Main-Thread Cache Guard:** Never breaks your main session's prompt prefix cache.
- **Isolated Subagent Checkability Routing:** Routes pure `Explore`/lookup subagents (`-97%` cost) and test-verified edits (`-80%` cost) onto Haiku/Sonnet while reserving Opus/Fable strictly for deep architecture choke-points.
- **Live Cost Monitor:** Logs every routed subagent to `~/.claude/lp-router-ledger.jsonl` and displays real-time savings in Claude Code's status bar.

---

## References
- **MAKER** — Meyerson et al. (arXiv:2511.09030): 1,048,575 consecutive zero-error steps via small checked models + voting (`k=3`)
- **Apple** (arXiv:2506.06941) & **ICLR '26** (arXiv:2509.09677): One-shot reasoning collapse & self-conditioning
- **LEAD** (arXiv:2603.06870): Lookahead escalation at irreversible choke-points
