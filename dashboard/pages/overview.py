from __future__ import annotations

import streamlit as st

from dashboard import charts, metrics
from dashboard.ui import date, duration, facts

plays = st.session_state["plays"]
hours = plays["hours_played"].sum()
artists = metrics.artist_table(plays)
tracks = metrics.track_table(plays)

st.title(f"{hours:,.0f} hours of music")
st.caption(f"{len(plays):,} plays, {date(plays['day'].min())} to {date(plays['day'].max())}")

left, right = st.columns([3, 2], gap="large", vertical_alignment="center")
with left:
    grid = metrics.record_grid(plays)
    chart = charts.record(grid, st.session_state["period"], f"{hours:,.0f} hours")
    with st.container(key="record"):
        st.altair_chart(chart, theme=None, alt="Minutes played by hour of day, one ring per stretch of time")
with right:
    by_day = plays.groupby("day")["hours_played"].sum()
    by_hour = plays.groupby("hour")["hours_played"].sum()
    top_track, top_artist = tracks.iloc[0], artists.iloc[0]
    facts([
        ("Top artist", artists.index[0], duration(top_artist["hours"])),
        ("Top track", top_track["track_name"], f"{top_track['artist_name']}, {top_track['streams']} streams"),
        ("Busiest hour", f"{by_hour.idxmax():02d}:00", f"{by_hour.max() / hours:.0%} of all listening"),
        ("Biggest day", date(by_day.idxmax()), duration(by_day.max())),
        ("Longest streak", f"{metrics.longest_streak(plays['day'])} days", ""),
        ("Different tracks", f"{len(tracks):,}", f"by {len(artists):,} artists"),
    ])
    unit = metrics.ring_unit(plays)
    st.caption(f"The record plays from the outside in. Each groove is one {unit}, starting at the rim, "
               "and one turn is a day, with midnight at the top. Brighter means more minutes.")
with st.expander("Show the record as a table"):
    st.dataframe(metrics.record_table(grid), hide_index=True)

st.header("Longest sittings")
sittings = metrics.longest_sessions(plays)
choice = st.segmented_control(
    "Sitting", range(len(sittings)), default=0, required=True, label_visibility="collapsed",
    format_func=lambda i: date(sittings[i]["day"].iloc[0]),
)
sitting = sittings[choice]
skipped = int(sitting["skipped"].fillna(False).sum())
st.write(f"{duration(sitting['hours_played'].sum())} of music: {len(sitting)} tracks, {skipped} skipped. "
         "Each block is a track: as wide as the time it played, and as tall as how often you stream it. "
         "Tall stretches are old favourites, low ones are you trying things out.")
st.altair_chart(charts.sitting(sitting, tracks["streams"]), theme=None, width="stretch")

seconds = metrics.seconds_before_skip(plays)
if len(seconds):
    st.header("How long a track gets")
    st.write(f"You skip {plays['skipped'].mean():.0%} of plays, and half of those are gone "
             f"within {seconds.median():.0f} seconds.")
    st.altair_chart(charts.skip_histogram(seconds, seconds.median()), theme=None, width="stretch")
