# Power BI Dashboard

The `.pbix` file isn't in the repo: build it in Power BI Desktop with the steps below.
Every measure here reads from the reporting views in `sql/analysis/views.sql`, so
the report doesn't need any modelling beyond what's listed.

## 1. Connect

1. Run the pipeline so the database has data (`python -m src.pipeline run`).
2. In Power BI Desktop, go to **Get Data → PostgreSQL database**.
   - Server: `localhost:5432`
   - Database: `spotify`
   - Data connectivity mode: Import
3. Select these views:
   - `vw_listening_fact`
   - `vw_artist_summary`
   - `vw_track_summary`
   - `vw_genre_monthly`
   - `vw_listening_heatmap`
   - `vw_audio_profile_monthly`
   - `vw_data_quality_latest`

## 2. Model

- Mark a date table: `Calendar = CALENDARAUTO()`, then relate
  `Calendar[Date]` → `vw_listening_fact[played_date]`.
- Relate `vw_artist_summary[artist_id]` → `vw_listening_fact[artist_id]` (one-to-many).
- Relate `vw_track_summary[song_id]` → `vw_listening_fact[song_id]` (one-to-many).

### Measures (DAX)

```DAX
Plays            = COUNTROWS(vw_listening_fact)
Streams          = CALCULATE([Plays], vw_listening_fact[is_stream] = TRUE())
Hours Listened   = DIVIDE(SUM(vw_listening_fact[minutes_played]), 60)
Unique Artists   = DISTINCTCOUNT(vw_listening_fact[artist_id])
Unique Tracks    = DISTINCTCOUNT(vw_listening_fact[song_id])
Skip Rate        = DIVIDE(CALCULATE([Plays], vw_listening_fact[skipped] = TRUE()),
                          CALCULATE([Plays], NOT ISBLANK(vw_listening_fact[skipped])))
Hours MoM %      = VAR prev = CALCULATE([Hours Listened], DATEADD('Calendar'[Date], -1, MONTH))
                   RETURN DIVIDE([Hours Listened] - prev, prev)
```

## 3. Report pages

| Page | Visuals |
|---|---|
| **Overview** | KPI cards (Hours Listened, Streams, Unique Artists, Skip Rate); line chart of hours by month with MoM %; top-10 artists bar chart |
| **Artists & Tracks** | Table from `vw_artist_summary` (minutes, plays, skip rate, first played); top tracks from `vw_track_summary`; slicers for year and platform |
| **Habits** | Matrix heatmap from `vw_listening_heatmap` (rows `day_name` sorted by `day_of_week`, columns `hour_of_day`, values `plays`, conditional formatting); donut chart of plays by platform |
| **Genres & Mood** | Stacked area of `vw_genre_monthly` minutes by genre; line chart of `avg_valence` / `avg_energy` / `avg_danceability` from `vw_audio_profile_monthly` |
| **Data Quality** | Table from `vw_data_quality_latest` with conditional formatting on `failed_pct` and `severity`; cards for quarantined and loaded rows from the latest run |

## 4. Refresh

Re-run the pipeline, then click **Refresh** in Power BI. The load is idempotent,
so re-processing the same export doesn't double-count plays.

Save the finished report here as `spotify_dashboard.pbix`, and add screenshots under
`dashboards/screenshots/` for the project README.
