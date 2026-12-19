-- Set-based upserts from the staging tables into the core schema.
-- Each statement is preceded by a "-- name:" marker; the loader runs them in
-- order inside one transaction and records the row count of each.
-- Re-running the same input is a no-op apart from metadata refreshes.

-- name: guard_artist_ids
-- A Spotify id already owned by a differently named artist is not reassigned.
UPDATE stg_artists s
SET spotify_artist_id = NULL
FROM artists a
WHERE a.spotify_artist_id = s.spotify_artist_id
  AND a.artist_name <> s.artist_name;

-- name: upsert_artists
INSERT INTO artists (artist_name, spotify_artist_id)
SELECT artist_name, spotify_artist_id
FROM stg_artists
ON CONFLICT (artist_name) DO UPDATE
SET spotify_artist_id = COALESCE(artists.spotify_artist_id, EXCLUDED.spotify_artist_id);

-- name: insert_genres
INSERT INTO genres (genre_name)
SELECT DISTINCT genre_name
FROM stg_artist_genres
ON CONFLICT (genre_name) DO NOTHING;

-- name: insert_artist_genres
INSERT INTO artist_genres (artist_id, genre_id)
SELECT a.artist_id, g.genre_id
FROM stg_artist_genres s
JOIN artists a ON a.artist_name = s.artist_name
JOIN genres g ON g.genre_name = s.genre_name
ON CONFLICT DO NOTHING;

-- name: guard_album_ids
UPDATE stg_albums s
SET spotify_album_id = NULL
FROM albums al
JOIN artists a ON a.artist_id = al.artist_id
WHERE al.spotify_album_id = s.spotify_album_id
  AND (al.album_name <> s.album_name OR a.artist_name <> s.artist_name);

-- name: upsert_albums
INSERT INTO albums (album_name, artist_id, spotify_album_id, release_date)
SELECT s.album_name, a.artist_id, s.spotify_album_id, s.release_date
FROM stg_albums s
JOIN artists a ON a.artist_name = s.artist_name
ON CONFLICT (album_name, artist_id) DO UPDATE
SET spotify_album_id = COALESCE(albums.spotify_album_id, EXCLUDED.spotify_album_id),
    release_date = COALESCE(EXCLUDED.release_date, albums.release_date);

-- name: update_songs
UPDATE songs
SET duration_ms = COALESCE(s.duration_ms, songs.duration_ms),
    explicit = COALESCE(s.explicit, songs.explicit),
    popularity = COALESCE(s.popularity, songs.popularity)
FROM stg_songs s
WHERE songs.spotify_track_uri = s.track_uri;

-- name: insert_songs
-- Songs without a URI (basic export format) are matched on name, artist and album.
INSERT INTO songs (spotify_track_id, spotify_track_uri, track_name, artist_id, album_id,
                   duration_ms, explicit, popularity)
SELECT s.spotify_track_id, s.track_uri, s.track_name, a.artist_id, al.album_id,
       s.duration_ms, s.explicit, s.popularity
FROM stg_songs s
JOIN artists a ON a.artist_name = s.artist_name
LEFT JOIN albums al ON al.album_name = s.album_name AND al.artist_id = a.artist_id
WHERE s.track_uri IS NOT NULL
   OR NOT EXISTS (
        SELECT 1 FROM songs so
        WHERE so.track_name = s.track_name
          AND so.artist_id = a.artist_id
          AND so.album_id IS NOT DISTINCT FROM al.album_id
   )
ON CONFLICT DO NOTHING;

-- name: resolve_song_ids
CREATE TEMP TABLE stg_song_ids ON COMMIT DROP AS
SELECT s.song_key,
       s.track_uri,
       COALESCE(
           (SELECT so.song_id FROM songs so WHERE so.spotify_track_uri = s.track_uri),
           (SELECT so.song_id
            FROM songs so
            JOIN artists a ON a.artist_id = so.artist_id
            LEFT JOIN albums al ON al.album_id = so.album_id
            WHERE so.track_name = s.track_name
              AND a.artist_name = s.artist_name
              AND al.album_name IS NOT DISTINCT FROM s.album_name
            ORDER BY so.song_id
            LIMIT 1)
       ) AS song_id
FROM stg_songs s;

-- name: upsert_audio_features
INSERT INTO audio_features (song_id, danceability, energy, valence, acousticness,
                            instrumentalness, liveness, speechiness, tempo)
SELECT DISTINCT ON (ids.song_id)
       ids.song_id, f.danceability, f.energy, f.valence, f.acousticness,
       f.instrumentalness, f.liveness, f.speechiness, f.tempo
FROM stg_audio_features f
JOIN stg_song_ids ids ON ids.track_uri = f.track_uri
WHERE ids.song_id IS NOT NULL
ORDER BY ids.song_id
ON CONFLICT (song_id) DO UPDATE
SET danceability = EXCLUDED.danceability,
    energy = EXCLUDED.energy,
    valence = EXCLUDED.valence,
    acousticness = EXCLUDED.acousticness,
    instrumentalness = EXCLUDED.instrumentalness,
    liveness = EXCLUDED.liveness,
    speechiness = EXCLUDED.speechiness,
    tempo = EXCLUDED.tempo,
    loaded_at = NOW();

-- name: insert_listening_history
INSERT INTO listening_history (played_at, song_id, ms_played, platform, country, skipped, source_file)
SELECT l.played_at, ids.song_id, l.ms_played, l.platform, l.country, l.skipped, l.source_file
FROM stg_listens l
JOIN stg_song_ids ids ON ids.song_key = l.song_key
WHERE ids.song_id IS NOT NULL
ON CONFLICT (played_at, song_id, ms_played) DO NOTHING;

-- name: unresolved_listens
SELECT COUNT(*)
FROM stg_listens l
LEFT JOIN stg_song_ids ids ON ids.song_key = l.song_key
WHERE ids.song_id IS NULL;
