"""Daily job:  python -m mfl.update            (fetch + score + snapshot; auto-resolves on first run)
Re-match:      python -m mfl.update --resolve  (match titles to IMDb/Letterboxd/Metacritic -> data/resolved.csv)
Offline:       python -m mfl.update --offline  (re-score from cached data, no network)"""
from __future__ import annotations
import argparse
import json
import re
import time
from datetime import date, datetime, timezone
import pandas as pd
from . import fetch
from .config import DATA, load_league, load_scoring
from .scoring import box_office_points, metacritic_points, letterboxd_points, award_points
from .project import project_movie

norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s).lower())
_s = lambda v: v if isinstance(v, str) and v else None


def _read(name):
    p = DATA / name
    return pd.read_csv(p) if p.exists() and p.stat().st_size else pd.DataFrame()


def resolve(movies, year):
    rows = []
    for m in movies:
        o = fetch.omdb(imdb=m.imdb) if m.imdb else fetch.omdb(title=m.title, year=year)
        imdb = m.imdb or (o or {}).get("imdb")
        lb = fetch.letterboxd(m.letterboxd, strict=False) if m.letterboxd else \
            fetch.letterboxd(m.lb_slug, year, imdb=imdb)
        mc = fetch.metacritic(m.metacritic, strict=False) if m.metacritic else fetch.metacritic(m.mc_slug, year)
        r = {"title": m.title, "owner": m.owner, "imdb": imdb, "omdb_title": (o or {}).get("omdb_title"),
             "year": (o or {}).get("year"), "director": (o or {}).get("director"),
             "release": m.release or (o or {}).get("release"),
             "lb_slug": (lb or {}).get("lb_slug"), "lb_title": (lb or {}).get("lb_title"),
             "mc_slug": (mc or {}).get("mc_slug"), "mc_title": (mc or {}).get("mc_title"),
             "mc_year": (mc or {}).get("mc_year")}
        rows.append(r)
        print(f"{m.title[:34]:34} | {r['omdb_title']} ({r['year']}) {imdb} | LB: {r['lb_title']} | "
              f"MC: {r['mc_slug']} ({r['mc_year']})")
        time.sleep(0.5)
    pd.DataFrame(rows).to_csv(DATA / "resolved.csv", index=False)
    print("\nWrote data/resolved.csv")


def update_no1(rules, today, titles, offline):
    df = _read("no1_weekends.csv")
    done = set(df["weekend"]) if len(df) else set()
    start = date.fromisoformat(str(rules["box_office"]["window_start"]))
    if not offline:
        new = []
        for y, w in fetch.completed_weekends(start, today):
            key = f"{y}W{w:02d}"
            if key not in done:
                t = fetch.bom_weekend_no1(y, w)
                if t:
                    new.append({"weekend": key, "title": t})
                time.sleep(0.5)
        if new:
            df = pd.concat([df, pd.DataFrame(new)], ignore_index=True)
            df.to_csv(DATA / "no1_weekends.csv", index=False)
    counts = {}
    for t in (df["title"] if len(df) else []):
        for mine in titles:
            if norm(t) == norm(mine):
                counts[mine] = counts.get(mine, 0) + 1
    return counts


