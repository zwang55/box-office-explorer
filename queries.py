"""Data-access layer. Every function takes an open sqlite3 connection and uses
parameterized SQL (never string formatting with user input)."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pandas as pd

DB_PATH = Path(__file__).resolve().parent / "movies.db"


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def connect_readonly(path: Path | str = DB_PATH) -> sqlite3.Connection:
    """Used by the Query lab: user-typed SQL cannot modify the database."""
    con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True,
                          check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def df(con, sql: str, params=()) -> pd.DataFrame:
    return pd.read_sql_query(sql, con, params=params)


# ---------------------------------------------------------------- lookups
def lookup_values(con, table: str) -> list[str]:
    allowed = {"genre", "distributor", "director", "source", "creative_type"}
    if table not in allowed:  # table names cannot be bound parameters
        raise ValueError(table)
    return [r[0] for r in con.execute(f"SELECT name FROM {table} ORDER BY name")]


def year_range(con) -> tuple[int, int]:
    return tuple(con.execute("SELECT MIN(release_year), MAX(release_year) FROM movie").fetchone())


def overview(con) -> dict:
    row = con.execute(
        """SELECT COUNT(*) AS movies,
                  COUNT(DISTINCT director_id) AS directors,
                  COUNT(DISTINCT distributor_id) AS distributors,
                  ROUND(AVG(imdb_rating), 2) AS avg_imdb,
                  SUM(world_gross_usd) AS total_world_gross
           FROM movie"""
    ).fetchone()
    return dict(row)


# ---------------------------------------------------------------- search
def search_movies(con, text: str = "", genres=(), years=(1900, 2030),
                  min_imdb: float = 0.0, mpaa=(), order_by: str = "world_gross_usd",
                  limit: int = 200) -> pd.DataFrame:
    # "(col IS NULL)" first puts missing values last on any SQLite version
    order_cols = {
        "world_gross_usd": "(v.world_gross_usd IS NULL), v.world_gross_usd DESC",
        "imdb_rating": "(v.imdb_rating IS NULL), v.imdb_rating DESC",
        "roi_multiple": "(v.roi_multiple IS NULL), v.roi_multiple DESC",
        "release_date": "v.release_date DESC",
        "title": "v.title ASC",
    }
    where = ["v.release_year BETWEEN ? AND ?", "COALESCE(v.imdb_rating, 0) >= ?"]
    params: list = [years[0], years[1], min_imdb]
    if text.strip():
        # FTS5 prefix query; quote each token so punctuation cannot break syntax
        tokens = [t.replace('"', '') for t in text.split() if t.replace('"', '')]
        if tokens:
            where.append("v.movie_id IN (SELECT rowid FROM movie_fts WHERE movie_fts MATCH ?)")
            params.append(" ".join(f'"{t}"*' for t in tokens))
    if genres:
        where.append(f"v.genre IN ({','.join('?' * len(genres))})")
        params.extend(genres)
    if mpaa:
        where.append(f"v.mpaa_code IN ({','.join('?' * len(mpaa))})")
        params.extend(mpaa)
    sql = f"""SELECT v.movie_id, v.title, v.release_year, v.genre, v.director, v.distributor,
                     v.mpaa_code, v.imdb_rating, v.rt_rating, v.budget_usd,
                     v.world_gross_usd, v.roi_multiple
              FROM v_movie v
              WHERE {' AND '.join(where)}
              ORDER BY {order_cols.get(order_by, order_cols['world_gross_usd'])}
              LIMIT ?"""
    params.append(limit)
    return df(con, sql, params)


# ---------------------------------------------------------------- aggregates
def genre_summary(con, years=(1900, 2030)) -> pd.DataFrame:
    return df(con, """
        SELECT g.name AS genre,
               COUNT(*)                         AS movies,
               ROUND(AVG(m.imdb_rating), 2)     AS avg_imdb,
               ROUND(AVG(m.rt_rating), 1)       AS avg_rt,
               ROUND(AVG(m.budget_usd) / 1e6, 1)       AS avg_budget_m,
               ROUND(AVG(m.world_gross_usd) / 1e6, 1)  AS avg_world_gross_m,
               ROUND(SUM(m.world_gross_usd) * 1.0 / SUM(m.budget_usd), 2) AS pooled_roi
        FROM movie m JOIN genre g ON g.genre_id = m.genre_id
        WHERE m.release_year BETWEEN ? AND ?
        GROUP BY g.name
        HAVING COUNT(*) >= 5
        ORDER BY movies DESC""", years)


def yearly_trend(con) -> pd.DataFrame:
    """Per-year totals with a running total and a 5-year moving average
    (window functions)."""
    return df(con, """
        WITH per_year AS (
            SELECT release_year AS year,
                   COUNT(*) AS movies,
                   SUM(world_gross_usd) / 1e9 AS world_gross_b,
                   AVG(imdb_rating) AS avg_imdb
            FROM movie
            WHERE release_year >= 1980
            GROUP BY release_year
            HAVING COUNT(*) >= 10)           -- drop sparse years (e.g. 2011: 2 films)
        SELECT year, movies,
               ROUND(world_gross_b, 2) AS world_gross_b,
               ROUND(SUM(world_gross_b) OVER (ORDER BY year), 2) AS running_total_b,
               ROUND(AVG(avg_imdb) OVER (ORDER BY year ROWS BETWEEN 4 PRECEDING AND CURRENT ROW), 2)
                   AS imdb_5yr_avg
        FROM per_year ORDER BY year""")


def top_n_per_genre(con, n: int = 3, metric: str = "roi") -> pd.DataFrame:
    """Top-N films inside each genre using RANK() OVER (PARTITION BY ...)."""
    expr = {
        "roi": "1.0 * m.world_gross_usd / m.budget_usd",
        "gross": "m.world_gross_usd",
        "imdb": "m.imdb_rating",
    }[metric]
    return df(con, f"""
        WITH ranked AS (
            SELECT g.name AS genre, m.title, m.release_year,
                   ROUND({expr}, 2) AS score,
                   RANK() OVER (PARTITION BY m.genre_id ORDER BY {expr} DESC) AS rnk
            FROM movie m JOIN genre g ON g.genre_id = m.genre_id
            WHERE {expr} IS NOT NULL
              AND (? <> 'roi' OR m.budget_usd >= 1000000)   -- ignore micro-budget outliers
              AND (? <> 'imdb' OR m.imdb_votes >= 10000)    -- require enough votes
        )
        SELECT genre, rnk AS rank, title, release_year, score
        FROM ranked WHERE rnk <= ? ORDER BY genre, rnk""", (metric, metric, n))


def director_leaderboard(con, min_films: int = 4) -> pd.DataFrame:
    return df(con, """
        SELECT d.name AS director,
               COUNT(*) AS films,
               ROUND(AVG(m.imdb_rating), 2) AS avg_imdb,
               ROUND(SUM(m.world_gross_usd) / 1e9, 2) AS total_world_gross_b,
               DENSE_RANK() OVER (ORDER BY SUM(m.world_gross_usd) DESC) AS gross_rank,
               DENSE_RANK() OVER (ORDER BY AVG(m.imdb_rating) DESC)     AS imdb_rank
        FROM movie m JOIN director d ON d.director_id = m.director_id
        GROUP BY d.director_id
        HAVING COUNT(*) >= ?
        ORDER BY total_world_gross_b DESC""", (min_films,))


def critics_vs_audience(con) -> pd.DataFrame:
    return df(con, """
        SELECT title, genre, imdb_rating, rt_rating, imdb_votes, world_gross_usd
        FROM v_movie
        WHERE imdb_rating IS NOT NULL AND rt_rating IS NOT NULL""")


def correlation_imdb_rt(con) -> float:
    """Pearson correlation computed in SQL (no window/stat functions needed)."""
    r = con.execute("""
        SELECT (COUNT(*) * SUM(x*y) - SUM(x) * SUM(y)) /
               (SQRT(COUNT(*) * SUM(x*x) - SUM(x)*SUM(x)) *
                SQRT(COUNT(*) * SUM(y*y) - SUM(y)*SUM(y)))
        FROM (SELECT imdb_rating AS x, rt_rating / 10.0 AS y FROM movie
              WHERE imdb_rating IS NOT NULL AND rt_rating IS NOT NULL)""").fetchone()[0]
    return round(r, 3)


# ---------------------------------------------------------------- watchlist CRUD
def watchlist(con) -> pd.DataFrame:
    return df(con, """
        SELECT w.watch_id, v.title, v.release_year, v.genre, w.status, w.my_rating,
               w.note, w.added_at, v.imdb_rating
        FROM watchlist w JOIN v_movie v ON v.movie_id = w.movie_id
        ORDER BY w.added_at DESC, w.watch_id DESC""")


def add_to_watchlist(con, movie_id: int, status: str = "to watch",
                     my_rating: int | None = None, note: str | None = None) -> None:
    with con:
        con.execute(
            "INSERT INTO watchlist(movie_id, status, my_rating, note) VALUES (?,?,?,?)",
            (movie_id, status, my_rating, note))


def update_watchlist(con, watch_id: int, status: str, my_rating: int | None,
                     note: str | None) -> None:
    with con:
        con.execute(
            "UPDATE watchlist SET status = ?, my_rating = ?, note = ? WHERE watch_id = ?",
            (status, my_rating, note, watch_id))


def delete_from_watchlist(con, watch_id: int) -> None:
    with con:
        con.execute("DELETE FROM watchlist WHERE watch_id = ?", (watch_id,))


# ---------------------------------------------------------------- query lab
LAB_QUERIES = {
    "Movies in a genre and year range": (
        "SELECT title, release_year FROM movie "
        "WHERE genre_id = (SELECT genre_id FROM genre WHERE name = 'Action') "
        "AND release_year BETWEEN 2000 AND 2005"),
    "All films by one director": (
        "SELECT title FROM movie "
        "WHERE director_id = (SELECT director_id FROM director WHERE name = 'Steven Spielberg')"),
    "Highly rated films (imdb >= 8.5)": (
        "SELECT title, imdb_rating FROM movie WHERE imdb_rating >= 8.5"),
    "Title search: LIKE vs full-text": (
        "SELECT title FROM movie WHERE title LIKE '%star%'"),
    "Title search with FTS5": (
        "SELECT rowid, title FROM movie_fts WHERE movie_fts MATCH 'star*'"),
}


def explain(con, sql: str) -> list[str]:
    return [r["detail"] for r in con.execute("EXPLAIN QUERY PLAN " + sql)]


def time_query(con, sql: str, repeat: int = 50) -> float:
    """Median wall time in milliseconds."""
    samples = []
    for _ in range(repeat):
        t0 = time.perf_counter()
        con.execute(sql).fetchall()
        samples.append((time.perf_counter() - t0) * 1000)
    samples.sort()
    return samples[len(samples) // 2]
