"""Load league, scoring and pre-release priors."""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG, DATA = ROOT / "config", ROOT / "data"


def slugify(title: str) -> str:
    s = title.lower().replace("&", "and")
    s = re.sub(r"[^a-z0-9\s-]", "", s)
    return re.sub(r"[\s-]+", "-", s).strip("-")


@dataclass
class Movie:
    title: str
    owner: str
    imdb: str | None = None
    letterboxd: str | None = None
    metacritic: str | None = None
    release: date | None = None
    priors: dict = field(default_factory=dict)

    @property
    def lb_slug(self) -> str:
        return self.letterboxd or slugify(self.title)

    @property
    def mc_slug(self) -> str:
        return self.metacritic or slugify(self.title)


def load_scoring() -> dict:
    return yaml.safe_load((CONFIG / "scoring.yaml").read_text(encoding="utf-8"))


def load_priors() -> dict:
    p = CONFIG / "priors.yaml"
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None
    return {str(k): {f"prior_{kk}": vv for kk, vv in (v or {}).items()} for k, v in (raw or {}).items()}


def load_league() -> tuple[dict, list[Movie]]:
    cfg = yaml.safe_load((CONFIG / "league.yaml").read_text(encoding="utf-8"))
    pri = load_priors()
    movies = []
    for owner, items in cfg["owners"].items():
        for it in items:
            if isinstance(it, str):
                it = {"title": it}
            priors = {**pri.get(str(it["title"]), {}),
                      **{k: v for k, v in it.items() if k.startswith("prior_")}}
            rel = it.get("release")
            movies.append(Movie(title=str(it["title"]), owner=owner, imdb=it.get("imdb"),
                                letterboxd=it.get("letterboxd"), metacritic=it.get("metacritic"),
                                release=date.fromisoformat(str(rel)) if rel else None, priors=priors))
    return cfg, movies
