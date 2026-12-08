"""Streamlit dashboard:  streamlit run app.py"""
import json
from datetime import date
import pandas as pd
import plotly.express as px
import streamlit as st
from mfl.config import DATA, load_scoring, load_league
from mfl.scoring import next_bonus
from mfl import scenario as sc

st.set_page_config(page_title="dejai · Movies Fantasy League", page_icon="🎬", layout="wide")
CATS = ["box_office", "critics", "audience", "awards"]
PROJ = ["proj_box_office", "proj_critics", "proj_audience", "proj_awards"]
LABEL = dict(zip(CATS + PROJ, ["Box office", "Metacritic", "Letterboxd", "Awards"] * 2))

# Keep award-pick selections alive when their event isn't on screen (Streamlit drops hidden widget state).
for _k in list(st.session_state.keys()):
    if _k.startswith("pick::"):
        st.session_state[_k] = st.session_state[_k]

if not (DATA / "latest.csv").exists():
    st.title("🎬 dejai — Movies Fantasy League")
    st.info("No data yet. Run the daily-update workflow once (GitHub → Actions → daily-update → Run workflow).")
    st.stop()


@st.cache_data(ttl=600)
def load():
    df = pd.read_csv(DATA / "latest.csv")
    files = sorted((DATA / "history").glob("*.csv"))
    hist = pd.concat([pd.read_csv(p) for p in files], ignore_index=True) if files else df
    log = pd.read_csv(DATA / "awards_log.csv") if (DATA / "awards_log.csv").exists() else pd.DataFrame()
    res = pd.read_csv(DATA / "awards_results.csv") if (DATA / "awards_results.csv").exists() else pd.DataFrame()
    run = json.loads((DATA / "last_run.json").read_text()) if (DATA / "last_run.json").exists() else {}
    return df, hist, log, res, run


df, hist, log, results, run = load()
if "proj_no1_weeks" not in df:                       # data from before the What-if release
    df["proj_no1_weeks"] = df.get("no1_weeks", 0)
rules = load_scoring()
_, _movies = load_league()
PRIOR_META = {m.title for m in _movies if m.priors.get("prior_metascore") is not None}
TITLES = sorted(df["title"])
OWNER_OF = dict(zip(df["title"], df["owner"]))

st.title("🎬 dejai — Movies Fantasy League")
st.caption(f"Data as of {run.get('as_of', '?')} · refreshed {run.get('run_at', '?')} UTC · "
           "Metacritic locks 4 Jan 2027 · Letterboxd locks 1 Mar 2027 · Official scores: Vulture")
banner = st.container()   # filled at the end once the What-if inputs are known

own = df.groupby("owner")[CATS + ["total"] + PROJ + ["proj_total"]].sum().reset_index()
own = own.sort_values("total", ascending=False)
own["rank_now"] = own["total"].rank(ascending=False, method="min").astype(int)
own["rank_proj"] = own["proj_total"].rank(ascending=False, method="min").astype(int)

tab1, tab2, tab3, tab_w, tab4, tab5 = st.tabs(
    ["🏆 Standings", "👥 Teams", "🎞️ All movies", "🧪 What-if", "📈 Trends", "🗓️ Awards"])

with tab1:
    cols = st.columns(len(own))
    for c, (_, r) in zip(cols, own.iterrows()):
        c.metric(f"#{r.rank_now} {r.owner}", f"{r.total:,.0f} pts", f"{r.proj_total:,.0f} projected", delta_color="off")
    view = st.radio("Show", ["Banked so far", "Projected final"], horizontal=True)
    use = PROJ if view.startswith("Proj") else CATS
    sort_col = "proj_total" if use == PROJ else "total"
    long = own.melt(id_vars="owner", value_vars=use, var_name="cat", value_name="pts")
    long["Category"] = long["cat"].map(LABEL)
    fig = px.bar(long, x="pts", y="owner", color="Category", orientation="h",
                 category_orders={"owner": list(own.sort_values(sort_col, ascending=False)["owner"])})
    fig.update_layout(height=380, yaxis_title=None, xaxis_title="Points", legend_title=None)
    st.plotly_chart(fig, width="stretch")
    st.dataframe(own[["rank_now", "owner"] + CATS + ["total", "rank_proj", "proj_total"]]
                 .rename(columns={**LABEL, "total": "Banked", "proj_total": "Projected",
                                  "rank_now": "Rank", "rank_proj": "Proj rank"}),
                 hide_index=True, width="stretch")

