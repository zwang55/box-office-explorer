-- Box Office Explorer - SQLite schema
-- Normalized (3NF) design: each repeated text attribute of the source file
-- (distributor, director, genre, source, creative type) becomes a lookup table.

PRAGMA foreign_keys = ON;

DROP VIEW  IF EXISTS v_movie;
DROP TABLE IF EXISTS movie_fts;
DROP TABLE IF EXISTS watchlist;
DROP TABLE IF EXISTS movie;
DROP TABLE IF EXISTS distributor;
DROP TABLE IF EXISTS director;
DROP TABLE IF EXISTS genre;
DROP TABLE IF EXISTS source;
DROP TABLE IF EXISTS creative_type;
DROP TABLE IF EXISTS mpaa_rating;

CREATE TABLE distributor   (distributor_id   INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE director      (director_id      INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE genre         (genre_id         INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE source        (source_id        INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE creative_type (creative_type_id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);

-- Small fixed domain: keep it as a lookup table so the FK acts like an enum.
CREATE TABLE mpaa_rating (
    code        TEXT PRIMARY KEY,
    description TEXT NOT NULL
);
INSERT INTO mpaa_rating (code, description) VALUES
    ('G',         'General audiences'),
    ('PG',        'Parental guidance suggested'),
    ('PG-13',     'Parents strongly cautioned'),
    ('R',         'Restricted'),
    ('NC-17',     'Adults only'),
    ('Not Rated', 'Not submitted for rating'),
    ('Open',      'Open / unrated release');

CREATE TABLE movie (
    movie_id          INTEGER PRIMARY KEY,
    title             TEXT    NOT NULL CHECK (length(trim(title)) > 0),
    release_date      TEXT    NOT NULL CHECK (release_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    release_year      INTEGER NOT NULL CHECK (release_year BETWEEN 1900 AND 2030),
    mpaa_code         TEXT    REFERENCES mpaa_rating(code),
    running_time_min  INTEGER CHECK (running_time_min > 0),
    budget_usd        INTEGER CHECK (budget_usd > 0),
    us_gross_usd      INTEGER CHECK (us_gross_usd >= 0),
    world_gross_usd   INTEGER CHECK (world_gross_usd >= 0),
    us_dvd_sales_usd  INTEGER CHECK (us_dvd_sales_usd >= 0),
    imdb_rating       REAL    CHECK (imdb_rating BETWEEN 1 AND 10),
    imdb_votes        INTEGER CHECK (imdb_votes >= 0),
    rt_rating         INTEGER CHECK (rt_rating BETWEEN 0 AND 100),
    distributor_id    INTEGER REFERENCES distributor(distributor_id),
    director_id       INTEGER REFERENCES director(director_id),
    genre_id          INTEGER REFERENCES genre(genre_id),
    source_id         INTEGER REFERENCES source(source_id),
    creative_type_id  INTEGER REFERENCES creative_type(creative_type_id),
    -- Worldwide gross includes US gross, so it can never be smaller.
    CHECK (world_gross_usd IS NULL OR us_gross_usd IS NULL OR world_gross_usd >= us_gross_usd),
    -- Remakes share titles (e.g. "The Alamo"), so uniqueness is title + date.
    UNIQUE (title, release_date)
);

-- User-editable table used by the Watchlist page (CRUD + constraints demo).
CREATE TABLE watchlist (
    watch_id   INTEGER PRIMARY KEY,
    movie_id   INTEGER NOT NULL UNIQUE REFERENCES movie(movie_id) ON DELETE CASCADE,
    status     TEXT    NOT NULL DEFAULT 'to watch'
               CHECK (status IN ('to watch', 'watching', 'watched')),
    my_rating  INTEGER CHECK (my_rating BETWEEN 1 AND 5),
    note       TEXT,
    added_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Indexes chosen from the app's actual WHERE / JOIN / ORDER BY clauses.
CREATE INDEX idx_movie_year        ON movie(release_year);
CREATE INDEX idx_movie_genre_year  ON movie(genre_id, release_year);
CREATE INDEX idx_movie_director    ON movie(director_id);
CREATE INDEX idx_movie_distributor ON movie(distributor_id);
CREATE INDEX idx_movie_imdb        ON movie(imdb_rating);

-- Full-text search over titles (external-content FTS5 table).
CREATE VIRTUAL TABLE movie_fts USING fts5(title, content='movie', content_rowid='movie_id');

-- Denormalized read view used by most pages.
CREATE VIEW v_movie AS
SELECT m.movie_id, m.title, m.release_date, m.release_year, m.mpaa_code,
       m.running_time_min, m.budget_usd, m.us_gross_usd, m.world_gross_usd,
       m.us_dvd_sales_usd, m.imdb_rating, m.imdb_votes, m.rt_rating,
       d.name  AS distributor,
       dr.name AS director,
       g.name  AS genre,
       s.name  AS source,
       c.name  AS creative_type,
       CASE WHEN m.budget_usd > 0 AND m.world_gross_usd IS NOT NULL
            THEN ROUND(1.0 * m.world_gross_usd / m.budget_usd, 2) END AS roi_multiple
FROM movie m
LEFT JOIN distributor   d  ON d.distributor_id    = m.distributor_id
LEFT JOIN director      dr ON dr.director_id      = m.director_id
LEFT JOIN genre         g  ON g.genre_id          = m.genre_id
LEFT JOIN source        s  ON s.source_id         = m.source_id
LEFT JOIN creative_type c  ON c.creative_type_id  = m.creative_type_id;
