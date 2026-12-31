# Architecture

## Source systems

| Source | Format | Notes |
|---|---|---|
| Extended streaming history | `Streaming_History_Audio_*.json` / `endsong_*.json` | One record per play: `ts`, `ms_played`, track/artist/album names, `spotify_track_uri`, `platform`, `conn_country`, `skipped`. Also contains podcast plays. |
| Account data | `StreamingHistory_music_*.json` | Only `endTime` (minute precision, UTC), `artistName`, `trackName`, `msPlayed`. No URIs. |
| Spotify Web API | REST/JSON | `/tracks`, `/artists` (genres), `/audio-features` (client credentials); `/me/player/recently-played` (refresh token). |
| Sample generator | Extended format + metadata JSON | Deterministic synthetic data with injected defects. |

## Flow

```
extract ──► clean_listens ──► validate_listens ──► build_dataset ──► validate_dataset ──► load
  │              │                  │                    │                  │               │
  raw frame   types, text,      error rows →         harmonise URIs,     ranges, RI,     COPY → staging
  (RAW_COLUMNS) platforms,      quarantine;          dedupe, derive      null bad values  → upserts (1 txn)
              artist variants,  warnings logged      dimensions                           → audit tables
              drop podcasts
```

1. **Extract** (`src/extract`): each reader maps its source onto the same raw column
   set. Metadata (from the API or a cached JSON file) is kept apart from plays.
2. **Clean** (`transform.clean_listens`): NFC normalisation and whitespace collapsing;
   timestamps parsed to UTC (bad values become `NaT`, so validation catches them);
   numeric and boolean coercion; platform strings bucketed into `android / ios / web /
   windows / macos / linux / device / other`; country codes upper-cased. Artist-name
   variants that share a case-, accent- and spacing-insensitive key are merged into one
   spelling. Catalogue metadata wins, then the most frequent spelling.
3. **Validate plays** (`validate.validate_listens`): see the checkpoints below.
4. **Build** (`transform.build_dataset`): every play of a URI gets the same
   track/artist/album name (catalogue first, otherwise the most common name in the
   history). Exact duplicate plays are dropped. Songs, albums keyed by (name, artist),
   artists, genres and audio features are derived. Each play carries a `song_key`
   (the URI, or `name:track|artist|album` when there is no URI).
5. **Validate tables** (`validate.validate_dataset`): out-of-range audio features
   are dropped, bad popularity or duration values are set to NULL, and referential
   integrity is checked.
6. **Load** (`load.postgres`): see the load strategy below.

## Validation checkpoints

| Table | Check | Severity | Action |
|---|---|---|---|
| listens | `null_played_at`, `null_track_name`, `null_artist_name`, `null_ms_played` | error | quarantine |
| listens | `negative_ms_played`, `future_played_at`, `played_before_spotify` | error | quarantine |
| listens | `invalid_track_uri` | error | quarantine |
| listens | `duplicate_listens` | warning | removed in build |
| listens | `inconsistent_track_metadata` | warning | harmonised in build |
| listens | `invalid_country_code`, `very_long_play` | warning | report only |
| listens | `missing_track_uri` | info | matched on names |
| audio_features | `feature_out_of_range` | error | row dropped |
| songs | `popularity_out_of_range`, `negative_duration` | warning | set to NULL |
| songs | `duplicate_track_uri`, `song_without_artist` | error | blocks the load |
| songs / artists | `missing_catalogue_metadata`, `artist_without_genre` | info | report only |

A schema check (required columns) raises `SchemaError` before any row-level check.
The load is skipped and the run is marked `failed` when either:

- quarantined rows are more than `--max-error-rate` (default 5%) of the cleaned plays, or
- a table-level `error` check fails.

## Load strategy

- All of a run happens in **one transaction**. A failure rolls everything back, and the
  run row plus its check results are still committed with status `failed`.
- DataFrames are streamed with `COPY` into `ON COMMIT DROP` temp tables
  (`sql/dml/staging.sql`).
- `sql/dml/load_from_staging.sql` runs named statements in dependency order:
  artists → genres → artist_genres → albums → songs → song-id resolution →
  audio_features → listening_history.
- Natural keys make re-runs idempotent:
  - `artists.artist_name`
  - `genres.genre_name`
  - `albums (album_name, artist_id)`
  - `songs.spotify_track_uri`, or (name, artist, album) when there is no URI
  - `listening_history (played_at, song_id, ms_played)`
- Catalogue attributes are only filled in, never overwritten with NULL (`COALESCE`).
  Spotify IDs that another row already owns are dropped from staging, so a conflicting
  ID can't break a load.

## Reporting layer

`sql/analysis/views.sql` defines the reporting views.

- `vw_listening_fact` is the wide fact table at the grain of one play. The dashboard's
  charts are computed from it.
- `vw_data_quality_latest` holds the check results of the last run, for the dashboard's
  data quality page.
- The rest are pre-aggregated for ad-hoc SQL: daily, artist, track, genre-by-month,
  heatmap and audio profile.

## Dashboard

`streamlit_app.py` sets up the pages and the period filter. The rest is in `dashboard/`:

| File | Responsibility |
|---|---|
| `data.py` | The three queries. Plays are cached until a new `run_id` appears, so a pipeline run shows up on the next page load. |
| `metrics.py` | Every calculation, in plain Pandas with no Streamlit, so it can be unit tested |
| `charts.py` | Altair charts |
| `ui.py`, `style.css` | Fact lists, the cassette and the track list. All text is HTML-escaped. |
| `pages/` | One script per page |

Timestamps are stored in UTC and shown in the browser's timezone.
