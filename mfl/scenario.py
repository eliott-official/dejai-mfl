"""What-if scenarios: personal overrides layered on top of the official projection.
Pure functions (no Streamlit) so they can be unit-tested. Nothing here writes to disk."""
from __future__ import annotations
from datetime import date
import pandas as pd
from .scoring import box_office_points, metacritic_points, letterboxd_points

ANY = "Any category"
OTHER = "Other category"


def _num(v):
    """float or None (handles NaN / blanks / strings)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def _date(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    try:
        return pd.to_datetime(v).date()
    except (ValueError, TypeError):
        return None


def remaining_events(rules: dict, results: pd.DataFrame) -> list[dict]:
    """Awards events with no results logged yet, each with its scoring categories.
    -> [{key, name, date, categories: [(category, points), ...]}], sorted by date (TBA last)."""
    done = set(results["event"]) if len(results) else set()
    out = []
    for key, ev in rules["awards"].items():
        if key in done:
            continue
        cats = []
        if "any" in ev:
            cats.append((ANY, int(ev["any"])))
        for pts, names in sorted((ev.get("tiers") or {}).items(), key=lambda kv: -int(kv[0])):
            cats += [(c, int(pts)) for c in names]
        if "other" in ev:
            cats.append((OTHER, int(ev["other"])))
        out.append({"key": key, "name": ev["name"], "date": _date(ev.get("date")), "categories": cats})
    return sorted(out, key=lambda e: (e["date"] is None, e["date"] or date.max))


def award_pick_points(rules: dict, picks: list[tuple[str, str, str]]) -> pd.DataFrame:
    """picks = [(event_key, category, movie)] -> rows with points."""
    rows = []
    for ev_key, cat, movie in picks:
        ev = rules["awards"].get(ev_key)
        if not ev:
            continue
        if cat == ANY:
            pts = ev.get("any", 0)
        elif cat == OTHER:
            pts = ev.get("other", 0)
        else:
            pts = next((int(p) for p, names in (ev.get("tiers") or {}).items() if cat in names), 0)
        rows.append({"event": ev_key, "event_name": ev["name"], "category": cat, "movie": movie, "points": int(pts)})
    return pd.DataFrame(rows, columns=["event", "event_name", "category", "movie", "points"])


def apply_scenario(df: pd.DataFrame, rules: dict, bo_over: dict | None = None, score_over: dict | None = None,
                   picks: list[tuple[str, str, str]] | None = None, prior_meta_titles: set | None = None) -> pd.DataFrame:
    """Per-movie official vs scenario projected points.
    bo_over    = {title: {"gross_m": float|None, "weeks": int|None}}   (blank = keep official)
    score_over = {title: {"metascore": float|None, "letterboxd": float|None}}
    picks      = [(event_key, category, title)]"""
    bo_over, score_over, picks = bo_over or {}, score_over or {}, picks or []
    prior_meta_titles = prior_meta_titles or set()
    crit_lock = _date(rules["critics"]["lock_date"])
    aud_lock = _date(rules["audience"]["lock_date"])
    need_meta = rules["audience"].get("requires_metascore", True)
    aw = award_pick_points(rules, picks).groupby("movie")["points"].sum().to_dict() if picks else {}

    out = []
    for _, r in df.iterrows():
        t = r["title"]
        rel = _date(r.get("release"))
        notes = []
        # ---- box office ----
        bo_off = _num(r.get("proj_box_office")) or 0.0
        bo_new = bo_off
        o = bo_over.get(t, {})
        g_in, w_in = _num(o.get("gross_m")), _num(o.get("weeks"))
        proj_w = _num(r.get("proj_no1_weeks"))
        if proj_w is None:
            proj_w = _num(r.get("no1_weeks")) or 0
        scen_gross_m = None
        if bool(r.get("bo_eligible")) and (g_in is not None or w_in is not None):
            scen_gross_m = g_in if g_in is not None else (_num(r.get("proj_gross_m")) or 0)
            weeks = w_in if w_in is not None else proj_w
            bo_new = float(box_office_points(scen_gross_m * 1e6, int(weeks), rules)["box_office"])
            notes.append("box office")
        # ---- critics ----
        mc_off = _num(r.get("proj_critics")) or 0.0
        mc_new = mc_off
        s = score_over.get(t, {})
        m_in, l_in = _num(s.get("metascore")), _num(s.get("letterboxd"))
        if m_in is not None:
            if _num(r.get("meta_locked")) is not None:
                notes.append("Metascore already locked")
            elif rel and crit_lock and rel > crit_lock:
                mc_new = 0.0
                notes.append("releases after Metacritic lock")
            else:
                mc_new = float(metacritic_points(m_in, rules))
                notes.append("Metascore")
        # ---- audience ----
        lb_off = _num(r.get("proj_audience")) or 0.0
        lb_new = lb_off
        if l_in is not None:
            has_meta = (_num(r.get("metascore")) is not None or m_in is not None or t in prior_meta_titles
                        or _num(r.get("meta_locked")) is not None)
            if _num(r.get("lb_locked")) is not None:
                notes.append("Letterboxd already locked")
            elif rel and aud_lock and rel > aud_lock:
                lb_new = 0.0
                notes.append("releases after Letterboxd lock")
            elif need_meta and not has_meta:
                lb_new = 0.0
                notes.append("Letterboxd needs a Metascore to score")
            else:
                lb_new = float(letterboxd_points(l_in, rules))
                notes.append("Letterboxd")
        # ---- awards ----
        aw_off = _num(r.get("proj_awards")) or 0.0
        aw_add = float(aw.get(t, 0))
        if aw_add:
            notes.append(f"+{aw_add:.0f} award picks")
        off_total = bo_off + mc_off + lb_off + aw_off
        new_total = bo_new + mc_new + lb_new + aw_off + aw_add
        out.append({"title": t, "owner": r["owner"],
                    "off_box_office": bo_off, "scen_box_office": bo_new, "scen_gross_m": scen_gross_m,
                    "off_critics": mc_off, "scen_critics": mc_new,
                    "off_audience": lb_off, "scen_audience": lb_new,
                    "off_awards": aw_off, "scen_awards": aw_off + aw_add,
                    "off_total": round(off_total, 1), "scen_total": round(new_total, 1),
                    "delta": round(new_total - off_total, 1), "changes": ", ".join(notes)})
    return pd.DataFrame(out)


def owner_summary(movies: pd.DataFrame) -> pd.DataFrame:
    s = movies.groupby("owner")[["off_total", "scen_total"]].sum().reset_index()
    s["delta"] = s["scen_total"] - s["off_total"]
    s["off_rank"] = s["off_total"].rank(ascending=False, method="min").astype(int)
    s["scen_rank"] = s["scen_total"].rank(ascending=False, method="min").astype(int)
    s["rank_move"] = s["off_rank"] - s["scen_rank"]
    return s.sort_values("scen_total", ascending=False).reset_index(drop=True)


def to_csv_rows(picks, bo_over, score_over) -> pd.DataFrame:
    """Scenario -> one flat CSV (download/upload format)."""
    rows = [{"type": "award", "movie": m, "event": e, "category": c} for e, c, m in picks]
    rows += [{"type": "box_office", "movie": t, "gross_m": v.get("gross_m"), "weeks_at_no1": v.get("weeks")}
             for t, v in bo_over.items()]
    rows += [{"type": "scores", "movie": t, "metascore": v.get("metascore"), "letterboxd": v.get("letterboxd")}
             for t, v in score_over.items()]
    return pd.DataFrame(rows, columns=["type", "movie", "event", "category", "gross_m", "weeks_at_no1",
                                       "metascore", "letterboxd"])


def from_csv_rows(d: pd.DataFrame, titles: set) -> tuple[list, dict, dict]:
    picks, bo, sc = [], {}, {}
    for _, r in d.iterrows():
        t = str(r.get("movie", ""))
        if t not in titles:
            continue
        kind = str(r.get("type", "")).strip()
        if kind == "award":
            picks.append((str(r["event"]), str(r["category"]), t))
        elif kind == "box_office":
            bo[t] = {"gross_m": _num(r.get("gross_m")), "weeks": _num(r.get("weeks_at_no1"))}
        elif kind == "scores":
            sc[t] = {"metascore": _num(r.get("metascore")), "letterboxd": _num(r.get("letterboxd"))}
    return picks, bo, sc
