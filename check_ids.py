"""Prints what each Letterboxd + Metacritic URL actually points to, so you can spot wrong films.
Run from the project folder:  python check_ids.py"""
import re, time, requests
try:
    import truststore; truststore.inject_into_ssl()
except ImportError:
    pass
import pandas as pd
from mfl.config import load_league

H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"}
res = pd.read_csv("data/resolved.csv").set_index("title")


def page_title(url):
    try:
        r = requests.get(url, headers=H, timeout=15)
        if r.status_code != 200:
            return f"HTTP {r.status_code}"
        m = re.search(r'<meta property="og:title" content="([^"]+)"', r.text) or re.search(r"<title>(.*?)</title>", r.text, re.S)
        return m.group(1).strip()[:60] if m else "?"
    except Exception as e:
        return f"ERR {type(e).__name__}"


_, movies = load_league()
print(f"{'MOVIE':38} | {'LETTERBOXD PAGE':42} | METACRITIC PAGE")
for m in movies:
    lb = m.letterboxd or (res.loc[m.title, "lb_slug"] if m.title in res.index and isinstance(res.loc[m.title, "lb_slug"], str) else m.lb_slug)
    print(f"{m.title[:38]:38} | {page_title(f'https://letterboxd.com/film/{lb}/')[:42]:42} | "
          f"{page_title(f'https://www.metacritic.com/movie/{m.mc_slug}/')}")
    time.sleep(0.5)
