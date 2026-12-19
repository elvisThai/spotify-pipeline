-- Session-scoped staging tables. The loader COPYs the transformed DataFrames
-- into these, then runs load_from_staging.sql in the same transaction.

CREATE TEMP TABLE stg_artists (
    artist_name TEXT NOT NULL,
    spotify_artist_id TEXT
) ON COMMIT DROP;

CREATE TEMP TABLE stg_artist_genres (
    artist_name TEXT NOT NULL,
    genre_name TEXT NOT NULL
) ON COMMIT DROP;

CREATE TEMP TABLE stg_albums (
    album_name TEXT NOT NULL,
    artist_name TEXT NOT NULL,
    spotify_album_id TEXT,
    release_date DATE
) ON COMMIT DROP;

CREATE TEMP TABLE stg_songs (
    song_key TEXT PRIMARY KEY,
    track_uri TEXT,
    spotify_track_id TEXT,
    track_name TEXT NOT NULL,
    artist_name TEXT NOT NULL,
    album_name TEXT,
    duration_ms INTEGER,
    explicit BOOLEAN,
    popularity INTEGER
) ON COMMIT DROP;

CREATE TEMP TABLE stg_audio_features (
    track_uri TEXT NOT NULL,
    danceability NUMERIC,
    energy NUMERIC,
    valence NUMERIC,
    acousticness NUMERIC,
    instrumentalness NUMERIC,
    liveness NUMERIC,
    speechiness NUMERIC,
    tempo NUMERIC
) ON COMMIT DROP;

CREATE TEMP TABLE stg_listens (
    song_key TEXT NOT NULL,
    played_at TIMESTAMPTZ NOT NULL,
    ms_played INTEGER NOT NULL,
    platform TEXT,
    country TEXT,
    skipped BOOLEAN,
    source_file TEXT
) ON COMMIT DROP;
