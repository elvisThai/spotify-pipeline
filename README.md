# Spotify ETL & Data Validation Pipeline

Project skeleton for an end-to-end Spotify ETL pipeline built with Python, SQL, PostgreSQL, Pandas, and Power BI.

## Planned Scope

- Ingest Spotify listening history and related metadata
- Clean and transform raw data before loading
- Validate duplicates, nulls, schema issues, and inconsistent metadata
- Store curated data in PostgreSQL
- Analyze trends with SQL and Power BI

## Initial Structure

- `src/` for pipeline code
- `sql/` for schema, staging, and analysis queries
- `data/` for raw, interim, and processed datasets
- `notebooks/` for exploration and validation checks
- `dashboards/` for Power BI assets
- `tests/` for future validation and pipeline tests
- `docs/` for project notes, assumptions, and architecture

## Setup Files Included

- `.gitignore`
- `.env.example`
- `requirements.txt`
- `pyproject.toml`

## Next Steps

1. Define source extraction strategy for Spotify API and exports
2. Design PostgreSQL schema for songs, artists, genres, history, and audio features
3. Build data cleaning and validation modules
4. Create load process and SQL analysis queries
5. Add Power BI dashboard assets and documentation
