# Spotify listening history

Turns a Spotify data export into a validated PostgreSQL warehouse, and a dashboard worth looking at.

![Overview page: listening drawn as a vinyl record, with key facts beside it](docs/images/overview.png)

The angle on the record is the hour of day and each groove is a month, playing from the outside in.
Screenshots use the bundled sample data, which is made up.

## Run it

You need Docker. A Spotify account is optional.

```bash
docker compose up -d --build
docker compose run --rm pipeline generate-sample
docker compose run --rm pipeline run
```

Open <http://localhost:8501>.

**With your own data:** request *Extended streaming history* at
<https://www.spotify.com/account/privacy/>, unzip it into `data/raw/`, and skip the `generate-sample`
line. The short *Account data* export works too, with less detail. `data/raw/` is git-ignored.

<details>
<summary>Without Docker for the Python side</summary>

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
docker compose up -d postgres
python -m src.pipeline generate-sample
python -m src.pipeline run
streamlit run streamlit_app.py
```

</details>

## Dashboard

| Page | What it shows |
|---|---|
| **Overview** | The record, your longest sittings track by track, and how quickly you skip |
| **Artists** | A barcode per artist showing when they were in rotation, and a lookup for any artist |
| **Mixtape** | A C60, C90 or C120 filled from your history: current favourites on side A, forgotten ones on side B. The track list downloads with URIs you can paste into Spotify. |
| **Data quality** | A ledger that accounts for every row of the export, every check, and past runs |

![Mixtape page: a cassette and two sides of tracks](docs/images/mixtape.png)

![Artists page: weekly listening barcodes](docs/images/artists.png)

## Pipeline

```
extract  ->  clean  ->  validate  ->  build tables  ->  load  ->  PostgreSQL  ->  Streamlit
                           |
                           +-> quarantine CSV, data quality report
```

- **Clean:** normalises text and timestamps, merges artist spellings (`"  RADIOHEAD "` and `Radiohead`),
  drops podcasts.
- **Validate:** 20 checks. Bad rows are quarantined with the reason. The load stops if more than 5% of
  rows are quarantined.
- **Load:** `COPY` into staging tables, then upserts in one transaction. Running the same export twice
  adds nothing.
- **Audit:** every run and check result is stored next to the data.

| Command | What it does |
|---|---|
| `generate-sample [--plays N] [--seed S]` | Writes a made-up export with deliberate errors in it |
| `run [--input PATH] [--dry-run] [--max-error-rate R]` | Runs the pipeline. `--dry-run` skips the database. |
| `run --enrich` | Also fetches track lengths, genres and release dates from the Spotify API |
| `run --recently-played` | Also fetches your last 50 plays |
| `init-db` | Creates the tables and views without loading anything |
| `auth [--code CODE]` | Gets the refresh token that `--recently-played` needs |

Prefix with `docker compose run --rm pipeline` or `python -m src.pipeline`. The two API options need an app
from <https://developer.spotify.com/dashboard>, with its credentials in `.env` (see `.env.example`).
Spotify closed the audio-features endpoint to apps created after November 2024; the pipeline carries on
without it.

## Layout

```
src/            extract, transform, validate, load, and the command line (pipeline.py)
sql/            schema, staging upserts, reporting views, example queries
dashboard/      queries, metrics, charts and pages
streamlit_app.py
tests/
docs/           architecture.md, data-dictionary.md
```

## Tests

```bash
pytest
ruff check .
```

The database tests are skipped unless `TEST_POSTGRES_DB` names a throwaway database, which they wipe.
