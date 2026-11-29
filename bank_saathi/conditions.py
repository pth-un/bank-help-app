"""A tiny condition language used in the KB: all / any / not / slot eq|ne|in|known."""
from __future__ import annotations

from typing import Any


def norm_value(v: Any) -> Any:
    """YAML turns bare yes/no into booleans. Map them back to strings."""
    if v is True:
        return "yes"
    if v is False:
        return "no"
    if isinstance(v, list):
        return [norm_value(x) for x in v]
    return v


def evaluate(cond: Any, ctx: dict) -> bool:
    if cond is None or cond is True or cond == "always":
        return True
    if cond is False:
        return False
    if not isinstance(cond, dict):
        raise ValueError(f"bad condition: {cond!r}")
    if "all" in cond:
        return all(evaluate(c, ctx) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, ctx) for c in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], ctx)
    slot = cond.get("slot")
    if slot is None:
        raise ValueError(f"condition has no slot: {cond!r}")
    val = ctx.get(slot)
    if "eq" in cond:
        return val == norm_value(cond["eq"])
    if "ne" in cond:
        return val is not None and val != norm_value(cond["ne"])
    if "in" in cond:
        return val in norm_value(cond["in"])
    if "known" in cond:
        return (val is not None) == bool(cond["known"])
    raise ValueError(f"unknown condition operator: {cond!r}")


def slots_in(cond: Any) -> set[str]:
    """All slot names mentioned by a condition (used by KB lint)."""
    out: set[str] = set()
    if isinstance(cond, dict):
        if "slot" in cond:
            out.add(cond["slot"])
        for key in ("all", "any"):
            for c in cond.get(key, []):
                out |= slots_in(c)
        if "not" in cond:
            out |= slots_in(cond["not"])
    return out
