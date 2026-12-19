# Notebooks

Use this folder for exploratory analysis and prototyping. Useful starting points:

- `data/processed/*.csv`: the clean tables from the last run (no database needed).
- `data/interim/dq_report_*.json` and `quarantine_*.csv`: what validation rejected, and why.
- The reporting views, for example
  `pd.read_sql("select * from vw_listening_fact", psycopg.connect(PostgresConfig().conninfo()))`.
