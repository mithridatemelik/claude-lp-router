"""Dec 2026 token pricing & cache-aware cost accounting ($ per 1M tokens)."""
from __future__ import annotations

# Standard prompt-caching multipliers: cache_read = 0.10x input, cache_create = 1.25x input.
TIERS = {
    "haiku": {
        "id": "haiku",
        "name": "Claude Haiku 5.5",
        "in": 0.10,
        "out": 0.50,
        "cr": 0.01,
        "cc": 0.125,
    },
    "sonnet": {
        "id": "sonnet",
        "name": "Claude Sonnet 5.6",
        "in": 2.00,
        "out": 10.00,
        "cr": 0.20,
        "cc": 2.50,
    },
    "opus": {
        "id": "opus",
        "name": "Claude Opus 5.6",
        "in": 4.00,
        "out": 20.00,
        "cr": 0.40,
        "cc": 5.00,
    },
    "fable": {
        "id": "fable",
        "name": "Claude Fable 5.2",
        "in": 8.00,
        "out": 40.00,
        "cr": 0.80,
        "cc": 10.00,
    },
}

TIER_ORDER = ["haiku", "sonnet", "opus", "fable"]


def normalize_tier(model_name: str) -> str:
    m = (model_name or "").lower()
    if "haiku" in m:
        return "haiku"
    if "sonnet" in m:
        return "sonnet"
    if "fable" in m:
        return "fable"
    return "opus"


def token_cost_usd(tokens: dict[str, int | float], tier: str) -> float:
    r = TIERS[tier]
    return (
        float(tokens.get("in", 0.0)) * r["in"]
        + float(tokens.get("out", 0.0)) * r["out"]
        + float(tokens.get("cr", 0.0)) * r["cr"]
        + float(tokens.get("cc", 0.0)) * r["cc"]
    ) / 1e6
