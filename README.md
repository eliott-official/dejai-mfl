# dejai · Vulture Movies Fantasy League dashboard

Shadow-scores all 48 movies in the **dejai** mini-league every day, with category breakdowns
and projected final points. Vulture's official leaderboard is still the source of truth.

## How it fits together
```
GitHub Actions (daily 13:00 UTC) ─► mfl/update.py ─► data/latest.csv + data/history/<date>.csv ─► app.py (Streamlit)
        │                              │
        │          fetch.py: OMDb · Box Office Mojo · Metacritic · Letterboxd
        │          scoring.py: rules from config/scoring.yaml
        │          project.py: projections
        └─ you: data/awards_results.csv, data/awards_predictions.csv, config/league.yaml
```

## Setup (~30 min)
1. `pip install -r requirements.txt`
2. Get a free OMDb key at omdbapi.com → `export OMDB_API_KEY=...`
3. `python -m mfl.update --resolve` → open **data/resolved.csv** and check every match.
   Generic titles (Obsession, Ink, Primetime, Artificial, Digger, Madden, Musk…) WILL mismatch.
   Fix them in `config/league.yaml` with `imdb:`, `letterboxd:`, `metacritic:`, `release:`.
4. `python -m mfl.update` then `streamlit run app.py`
5. Deploy: push to a GitHub repo → add `OMDB_API_KEY` under Settings › Secrets › Actions →
   connect the repo at share.streamlit.io (free). The workflow commits fresh data daily.

## Your weekly chores
| When | Do |
|---|---|
| After each awards announcement | Add rows to `data/awards_results.csv`: `event,category,movie,note` (event keys are in `config/scoring.yaml`, e.g. `oscar_nom,Best Picture,The Odyssey,`). One row per nomination/win. |
| Whenever you have a view | Add `data/awards_predictions.csv`: `event,category,movie,probability`. These are ignored once that event has results logged. |
| Before a film opens | Optionally set `prior_gross_m`, `prior_metascore`, `prior_letterboxd`, `prior_no1_weeks` in league.yaml. |
| 4 Jan & 1 Mar 2027 | Check `data/locks.json` – it freezes Metacritic/Letterboxd on the first run on/after the lock date. Edit it by hand if the job missed the day. |

## Scoring notes / assumptions
- Box office: floor($M) + cumulative threshold bonuses + 20/week at No. 1 (Box Office Mojo weekend chart; matched by title, so check `data/no1_weekends.csv`). Only films released on/after 2 Oct 2026.
- Letterboxd: the average is rounded half-up to 1 decimal (as displayed) before banding – `audience.display_decimals`.
- Rules text says Letterboxd points also need a Metascore (`audience.requires_metascore`) – flip to false if Vulture clarifies.
- Projections: box office uses an exponential-decay run model (legs lengthen with Letterboxd score);
  Metacritic/Letterboxd use probability-weighted band points around today's score, with uncertainty shrinking as reviews/ratings accumulate.
  All knobs are in `scoring.yaml › projection`.

## Fragility
Box Office Mojo, Metacritic and Letterboxd have no public API; these are light scrapers (~100 requests/day) that
fail soft (keep yesterday's value). If a column stops updating, a site probably changed its HTML – fix the matching function in `fetch.py`.
Respect each site's terms of use.

`pytest` checks the scoring rules.
