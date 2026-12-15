# 🎬 Box Office Explorer

**Final project, Advanced Database System Design, Fall 2026 (Kent State University)**
Author: Zixu Wang

Box Office Explorer is a small data application built with **SQLite and Streamlit**. It loads
3,200 films (budget, US and worldwide gross, DVD sales, MPAA rating, genre, director,
distributor, IMDb and Rotten Tomatoes ratings) into a normalized SQLite database, then serves an
interactive dashboard for searching, analysing and ranking them. It also includes a
watchlist with full CRUD and an "EXPLAIN QUERY PLAN" lab.

It brings together the course topics: SQL, SQL from Python, database constraints, schema design,
indexes and query plans, window functions, and Streamlit dashboards.

![Overview page](docs/screenshots/overview.png)

---

## Quick start

Requires Python 3.9 or newer.

```bash
git clone <this repository>
cd box-office-explorer

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python etl.py                      # builds movies.db from data/raw/movies.json (≈1 s)
streamlit run app.py               # opens http://localhost:8501
```

`app.py` builds `movies.db` on its own the first time it runs if the file is missing, so
`python etl.py` is optional.

Optional:

```bash
python -m pytest -q                # 14 tests: ETL, constraints, queries, indexes
python benchmark.py                # index benchmark on a 100x scaled copy (≈10 s)
```

## How to use it

| Page | What it does | Database concepts shown |
|------|--------------|-------------------------|
| **Overview** | KPI tiles; worldwide gross per year with a running total | `SUM() OVER (ORDER BY ...)`, moving average with `ROWS BETWEEN` |
| **Search** | Full-text title search plus genre, MPAA, year and rating filters; add a result to the watchlist | FTS5 prefix search, parameterized SQL, `UNIQUE` constraint |
| **Genre analytics** | Per-genre averages and ROI; critics vs. audience scatter plot | `GROUP BY` / `HAVING`, Pearson correlation computed in SQL |
| **Rankings** | Top-N films per genre by ROI, gross or IMDb; director leaderboard | `RANK() OVER (PARTITION BY ...)`, `DENSE_RANK()` |
| **Watchlist** | Add / edit / delete films with a status, a 1-5 rating and a note | CRUD, `CHECK` and foreign-key constraints; the app shows SQLite rejecting bad data |
| **Query lab** | Type a SELECT and see its plan, its median run time and its result | `EXPLAIN QUERY PLAN`, read-only connection (`mode=ro`) |

## Project structure

```
box-office-explorer/
├── app.py                 Streamlit UI (6 pages)
├── queries.py             data-access layer: all SQL lives here
├── etl.py                 extract → clean → load into SQLite
├── benchmark.py           index benchmark (with / without indexes)
├── sql/schema.sql         tables, constraints, indexes, FTS5 table, view
├── data/raw/movies.json   source data (3,201 records)
├── data/cleaning_report.json  counts for every cleaning rule
├── results/benchmark.csv  benchmark output
├── tests/test_project.py  pytest suite
├── docs/                  screenshots and the short paper
└── requirements.txt
```

## Database design

```mermaid
erDiagram
    movie }o--|| genre : genre_id
    movie }o--|| director : director_id
    movie }o--|| distributor : distributor_id
    movie }o--|| source : source_id
    movie }o--|| creative_type : creative_type_id
    movie }o--|| mpaa_rating : mpaa_code
    watchlist |o--|| movie : movie_id
```

* **Normalization:** the repeated text attributes in the flat JSON file become five lookup
  tables. `movie` keeps only foreign keys.
* **Constraints:** value ranges (`imdb_rating` 1-10, `rt_rating` 0-100), positive money,
  `world_gross >= us_gross`, an ISO date format check, `UNIQUE(title, release_date)` (remakes
  share titles), and the watchlist's `status` and `my_rating` domains.
* **Indexes:** `(genre_id, release_year)` composite, plus `release_year`, `director_id`,
  `distributor_id` and `imdb_rating`. Each one matches a `WHERE`, `JOIN` or `ORDER BY` the app
  actually runs.
* **Full-text search:** an external-content FTS5 table over `title`.
* **View:** `v_movie` joins everything back together and computes `roi_multiple`.

## Data cleaning (`etl.py`)

| Rule | Rows affected |
|------|---------------|
| Record with no title dropped | 1 |
| Numeric titles (`1776`, `2012`, `300`, ...) stored as text | 9 |
| Two-digit-year errors fixed (e.g. *The Birth of a Nation* stored as 2015 → 1915) | 22 |
| A gross of `0` meaning "unknown" stored as `NULL` | 66 |
| Loaded | **3,200** |

## Index benchmark (320,000 rows)

| Query | No index | Indexed | Speed-up |
|-------|---------:|--------:|---------:|
| genre + year range | 32.7 ms | 1.36 ms | 24× |
| by director | 26.8 ms | 0.09 ms | 286× |
| imdb ≥ 8.5 | 28.4 ms | 0.10 ms | 273× |
| single year | 20.0 ms | 0.70 ms | 29× |
| `title LIKE '%star%'` | 35.4 ms | 33.5 ms | 1.1× (a B-tree cannot help with a leading wildcard; FTS5 can) |

Timings vary by machine. Run `python benchmark.py` to reproduce them.

## Data source

`movies.json` is distributed with the [vega-datasets](https://github.com/vega/vega-datasets)
project (BSD-3-Clause). It combines box-office figures with IMDb and Rotten Tomatoes ratings
for films released up to 2010. The official IMDb TSV dumps used in class were not reachable
from the build environment. Adapting `etl.py` to them only means changing the extract step,
because the rest of the pipeline is source-independent.

## Course references

Built on the patterns from
[zwang55/advanced-database](https://github.com/zwang55/advanced-database): chapter 2 (SQL in
Python), chapter 5 (constraints), chapter 9 (optimization), chapter 15 (indexes, query plans,
Streamlit dashboards, window functions).
