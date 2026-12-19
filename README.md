# Spotify ETL & Data Validation Pipeline

An end-to-end pipeline that turns Spotify listening history into a clean, validated
PostgreSQL warehouse for SQL analysis and Power BI dashboards.

```
Spotify export JSON ─┐                                    ┌─► PostgreSQL (core tables + audit)
Spotify Web API ─────┼─► extract ─► clean ─► validate ─► build ─► load ─┤
sample generator ────┘                │                     └─► reporting views ─► Power BI
                                      └─► quarantine CSV + data-quality report
```

**Stack:** Python 3.11+, Pandas, PostgreSQL 16, psycopg 3, SQL, Power BI.

## Features

- **Two export formats:** the extended streaming history (`Streaming_History_Audio_*.json`)
  and the short account-data format (`StreamingHistory_music_*.json`).
- **Optional API enrichment:** duration, popularity, release dates, genres and audio
  features from the Spotify Web API, plus recently played tracks.
- **Cleaning:** Unicode and whitespace normalisation, UTC timestamps, platform
  bucketing, merged artist-name variants (`"  RADIOHEAD "` becomes `Radiohead`), one
  name per track URI, and podcasts filtered out.
- **Validation:** 20 checks covering nulls, ranges, future dates, malformed URIs,
  duplicates, inconsistent metadata and referential integrity. Bad rows are
  quarantined with reasons instead of failing the run. The run aborts only if the
  quarantine rate passes a threshold (5% by default).
- **Idempotent loads:** rows are COPYed into staging tables, then set-based
  `INSERT … ON CONFLICT` upserts run in one transaction. Re-running the same files
  adds nothing.
- **Audit trail:** every run is logged in `etl_runs`, and every check result in
  `data_quality_results`.
- **Analysis layer:** eight reporting views for Power BI and ten example queries (window
  functions, gaps-and-islands streaks, sessionisation).
- **Tests:** 31 pytest tests (unit tests plus PostgreSQL integration tests) and a
  GitHub Actions CI workflow.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env

docker compose up -d                       # PostgreSQL 16 on localhost:5432
python -m src.pipeline generate-sample     # synthetic export in data/raw/ (no Spotify account needed)
python -m src.pipeline run                 # extract → transform → validate → load
psql postgresql://spotify:spotify@localhost/spotify -f sql/analysis/queries.sql
```

Use `python -m src.pipeline run --dry-run` to run everything except the database load.
It still writes the CSVs and the data-quality report.

### Using your own Spotify data

1. Request your data at <https://www.spotify.com/account/privacy/>. For full detail,
   choose *Extended streaming history*.
2. Unzip the export into `data/raw/`. The folder is git-ignored.
3. `python -m src.pipeline run`

### Enriching from the Spotify API (optional)

1. Create an app at <https://developer.spotify.com/dashboard> and put the client
   ID, secret and redirect URI in `.env`.
2. `python -m src.pipeline run --enrich` fetches track, artist and genre metadata
   and caches it as `data/raw/metadata_api_*.json`. Later runs pick that file up
   automatically.
3. For recently played tracks, run `python -m src.pipeline auth`, approve access,
   then run `python -m src.pipeline auth --code <code>` and save the refresh token
   in `.env`. After that, use `run --recently-played`.

> Spotify restricted the audio-features endpoint for apps created after November 2024.
> If your app can't use it, the pipeline logs a warning and continues without audio features.

## CLI

| Command | What it does |
|---|---|
| `generate-sample [--plays N] [--seed S]` | Writes a deterministic synthetic export with deliberate data-quality issues |
| `init-db` | Creates the tables and reporting views (safe to re-run) |
| `run [--input PATH] [--metadata FILE] [--enrich] [--recently-played] [--dry-run] [--max-error-rate R]` | Runs the pipeline |
| `auth [--code CODE]` | One-time OAuth step to get a refresh token |

## Outputs of each run

| Where | What |
|---|---|
| `data/processed/*.csv` | Clean tables as loaded (listens, songs, artists, albums, genres, artist_genres, audio_features) |
| `data/interim/quarantine_<ts>.csv` | Rejected rows, with a `reasons` column |
| `data/interim/dq_report_<ts>.json` | Every check result, plus transform statistics |
| `logs/pipeline.log` | Rotating run log |
| `etl_runs`, `data_quality_results` | The same audit data, in PostgreSQL |

## Project layout

```
src/
  extract/    streaming_history.py (export readers), spotify_api.py (API client), sample_data.py
  transform/  clean.py (cleaning, harmonisation, dimension building)
  validate/   checks.py (data-quality checks and quarantine)
  load/       postgres.py (COPY to staging, upserts, run audit)
  utils/      config, logging, text helpers
  pipeline.py CLI entry point
sql/
  ddl/        schema.sql (core tables and audit tables)
  dml/        staging.sql, load_from_staging.sql (set-based upserts)
  analysis/   views.sql (Power BI views), queries.sql (example analysis)
dashboards/   Power BI build guide
docs/         architecture.md, data-dictionary.md
tests/        pytest suite
```

## Tests

```bash
pytest -q                                          # unit tests; integration tests are skipped
TEST_POSTGRES_DB=spotify_test pytest -q            # also run the PostgreSQL tests (the DB is wiped)
ruff check src tests
```

## Documentation

- [Architecture](docs/architecture.md): flow, validation checkpoints, load strategy
- [Data dictionary](docs/data-dictionary.md): every table, column and view
- [Power BI guide](dashboards/README.md): connecting to the views and the suggested report pages
