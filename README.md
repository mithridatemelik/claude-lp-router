# claude-lp-router

**Cache-Aware Linear Programming Model Router & Live Cost Monitor for Claude Code.**

- **Interactive Circos Eye & Live Cache Simulator:** [mithridatemelik.github.io/books/smallest-model-first/](https://mithridatemelik.github.io/books/smallest-model-first/)
- **Original LinkedIn Proof Discussion:** [Smallest Model First — LinkedIn Post](https://www.linkedin.com/feed/update/urn:li:activity:7543460918349983744/)
- **Share Your Real Audit Results & Plugin Feedback:** [GitHub Issue #1 — Community Benchmarks & Feedback](https://github.com/mithridatemelik/claude-lp-router/issues/1)

---

## System Architecture

![Cache-Aware Linear Programming Routing Architecture for Claude Code](docs/screenshots/00_architecture_flow.png)

## How Automatic Model Routing Works (Without Manual Model Selection)

Normally in Claude Code, you pick one model manually and every turn hits that model. **claude-lp-router** gives you **three practical, automatic ways** to route without ever breaking Claude Code's prompt prefix cache:

1. **Automatic Subagent `PreToolUse` Hook (`updatedInput.model`):** Whenever Claude Code spawns an isolated `Agent`/`Task` subagent, `claude_lp_router.hook` classifies checkability and returns `hookSpecificOutput.updatedInput.model` (`"haiku"`, `"sonnet"`, or `"opus"`). Your main thread stays locked (preserving its `98.7%` prompt prefix cache) while isolated subagents automatically route to the LP-optimal tier.
2. **Cache-Locking Local Proxy (`ANTHROPIC_BASE_URL=http://127.0.0.1:8787 claude`):** Works across Claude Code CLI, Desktop, and VS Code. Any active thread (`len(messages) > 2`) is strictly model-locked to protect prefix caching; fresh task boundaries automatically rewrite `model` to the LP optimum.
3. **Auto-Routing CLI Wrapper (`claude-lp-router run "<prompt>" --verify-cmd "pytest"`):** Runs the real `claude -p --model <tier>` CLI automatically and escalates `haiku → sonnet → opus` **only** if your deterministic test command returns non-zero.

---

## Step-by-Step Practical Proof (Real Outputs, Zero Hypotheticals)

### Step 1 — Audit Your Own Real `~/.claude/projects/` Logs (100% Local, Zero Data Leaves Your Machine)

Auditing **65,118 real Claude Code assistant turns** (`208` boundaries: `34` main sessions, `174` isolated subagents, `26.97B` input tokens, **`98.7%` prompt-cache hit rate**, `98.8%` Opus/Fable default vs `0.4%` Haiku):

![Step 1 Real 65,118-Turn Claude Code Audit](docs/screenshots/01_real_65k_audit.png)

| Strategy | API-Equiv. Cost | Delta vs Actual | Notes |
|---|---:|---:|---|
| All-Fable 5.2 Baseline | `$28,489.52` | `+69.4%` | Max frontier baseline |
| **Actual Historical (`98.8%` Frontier)** | **`$16,822.69`** | `0.0%` | Only `0.4%` of turns ever touched Haiku |
| **Naive Mid-Session Switching** | **`$30,021.33`** | **`+78.5%` (1.78× WORSE!)** | Shatters `98.7%` prompt prefix cache (`12.5×` write penalty) |
| **Cache-Aware Boundary LP (`claude-lp-router`)** | **`$9,924.38`** | **`-41.0%` (`$6,898` saved) / `-65.2%` vs Fable** | Preserves main prefix cache + exact `≥95.0%` SLA (`-97.6%` Explore subagents) |

### Step 2 — Drop In the Auto-Routing `PreToolUse` Hook & Live `statusLine` Monitor

Add `examples/claude_settings_snippet.json` to `~/.claude/settings.json` — every `Agent`/`Task` subagent automatically rewrites `updatedInput.model` and updates your Claude Code status bar live:

![Step 2 Automatic PreToolUse Hook Rewrite and Unit Tests](docs/screenshots/02_auto_hook_updated_input.png)

### Step 3 — Explore Live in the Interactive Circos Eye Observatory

Test your own prompt-cache hit rate, target SLA, and hook calls live at [mithridatemelik.github.io/books/smallest-model-first/](https://mithridatemelik.github.io/books/smallest-model-first/):

![Step 3 Interactive Circos Eye and Live Claude Code Plugin Panel](docs/screenshots/03_circos_eye_live_plugin.png)

### Step 4 — Verified Live on Authenticated Claude Code `2.1.49` (`-75.1%` Real Measured Savings!)

Executed directly against authenticated `claude 2.1.49` comparing default `claude-opus-4-6` against automatic `claude-lp-router` routing (`claude-haiku-4-5-20251001`) + live `PreToolUse:Task` subagent hook interception:

- **Live Task 1 (Repo Line-Count JSON):** Opus `$0.29218` → LP-Router `$0.07348` (**`-74.8%`**, identical exact counts across all 9 files)
- **Live Task 2 (Unittest Verification Gate):** Opus `$0.06542` (`8.3s`) → LP-Router `$0.01556` (`6.7s`, **`-76.2%` & `1.24×` faster**, 4/4 tests OK)
- **Combined Live A/B Total:** **`$0.35760` → `$0.08904` (`-75.1%` measured Anthropic API-equivalent savings, `4.02×` cheaper)**
- **Live `PreToolUse:Task` Hook Inside Active Opus Session:** Intercepted `Task(subagent_type="Explore", model="inherit")`, auto-rewrote `updatedInput.model = "haiku"` in `0.31s`, executed the subagent on `claude-haiku-4-5-20251001` (`$0.0468`), and kept **`80,837` main-thread `claude-opus-4-6` cached tokens (`96.6%`) intact**!

![Step 4 Live Authenticated Claude Code 2.1.49 Proof](docs/screenshots/04_live_claude_code_ab_proof.png)

---

## Head-to-Head Benchmark Against Existing Open-Source Routers

Reproducible via `python3 benchmarks/compare_open_source_routers.py` (executes real cloned upstream routers on the identical 15-prompt / 100-step coding sprint + evaluates numerical optimizers):

| Router / Policy | Mechanism | 100-Step Sprint | Achieved SLA | Cache-Safe Main Thread? |
|---|---|---:|---:|---|
| `All-Fable 5.2` | Fixed max frontier | `$13.92` | `99.02%` | Yes |
| `All-Opus 4.6` | Default Claude Code | `$7.48` | `97.39%` | Yes |
| `tzachbon/claude-model-router-hook` *(cloned & executed)* | Local keyword/effort heuristics (`PreToolUse`) | `$6.80` | `97.04%` | Subagent only (`82%` Opus) |
| `Luigigreco/claude-code-model-router` *(cloned & executed)* | Keyword/word-count `UserPromptSubmit` | `$4.80`* | `95.94%` | Advisory-only (`$7.48` unless obeyed) |
| `All-Sonnet 4.6` | Fixed mid-tier | `$4.56` | `90.44%` | Yes *(misses `95%` SLA)* |
| `alexei-led/claude-router` *(Dec 17 2026 report)* | External LLM classifier + table | `$15.69–$18.25` (40t) | `43–44/45` | Mid-thread switch paid `$4.05/$4.84` cache write |
| `musistudio/claude-code-router` / `lm-sys/RouteLLM` | Multi-provider gateway / ML classifier | — | Uncertified | No Anthropic prefix-cache lock (`+78.5%` if mid-thread) |
| **`claude-lp-router` (Exact LP / MILP / NLP)** | **Cache Lock + Log-Reliability Optimization** | **`$3.94`** | **`95.00%`** | **Strict Main-Thread Prefix Lock** |

### Open & Pluggable Numerical Optimizers (LP vs. MILP vs. Direct NLP)

Multiplicative task reliability $\prod_{i,m} P(i,m)^{N_i x_{i,m}} \ge T$ is a **non-linear constraint** in raw probability space. Taking $-\ln(\cdot)$ performs an exact monotonic transformation into a globally optimal Linear Program (`scipy.optimize.linprog`). To keep the repo scientifically open to alternative numerical optimization strategies, `compare_optimizers()` benchmarks all three side-by-side:

| Numerical Optimizer | Formulation | 100-Step Cost | Achieved SLA | Solve Time |
|---|---|---:|---:|---:|
| **LP (`scipy.optimize.linprog` HiGHS)** | Exact log-linearized global relaxation | **`$3.94`** | **`95.00%`** | `< 2 ms` |
| **MILP (`scipy.optimize.milp`)** | Exact discrete integer step counts | **`$3.95`** | **`95.01%`** | `~3 ms` |
| **Direct NLP (`scipy.optimize.minimize` SLSQP)** | Raw multiplicative $\prod P^{N_i x} \ge 0.95$ | **`$3.94`** | **`95.00%`** | `~5 ms` |

PRs testing correlated-failure NLP, convex latency-risk trade-offs, or contextual-bandit estimators against this exact baseline are explicitly welcome in [Issue #1](https://github.com/mithridatemelik/claude-lp-router/issues/1).

---

## 60-Second Quickstart

```bash
git clone https://github.com/mithridatemelik/claude-lp-router.git
cd claude-lp-router
pip install -e .

# 1. Audit YOUR OWN local Claude Code telemetry (100% offline)
python3 -m claude_lp_router audit

# 2. Solve the canonical 100-step sprint LP ($3.94 @ 95.0% SLA vs $13.92 All-Fable)
python3 -m claude_lp_router simulate --sla 0.95

# 3. Print the ~/.claude/settings.json hook + statusLine config
python3 -m claude_lp_router install-hook --dry-run

# 4. Run a prompt with automatic LP routing + deterministic test-gate escalation
python3 -m claude_lp_router run "List all Python modules and line counts"

# 5. Or run the transparent cache-locking proxy for Claude Code CLI / Desktop / VS Code
python3 -m claude_lp_router proxy --port 8787
# Then launch: ANTHROPIC_BASE_URL=http://127.0.0.1:8787 claude
```

---

## Test It & Share Your Real Numbers!

Run `python3 -m claude_lp_router audit` on your own machine (it never reads prompts or file paths — only token counts and tool names) and drop your anonymized output in **[GitHub Issue #1 — Community Benchmarks & Feedback](https://github.com/mithridatemelik/claude-lp-router/issues/1)**!

## References
- **Original LinkedIn Post & Visual Proof:** [Smallest Model First (LinkedIn)](https://www.linkedin.com/feed/update/urn:li:activity:7543460918349983744/)
- **MAKER** — Meyerson et al. (arXiv:2511.09030) · **Apple** (arXiv:2506.06941) · **ICLR '26** (arXiv:2509.09677) · **LEAD** (arXiv:2603.06870)
