from __future__ import annotations

import streamlit as st

from dashboard import charts, metrics
from dashboard.ui import date, duration, facts

plays = st.session_state["plays"]
artists = metrics.artist_table(plays)
half = metrics.artists_for_half(artists)

st.title(f"{half} of {len(artists):,} artists make up half your listening")

st.header("Rotation")
st.write("One stripe per week, darker for more minutes. Solid blocks are phases; "
         "gaps are weeks you didn't play them.")
top = artists.index[:15].tolist()
weekly = metrics.rotation(plays, top)
st.altair_chart(charts.rotation(weekly, top), theme=None, width="stretch")
with st.expander("Show the rotation as a table"):
    st.dataframe(
        weekly.assign(minutes=weekly["minutes"].round()), hide_index=True,
        column_config={
            "artist_name": "Artist",
            "week": st.column_config.DateColumn("Week of", format="D MMM YYYY"),
            "minutes": st.column_config.NumberColumn("Minutes", format="%d"),
        },
    )

st.header("Look up an artist")
name = st.selectbox("Artist", artists.index, label_visibility="collapsed")
artist = artists.loc[name]
left, right = st.columns([2, 3], gap="large")
with left:
    facts([
        ("Listened", duration(artist["hours"]), f"{artist['plays']:,} plays of {artist['tracks']} tracks"),
        ("Rank", f"{artists.index.get_loc(name) + 1} of {len(artists):,}", ""),
        ("First play", date(artist["first"]), ""),
        ("Last play", date(artist["last"]), ""),
    ])
with right:
    tracks = metrics.track_table(plays[plays["artist_name"] == name])
    st.dataframe(
        tracks[["track_name", "streams", "hours", "skip_rate"]].assign(
            skip_rate=tracks["skip_rate"].astype("Float64") * 100), hide_index=True, height="content",
        column_config={
            "track_name": st.column_config.TextColumn("Track", width="medium"),
            "streams": st.column_config.NumberColumn("Streams"),
            "hours": st.column_config.NumberColumn("Hours", format="%.1f"),
            "skip_rate": st.column_config.NumberColumn("Skipped", format="%.0f%%"),
        },
    )