# Column order for every movie table (Teams + All movies tabs)
SHOW = {
    "title": "Movie",
    "release": "Release",
    "bo_eligible": "BO eligible",
    "gross": "Domestic gross",
    "no1_weeks": "Weeks at #1",
    "box_office": "BO pts (current)",
    "awards": "Awards pts (current)",
    "total": "Banked pts",
    "metascore": "Metascore",
    "letterboxd": "Letterboxd",
    "proj_gross_m": "Proj. gross $M",
    "proj_box_office": "BO pts (projected)",
    "proj_awards": "Awards pts (projected)",
    "critics_if_today": "MC pts if locked now",
    "audience_if_today": "LB pts if locked now",
    "proj_total": "Total projected pts",
}
HELP = {
    "BO eligible": "US release on or after 2 Oct 2026, so the movie can earn box-office points",
    "Banked pts": "Points already earned (box office + awards; Metacritic locks 4 Jan, Letterboxd 1 Mar)",
    "Proj. gross $M": "Projected domestic gross by 14 Mar 2027. Unreleased films use the pre-release estimate in "
                      "config/priors.yaml; after release it blends into the actual run rate over ~3 weeks",
    "BO pts (projected)": "Box-office points at the projected gross (incl. expected weeks at #1)",
    "Awards pts (projected)": "Awards banked + probability-weighted predictions",
    "MC pts if locked now": "Metacritic points if today's Metascore were the final one",
    "LB pts if locked now": "Letterboxd points if today's average were the final one",
    "Total projected pts": "Projected BO + expected Metacritic + expected Letterboxd + projected awards",
}


def table(d):
    d = d[list(SHOW)].rename(columns=SHOW).sort_values("Total projected pts", ascending=False)
    d["Release"] = pd.to_datetime(d["Release"], errors="coerce").dt.date
    d["BO eligible"] = d["BO eligible"].astype(bool)
    pmax = float(df.proj_total.max() or 1)
    cfg = {
        "Movie": st.column_config.TextColumn(pinned=True),
        "Release": st.column_config.DateColumn(format="D MMM YYYY"),
        "BO eligible": st.column_config.CheckboxColumn(help=HELP["BO eligible"]),
        "Domestic gross": st.column_config.NumberColumn(format="dollar"),
        "Weeks at #1": st.column_config.NumberColumn(format="%d"),
        "Metascore": st.column_config.NumberColumn(format="%d"),
        "Letterboxd": st.column_config.NumberColumn(format="%.2f ★"),
    }
    for col in ["BO pts (current)", "Awards pts (current)", "Banked pts", "BO pts (projected)",
                "Awards pts (projected)", "MC pts if locked now", "LB pts if locked now"]:
        cfg[col] = st.column_config.NumberColumn(format="%.0f", help=HELP.get(col))
    cfg["Proj. gross $M"] = st.column_config.NumberColumn(format="$%.1fM", help=HELP["Proj. gross $M"])
    cfg["Total projected pts"] = st.column_config.ProgressColumn(min_value=0, max_value=pmax, format="%.0f",
                                                                 help=HELP["Total projected pts"])
    st.dataframe(d, hide_index=True, width="stretch", column_config=cfg, height=min(38 * len(d) + 40, 900))


with tab2:
    who = st.selectbox("Owner", own["owner"])
    t = df[df.owner == who]
    a, b, c = st.columns(3)
    a.metric("Banked", f"{t.total.sum():,.0f}")
    b.metric("Projected", f"{t.proj_total.sum():,.0f}")
    c.metric("Movies released", f"{int(t.released.sum())}/8")
    table(t)
    if len(log):
        st.subheader("Awards points")
        st.dataframe(log[log.movie.isin(t.title)], hide_index=True, width="stretch")

