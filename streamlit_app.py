"""Dashboard entry point: `streamlit run streamlit_app.py`."""

from __future__ import annotations

from pathlib import Path

import psycopg
import streamlit as st

from dashboard import data, metrics

HERE = Path(__file__).parent / "dashboard"

st.set_page_config(page_title="Listening history", page_icon=":material/album:", layout="wide")
st.html(HERE / "style.css")

page = st.navigation(
    [
        st.Page(HERE / "pages/overview.py", title="Overview", default=True),
        st.Page(HERE / "pages/artists.py", title="Artists"),
        st.Page(HERE / "pages/mixtape.py", title="Mixtape"),
        st.Page(HERE / "pages/quality.py", title="Data quality"),
    ],
    position="top",
)

try:
    runs = data.runs()
except psycopg.OperationalError:
    st.title("Can't reach PostgreSQL")
    st.write("Start it, then reload this page.")
    st.code("docker compose up -d postgres", language="bash")
    st.stop()
except psycopg.errors.UndefinedTable:
    runs = None

if runs is None or runs.empty:
    st.title("No listening history yet")
    st.write("Load the sample data, or put your own Spotify export in data/raw and skip the first line.")
    st.code("docker compose run --rm pipeline generate-sample\n"
            "docker compose run --rm pipeline run", language="bash")
    st.caption("Outside Docker, replace `docker compose run --rm pipeline` with `python -m src.pipeline`.")
    st.stop()

st.session_state["runs"] = runs
if "period" in st.session_state:
    # Streamlit forgets a widget's value on pages that don't draw it; this keeps the choice.
    st.session_state["period"] = st.session_state["period"]

if page.title != "Data quality":
    plays = data.plays(int(runs["run_id"].iloc[0]), st.context.timezone or "UTC")
    if plays.empty:
        st.title("The warehouse is empty")
        st.write("The last run loaded nothing. The Data quality page says why.")
        st.stop()
    if page.title != "Mixtape":  # a tape is always made from the whole history
        st.session_state.setdefault("period", metrics.ALL_TIME)
        st.segmented_control("Period", metrics.periods(plays), required=True, key="period",
                             label_visibility="collapsed")
        plays = metrics.in_period(plays, st.session_state["period"])
    st.session_state["plays"] = plays

page.run()
