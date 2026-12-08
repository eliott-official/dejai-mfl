"""Data fetchers. Each fails soft (returns None) so one broken source never kills the daily run.
Sources: OMDb (release, Metascore fallback), Box Office Mojo (domestic gross, weekend No. 1),
Metacritic (Metascore + review count), Letterboxd (average + count, found via IMDb ID)."""
from __future__ import annotations
try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass
import json
import os
import re
import time
from datetime import date, datetime, timedelta
import requests
from bs4 import BeautifulSoup

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}
OMDB_KEY = os.getenv("OMDB_API_KEY")
OK_YEARS = {2025, 2026, 2027}
_session = requests.Session()
_session.headers.update(UA)


def _get(url, **kw):
    for attempt in range(3):
        try:
            r = _session.get(url, timeout=20, **kw)
            if r.status_code == 200:
                return r
            if r.status_code == 404:
                return None
        except requests.RequestException:
            pass
        time.sleep(2 * (attempt + 1))
    return None


def _ld_json(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    for s in soup.find_all("script", type="application/ld+json"):
        txt = re.sub(r"/\*.*?\*/", "", s.string or "", flags=re.S).strip()
        try:
            d = json.loads(txt)
            out.extend(d if isinstance(d, list) else [d])
        except json.JSONDecodeError:
            continue
    return out


def _year_from(text):
    m = re.search(r"\((\d{4})\)", text or "")
    return int(m.group(1)) if m else None


def _tries(slug, year, strict):
    if not strict or not year:
        return [slug]
    return [slug, f"{slug}-{year}", f"{slug}-{year - 1}"]


# ---------- OMDb ----------
def omdb(title=None, imdb=None, year=None) -> dict | None:
    if not OMDB_KEY:
        return None
    params = {"apikey": OMDB_KEY, "type": "movie"}
    if imdb:
        params["i"] = imdb
    else:
        params["t"] = title
        if year:
            params["y"] = year
    r = _get("https://www.omdbapi.com/", params=params)
    if not r or r.json().get("Response") != "True":
        return None if (imdb or not year) else omdb(title=title)
    d = r.json()
    try:
        rel = datetime.strptime(d.get("Released", ""), "%d %b %Y").date()
    except ValueError:
        rel = None
    ms = d.get("Metascore")
    return {"imdb": d["imdbID"], "omdb_title": d.get("Title"), "year": d.get("Year"), "release": rel,
            "metascore_omdb": int(ms) if ms and ms.isdigit() else None, "director": d.get("Director")}


# ---------- Box Office Mojo ----------
def bom_domestic(imdb: str) -> float | None:
    r = _get(f"https://www.boxofficemojo.com/title/{imdb}/")
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    table = soup.select_one("div.mojo-performance-summary-table")
    if not table:
        return None
    for sec in table.find_all("div", recursive=False):
        if sec.get_text(" ", strip=True).startswith("Domestic"):
            m = sec.select_one("span.money")
            if m:
                return float(re.sub(r"[^\d.]", "", m.text))
    return None


def bom_weekend_no1(year: int, week: int) -> str | None:
    r = _get(f"https://www.boxofficemojo.com/weekend/{year}W{week:02d}/")
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    for tr in soup.select("table tr"):
        tds = tr.find_all("td")
        if tds and tds[0].get_text(strip=True) == "1":
            a = tr.select_one("a[href*='/release/']")
            return a.get_text(strip=True) if a else None
    return None


def completed_weekends(start: date, today: date) -> list[tuple[int, int]]:
    d = start + timedelta(days=(4 - start.weekday()) % 7)
    out = []
    while d + timedelta(days=2) < today:
        y, w, _ = d.isocalendar()
        out.append((y, w))
        d += timedelta(days=7)
    return out


# ---------- Metacritic ----------
def _mc_page(slug):
    r = _get(f"https://www.metacritic.com/movie/{slug}/")
    if not r:
        return None
    out = {"mc_slug": slug, "mc_title": None, "mc_year": None, "metascore": None, "mc_reviews": 0}
    for d in _ld_json(r.text):
        if d.get("@type") != "Movie" and "aggregateRating" not in d:
            continue
        yr = str(d.get("datePublished", ""))[:4]
        ar = d.get("aggregateRating") or {}
        out.update(mc_title=d.get("name"), mc_year=int(yr) if yr.isdigit() else None)
        if ar.get("ratingValue") is not None:
            out.update(metascore=int(float(ar["ratingValue"])),
                       mc_reviews=int(ar.get("reviewCount") or ar.get("ratingCount") or 0))
        break
    return out


def metacritic(slug, year=None, strict=True) -> dict | None:
    for s in _tries(slug, year, strict):
        d = _mc_page(s)
        if d and (not strict or d["mc_year"] is None or d["mc_year"] in OK_YEARS):
            return d
    return None


# ---------- Letterboxd ----------
def _lb_parse(r):
    soup = BeautifulSoup(r.text, "html.parser")
    og = soup.find("meta", property="og:title")
    title = og["content"] if og and og.get("content") else ""
    slug = r.url.rstrip("/").split("/film/")[-1] if "/film/" in r.url else None
    out = {"lb_slug": slug, "lb_title": title, "lb_year": _year_from(title), "letterboxd": None, "lb_ratings": 0}
    for d in _ld_json(r.text):
        ar = d.get("aggregateRating") or {}
        if ar.get("ratingValue"):
            out.update(letterboxd=float(ar["ratingValue"]), lb_ratings=int(ar.get("ratingCount") or 0))
            break
    return out


def letterboxd(slug=None, year=None, imdb=None, strict=True) -> dict | None:
    """Best route: letterboxd.com/imdb/<tt>/ redirects to the exact film."""
    if imdb:
        r = _get(f"https://letterboxd.com/imdb/{imdb}/")
        if r and "/film/" in r.url:
            return _lb_parse(r)
    if not slug:
        return None
    for s in _tries(slug, year, strict):
        r = _get(f"https://letterboxd.com/film/{s}/")
        if not r:
            continue
        d = _lb_parse(r)
        if not strict or d["lb_year"] is None or d["lb_year"] in OK_YEARS:
            return d
    return None
