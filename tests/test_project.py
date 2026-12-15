"""Run with:  python -m pytest -q"""
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import queries as q  # noqa: E402
from etl import build  # noqa: E402


@pytest.fixture(scope="module")
def con(tmp_path_factory):
    db = tmp_path_factory.mktemp("db") / "test.db"
    stats = build(db, report_path=None)
    con = q.connect(db)
    yield con, stats
    con.close()


def test_etl_counts(con):
    c, stats = con
    assert stats["raw_rows"] == 3201
    assert stats["dropped_missing_title"] == 1
    assert c.execute("SELECT COUNT(*) FROM movie").fetchone()[0] == stats["loaded_rows"] == 3200


def test_century_fix(con):
    c, _ = con
    assert c.execute("SELECT MAX(release_year) FROM movie").fetchone()[0] <= 2012
    year = c.execute("SELECT release_year FROM movie WHERE title = 'The Birth of a Nation'").fetchone()[0]
    assert year == 1915


def test_numeric_titles_are_text(con):
    c, _ = con
    assert c.execute("SELECT typeof(title) FROM movie WHERE title = '1776'").fetchone()[0] == "text"


def test_zero_means_null(con):
    c, _ = con
    assert c.execute("SELECT COUNT(*) FROM movie WHERE us_gross_usd = 0 OR budget_usd = 0").fetchone()[0] == 0


def test_foreign_keys_hold(con):
    c, _ = con
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []


def test_check_constraint_rejects_bad_rating(con):
    c, _ = con
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("UPDATE movie SET imdb_rating = 11 WHERE movie_id = 1")


def test_world_gross_ge_us_gross(con):
    c, _ = con
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("UPDATE movie SET us_gross_usd = 10, world_gross_usd = 5 WHERE movie_id = 1")


def test_watchlist_crud_and_constraints(con):
    c, _ = con
    q.add_to_watchlist(c, 1, note="first")
    with pytest.raises(sqlite3.IntegrityError):       # UNIQUE(movie_id)
        q.add_to_watchlist(c, 1)
    with pytest.raises(sqlite3.IntegrityError):       # FK to movie
        q.add_to_watchlist(c, 999999)
    wid = int(q.watchlist(c)["watch_id"].iat[0])
    with pytest.raises(sqlite3.IntegrityError):       # CHECK status
        q.update_watchlist(c, wid, "abandoned", None, None)
    with pytest.raises(sqlite3.IntegrityError):       # CHECK rating
        q.update_watchlist(c, wid, "watched", 9, None)
    q.update_watchlist(c, wid, "watched", 5, "great")
    assert q.watchlist(c)["my_rating"].iat[0] == 5
    q.delete_from_watchlist(c, wid)
    assert q.watchlist(c).empty


def test_fts_search(con):
    c, _ = con
    res = q.search_movies(c, "star war", years=(1900, 2030))
    assert any(t.startswith("Star Wars") for t in res["title"])
    # punctuation in user input must not raise
    q.search_movies(c, 'star" OR', years=(1900, 2030))


def test_search_filters(con):
    c, _ = con
    res = q.search_movies(c, genres=["Horror"], years=(2000, 2005), min_imdb=6)
    assert not res.empty
    assert set(res["genre"]) == {"Horror"}
    assert res["release_year"].between(2000, 2005).all()
    assert (res["imdb_rating"] >= 6).all()


def test_window_function_queries(con):
    c, _ = con
    top = q.top_n_per_genre(c, 3, "gross")
    assert top.groupby("genre")["rank"].max().le(3).all()
    trend = q.yearly_trend(c)
    assert trend["running_total_b"].is_monotonic_increasing
    assert not q.director_leaderboard(c, 4).empty


def test_correlation_matches_pandas(con):
    c, _ = con
    d = q.critics_vs_audience(c)
    assert q.correlation_imdb_rt(c) == pytest.approx(d["imdb_rating"].corr(d["rt_rating"]), abs=1e-3)


def test_indexes_used(con):
    c, _ = con
    plan = " ".join(q.explain(c, "SELECT title FROM movie WHERE director_id = 3"))
    assert "USING INDEX idx_movie_director" in plan


def test_readonly_connection(con, tmp_path):
    c, _ = con
    path = c.execute("PRAGMA database_list").fetchone()[2]
    ro = q.connect_readonly(path)
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("DELETE FROM movie")
