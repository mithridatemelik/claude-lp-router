"""Exact Cache-Aware Log-Reliability Linear Program for LLM agent routing.

Transforms multiplicative end-to-end reliability across N steps:
    Prod_{i,m} P_clean(i, m)^(N_i * x_{i,m}) >= T_target
into a single exact linear inequality via negative logarithms:
    Sum_{i,m} N_i * (-ln P_clean(i, m)) * x_{i,m} <= -ln(T_target)
subject to simplex bounds Sum_m x_{i,m} = 1, x_{i,m} >= 0.
"""
from __future__ import annotations
import math
import time
from typing import Any
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, milp, minimize
from .pricing import TIERS, TIER_ORDER, token_cost_usd

DEFAULT_SPRINT_CLASSES = [
    {
        "id": "routine",
        "name": "Search, grep, formatting & schema checks",
        "steps": 45, "tin": 6000, "tout": 800,
        "perf": {
            "haiku":  (2.05, 0.9997),   # k=2 vote or deterministic linter
            "sonnet": (1.00, 0.9998),
            "opus":   (1.00, 0.9999),
            "fable":  (1.00, 0.99995),
        },
    },
    {
        "id": "verified_edits",
        "name": "Unit-test & type-checked scoped edits",
        "steps": 30, "tin": 10000, "tout": 1400,
        "perf": {
            "haiku":  (2.40, 0.9992),   # Haiku + pytest/tsc gate
            "sonnet": (1.15, 0.9996),
            "opus":   (1.05, 0.9998),
            "fable":  (1.00, 0.9999),
        },
    },
    {
        "id": "multi_file",
        "name": "Multi-file refactors & bug triage",
        "steps": 18, "tin": 16000, "tout": 2200,
        "perf": {
            "haiku":  (3.20, 0.9880),
            "sonnet": (1.35, 0.9991),
            "opus":   (1.10, 0.9997),
            "fable":  (1.00, 0.9999),
        },
    },
    {
        "id": "choke_points",
        "name": "Architecture, proofs & irreversible choke-points",
        "steps": 7, "tin": 24000, "tout": 3200,
        "perf": {
            "haiku":  (4.00, 0.9400),
            "sonnet": (2.10, 0.9910),
            "opus":   (1.25, 0.9985),
            "fable":  (1.05, 0.9996),
        },
    },
]


def _sprint_step_cost(cls: dict[str, Any], tier_id: str) -> float:
    calls, _ = cls["perf"][tier_id]
    t = TIERS[tier_id]
    return calls * (cls["tin"] * t["in"] + cls["tout"] * t["out"]) / 1e6


