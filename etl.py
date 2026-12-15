"""Extract-Transform-Load: data/raw/movies.json -> movies.db (SQLite).

Usage:
    python etl.py                     # builds movies.db next to this file
    python etl.py --db other.db       # custom output path

Every cleaning decision is counted and written to data/cleaning_report.json
so the transformation is reproducible and auditable.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw" / "movies.json"
SCHEMA = ROOT / "sql" / "schema.sql"
DEFAULT_DB = ROOT / "movies.db"
REPORT = ROOT / "data" / "cleaning_report.json"

# The source file was compiled around 2010 and stores some old films with a
# two-digit year that was expanded into the wrong century ("2046" = 1946).
LATEST_PLAUSIBLE_YEAR = 2012

LOOKUPS = {
    "Distributor": "distributor",
    "Director": "director",
    "Major Genre": "genre",
    "Source": "source",
    "Creative Type": "creative_type",
}


def clean_text(value):
    if value is None:
        return None
    text = str(value).strip()  # numeric titles such as 1776 or 2012 become text
    return text or None


def positive_or_none(value):
    """0 is used in the source file to mean 'unknown', so map it to NULL."""
    if value is None:
        return None
    return int(value) if value > 0 else None


def parse_date(raw: str, stats: Counter):
    dt = datetime.strptime(raw.strip(), "%b %d %Y")
    if dt.year > LATEST_PLAUSIBLE_YEAR:
        dt = dt.replace(year=dt.year - 100)
        stats["release_year_century_fixed"] += 1
    return dt.date().isoformat(), dt.year


def transform(records: list[dict], stats: Counter) -> list[dict]:
    rows = []
    seen = set()
    for rec in records:
        stats["raw_rows"] += 1
        title = clean_text(rec.get("Title"))
        if title is None:
            stats["dropped_missing_title"] += 1
            continue
        if not isinstance(rec.get("Title"), str):
            stats["numeric_title_cast_to_text"] += 1
        try:
            release_date, year = parse_date(rec["Release Date"], stats)
        except (KeyError, TypeError, ValueError):
            stats["dropped_bad_date"] += 1
            continue
        key = (title.lower(), release_date)
        if key in seen:
            stats["dropped_duplicate"] += 1
            continue
        seen.add(key)

        us = positive_or_none(rec.get("US Gross"))
        world = positive_or_none(rec.get("Worldwide Gross"))
        if rec.get("US Gross") == 0 or rec.get("Worldwide Gross") == 0:
            stats["zero_gross_set_null"] += 1
        if us is not None and world is not None and world < us:
            # Worldwide gross must include US gross; trust US figure.
            world = None
            stats["world_lt_us_set_null"] += 1

        rating = rec.get("MPAA Rating")
        rt = rec.get("Rotten Tomatoes Rating")
        imdb = rec.get("IMDB Rating")

        rows.append({
            "title": title,
            "release_date": release_date,
            "release_year": year,
            "mpaa_code": clean_text(rating),
            "running_time_min": positive_or_none(rec.get("Running Time min")),
            "budget_usd": positive_or_none(rec.get("Production Budget")),
            "us_gross_usd": us,
            "world_gross_usd": world,
            "us_dvd_sales_usd": positive_or_none(rec.get("US DVD Sales")),
            "imdb_rating": float(imdb) if imdb is not None else None,
            "imdb_votes": rec.get("IMDB Votes"),
            "rt_rating": int(rt) if rt is not None else None,
            **{table: clean_text(rec.get(field)) for field, table in LOOKUPS.items()},
        })
    stats["loaded_rows"] = len(rows)
    return rows


def lookup_id(cur, table: str, name, cache: dict):
    if name is None:
        return None
    key = (table, name)
    if key not in cache:
        cur.execute(f"INSERT OR IGNORE INTO {table}(name) VALUES (?)", (name,))
        cur.execute(f"SELECT {table}_id FROM {table} WHERE name = ?", (name,))
        cache[key] = cur.fetchone()[0]
    return cache[key]


def load(rows: list[dict], db_path: Path) -> None:
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA.read_text())
    cur = con.cursor()
    cache: dict = {}
    with con:  # one transaction: all-or-nothing load
        for r in rows:
            ids = {f"{t}_id": lookup_id(cur, t, r[t], cache) for t in LOOKUPS.values()}
            cur.execute(
                """INSERT INTO movie (title, release_date, release_year, mpaa_code,
                       running_time_min, budget_usd, us_gross_usd, world_gross_usd,
                       us_dvd_sales_usd, imdb_rating, imdb_votes, rt_rating,
                       distributor_id, director_id, genre_id, source_id, creative_type_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (r["title"], r["release_date"], r["release_year"], r["mpaa_code"],
                 r["running_time_min"], r["budget_usd"], r["us_gross_usd"],
                 r["world_gross_usd"], r["us_dvd_sales_usd"], r["imdb_rating"],
                 r["imdb_votes"], r["rt_rating"], ids["distributor_id"],
                 ids["director_id"], ids["genre_id"], ids["source_id"],
                 ids["creative_type_id"]),
            )
        cur.execute("INSERT INTO movie_fts(movie_fts) VALUES ('rebuild')")
    con.execute("ANALYZE")  # give the query planner statistics
    con.close()


def build(db_path: Path = DEFAULT_DB, report_path: Path | None = REPORT) -> Counter:
    stats: Counter = Counter()
    records = json.loads(RAW.read_text(encoding="utf-8"))
    rows = transform(records, stats)
    if db_path.exists():
        db_path.unlink()
    load(rows, db_path)
    if report_path is not None:
        report_path.write_text(json.dumps(dict(stats), indent=2))
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    stats = build(args.db)
    print(f"Built {args.db}")
    for key, value in stats.items():
        print(f"  {key:30s} {value}")


if __name__ == "__main__":
    main()
