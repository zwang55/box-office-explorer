"""Box Office Explorer - Streamlit front end for movies.db.

Run:  streamlit run app.py
"""
from __future__ import annotations

import sqlite3

import pandas as pd
import streamlit as st

import queries as q
from etl import DEFAULT_DB, build

st.set_page_config(page_title="Box Office Explorer", page_icon="🎬", layout="wide")


@st.cache_resource
def get_connection() -> sqlite3.Connection:
    if not DEFAULT_DB.exists():  # first run: build the database automatically
        build()
    return q.connect(DEFAULT_DB)


@st.cache_resource
def get_readonly_connection() -> sqlite3.Connection:
    get_connection()  # make sure the file exists
    return q.connect_readonly(DEFAULT_DB)


con = get_connection()
lo_year, hi_year = q.year_range(con)
genres_all = q.lookup_values(con, "genre")
MPAA = ["G", "PG", "PG-13", "R", "NC-17", "Not Rated", "Open"]

st.title("🎬 Box Office Explorer")
st.caption("SQLite + Streamlit · 3,200 films with budgets, grosses, IMDb and Rotten Tomatoes ratings")

page = st.sidebar.radio(
    "Page",
    ["Overview", "Search", "Genre analytics", "Rankings", "Watchlist", "Query lab"],
)


def money(x):
    return "—" if pd.isna(x) else f"${x / 1e6:,.1f}M"


# ------------------------------------------------------------------ Overview
if page == "Overview":
    o = q.overview(con)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Movies", f"{o['movies']:,}")
    c2.metric("Directors", f"{o['directors']:,}")
    c3.metric("Avg IMDb rating", o["avg_imdb"])
    c4.metric("Total worldwide gross", f"${o['total_world_gross'] / 1e9:,.0f}B")

    st.subheader("Worldwide gross per year (window functions)")
    trend = q.yearly_trend(con)
    chart_data = trend.assign(year=trend["year"].astype(str))  # avoid "1,980" axis labels
    a, b = st.columns(2)
    a.write("Worldwide gross that year ($B)")
    a.bar_chart(chart_data, x="year", y="world_gross_b")
    b.write("Running total since 1980 ($B)")
    b.line_chart(chart_data, x="year", y="running_total_b")
    st.caption("`running_total_b` = SUM(...) OVER (ORDER BY year); "
               "the 5-year IMDb average uses ROWS BETWEEN 4 PRECEDING AND CURRENT ROW.")
    st.dataframe(trend, hide_index=True, width="stretch")

# ------------------------------------------------------------------ Search
elif page == "Search":
    with st.form("search"):
        text = st.text_input("Title contains (full-text, prefix match)", placeholder="e.g. star war")
        a, b = st.columns(2)
        sel_genres = a.multiselect("Genre", genres_all)
        sel_mpaa = b.multiselect("MPAA rating", MPAA)
        years = st.slider("Release year", lo_year, hi_year, (1990, hi_year))
        a, b = st.columns(2)
        min_imdb = a.slider("Minimum IMDb rating", 0.0, 10.0, 0.0, 0.5)
        order = b.selectbox("Sort by", ["world_gross_usd", "imdb_rating", "roi_multiple",
                                        "release_date", "title"])
        st.form_submit_button("Search")
    res = q.search_movies(con, text, sel_genres, years, min_imdb, sel_mpaa, order)
    st.write(f"**{len(res)}** result(s) (max 200)")
    st.dataframe(res.drop(columns=["movie_id"]), hide_index=True, width="stretch",
                 column_config={
                     "budget_usd": st.column_config.NumberColumn("budget", format="$%d"),
                     "world_gross_usd": st.column_config.NumberColumn("world gross", format="$%d"),
                 })

    if not res.empty:
        st.subheader("Add a result to your watchlist")
        choice = st.selectbox(
            "Movie", res["movie_id"],
            format_func=lambda i: f"{res.loc[res.movie_id == i, 'title'].iat[0]} "
                                  f"({res.loc[res.movie_id == i, 'release_year'].iat[0]})")
        if st.button("➕ Add to watchlist"):
            try:
                q.add_to_watchlist(con, int(choice))
                st.success("Added.")
            except sqlite3.IntegrityError as exc:
                # UNIQUE(movie_id) constraint: the database enforces "no duplicates"
                st.warning(f"Not added - database constraint: {exc}")

# ------------------------------------------------------------------ Genre analytics
elif page == "Genre analytics":
    years = st.slider("Release year", lo_year, hi_year, (lo_year, hi_year))
    gs = q.genre_summary(con, years)
    st.subheader("GROUP BY genre")
    st.dataframe(gs, hide_index=True, width="stretch")
    a, b = st.columns(2)
    a.write("Average worldwide gross ($M)")
    a.bar_chart(gs, x="genre", y="avg_world_gross_m")
    b.write("Pooled ROI (total gross ÷ total budget)")
    b.bar_chart(gs, x="genre", y="pooled_roi")

    st.subheader("Critics vs. audience")
    cva = q.critics_vs_audience(con)
    st.scatter_chart(cva, x="rt_rating", y="imdb_rating", color="genre", height=420)
    st.write(f"Pearson correlation between IMDb and Rotten Tomatoes (computed in SQL): "
             f"**r = {q.correlation_imdb_rt(con)}** over {len(cva):,} films")

