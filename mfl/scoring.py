"""Pure scoring functions – no I/O, fully unit-tested."""
from __future__ import annotations
import math
from functools import lru_cache
from .config import load_scoring


def box_office_points(gross_usd: float | None, weeks_at_no1: int = 0, rules=None) -> dict:
    c = (rules or load_scoring())["box_office"]
    g = (gross_usd or 0) / 1e6
    base = math.floor(g) * c["per_million"]
    bonus = sum(p for thr, p in c["bonuses"].items() if g >= float(thr))
    no1 = int(weeks_at_no1 or 0) * c["per_week_at_no1"]
    return {"bo_base": base, "bo_bonus": bonus, "bo_no1": no1, "box_office": base + bonus + no1}


def next_bonus(gross_usd: float | None, rules=None) -> tuple[float, int] | None:
    """(threshold $M, bonus points) of the next box-office bonus, or None if all cleared."""
    c = (rules or load_scoring())["box_office"]
    g = (gross_usd or 0) / 1e6
    for thr, p in sorted((float(t), p) for t, p in c["bonuses"].items()):
        if g < thr:
            return thr, p
    return None


def band_points(value, bands) -> int:
    if value is None:
        return 0
    for lo, pts in bands:
        if value >= lo:
            return pts
    return bands[-1][1]


def metacritic_points(score, rules=None):
    return band_points(score, (rules or load_scoring())["critics"]["bands"])


def round_half_up(x: float, d: int) -> float:
    m = 10 ** d
    return math.floor(x * m + 0.5) / m


def letterboxd_points(avg, rules=None):
    r = (rules or load_scoring())["audience"]
    if avg is None:
        return 0
    return band_points(round_half_up(avg, r["display_decimals"]), r["bands"])


def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def expected_band_points(mean, sd, bands, step) -> float:
    """E[points] when the final value ~ Normal(mean, sd), discretised to `step`."""
    if mean is None:
        return 0.0
    if sd <= 0:
        return float(band_points(mean, bands))
    ev, upper = 0.0, math.inf
    for lo, pts in bands:  # sorted high -> low
        lo_edge = lo - step / 2
        hi = 1.0 if upper == math.inf else _phi((upper - mean) / sd)
        ev += (hi - _phi((lo_edge - mean) / sd)) * pts
        upper = lo_edge
    ev += _phi((upper - mean) / sd) * bands[-1][1]
    return ev


@lru_cache(maxsize=1)
def _awards():
    return load_scoring()["awards"]


def award_points(event: str, category: str) -> int:
    ev = _awards().get(event)
    if ev is None:
        raise KeyError(f"Unknown event '{event}'. Valid: {sorted(_awards())}")
    if "any" in ev:
        return ev["any"]
    norm = lambda s: str(s).lower().replace(",", "").replace("’", "'").strip()
    for pts, cats in (ev.get("tiers") or {}).items():
        if norm(category) in {norm(c) for c in cats}:
            return int(pts)
    if "other" in ev:
        return ev["other"]
    raise KeyError(f"Category '{category}' doesn't score for {ev['name']}")
