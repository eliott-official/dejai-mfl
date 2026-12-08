"""Projections: turn today's numbers (and pre-release estimates) into expected final points."""
from __future__ import annotations
import math
from datetime import date
from .scoring import box_office_points, expected_band_points, metacritic_points, letterboxd_points


def _share(days, tau):
    return 1 - math.exp(-(max(days, 0) + 3) / tau)


def project_gross(current, release, today, end, lb, prior_m, p) -> tuple[float, str]:
    """Projected domestic gross by `end` (Oscars night) and the basis used.
    Run rate: exponential-decay model, share earned by day d = 1 - exp(-(d+3)/tau);
    better Letterboxd scores lengthen tau (better legs).
    Prior: pre-release estimate from config/priors.yaml, blended out over ~3 weeks after release."""
    prior = (prior_m or 0) * 1e6
    if release is None or release > today or not current:
        cur = current or 0
        return max(prior, cur), ("Prior" if prior > cur else ("Current" if cur else "None"))
    if today >= end:
        return current, "Final"
    tau = max(7, p["bo_tau_days"] + p["bo_tau_per_lb_star"] * ((lb or 3.0) - 3.0))
    days, days_end = (today - release).days, (end - release).days
    run = current / max(_share(days, tau), 0.05) * _share(days_end, tau)
    if prior:
        w = math.exp(-days / p.get("prior_weight_days", 10))
        return max(w * prior + (1 - w) * run, current), ("Blend" if w > 0.05 else "Run rate")
    return max(run, current), "Run rate"


def project_movie(row: dict, rules: dict, today: date) -> dict:
    p, crit, aud = rules["projection"], rules["critics"], rules["audience"]
    pri = row.get("priors", {})
    rel = row.get("release")

    end = date.fromisoformat(str(rules["box_office"].get("end_date", "2027-03-14")))
    if row.get("bo_eligible"):
        proj_gross, basis = project_gross(row.get("gross"), rel, today, end, row.get("letterboxd"),
                                          pri.get("prior_gross_m"), p)
    else:
        proj_gross, basis = 0, "Not eligible"
    no1 = max(row.get("no1_weeks", 0) or 0, pri.get("prior_no1_weeks", 0) or 0)
    bo = box_office_points(proj_gross, no1, rules)["box_office"] if row.get("bo_eligible") else 0

    crit_lock = date.fromisoformat(str(crit["lock_date"]))
    if row.get("meta_locked") is not None:
        mc = float(metacritic_points(row["meta_locked"], rules))
    elif rel and rel > crit_lock:
        mc = 0.0
    elif row.get("metascore") is not None:
        sd = max(p["meta_sd_min"], p["meta_sd_scale"] / math.sqrt(max(row.get("mc_reviews") or 1, 1)))
        mc = expected_band_points(row["metascore"], sd, crit["bands"], 1)
    elif pri.get("prior_metascore") is not None:
        mc = expected_band_points(pri["prior_metascore"], p["meta_sd_prior"], crit["bands"], 1)
    else:
        mc = 0.0

    aud_lock = date.fromisoformat(str(aud["lock_date"]))
    has_meta = row.get("metascore") is not None or pri.get("prior_metascore") is not None
    if row.get("lb_locked") is not None:
        lbp = float(letterboxd_points(row["lb_locked"], rules))
    elif (rel and rel > aud_lock) or (aud.get("requires_metascore") and not has_meta):
        lbp = 0.0
    elif row.get("letterboxd") is not None:
        mean = row["letterboxd"] + (p["lb_drift_unreleased"] if (not rel or rel > today) else 0)
        sd = max(p["lb_sd_min"], p["lb_sd_scale"] / math.sqrt(max(row.get("lb_ratings") or 1, 1)))
        lbp = expected_band_points(mean, sd, aud["bands"], 0.1)
    elif pri.get("prior_letterboxd") is not None:
        lbp = expected_band_points(pri["prior_letterboxd"], p["lb_sd_prior"], aud["bands"], 0.1)
    else:
        lbp = 0.0

    aw = row.get("awards", 0) + row.get("awards_expected", 0)
    return {"proj_basis": basis, "proj_gross_m": round(proj_gross / 1e6, 1),
            "proj_no1_weeks": int(no1) if row.get("bo_eligible") else 0,
            "proj_box_office": round(bo, 1), "proj_critics": round(mc, 1), "proj_audience": round(lbp, 1),
            "has_meta_source": bool(has_meta or row.get("meta_locked") is not None),
            "proj_awards": round(aw, 1), "proj_total": round(bo + mc + lbp + aw, 1)}
