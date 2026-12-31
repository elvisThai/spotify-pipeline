"""Small HTML pieces. Every value is escaped: track and artist names are untrusted text."""

from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st

from .charts import ACCENT, FONT, INK, MUTED
from .metrics import Side


def clock(ms: float) -> str:
    minutes, seconds = divmod(round(ms / 1000), 60)
    return f"{minutes}:{seconds:02d}"


def duration(hours: float) -> str:
    h, m = divmod(round(hours * 60), 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


def date(day: pd.Timestamp) -> str:
    return f"{day.day} {day:%b %Y}"


def facts(rows: list[tuple[str, str, str]], kind: str = "") -> None:
    """A plain label/value list; the third item is an optional second line."""
    body = ""
    for label, value, note in rows:
        small = f"<small>{escape(note)}</small>" if note else ""
        body += f"<div><dt>{escape(label)}</dt><dd>{escape(value)}{small}</dd></div>"
    st.html(f'<dl class="facts {kind}">{body}</dl>')


def tape_side(letter: str, side: Side) -> None:
    items = "".join(
        f'<li data-side="{letter}"><div>{escape(t.track_name)}<small>{escape(t.artist_name)}</small></div>'
        f"<time>{clock(t.length_ms)}</time></li>"
        for t in side.tracks.itertuples()
    )
    st.html(
        f'<section class="side"><header><h3>{escape(side.title)}</h3>'
        f"<span>{clock(side.length_ms)} of {side.minutes}:00</span></header>"
        f"<p>{escape(side.note)}</p><ol>{items}</ol></section>"
    )


def cassette(name: str, a: Side, b: Side) -> None:
    """A line drawing of the tape. Each reel is wound as full as its side."""
    def reel(x: int, side: Side) -> str:
        wound = 17 + 25 * min(side.length_ms / (side.minutes * 60_000), 1)
        teeth = "".join(f'<rect x="{x - 1.5}" y="101" width="3" height="5" transform="rotate({d} {x} 112)"/>'
                        for d in range(0, 360, 60))
        return (f'<circle cx="{x}" cy="112" r="{wound:.1f}" fill="{INK}"/>'
                f'<circle cx="{x}" cy="112" r="12" fill="#fff"/><g fill="{INK}">{teeth}</g>')

    svg = f"""
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 340 220" font-family="{FONT}" font-size="13">
      <rect x="1.5" y="1.5" width="337" height="217" rx="12" fill="#fff" stroke="{INK}" stroke-width="2"/>
      <rect x="22" y="20" width="296" height="142" rx="6" fill="{ACCENT}"/>
      <rect x="34" y="30" width="272" height="30" rx="2" fill="#fff"/>
      <text x="44" y="50" font-weight="600" fill="{INK}">{escape(a.title)} / {escape(b.title)}</text>
      <text x="296" y="50" text-anchor="end" fill="{MUTED}">{escape(name)}</text>
      <rect x="62" y="68" width="216" height="88" rx="44" fill="#fff"/>
      {reel(108, a)}{reel(232, b)}
      <g fill="none" stroke="{INK}" stroke-width="2">
        <path d="M74 218 L86 178 H254 L266 218"/>
        <circle cx="112" cy="200" r="5"/><circle cx="228" cy="200" r="5"/>
      </g>
    </svg>"""
    st.image(svg.strip(), width="stretch")


def tracklist(sides: dict[str, Side]) -> str:
    """The tape as plain text, with track URIs that Spotify accepts pasted into a playlist."""
    lines: list[str] = []
    for letter, side in sides.items():
        lines += [f"Side {letter}: {side.title}", ""]
        lines += [f"{letter}{i}  {t.artist_name} - {t.track_name}  ({clock(t.length_ms)})"
                  for i, t in enumerate(side.tracks.itertuples(), 1)]
        lines.append("")
    uris = [u for s in sides.values() if len(s.tracks) for u in s.tracks["track_uri"].dropna()]
    if uris:
        lines += ["Paste these into a playlist in the Spotify desktop app:", "", *uris, ""]
    return "\n".join(lines)