# ------------------------------------------------------------------ Rankings
elif page == "Rankings":
    st.subheader("Top films within each genre — RANK() OVER (PARTITION BY genre)")
    a, b = st.columns(2)
    metric = a.selectbox("Rank by", ["roi", "gross", "imdb"],
                         format_func={"roi": "ROI (gross ÷ budget, budget ≥ $1M)",
                                      "gross": "Worldwide gross",
                                      "imdb": "IMDb rating (≥ 10k votes)"}.get)
    n = b.number_input("Top N", 1, 10, 3)
    st.dataframe(q.top_n_per_genre(con, int(n), metric), hide_index=True, width="stretch")

    st.subheader("Director leaderboard — DENSE_RANK() on two metrics")
    k = st.slider("Minimum films per director", 2, 15, 4)
    st.dataframe(q.director_leaderboard(con, k), hide_index=True, width="stretch")

# ------------------------------------------------------------------ Watchlist (CRUD)
elif page == "Watchlist":
    st.subheader("My watchlist")
    wl = q.watchlist(con)
    if wl.empty:
        st.info("Your watchlist is empty. Add films from the Search page.")
    else:
        st.dataframe(wl.drop(columns=["watch_id"]), hide_index=True, width="stretch")
        st.subheader("Edit or remove an entry")
        wid = st.selectbox("Entry", wl["watch_id"],
                           format_func=lambda i: wl.loc[wl.watch_id == i, "title"].iat[0])
        row = wl[wl.watch_id == wid].iloc[0]
        statuses = ["to watch", "watching", "watched"]
        with st.form("edit"):
            status = st.selectbox("Status", statuses, index=statuses.index(row.status))
            rating = st.select_slider("My rating (1-5, 0 = none)", options=[0, 1, 2, 3, 4, 5],
                                      value=0 if pd.isna(row.my_rating) else int(row.my_rating))
            note = st.text_area("Note", value="" if pd.isna(row.note) else row.note)
            save, delete = st.columns(2)
            do_save = save.form_submit_button("💾 Save")
            do_delete = delete.form_submit_button("🗑️ Delete")
        if do_save:
            q.update_watchlist(con, int(wid), status, rating or None, note or None)
            st.rerun()
        if do_delete:
            q.delete_from_watchlist(con, int(wid))
            st.rerun()

    with st.expander("Try to break a constraint"):
        st.write("The schema has `CHECK (status IN (...))` and `CHECK (my_rating BETWEEN 1 AND 5)`. "
                 "The buttons below send invalid data directly to SQLite.")
        if not wl.empty:
            target = int(wl["watch_id"].iat[0])
            c1, c2 = st.columns(2)
            if c1.button("Set rating = 9"):
                try:
                    q.update_watchlist(con, target, "watched", 9, None)
                except sqlite3.IntegrityError as exc:
                    st.error(f"Rejected by SQLite: {exc}")
            if c2.button("Set status = 'abandoned'"):
                try:
                    q.update_watchlist(con, target, "abandoned", None, None)
                except sqlite3.IntegrityError as exc:
                    st.error(f"Rejected by SQLite: {exc}")

# ------------------------------------------------------------------ Query lab
elif page == "Query lab":
    st.subheader("EXPLAIN QUERY PLAN")
    ro = get_readonly_connection()
    name = st.selectbox("Example query", list(q.LAB_QUERIES))
    sql = st.text_area("SQL (read-only SELECT)", q.LAB_QUERIES[name], height=110)
    if not sql.lstrip().lower().startswith(("select", "with")):
        st.error("Only SELECT / WITH queries are allowed here.")
    else:
        try:
            plan = q.explain(ro, sql)
            st.code("\n".join(plan), language="text")
            st.write(f"Median time over 50 runs: **{q.time_query(ro, sql):.3f} ms**")
            st.dataframe(q.df(ro, sql + (" LIMIT 50" if "limit" not in sql.lower() else "")),
                         hide_index=True, width="stretch")
        except sqlite3.Error as exc:
            st.error(str(exc))
    st.caption("SEARCH ... USING INDEX means an index was used; SCAN means every row was read.")

    st.subheader("Index benchmark on a 100× scaled copy")
    from pathlib import Path
    bench = Path(__file__).resolve().parent / "results" / "benchmark.csv"
    if bench.exists():
        st.dataframe(pd.read_csv(bench)[["query", "rows", "no_index_ms", "indexed_ms", "speedup_x"]],
                     hide_index=True, width="stretch")
    else:
        st.info("Run `python benchmark.py` to generate results/benchmark.csv.")