with tab3:
    f = st.multiselect("Filter owners", own["owner"], default=list(own["owner"]))
    table(df[df.owner.isin(f)].assign(title=lambda x: x.title + " · " + x.owner))

# =============================== WHAT-IF ===============================
WHATIF_KEYS = ("ed_bo", "ed_sc", "ov_bo", "ov_sc")


def _reset_scenario():
    for k in list(st.session_state.keys()):
        if k.startswith("pick::") or k in WHATIF_KEYS:
            del st.session_state[k]


def _fmt_movie(t):
    return f"{t} · {OWNER_OF.get(t, '')}"


with tab_w:
    st.subheader("🧪 What-if")
    st.caption("Play with outcomes and see how the projected standings move. Your changes are **personal**: they "
               "stay in this browser tab, reset when you close it, and never change the official numbers. "
               "Use **Download** to keep a scenario or send it to the group, and **Load** to bring one back.")

    t1, t2, t3 = st.columns([1, 1, 3])
    t1.button("↺ Reset all", on_click=_reset_scenario, width="stretch")
    dl_slot = t2.empty()
    up = t3.file_uploader("Load a scenario (.csv)", type="csv", label_visibility="collapsed")
    if up is not None:
        up_id = getattr(up, "file_id", None) or f"{up.name}-{up.size}"
        if st.session_state.get("_scen_upload_id") != up_id:
            p, b, s = sc.from_csv_rows(pd.read_csv(up), set(TITLES))
            _reset_scenario()
            st.session_state["ov_bo"], st.session_state["ov_sc"] = b, s
            grouped = {}
            for e, c_, m in p:
                grouped.setdefault(f"pick::{e}::{c_}", []).append(m)
            st.session_state.update(grouped)
            st.session_state["_scen_upload_id"] = up_id
            st.rerun()

    results_slot = st.container()
    st.divider()
    w1, w2, w3 = st.tabs(["🏅 Award picks", "💰 Box office", "⭐ Metacritic & Letterboxd"])

    # ---------- 1) awards not given yet ----------
    with w1:
        events = sc.remaining_events(rules, results)
        ev_by_key = {e["key"]: e for e in events}

        def n_picks(ev_key):
            return sum(len(v or []) for k, v in st.session_state.items() if k.startswith(f"pick::{ev_key}::"))

        if not events:
            st.info("Every award event has results logged.")
        else:
            ev_key = st.selectbox(
                "Award event (only events with no results logged yet)", [e["key"] for e in events],
                format_func=lambda k: (f"{ev_by_key[k]['name']} · "
                                       f"{ev_by_key[k]['date'].strftime('%d %b %Y') if ev_by_key[k]['date'] else 'date TBA'}"),
                key="whatif_event")
            done_ev = [ev_by_key[k]["name"] for k in ev_by_key if n_picks(k)]
            if done_ev:
                st.caption("✅ Picks made in: " + ", ".join(done_ev))
            st.caption("Pick the movies you think will be nominated / win. Each pick adds that category's points.")
            ev = ev_by_key[ev_key]
            cc = st.columns(2)
            for i, (cat, pts) in enumerate(ev["categories"]):
                cc[i % 2].multiselect(f"{cat} · {pts} pts", TITLES, key=f"pick::{ev_key}::{cat}",
                                      format_func=_fmt_movie, placeholder="Pick movies…")

    picks = []
    for k, v in st.session_state.items():
        if k.startswith("pick::") and v:
            _, e, c_ = k.split("::", 2)
            if e in ev_by_key:
                picks += [(e, c_, m) for m in v]
    with w1:
        if picks:
            pp = sc.award_pick_points(rules, picks)
            pp["owner"] = pp["movie"].map(OWNER_OF)
            st.markdown(f"**Your picks across all events: {len(pp)} · +{pp.points.sum():,.0f} pts**")
            st.dataframe(pp[["event_name", "category", "movie", "owner", "points"]].rename(columns={
                "event_name": "Event", "category": "Category", "movie": "Movie", "owner": "Owner", "points": "Pts"}),
                hide_index=True, width="stretch")

    # ---------- 2) box office tester ----------
    with w2:
        st.caption("Enter a **final domestic gross** (and optionally weeks at #1) for any box-office-eligible movie. "
                   "Leave blank to keep the official projection.")
        ov_bo = st.session_state.get("ov_bo", {})
        e = df[df.bo_eligible.astype(bool)].sort_values("title")
        bo_base = pd.DataFrame({
            "Movie": e["title"].values,
            "Owner": e["owner"].values,
            "Release": pd.to_datetime(e["release"], errors="coerce").dt.date.values,
            "Current gross $M": (e["gross"].fillna(0) / 1e6).round(1).values,
            "Official proj. $M": e["proj_gross_m"].values,
            "Official wks #1": e["proj_no1_weeks"].fillna(0).astype(int).values,
            "Official BO pts": e["proj_box_office"].values,
            "Your final gross $M": pd.Series([ov_bo.get(x, {}).get("gross_m") for x in e["title"]], dtype=float).values,
            "Your wks #1": pd.Series([ov_bo.get(x, {}).get("weeks") for x in e["title"]], dtype=float).values,
        })
        bo_ed = st.data_editor(
            bo_base, key="ed_bo", hide_index=True, width="stretch", height=min(38 * len(bo_base) + 40, 700),
            disabled=[c for c in bo_base.columns if not c.startswith("Your")],
            column_config={
                "Movie": st.column_config.TextColumn(pinned=True),
                "Release": st.column_config.DateColumn(format="D MMM YYYY"),
                "Current gross $M": st.column_config.NumberColumn(format="$%.1fM"),
                "Official proj. $M": st.column_config.NumberColumn(format="$%.1fM"),
                "Official BO pts": st.column_config.NumberColumn(format="%.0f"),
                "Your final gross $M": st.column_config.NumberColumn(min_value=0, max_value=3000, step=0.1,
                                                                     format="$%.1fM", help="Final domestic gross by 14 Mar"),
                "Your wks #1": st.column_config.NumberColumn(min_value=0, max_value=20, step=1, format="%d",
                                                             help="Total weekends at #1 (blank = official)"),
            })
        bo_over = {r["Movie"]: {"gross_m": sc._num(r["Your final gross $M"]), "weeks": sc._num(r["Your wks #1"])}
                   for _, r in bo_ed.iterrows()
                   if sc._num(r["Your final gross $M"]) is not None or sc._num(r["Your wks #1"]) is not None}

    # ---------- 3) Metacritic / Letterboxd tester ----------
    with w3:
        st.caption("Enter a Metascore and/or Letterboxd average to see the points. Movies with no score yet are "
                   "listed first. Leave blank to keep the official projection. Reminder: Metacritic counts only "
                   "for films released by 4 Jan; Letterboxd only for films released by 1 Mar *with* a Metascore.")
        ov_sc = st.session_state.get("ov_sc", {})
        s_ = df.assign(_has=df["metascore"].notna() & df["letterboxd"].notna()).sort_values(["_has", "title"])
        sc_base = pd.DataFrame({
            "Movie": s_["title"].values,
            "Owner": s_["owner"].values,
            "Release": pd.to_datetime(s_["release"], errors="coerce").dt.date.values,
            "Metascore now": s_["metascore"].values,
            "Letterboxd now": s_["letterboxd"].values,
            "Official MC pts": s_["proj_critics"].values,
            "Official LB pts": s_["proj_audience"].values,
            "Your Metascore": pd.Series([ov_sc.get(x, {}).get("metascore") for x in s_["title"]], dtype=float).values,
            "Your Letterboxd": pd.Series([ov_sc.get(x, {}).get("letterboxd") for x in s_["title"]], dtype=float).values,
        })
        sc_ed = st.data_editor(
            sc_base, key="ed_sc", hide_index=True, width="stretch", height=min(38 * len(sc_base) + 40, 700),
            disabled=[c for c in sc_base.columns if not c.startswith("Your")],
            column_config={
                "Movie": st.column_config.TextColumn(pinned=True),
                "Release": st.column_config.DateColumn(format="D MMM YYYY"),
                "Metascore now": st.column_config.NumberColumn(format="%d"),
                "Letterboxd now": st.column_config.NumberColumn(format="%.2f ★"),
                "Official MC pts": st.column_config.NumberColumn(format="%.0f", help="Expected (probability-weighted)"),
                "Official LB pts": st.column_config.NumberColumn(format="%.0f", help="Expected (probability-weighted)"),
                "Your Metascore": st.column_config.NumberColumn(min_value=0, max_value=100, step=1, format="%d"),
                "Your Letterboxd": st.column_config.NumberColumn(min_value=0.5, max_value=5.0, step=0.01, format="%.2f ★"),
            })
        score_over = {r["Movie"]: {"metascore": sc._num(r["Your Metascore"]), "letterboxd": sc._num(r["Your Letterboxd"])}
                      for _, r in sc_ed.iterrows()
                      if sc._num(r["Your Metascore"]) is not None or sc._num(r["Your Letterboxd"]) is not None}

    # ---------- results ----------
    movies_s = sc.apply_scenario(df, rules, bo_over, score_over, picks, PRIOR_META)
    summ = sc.owner_summary(movies_s)
    n_changes = len(picks) + len(bo_over) + len(score_over)
    changed = movies_s[(movies_s["delta"] != 0) | (movies_s["changes"] != "")].sort_values("delta", ascending=False)

    with w2:
        bo_rows = movies_s[movies_s.title.isin(bo_over)]
        if len(bo_rows):
            r2 = bo_rows[["title", "owner", "scen_gross_m", "off_box_office", "scen_box_office"]].copy()
            r2["Δ"] = r2["scen_box_office"] - r2["off_box_office"]
            r2["Next bonus"] = [
                (lambda nb: f"${nb[0]:,.0f}M (+{nb[1]})" if nb else "All cleared")(next_bonus((g or 0) * 1e6, rules))
                for g in r2["scen_gross_m"]]
            st.markdown("**Your box-office results**")
            st.dataframe(r2.rename(columns={"title": "Movie", "owner": "Owner", "scen_gross_m": "Your gross $M",
                                            "off_box_office": "Official BO pts", "scen_box_office": "Your BO pts"}),
                         hide_index=True, width="stretch",
                         column_config={"Your gross $M": st.column_config.NumberColumn(format="$%.1fM"),
                                        "Official BO pts": st.column_config.NumberColumn(format="%.0f"),
                                        "Your BO pts": st.column_config.NumberColumn(format="%.0f"),
                                        "Δ": st.column_config.NumberColumn(format="%+.0f")})
    with w3:
        s_rows = movies_s[movies_s.title.isin(score_over)]
        if len(s_rows):
            r3 = s_rows[["title", "owner", "off_critics", "scen_critics", "off_audience", "scen_audience", "changes"]]
            st.markdown("**Your score results**")
            st.dataframe(r3.rename(columns={"title": "Movie", "owner": "Owner", "off_critics": "Official MC pts",
                                            "scen_critics": "Your MC pts", "off_audience": "Official LB pts",
                                            "scen_audience": "Your LB pts", "changes": "Notes"}),
                         hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(format="%.0f") for c in
                                        ["Official MC pts", "Your MC pts", "Official LB pts", "Your LB pts"]})

    dl_slot.download_button("⬇ Download", sc.to_csv_rows(picks, bo_over, score_over).to_csv(index=False).encode(),
                            file_name="dejai-scenario.csv", mime="text/csv", width="stretch",
                            disabled=n_changes == 0)

    with results_slot:
        if n_changes == 0:
            st.info("No changes yet — pick award winners, enter a final gross, or try a Metascore below.")
        else:
            st.markdown(f"#### Scenario projected standings · {n_changes} change(s)")
            mc = st.columns(len(summ))
            for col, (_, r) in zip(mc, summ.iterrows()):
                move = "" if r.rank_move == 0 else (f" ▲{r.rank_move}" if r.rank_move > 0 else f" ▼{-r.rank_move}")
                col.metric(f"#{r.scen_rank} {r.owner}{move}", f"{r.scen_total:,.0f}",
                           f"{r.delta:+,.0f} vs official", delta_color="normal" if r.delta else "off")
            long_s = summ.melt(id_vars="owner", value_vars=["off_total", "scen_total"], var_name="which", value_name="pts")
            long_s["which"] = long_s["which"].map({"off_total": "Official projection", "scen_total": "Your scenario"})
            fig_s = px.bar(long_s, x="pts", y="owner", color="which", barmode="group", orientation="h",
                           category_orders={"owner": list(summ["owner"])},
                           color_discrete_map={"Official projection": "#B0B7C3", "Your scenario": "#E4572E"})
            fig_s.update_layout(height=360, yaxis_title=None, xaxis_title="Projected points", legend_title=None)
            st.plotly_chart(fig_s, width="stretch")
            st.markdown("**Movies affected**")
            st.dataframe(changed[["title", "owner", "off_total", "scen_total", "delta", "changes"]].rename(columns={
                "title": "Movie", "owner": "Owner", "off_total": "Official proj.", "scen_total": "Scenario proj.",
                "delta": "Δ", "changes": "What changed"}), hide_index=True, width="stretch",
                column_config={"Official proj.": st.column_config.NumberColumn(format="%.0f"),
                               "Scenario proj.": st.column_config.NumberColumn(format="%.0f"),
                               "Δ": st.column_config.NumberColumn(format="%+.0f")})

