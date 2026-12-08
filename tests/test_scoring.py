from datetime import date
import pandas as pd
from mfl.scoring import (box_office_points, metacritic_points, letterboxd_points, award_points,
                         expected_band_points, next_bonus)
from mfl.config import load_scoring, load_league
from mfl.project import project_movie
from mfl import scenario as sc


def test_box_office():
    assert box_office_points(24.9e6)["box_office"] == 24
    assert box_office_points(25e6)["box_office"] == 35
    assert box_office_points(119.3e6, 1)["box_office"] == 199      # Hunger Games check vs Vulture
    assert box_office_points(132.2e6, 1)["box_office"] == 227
    assert box_office_points(450e6, 3)["box_office"] == 450 + 130 + 60
    assert next_bonus(132.2e6) == (150.0, 15) and next_bonus(250e6) is None


def test_metacritic():
    assert [metacritic_points(s) for s in (15, 39, 45, 59, 60, 79, 80, 90, None)] == [-10, -5, 0, 10, 20, 40, 70, 100, 0]


def test_letterboxd():
    assert letterboxd_points(3.96) == 100
    assert letterboxd_points(3.94) == 70
    assert letterboxd_points(0.5) == -10


def test_awards():
    assert award_points("oscar_nom", "Best Picture") == 50
    assert award_points("dga_nom", "anything") == 15
    assert award_points("sag_nom", "Stunt Ensemble") == 5
    assert award_points("gotham_nom", "Gotham Audience Award") == 10
    assert award_points("aarp_nom", "Best Documentary") == 5


def test_expected_band():
    b = load_scoring()["critics"]["bands"]
    assert abs(expected_band_points(85, 0.01, b, 1) - 70) < 1e-6
    assert 40 < expected_band_points(80, 2, b, 1) < 70


def test_config_loads_48_with_priors():
    _, ms = load_league()
    assert len(ms) == 48
    avg = next(m for m in ms if m.title == "Avengers: Doomsday")
    assert avg.priors["prior_gross_m"] == 900


def test_unreleased_projection_uses_prior():
    r = load_scoring()
    row = {"bo_eligible": True, "release": date(2026, 12, 18), "gross": None, "no1_weeks": 0, "awards": 0,
           "awards_expected": 0, "priors": {"prior_gross_m": 900, "prior_no1_weeks": 4}}
    out = project_movie(row, r, date(2026, 11, 24))
    assert out["proj_gross_m"] == 900 and out["proj_box_office"] == 900 + 130 + 80 and out["proj_no1_weeks"] == 4


# ---------------- scenarios ----------------
def _df():
    return pd.DataFrame([
        {"title": "Avengers: Doomsday", "owner": "Alfonso", "release": "2026-12-18", "bo_eligible": True,
         "proj_gross_m": 900, "proj_no1_weeks": 4, "no1_weeks": 0, "proj_box_office": 1110, "proj_critics": 35,
         "proj_audience": 70, "proj_awards": 0, "metascore": None, "meta_locked": None, "lb_locked": None},
        {"title": "Look Back", "owner": "DoozeyFranco", "release": "2027-01-15", "bo_eligible": True,
         "proj_gross_m": 3, "proj_no1_weeks": 0, "no1_weeks": 0, "proj_box_office": 3, "proj_critics": 0,
         "proj_audience": 0, "proj_awards": 0, "metascore": 76, "meta_locked": None, "lb_locked": None},
        {"title": "The Odyssey", "owner": "Lauti", "release": "2026-07-17", "bo_eligible": False,
         "proj_gross_m": 0, "proj_no1_weeks": 0, "no1_weeks": 0, "proj_box_office": 0, "proj_critics": 40,
         "proj_audience": 70, "proj_awards": 25, "metascore": 78, "meta_locked": None, "lb_locked": None},
    ])


def test_scenario_no_changes_matches_official():
    m = sc.apply_scenario(_df(), load_scoring())
    assert (m["delta"] == 0).all()


def test_scenario_box_office_and_scores_and_picks():
    r = load_scoring()
    m = sc.apply_scenario(
        _df(), r,
        bo_over={"Avengers: Doomsday": {"gross_m": 600, "weeks": None},
                 "The Odyssey": {"gross_m": 500, "weeks": 2}},             # not eligible -> ignored
        score_over={"Look Back": {"metascore": 90, "letterboxd": None},    # after MC lock -> 0
                    "The Odyssey": {"metascore": 85, "letterboxd": 4.2}},
        picks=[("oscar_nom", "Best Picture", "The Odyssey"), ("dga_nom", sc.ANY, "The Odyssey")])
    a = m.set_index("title")
    assert a.loc["Avengers: Doomsday", "scen_box_office"] == 600 + 130 + 80
    assert a.loc["Look Back", "scen_critics"] == 0
    assert a.loc["The Odyssey", "scen_box_office"] == 0
    assert a.loc["The Odyssey", "scen_critics"] == 70 and a.loc["The Odyssey", "scen_audience"] == 100
    assert a.loc["The Odyssey", "scen_awards"] == 25 + 50 + 15
    s = sc.owner_summary(m)
    assert set(s.columns) >= {"owner", "off_total", "scen_total", "delta", "scen_rank"}


def test_remaining_events_excludes_logged():
    r = load_scoring()
    res = pd.DataFrame({"event": ["gotham_nom", "aarp_nom"]})
    ev = sc.remaining_events(r, res)
    keys = [e["key"] for e in ev]
    assert "gotham_nom" not in keys and "oscar_win" in keys
    dga = next(e for e in ev if e["key"] == "dga_nom")
    assert dga["categories"] == [(sc.ANY, 15)]


def test_csv_roundtrip():
    picks = [("oscar_nom", "Best Picture", "The Odyssey")]
    bo = {"Avengers: Doomsday": {"gross_m": 750.0, "weeks": 3.0}}
    scores = {"Look Back": {"metascore": 80.0, "letterboxd": None}}
    d = sc.to_csv_rows(picks, bo, scores)
    p2, b2, s2 = sc.from_csv_rows(d, {"The Odyssey", "Avengers: Doomsday", "Look Back"})
    assert p2 == picks and b2 == bo and s2["Look Back"]["metascore"] == 80.0
