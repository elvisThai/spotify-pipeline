-- Reporting views for the dashboard and ad-hoc SQL. Applied by `init-db` and on
-- every pipeline run. A "stream" follows Spotify's convention: 30s or more.

CREATE OR REPLACE VIEW vw_listening_fact AS
SELECT
    lh.listen_id,
    lh.played_at,
    lh.played_at::date                          AS played_date,
    EXTRACT(YEAR FROM lh.played_at)::int        AS played_year,
    DATE_TRUNC('month', lh.played_at)::date     AS played_month,
    EXTRACT(ISODOW FROM lh.played_at)::int      AS day_of_week,     -- 1 = Monday
    TO_CHAR(lh.played_at, 'Dy')                 AS day_name,
    EXTRACT(HOUR FROM lh.played_at)::int        AS hour_of_day,
    lh.ms_played,
    ROUND(lh.ms_played / 60000.0, 2)            AS minutes_played,
    (lh.ms_played >= 30000)                     AS is_stream,
    lh.skipped,
    lh.platform,
    lh.country,
    s.song_id,
    s.track_name,
    a.artist_id,
    a.artist_name,
    al.album_id,
    al.album_name,
    EXTRACT(YEAR FROM al.release_date)::int     AS release_year,
    s.duration_ms,
    s.popularity,
    s.explicit,
    CASE WHEN s.duration_ms > 0
         THEN LEAST(lh.ms_played::numeric / s.duration_ms, 1) END AS completion_ratio,
    s.spotify_track_uri
FROM listening_history lh
JOIN songs s    ON s.song_id = lh.song_id
JOIN artists a  ON a.artist_id = s.artist_id
LEFT JOIN albums al ON al.album_id = s.album_id;

CREATE OR REPLACE VIEW vw_daily_listening AS
SELECT
    played_date,
    COUNT(*)                                   AS plays,
    COUNT(*) FILTER (WHERE is_stream)          AS streams,
    ROUND(SUM(minutes_played), 1)              AS minutes_played,
    COUNT(DISTINCT song_id)                    AS unique_tracks,
    COUNT(DISTINCT artist_id)                  AS unique_artists
FROM vw_listening_fact
GROUP BY played_date;

CREATE OR REPLACE VIEW vw_artist_summary AS
SELECT
    artist_id,
    artist_name,
    COUNT(*)                                            AS plays,
    COUNT(*) FILTER (WHERE is_stream)                   AS streams,
    ROUND(SUM(minutes_played), 1)                       AS minutes_played,
    COUNT(DISTINCT song_id)                             AS unique_tracks,
    ROUND(AVG(skipped::int) FILTER (WHERE skipped IS NOT NULL), 3) AS skip_rate,
    MIN(played_at)                                      AS first_played,
    MAX(played_at)                                      AS last_played
FROM vw_listening_fact
GROUP BY artist_id, artist_name;

CREATE OR REPLACE VIEW vw_track_summary AS
SELECT
    song_id,
    track_name,
    artist_name,
    album_name,
    COUNT(*)                                            AS plays,
    COUNT(*) FILTER (WHERE is_stream)                   AS streams,
    ROUND(SUM(minutes_played), 1)                       AS minutes_played,
    ROUND(AVG(skipped::int) FILTER (WHERE skipped IS NOT NULL), 3) AS skip_rate,
    ROUND(AVG(completion_ratio), 3)                     AS avg_completion,
    MIN(played_at)                                      AS first_played,
    MAX(played_at)                                      AS last_played
FROM vw_listening_fact
GROUP BY song_id, track_name, artist_name, album_name;

-- Artists with several genres count toward each of them.
CREATE OR REPLACE VIEW vw_genre_monthly AS
SELECT
    f.played_month,
    g.genre_name,
    COUNT(*)                         AS plays,
    ROUND(SUM(f.minutes_played), 1)  AS minutes_played
FROM vw_listening_fact f
JOIN artist_genres ag ON ag.artist_id = f.artist_id
JOIN genres g         ON g.genre_id = ag.genre_id
GROUP BY f.played_month, g.genre_name;

CREATE OR REPLACE VIEW vw_listening_heatmap AS
SELECT
    day_of_week,
    day_name,
    hour_of_day,
    COUNT(*)                         AS plays,
    ROUND(SUM(minutes_played), 1)    AS minutes_played
FROM vw_listening_fact
GROUP BY day_of_week, day_name, hour_of_day;

-- Play-weighted audio profile per month ("mood" over time).
CREATE OR REPLACE VIEW vw_audio_profile_monthly AS
SELECT
    f.played_month,
    COUNT(*)                         AS plays_with_features,
    ROUND(AVG(af.valence), 3)        AS avg_valence,
    ROUND(AVG(af.energy), 3)         AS avg_energy,
    ROUND(AVG(af.danceability), 3)   AS avg_danceability,
    ROUND(AVG(af.acousticness), 3)   AS avg_acousticness,
    ROUND(AVG(af.tempo), 1)          AS avg_tempo
FROM vw_listening_fact f
JOIN audio_features af ON af.song_id = f.song_id
GROUP BY f.played_month;

CREATE OR REPLACE VIEW vw_data_quality_latest AS
SELECT r.run_id, r.started_at, r.status, d.table_name, d.check_name, d.severity,
       d.failed_rows, d.total_rows,
       ROUND(100.0 * d.failed_rows / NULLIF(d.total_rows, 0), 2) AS failed_pct,
       d.message
FROM etl_runs r
JOIN data_quality_results d ON d.run_id = r.run_id
WHERE r.run_id = (SELECT MAX(run_id) FROM etl_runs WHERE status <> 'running');
