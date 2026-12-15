"""Index benchmark.

The real table has only ~3,200 rows, where every query takes well under a
millisecond with or without indexes. To make the effect of indexing visible,
this script builds a scaled copy (each movie replicated N times, default 100
-> ~320,000 rows), then times each workload query with no secondary indexes
and again with the project's indexes.

Usage:
    python benchmark.py               # scale 100, writes results/benchmark.csv
    python benchmark.py --scale 20
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import tempfile
from pathlib import Path

from etl import DEFAULT_DB, build
from queries import explain, time_query

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results" / "benchmark.csv"

INDEXES = [
    "CREATE INDEX idx_movie_year        ON movie(release_year)",
    "CREATE INDEX idx_movie_genre_year  ON movie(genre_id, release_year)",
    "CREATE INDEX idx_movie_director    ON movie(director_id)",
    "CREATE INDEX idx_movie_imdb        ON movie(imdb_rating)",
]

WORKLOAD = {
    "genre + year range": (
        "SELECT COUNT(*) FROM movie WHERE genre_id = 1 AND release_year BETWEEN 2000 AND 2005"),
    "by director": (
        "SELECT COUNT(*) FROM movie WHERE director_id = 7"),
    "imdb >= 8.5": (
        "SELECT COUNT(*) FROM movie WHERE imdb_rating >= 8.5"),
    "single year": (
        "SELECT COUNT(*) FROM movie WHERE release_year = 1999"),
    "title LIKE '%star%' (index cannot help)": (
        "SELECT COUNT(*) FROM movie WHERE title LIKE '%star%'"),
}


def make_scaled_copy(src: Path, dst: Path, scale: int) -> int:
    con = sqlite3.connect(dst)
    con.execute(f"ATTACH DATABASE '{src}' AS src")
    con.execute("CREATE TABLE movie AS SELECT * FROM src.movie WHERE 0")
    with con:
        for i in range(scale):
            con.execute(
                "INSERT INTO movie SELECT movie_id + ? * 100000, title || ' #' || ?, "
                "release_date, release_year, mpaa_code, running_time_min, budget_usd, "
                "us_gross_usd, world_gross_usd, us_dvd_sales_usd, imdb_rating, imdb_votes, "
                "rt_rating, distributor_id, director_id, genre_id, source_id, creative_type_id "
                "FROM src.movie", (i, i))
    con.execute("DETACH DATABASE src")
    n = con.execute("SELECT COUNT(*) FROM movie").fetchone()[0]
    con.close()
    return n


def run(scale: int) -> list[dict]:
    if not DEFAULT_DB.exists():
        build()
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "scaled.db"
        rows = make_scaled_copy(DEFAULT_DB, db, scale)
        con = sqlite3.connect(db)
        con.row_factory = sqlite3.Row
        results = []
        before = {name: (time_query(con, sql, 15), explain(con, sql)) for name, sql in WORKLOAD.items()}
        for ddl in INDEXES:
            con.execute(ddl)
        con.execute("ANALYZE")
        for name, sql in WORKLOAD.items():
            t_after = time_query(con, sql, 15)
            t_before, plan_before = before[name]
            results.append({
                "query": name,
                "rows": rows,
                "no_index_ms": round(t_before, 3),
                "indexed_ms": round(t_after, 3),
                "speedup_x": round(t_before / t_after, 1) if t_after else None,
                "plan_no_index": " | ".join(plan_before),
                "plan_indexed": " | ".join(explain(con, sql)),
            })
        con.close()
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scale", type=int, default=100)
    args = parser.parse_args()
    results = run(args.scale)
    OUT.parent.mkdir(exist_ok=True)
    with OUT.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    print(f"{results[0]['rows']:,} rows")
    for r in results:
        print(f"{r['query']:42s} {r['no_index_ms']:9.3f} ms -> {r['indexed_ms']:8.3f} ms "
              f"({r['speedup_x']}x)\n    before: {r['plan_no_index']}\n    after:  {r['plan_indexed']}")
    print(f"Saved {OUT}")


if __name__ == "__main__":
    main()
