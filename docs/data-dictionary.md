# Data Dictionary

All timestamps are `TIMESTAMPTZ` stored in UTC. Surrogate keys are `BIGSERIAL`.

## Core tables

### `artists`
| Column | Type | Description |
|---|---|---|
| artist_id | BIGINT PK | Surrogate key |
| spotify_artist_id | TEXT UNIQUE | Spotify artist ID (from enrichment; may be NULL) |
| artist_name | TEXT UNIQUE NOT NULL | Canonical display name after variants are merged |
| created_at | TIMESTAMPTZ | First load time |

### `genres` / `artist_genres`
| Column | Type | Description |
|---|---|---|
| genre_id | BIGINT PK | Surrogate key |
| genre_name | TEXT UNIQUE | Lower-cased Spotify genre label |
| artist_genres.(artist_id, genre_id) | PK | Many-to-many bridge |

### `albums`
| Column | Type | Description |
|---|---|---|
| album_id | BIGINT PK | Surrogate key |
| spotify_album_id | TEXT UNIQUE | Spotify album ID (may be NULL) |
| album_name | TEXT NOT NULL | Album title |
| artist_id | BIGINT FK → artists | Album artist; `(album_name, artist_id)` is unique |
| release_date | DATE | Year- or month-precision dates become the 1st of the period |
| created_at | TIMESTAMPTZ | First load time |

### `songs`
| Column | Type | Description |
|---|---|---|
| song_id | BIGINT PK | Surrogate key |
| spotify_track_id | TEXT UNIQUE | 22-character Spotify ID |
| spotify_track_uri | TEXT UNIQUE | `spotify:track:<id>`; NULL for the basic export format |
| track_name | TEXT NOT NULL | Harmonised track title |
| artist_id | BIGINT FK → artists | Primary (album) artist |
| album_id | BIGINT FK → albums | Album, if known |
| duration_ms | INTEGER ≥ 0 | Track length (enrichment) |
| explicit | BOOLEAN | Explicit flag (enrichment) |
| popularity | INTEGER 0–100 | Spotify popularity at enrichment time |
| | UNIQUE | `(track_name, artist_id, album_id)` |

### `audio_features`
| Column | Type | Description |
|---|---|---|
| song_id | BIGINT PK/FK → songs | One row per song |
| danceability, energy, valence, acousticness, instrumentalness, liveness, speechiness | NUMERIC(5,4) 0–1 | Spotify audio features |
| tempo | NUMERIC(7,3) ≥ 0 | Beats per minute |
| loaded_at | TIMESTAMPTZ | Last refresh |

### `listening_history`
| Column | Type | Description |
|---|---|---|
| listen_id | BIGINT PK | Surrogate key |
| played_at | TIMESTAMPTZ NOT NULL | When playback ended (Spotify `ts` / `endTime`) |
| song_id | BIGINT FK → songs | Track played |
| ms_played | INTEGER ≥ 0 | Milliseconds listened |
| platform | TEXT | `android`, `ios`, `web`, `windows`, `macos`, `linux`, `device`, `api` or `other` |
| country | TEXT | ISO country code of the connection |
| skipped | BOOLEAN | Spotify's skip flag (NULL when the source doesn't provide it) |
| source_file | TEXT | Export file the play came from |
| loaded_at | TIMESTAMPTZ | Load time |
| | UNIQUE | `(played_at, song_id, ms_played)`, which makes re-loads idempotent |

## Audit tables

### `etl_runs`
| Column | Description |
|---|---|
| run_id | Surrogate key |
| started_at / finished_at | Run timing |
| status | `running`, `succeeded` or `failed` |
| source | Input path |
| rows_extracted / rows_quarantined / rows_loaded | Row counts; `rows_loaded` counts only new plays |
| details | JSONB: transform stats, metadata files, per-statement load counts, error message |

### `data_quality_results`
| Column | Description |
|---|---|
| run_id | FK → etl_runs |
| table_name, check_name, severity | Which check ran (see [architecture.md](architecture.md#validation-checkpoints)) |
| failed_rows / total_rows | Result |
| message | What the check means and what was done |
| sample | JSONB with up to 3 example failing rows |

## Reporting views

| View | Grain | Key columns |
|---|---|---|
| `vw_listening_fact` | one play | dates/hour/day, minutes_played, is_stream (≥30s), skipped, platform, track, artist, album, release_year, completion_ratio, spotify_track_uri |
| `vw_daily_listening` | day | plays, streams, minutes, unique tracks/artists |
| `vw_artist_summary` | artist | plays, minutes, unique tracks, skip rate, first/last played |
| `vw_track_summary` | song | plays, minutes, skip rate, average completion |
| `vw_genre_monthly` | month × genre | plays, minutes (artists with several genres count toward each) |
| `vw_listening_heatmap` | weekday × hour | plays, minutes |
| `vw_audio_profile_monthly` | month | play-weighted average valence, energy, danceability, acousticness, tempo |
| `vw_data_quality_latest` | check | results of the most recent finished run |

## Business definitions

- **Play:** any row in `listening_history`.
- **Stream:** a play of 30 seconds or more (Spotify's royalty threshold).
- **Skip rate:** share of plays with `skipped = true`, among plays where the flag is known.
- **Completion ratio:** `ms_played / duration_ms`, capped at 1.
- **Session:** consecutive plays with 30 minutes of silence or less between them, measured from
  the end of one play to the start of the next. `queries.sql` and the dashboard use the same rule.
