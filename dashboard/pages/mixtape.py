from __future__ import annotations

import streamlit as st

from dashboard import metrics
from dashboard.ui import cassette, tape_side, tracklist

LENGTHS = {"C60": 30, "C90": 45, "C120": 60}

plays = st.session_state["plays"]

left, right = st.columns([3, 2], gap="large", vertical_alignment="center")
with left:
    st.title("A tape from your own history")
    st.write("Side A is what you play now. Side B is what you used to play and then dropped. "
             "No artist gets more than two tracks a side.")
    length = st.segmented_control("Tape", LENGTHS, default="C90", required=True, label_visibility="collapsed")
    side_a, side_b = metrics.mixtape(plays, LENGTHS[length])
    st.download_button("Download tracklist", tracklist({"A": side_a, "B": side_b}), "mixtape.txt")
with right:
    cassette(length, side_a, side_b)

for column, letter, side in zip(st.columns(2, gap="large"), "AB", (side_a, side_b), strict=True):
    with column:
        tape_side(letter, side)
        if side.tracks.empty:
            st.caption("Nothing fits this side yet. It fills up as your history grows.")