def awards_tally(titles):
    res, pred = _read("awards_results.csv"), _read("awards_predictions.csv")
    actual, expected, log = {t: 0 for t in titles}, {t: 0.0 for t in titles}, []
    lookup = {norm(t): t for t in titles}
    for _, r in res.iterrows():
        t = lookup.get(norm(r["movie"]))
        if not t:
            print(f"WARN awards_results: unknown movie '{r['movie']}'")
            continue
        pts = award_points(r["event"], r["category"])
        actual[t] += pts
        log.append({"movie": t, "event": r["event"], "category": r["category"], "points": pts})
    done_events = set(res["event"]) if len(res) else set()
    for _, r in pred.iterrows():
        t = lookup.get(norm(r["movie"]))
        if t and r["event"] not in done_events:
            expected[t] += float(r["probability"]) * award_points(r["event"], r["category"])
    pd.DataFrame(log, columns=["movie", "event", "category", "points"]).to_csv(DATA / "awards_log.csv", index=False)
    return actual, expected


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--resolve", action="store_true")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--today", help="override date (YYYY-MM-DD) for testing")
    a = ap.parse_args()

    cfg, movies = load_league()
    rules = load_scoring()
    yr = cfg["season_year"]
    today = date.fromisoformat(a.today) if a.today else date.today()
    if a.resolve:
        return resolve(movies, yr)

    resolved = _read("resolved.csv")
    if not a.offline and (not len(resolved) or set(m.title for m in movies) - set(resolved["title"])):
        print("resolved.csv missing or incomplete -> matching titles first")
        resolve(movies, yr)
        resolved = _read("resolved.csv")
    resolved = {r["title"]: r for _, r in resolved.iterrows()} if len(resolved) else {}
    prev = _read("latest.csv")
    prev = {r["title"]: r.to_dict() for _, r in prev.iterrows()} if len(prev) else {}
    lp = DATA / "locks.json"
    locks = json.loads(lp.read_text() or "{}") if lp.exists() else {}
    window = date.fromisoformat(str(rules["box_office"]["window_start"]))
    crit_lock = date.fromisoformat(str(rules["critics"]["lock_date"]))
    aud_lock = date.fromisoformat(str(rules["audience"]["lock_date"]))

    titles = [m.title for m in movies]
    no1 = update_no1(rules, today, titles, a.offline)
    aw_actual, aw_expected = awards_tally(titles)

    rows = []
    for m in movies:
        rv = resolved.get(m.title, {})
        old = prev.get(m.title, {})
        imdb = m.imdb or _s(rv.get("imdb"))
        rel = m.release or (date.fromisoformat(rv["release"]) if _s(rv.get("release")) else None)
        lb_slug = m.letterboxd or _s(rv.get("lb_slug"))
        mc_slug = m.metacritic or _s(rv.get("mc_slug"))

        row = {"title": m.title, "owner": m.owner, "imdb": imdb, "release": rel,
               "gross": old.get("gross"), "metascore": old.get("metascore"), "mc_reviews": old.get("mc_reviews"),
               "letterboxd": old.get("letterboxd"), "lb_ratings": old.get("lb_ratings")}
        if not a.offline:
            o = fetch.omdb(imdb=imdb) if imdb else None
            if o and rel is None:
                rel = row["release"] = o["release"]
            if imdb and rel and rel <= today:
                row["gross"] = fetch.bom_domestic(imdb) or row["gross"]
            mc = fetch.metacritic(mc_slug, strict=False) if mc_slug else fetch.metacritic(m.mc_slug, yr)
            if mc and mc["metascore"] is not None:
                row.update({k: mc[k] for k in ("metascore", "mc_reviews")})
            elif o and o.get("metascore_omdb") is not None:
                row["metascore"] = o["metascore_omdb"]
            lb = fetch.letterboxd(lb_slug, strict=False) if lb_slug else fetch.letterboxd(m.lb_slug, yr, imdb=imdb)
            if lb and lb["letterboxd"] is not None:
                row.update({k: lb[k] for k in ("letterboxd", "lb_ratings")})
            time.sleep(0.5)

        for k in ("gross", "metascore", "mc_reviews", "letterboxd", "lb_ratings"):
            if isinstance(row.get(k), float) and pd.isna(row[k]):
                row[k] = None
        released = bool(rel and rel <= today)
        row["released"] = released
        row["bo_eligible"] = rel is None or rel >= window
        row["no1_weeks"] = no1.get(m.title, 0)

        L = locks.setdefault(m.title, {})
        if today >= crit_lock and "meta" not in L:
            L["meta"] = row["metascore"] if (released and row["metascore"] is not None) else None
        if today >= aud_lock and "lb" not in L:
            ok = released and row["letterboxd"] is not None and \
                (not rules["audience"]["requires_metascore"] or L.get("meta") is not None or row["metascore"] is not None)
            L["lb"] = row["letterboxd"] if ok else None
        row["meta_locked"], row["lb_locked"] = L.get("meta"), L.get("lb")

        bo = box_office_points(row["gross"], row["no1_weeks"], rules) if row["bo_eligible"] else \
            {"bo_base": 0, "bo_bonus": 0, "bo_no1": 0, "box_office": 0}
        row.update(bo)
        row["critics"] = metacritic_points(row["meta_locked"], rules) if "meta" in L else 0
        row["audience"] = letterboxd_points(row["lb_locked"], rules) if "lb" in L else 0
        row["critics_if_today"] = metacritic_points(row["metascore"], rules) if released else 0
        row["audience_if_today"] = letterboxd_points(row["letterboxd"], rules) if released else 0
        row["awards"] = aw_actual[m.title]
        row["awards_expected"] = round(aw_expected[m.title], 1)
        row["total"] = row["box_office"] + row["critics"] + row["audience"] + row["awards"]
        row.update(project_movie({**row, "priors": m.priors}, rules, today))
        rows.append(row)

    df = pd.DataFrame(rows)
    df["as_of"] = today.isoformat()
    (DATA / "history").mkdir(exist_ok=True)
    df.to_csv(DATA / "latest.csv", index=False)
    df.to_csv(DATA / "history" / f"{today.isoformat()}.csv", index=False)
    lp.write_text(json.dumps(locks, indent=1, default=str))
    (DATA / "last_run.json").write_text(json.dumps({"as_of": today.isoformat(),
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}))
    print(df.groupby("owner")[["total", "proj_total"]].sum().sort_values("total", ascending=False))


if __name__ == "__main__":
    main()