# Banner on every tab while a scenario is active
with banner:
    if n_changes:
        with st.container(border=True):
            st.markdown(f"🧪 **What-if scenario active** · {n_changes} change(s) · the tables below still show the "
                        "**official** numbers. Scenario projected totals:")
            line = "  ·  ".join(f"**{r.owner}** {r.scen_total:,.0f} ({r.delta:+,.0f})" for _, r in summ.iterrows())
            st.markdown(line)
            st.button("↺ Clear scenario", on_click=_reset_scenario, key="reset_banner")

with tab4:
    metric = st.radio("Metric", ["total", "proj_total"], format_func=lambda m: "Banked" if m == "total" else "Projected",
                      horizontal=True)
    h = hist.groupby(["as_of", "owner"])[metric].sum().reset_index()
    st.plotly_chart(px.line(h, x="as_of", y=metric, color="owner", markers=True)
                    .update_layout(xaxis_title=None, yaxis_title="Points"), width="stretch")
    mv = st.selectbox("Movie", TITLES)
    hm = hist[hist.title == mv][["as_of", "metascore", "letterboxd", "gross"]]
    c1, c2, c3 = st.columns(3)
    c1.plotly_chart(px.line(hm, x="as_of", y="metascore", title="Metascore"), width="stretch")
    c2.plotly_chart(px.line(hm, x="as_of", y="letterboxd", title="Letterboxd"), width="stretch")
    c3.plotly_chart(px.line(hm, x="as_of", y="gross", title="Domestic gross"), width="stretch")

with tab5:
    cal = pd.DataFrame([{"Event": v["name"], "Date": v["date"], "key": k} for k, v in rules["awards"].items()])
    cal["Date"] = pd.to_datetime(cal["Date"])
    up_ = cal[(cal.Date.isna()) | (cal.Date.dt.date >= date.today())].sort_values("Date")
    c1, c2 = st.columns(2)
    c1.subheader("Upcoming")
    c1.dataframe(up_[["Date", "Event", "key"]], hide_index=True, width="stretch")
    c2.subheader("Points scored")
    if len(log):
        c2.dataframe(log.merge(df[["title", "owner"]], left_on="movie", right_on="title").drop(columns="title"),
                     hide_index=True, width="stretch")
    else:
        c2.info("No awards logged yet.")