def solve_sprint_lp(
    target_reliability: float = 0.95,
    sprint_classes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Solve the exact minimum-cost routing LP for a multi-step engineering sprint."""
    classes = sprint_classes or DEFAULT_SPRINT_CLASSES
    n_c = len(classes)
    n_m = len(TIER_ORDER)
    c_obj, risk_row, A_eq, b_eq = [], [], [], []
    for i, cls in enumerate(classes):
        eq = [0.0] * (n_c * n_m)
        for j, tid in enumerate(TIER_ORDER):
            sc = _sprint_step_cost(cls, tid)
            _, p_clean = cls["perf"][tid]
            c_obj.append(cls["steps"] * sc)
            risk_row.append(cls["steps"] * (-math.log(p_clean)))
            eq[i * n_m + j] = 1.0
        A_eq.append(eq)
        b_eq.append(1.0)

    res = linprog(
        c=c_obj,
        A_ub=[risk_row],
        b_ub=[-math.log(target_reliability)],
        A_eq=A_eq,
        b_eq=b_eq,
        bounds=[(0.0, 1.0)] * (n_c * n_m),
        method="highs",
    )
    if not res.success:
        raise RuntimeError(f"LP infeasible for target_reliability={target_reliability}: {res.message}")

    alloc = []
    achieved_neg_log = 0.0
    for i, cls in enumerate(classes):
        mix = {}
        for j, tid in enumerate(TIER_ORDER):
            w = float(res.x[i * n_m + j])
            if w > 1e-4:
                mix[tid] = round(w, 4)
            achieved_neg_log += w * risk_row[i * n_m + j]
        alloc.append({"class": cls["name"], "steps": cls["steps"], "mix": mix})

    baselines = {}
    for tid in TIER_ORDER:
        tot_c = sum(cls["steps"] * _sprint_step_cost(cls, tid) for cls in classes)
        tot_r = math.exp(-sum(cls["steps"] * (-math.log(cls["perf"][tid][1])) for cls in classes))
        baselines[tid] = {"cost_usd": round(tot_c, 2), "reliability": round(tot_r, 4)}

    opt_cost = float(res.fun)
    return {
        "target_reliability": target_reliability,
        "optimal_cost_usd": round(opt_cost, 2),
        "achieved_reliability": round(math.exp(-achieved_neg_log), 4),
        "allocation": alloc,
        "baselines": baselines,
        "savings_vs_fable_pct": round((1.0 - opt_cost / baselines["fable"]["cost_usd"]) * 100.0, 1),
        "savings_vs_opus_pct": round((1.0 - opt_cost / baselines["opus"]["cost_usd"]) * 100.0, 1),
        "savings_vs_sonnet_pct": round((1.0 - opt_cost / baselines["sonnet"]["cost_usd"]) * 100.0, 1),
    }


def solve_boundary_lp(
    class_summary: dict[str, dict[str, Any]],
    target_reliability: float = 0.95,
    naive_cache_bust_frac: float = 0.48,
) -> dict[str, Any]:
    """Compare Actual vs All-Flagship vs Naive Mid-Session (cache-busting) vs Cache-Aware Boundary LP.

    Key principle: NEVER switch models mid-thread when a session holds a hot prompt prefix cache.
    Route strictly at isolated subagent / fresh-task boundaries using the LP log-reliability budget.
    """
    # Per-class clean step reliability & verification overhead multiplier for isolated boundary execution
    class_specs = {
        "subagent_lookup_explore": {
            "haiku": (1.15, 0.99985), "sonnet": (1.00, 0.99992), "opus": (1.00, 0.99997), "fable": (1.00, 0.99999)
        },
        "subagent_verified_exec": {
            "haiku": (1.35, 0.99935), "sonnet": (1.05, 0.99975), "opus": (1.00, 0.99992), "fable": (1.00, 0.99997)
        },
        "short_scoped_sprint": {
            "haiku": (1.90, 0.99600), "sonnet": (1.05, 0.99950), "opus": (1.00, 0.99988), "fable": (1.00, 0.99995)
        },
        "deep_main_architecture": {
            "haiku": (3.20, 0.98500), "sonnet": (1.12, 0.99920), "opus": (1.00, 0.99985), "fable": (1.00, 0.99995)
        },
    }

    active_classes = [k for k in class_specs if class_summary.get(k, {}).get("turns", 0) > 0]
    if not active_classes:
        return {"error": "No Claude Code turns found"}

    # Normalize risk budget to a standard 100-step session horizon weighted by turn share
    total_turns = sum(class_summary[k]["turns"] for k in active_classes)
    n_c = len(active_classes)
    n_m = len(TIER_ORDER)
    c_obj, risk_row, A_eq, b_eq = [], [], [], []
    for i, cname in enumerate(active_classes):
        tok = class_summary[cname]["tokens"]
        turn_share_100 = 100.0 * (class_summary[cname]["turns"] / total_turns)
        eq = [0.0] * (n_c * n_m)
        for j, tid in enumerate(TIER_ORDER):
            mult, p_clean = class_specs[cname][tid]
            c_obj.append(token_cost_usd(tok, tid) * mult)
            risk_row.append(turn_share_100 * (-math.log(p_clean)))
            eq[i * n_m + j] = 1.0
        A_eq.append(eq)
        b_eq.append(1.0)

    res = linprog(
        c=c_obj,
        A_ub=[risk_row],
        b_ub=[-math.log(target_reliability)],
        A_eq=A_eq,
        b_eq=b_eq,
        bounds=[(0.0, 1.0)] * (n_c * n_m),
        method="highs",
    )
    if not res.success:
        raise RuntimeError(f"Boundary LP infeasible: {res.message}")

    # Totals across all active classes
    tot_tokens = {k: sum(class_summary[c]["tokens"][k] for c in active_classes) for k in ("in", "out", "cr", "cc")}
    actual_total = sum(class_summary[c]["actual_cost_usd"] for c in active_classes)
    all_fable = token_cost_usd(tot_tokens, "fable")
    all_opus = token_cost_usd(tot_tokens, "opus")
    all_sonnet = token_cost_usd(tot_tokens, "sonnet")

    # Naive mid-session switching breaks prompt prefix cache -> cache_read converts to cache_create (12.5x input cost!)
    busted_tok = {
        "in": tot_tokens["in"],
        "out": tot_tokens["out"],
        "cr": tot_tokens["cr"] * (1.0 - naive_cache_bust_frac),
        "cc": tot_tokens["cc"] + tot_tokens["cr"] * naive_cache_bust_frac,
    }
    naive_mid_session_cost = (
        0.45 * token_cost_usd(busted_tok, "haiku")
        + 0.30 * token_cost_usd(busted_tok, "sonnet")
        + 0.25 * token_cost_usd(busted_tok, "opus")
    )

    per_class_out = {}
    subagent_actual = 0.0
    subagent_lp = 0.0
    achieved_neg_log = 0.0
    for i, cname in enumerate(active_classes):
        mix = {}
        cls_lp_cost = 0.0
        for j, tid in enumerate(TIER_ORDER):
            w = float(res.x[i * n_m + j])
            if w > 1e-4:
                mix[tid] = round(w, 4)
            cls_lp_cost += w * c_obj[i * n_m + j]
            achieved_neg_log += w * risk_row[i * n_m + j]
        cls_act = class_summary[cname]["actual_cost_usd"]
        per_class_out[cname] = {
            "boundaries": class_summary[cname]["boundaries"],
            "turns": class_summary[cname]["turns"],
            "actual_cost_usd": round(cls_act, 2),
            "lp_cost_usd": round(cls_lp_cost, 2),
            "savings_pct": round((1.0 - cls_lp_cost / cls_act) * 100.0, 1) if cls_act > 0 else 0.0,
            "optimal_mix": mix,
        }
        if cname.startswith("subagent_"):
            subagent_actual += cls_act
            subagent_lp += cls_lp_cost

    lp_total = float(res.fun)
    return {
        "target_reliability": target_reliability,
        "achieved_100step_reliability": round(math.exp(-achieved_neg_log), 4),
        "actual_cost_usd": round(actual_total, 2),
        "all_fable_cost_usd": round(all_fable, 2),
        "all_opus_cost_usd": round(all_opus, 2),
        "all_sonnet_cost_usd": round(all_sonnet, 2),
        "naive_mid_session_cost_usd": round(naive_mid_session_cost, 2),
        "naive_delta_vs_actual_pct": round((naive_mid_session_cost / actual_total - 1.0) * 100.0, 1) if actual_total else 0.0,
        "boundary_lp_cost_usd": round(lp_total, 2),
        "boundary_lp_savings_vs_actual_usd": round(actual_total - lp_total, 2),
        "boundary_lp_savings_vs_actual_pct": round((1.0 - lp_total / actual_total) * 100.0, 1) if actual_total else 0.0,
        "boundary_lp_savings_vs_fable_pct": round((1.0 - lp_total / all_fable) * 100.0, 1) if all_fable else 0.0,
        "subagent_actual_cost_usd": round(subagent_actual, 2),
        "subagent_lp_cost_usd": round(subagent_lp, 2),
        "subagent_savings_pct": round((1.0 - subagent_lp / subagent_actual) * 100.0, 1) if subagent_actual else 0.0,
        "per_class": per_class_out,
    }


def compare_optimizers(
    target_reliability: float = 0.95,
    sprint_classes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compare three pluggable numerical optimization methods on the identical routing problem:

    1. LP   (scipy.optimize.linprog, HiGHS): exact log-linearized global optimum (<1.5 ms).
    2. MILP (scipy.optimize.milp): exact discrete integer step counts (no fractional splits).
    3. NLP  (scipy.optimize.minimize, SLSQP): direct non-linear programming on Prod P^(N_i x) >= T.

    Open interface: researchers can swap in correlated-failure NLP, convex latency penalties,
    or contextual-bandit risk estimators while benchmarking against the exact LP lower bound.
    """
    classes = sprint_classes or DEFAULT_SPRINT_CLASSES
    n_c, n_m = len(classes), len(TIER_ORDER)

    # 1. Exact Log-Linearized LP
    t0 = time.perf_counter()
    lp_out = solve_sprint_lp(target_reliability=target_reliability, sprint_classes=classes)
    lp_ms = (time.perf_counter() - t0) * 1000.0

    # 2. Exact Discrete Integer MILP
    c_step = np.array([_sprint_step_cost(cls, tid) for cls in classes for tid in TIER_ORDER])
    r_step = np.array([-math.log(cls["perf"][tid][1]) for cls in classes for tid in TIER_ORDER])
    A_eq = np.zeros((n_c, n_c * n_m))
    b_eq = np.array([cls["steps"] for cls in classes], dtype=float)
    for i in range(n_c):
        A_eq[i, i * n_m : (i + 1) * n_m] = 1.0
    t1 = time.perf_counter()
    res_milp = milp(
        c=c_step,
        integrality=np.ones(n_c * n_m),
        bounds=Bounds(0, np.repeat(b_eq, n_m)),
        constraints=[
            LinearConstraint(A_eq, b_eq, b_eq),
            LinearConstraint(r_step.reshape(1, -1), -np.inf, -math.log(target_reliability)),
        ],
    )
    milp_ms = (time.perf_counter() - t1) * 1000.0
    milp_sla = math.exp(-float(r_step @ res_milp.x))

    # 3. Direct Non-Linear Program (SLSQP on multiplicative Prod P_clean^(N_i * x) >= T)
    c_frac = np.array([cls["steps"] * _sprint_step_cost(cls, tid) for cls in classes for tid in TIER_ORDER])
    log_p_frac = np.array([cls["steps"] * math.log(cls["perf"][tid][1]) for cls in classes for tid in TIER_ORDER])
    x0 = np.full(n_c * n_m, 1.0 / n_m)
    cons: list[dict[str, Any]] = [
        {"type": "ineq", "fun": lambda x: math.exp(float(log_p_frac @ x)) - target_reliability}
    ]
    for i in range(n_c):
        cons.append({"type": "eq", "fun": lambda x, ii=i: float(np.sum(x[ii * n_m : (ii + 1) * n_m])) - 1.0})
    t2 = time.perf_counter()
    res_nlp = minimize(
        lambda x: float(c_frac @ x),
        x0,
        method="SLSQP",
        bounds=[(0.0, 1.0)] * (n_c * n_m),
        constraints=cons,
        options={"ftol": 1e-10, "maxiter": 500},
    )
    nlp_ms = (time.perf_counter() - t2) * 1000.0
    nlp_sla = math.exp(float(log_p_frac @ res_nlp.x))

    return {
        "target_reliability": target_reliability,
        "lp_highs": {
            "cost_usd": lp_out["optimal_cost_usd"],
            "achieved_reliability": lp_out["achieved_reliability"],
            "solve_ms": round(lp_ms, 2),
        },
        "milp_integer": {
            "cost_usd": round(float(res_milp.fun), 2),
            "achieved_reliability": round(milp_sla, 4),
            "solve_ms": round(milp_ms, 2),
        },
        "nlp_slsqp": {
            "cost_usd": round(float(res_nlp.fun), 2),
            "achieved_reliability": round(nlp_sla, 4),
            "solve_ms": round(nlp_ms, 2),
        },
    }
