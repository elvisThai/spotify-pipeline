-- PostgreSQL schema

CREATE TABLE IF NOT EXISTS artists (
    artist_id BIGSERIAL PRIMARY KEY,
    spotify_artist_id TEXT UNIQUE,
    artist_name TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS genres (
    genre_id BIGSERIAL PRIMARY KEY,
    genre_name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS artist_genres (
    artist_id BIGINT NOT NULL REFERENCES artists(artist_id) ON DELETE CASCADE,
    genre_id BIGINT NOT NULL REFERENCES genres(genre_id) ON DELETE CASCADE,
    PRIMARY KEY (artist_id, genre_id)
);

CREATE TABLE IF NOT EXISTS albums (
    album_id BIGSERIAL PRIMARY KEY,
    spotify_album_id TEXT UNIQUE,
    album_name TEXT NOT NULL,
    release_date DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS songs (
    song_id BIGSERIAL PRIMARY KEY,
    spotify_track_id TEXT UNIQUE,
    spotify_track_uri TEXT UNIQUE,
    track_name TEXT NOT NULL,
    artist_id BIGINT NOT NULL REFERENCES artists(artist_id),
    album_id BIGINT REFERENCES albums(album_id),
    duration_ms INTEGER CHECK (duration_ms IS NULL OR duration_ms >= 0),
    explicit BOOLEAN,
    popularity INTEGER CHECK (popularity IS NULL OR popularity BETWEEN 0 AND 100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (track_name, artist_id, album_id)
);

CREATE TABLE IF NOT EXISTS audio_features (
    song_id BIGINT PRIMARY KEY REFERENCES songs(song_id) ON DELETE CASCADE,
    danceability NUMERIC(5,4) CHECK (danceability IS NULL OR danceability BETWEEN 0 AND 1),
    energy NUMERIC(5,4) CHECK (energy IS NULL OR energy BETWEEN 0 AND 1),
    valence NUMERIC(5,4) CHECK (valence IS NULL OR valence BETWEEN 0 AND 1),
    acousticness NUMERIC(5,4) CHECK (acousticness IS NULL OR acousticness BETWEEN 0 AND 1),
    instrumentalness NUMERIC(5,4) CHECK (instrumentalness IS NULL OR instrumentalness BETWEEN 0 AND 1),
    liveness NUMERIC(5,4) CHECK (liveness IS NULL OR liveness BETWEEN 0 AND 1),
    speechiness NUMERIC(5,4) CHECK (speechiness IS NULL OR speechiness BETWEEN 0 AND 1),
    tempo NUMERIC(7,3) CHECK (tempo IS NULL OR tempo >= 0),
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS listening_history (
    listen_id BIGSERIAL PRIMARY KEY,
    played_at TIMESTAMPTZ NOT NULL,
    song_id BIGINT NOT NULL REFERENCES songs(song_id),
    ms_played INTEGER NOT NULL CHECK (ms_played >= 0),
    platform TEXT,
    country TEXT,
    skipped BOOLEAN,
    source_file TEXT,
    loaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (played_at, song_id, ms_played)
);

CREATE INDEX IF NOT EXISTS idx_listening_history_played_at
    ON listening_history (played_at);

CREATE INDEX IF NOT EXISTS idx_listening_history_song_id
    ON listening_history (song_id);

CREATE INDEX IF NOT EXISTS idx_songs_artist_id
    ON songs (artist_id);

CREATE INDEX IF NOT EXISTS idx_songs_album_id
    ON songs (album_id);