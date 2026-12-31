-- Ad-hoc analysis queries. Run against a loaded database, e.g.
--   psql "$DATABASE_URL" -f sql/analysis/queries.sql

-- 1. Top 10 artists by listening time
SELECT artist_name, minutes_played, plays, unique_tracks, skip_rate
FROM vw_artist_summary
ORDER BY minutes_played DESC
LIMIT 10;

-- 2. Most-played track in each month (window function)
SELECT played_month, track_name, artist_name, plays
FROM (
    SELECT played_month, track_name, artist_name, COUNT(*) AS plays,
           RANK() OVER (PARTITION BY played_month ORDER BY COUNT(*) DESC) AS rnk
    FROM vw_listening_fact
    WHERE is_stream
    GROUP BY played_month, track_name, artist_name
) ranked
WHERE rnk = 1
ORDER BY played_month;

-- 3. Month-over-month change in listening time
SELECT played_month,
       ROUND(SUM(minutes_played), 0) AS minutes,
       ROUND(100.0 * (SUM(minutes_played) - LAG(SUM(minutes_played)) OVER (ORDER BY played_month))
             / NULLIF(LAG(SUM(minutes_played)) OVER (ORDER BY played_month), 0), 1) AS pct_change
FROM vw_listening_fact
GROUP BY played_month
ORDER BY played_month;

-- 4. Skip rate by platform
SELECT platform,
       COUNT(*) AS plays,
       ROUND(AVG(skipped::int), 3) AS skip_rate
FROM vw_listening_fact
WHERE skipped IS NOT NULL
GROUP BY platform
ORDER BY plays DESC;

-- 5. New artists discovered per month (first ever play)
SELECT DATE_TRUNC('month', first_played)::date AS month, COUNT(*) AS new_artists
FROM vw_artist_summary
GROUP BY 1
ORDER BY 1;

-- 6. Longest daily listening streak (gaps-and-islands)
WITH days AS (
    SELECT DISTINCT played_date FROM vw_listening_fact
),
grouped AS (
    SELECT played_date,
           played_date - (ROW_NUMBER() OVER (ORDER BY played_date))::int AS grp
    FROM days
)
SELECT MIN(played_date) AS streak_start, MAX(played_date) AS streak_end, COUNT(*) AS days
FROM grouped
GROUP BY grp
ORDER BY days DESC, streak_start
LIMIT 5;

-- 7. Listening sessions: a new session starts after 30 minutes of silence.
--    played_at is when a play ended, so its start is played_at minus ms_played.
WITH ordered AS (
    SELECT played_at, ms_played,
           LAG(played_at) OVER (ORDER BY played_at) AS prev_played_at
    FROM vw_listening_fact
),
flagged AS (
    SELECT *, CASE WHEN prev_played_at IS NULL
                     OR played_at - ms_played * INTERVAL '1 millisecond' - prev_played_at
                        > INTERVAL '30 minutes'
                   THEN 1 ELSE 0 END AS new_session
    FROM ordered
),
sessions AS (
    SELECT SUM(new_session) OVER (ORDER BY played_at) AS session_id, played_at, ms_played
    FROM flagged
)
SELECT COUNT(DISTINCT session_id)                                     AS sessions,
       ROUND(AVG(tracks), 1)                                          AS avg_tracks_per_session,
       ROUND(AVG(minutes), 1)                                         AS avg_minutes_per_session
FROM (
    SELECT session_id, COUNT(*) AS tracks, SUM(ms_played) / 60000.0 AS minutes
    FROM sessions GROUP BY session_id
) s;

-- 8. Top genres by share of listening time
SELECT genre_name,
       SUM(minutes_played) AS minutes,
       ROUND(100.0 * SUM(minutes_played) / SUM(SUM(minutes_played)) OVER (), 1) AS pct_of_total
FROM vw_genre_monthly
GROUP BY genre_name
ORDER BY minutes DESC
LIMIT 10;

-- 9. Repeat listening: share of streams that go to tracks played 10+ times
WITH counts AS (
    SELECT song_id, COUNT(*) AS streams
    FROM vw_listening_fact WHERE is_stream GROUP BY song_id
)
SELECT ROUND(100.0 * SUM(streams) FILTER (WHERE streams >= 10) / SUM(streams), 1) AS pct_heavy_rotation
FROM counts;

-- 10. Data-quality trend across runs
SELECT r.run_id, r.started_at, r.status, r.rows_extracted, r.rows_quarantined, r.rows_loaded,
       COUNT(*) FILTER (WHERE d.failed_rows > 0 AND d.severity = 'error')   AS failing_error_checks,
       COUNT(*) FILTER (WHERE d.failed_rows > 0 AND d.severity = 'warning') AS failing_warning_checks
FROM etl_runs r
LEFT JOIN data_quality_results d ON d.run_id = r.run_id
GROUP BY r.run_id
ORDER BY r.run_id DESC;
