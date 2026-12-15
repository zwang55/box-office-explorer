# Box Office Explorer

Final project for Advanced Database Systems Design (Fall 2026), Zixu Wang.

A small movie database app built with SQLite and Streamlit. It loads about 3,200 films
(budget, box office gross, MPAA rating, genre, director, IMDb and Rotten Tomatoes scores)
into a normalized SQLite database and lets you search, compare genres, rank films and keep
a watchlist. There is also a page for looking at query plans.

The short paper for the project is in `docs/`.

## Running it

You need Python 3.9 or newer.

```
git clone https://github.com/zwang55/box-office-explorer.git
cd box-office-explorer
python -m venv .venv
source .venv/bin/activate        # on Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

The app opens at http://localhost:8501. The database file (`movies.db`) is built
automatically the first time. You can also build it yourself with `python etl.py`.

Other commands:

```
python -m pytest -q      # run the tests
python benchmark.py      # index benchmark on a 320,000-row copy of the table
```

## Files

- `app.py` - the Streamlit app
- `queries.py` - all the SQL queries
- `etl.py` - reads `data/raw/movies.json`, cleans it and loads it into SQLite
- `sql/schema.sql` - tables, constraints, indexes, full-text table and view
- `benchmark.py` - times queries with and without indexes
- `tests/test_project.py` - pytest tests
- `data/cleaning_report.json` - how many rows each cleaning step changed
- `results/benchmark.csv` - benchmark output
- `docs/` - paper and screenshots

## Pages in the app

- **Overview**: totals and box office per year with a running total (window functions)
- **Search**: full-text title search with filters, add films to the watchlist
- **Genre analytics**: averages per genre, critics vs. audience scores
- **Rankings**: top films in each genre (`RANK() OVER (PARTITION BY ...)`), director leaderboard
- **Watchlist**: add, edit and delete entries (CHECK, UNIQUE and foreign key constraints)
- **Query lab**: run a SELECT and see its query plan and timing (read-only connection)

## Data

`data/raw/movies.json` comes from the [vega-datasets](https://github.com/vega/vega-datasets)
project (BSD-3-Clause). It covers films released up to 2010. The data needed some cleaning:
one record without a title was dropped, 22 films had their year off by 100 years (for
example The Birth of a Nation was listed as 2015), and gross values of 0 were changed
to NULL because they meant "unknown".

## Index benchmark

On a 320,000-row copy of the movie table, the indexed queries were 24 to 286 times faster.
`LIKE '%star%'` did not improve because an index cannot be used with a leading wildcard,
which is why the app uses SQLite FTS5 for title search. Exact times depend on the machine.
