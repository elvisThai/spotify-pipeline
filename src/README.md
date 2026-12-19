# Source Layout

| Package | Responsibility |
|---|---|
| `extract/` | Read Spotify exports (`streaming_history.py`), call the Web API (`spotify_api.py`), generate synthetic data (`sample_data.py`) |
| `transform/` | Clean plays, merge name variants, dedupe, build dimension tables (`clean.py`) |
| `validate/` | Data-quality checks, quarantine and reports (`checks.py`) |
| `load/` | COPY to staging, set-based upserts, run audit (`postgres.py`) |
| `utils/` | Config, logging, text helpers |
| `pipeline.py` | CLI that wires the steps together: `python -m src.pipeline --help` |
