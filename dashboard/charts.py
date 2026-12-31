"""Altair charts. One accent colour; everything else is ink, grey or white."""

from __future__ import annotations

import math

import altair as alt
import pandas as pd

ACCENT = "#d6431a"
INK = "#191919"
MUTED = "#6b6b6b"
GREY = "#c4c4c1"
RULE = "#e4e4e2"
VINYL = "#141414"
# One hue, dark to light: silence sinks into the vinyl, busy hours glow.
GROOVES = ["#1f1a18", "#5e2411", "#a83515", "#ec5a2c", "#ffb193"]
WEEKS = ["#fbe3da", "#f0a183", "#d6431a", "#7d220a"]
FONT = "Helvetica Neue, Helvetica, Arial, sans-serif"


def _style(chart: alt.TopLevelMixin) -> alt.TopLevelMixin:
    return (
        chart.configure(font=FONT, background="transparent")
        .configure_view(stroke=None)
        .configure_axis(labelColor=MUTED, titleColor=MUTED, labelFontSize=12, titleFontSize=12,
                        titleFontWeight="normal", gridColor=RULE, domainColor=GREY, ticks=False,
                        labelPadding=8, titlePadding=12)
        .configure_legend(labelColor=MUTED, titleColor=MUTED, labelFontSize=12, titleFontSize=12,
                          titleFontWeight="normal")
    )


def _scale_legend(title: str) -> alt.Legend:
    return alt.Legend(title=title, orient="bottom", gradientLength=160, gradientThickness=6, tickCount=2)


def record(grid: pd.DataFrame, title: str, subtitle: str, size: int = 520) -> alt.TopLevelMixin:
    """Listening as a vinyl record: the angle is the hour of day, each groove is a slice of time.

    Like a real record it plays from the outside in, so the oldest groove is on the rim.
    """
    disc, first, last = size / 2 - 26, size / 2 - 36, size * 0.17
    rings = grid["index"].max() + 1
    step = (first - last) / rings
    turn = 2 * math.pi / 24
    df = grid.assign(
        a0=grid["hour"] * turn, a1=(grid["hour"] + 1) * turn,
        r0=first - grid["index"] * step, r1=first - (grid["index"] + 1) * step + min(1.5, step * 0.2),
        clock=grid["hour"].map(lambda h: f"{h:02d}:00 to {(h + 1) % 24:02d}:00"),
    )
    one = alt.Data(values=[{}])
    vinyl = alt.Chart(one).mark_arc(theta=0, theta2=2 * math.pi, outerRadius=disc, color=VINYL)
    grooves = alt.Chart(df).mark_arc().encode(
        theta=alt.Theta("a0:Q", scale=None, stack=None), theta2="a1:Q",
        radius=alt.Radius("r0:Q", scale=None, stack=None), radius2="r1:Q",
        color=alt.Color("minutes:Q", scale=alt.Scale(type="sqrt", range=GROOVES, interpolate="lab"),
                        legend=_scale_legend("Minutes played")),
        tooltip=[alt.Tooltip("minutes:Q", format=",.0f", title="Minutes"),
                 alt.Tooltip("ring:N", title="Groove"), alt.Tooltip("clock:N", title="Time of day")],
    )
    label = alt.Chart(one).mark_arc(theta=0, theta2=2 * math.pi, outerRadius=last - 8, color=ACCENT)
    hole = alt.Chart(one).mark_arc(theta=0, theta2=2 * math.pi, outerRadius=4, color="white")
    name = alt.Chart(one).mark_text(fontSize=22, fontWeight=600, color="white", dy=-30).encode(
        text=alt.value(title))
    length = alt.Chart(one).mark_text(fontSize=13, color="white", dy=28).encode(text=alt.value(subtitle))
    ticks = pd.DataFrame({"hour": range(0, 24, 3)}).assign(
        angle=lambda d: d["hour"].replace(0, 24) * turn,  # Vega drops text at angle 0
        text=lambda d: d["hour"].map(lambda h: f"{h:02d}"),
    )
    clock = alt.Chart(ticks).mark_text(radius=disc + 14, fontSize=12, color=MUTED).encode(
        theta=alt.Theta("angle:Q", scale=None, stack=None), text="text:N")
    return _style(alt.layer(vinyl, grooves, label, hole, name, length, clock)
                  .properties(width=size, height=size, autosize=alt.AutoSizeParams(type="pad")))


def sitting(session: pd.DataFrame, streams: pd.Series) -> alt.TopLevelMixin:
    """One sitting as a skyline: width is time, height is how often the track gets streamed."""
    df = pd.DataFrame({
        "start": session["started_at"].dt.tz_localize(None),
        "end": session["played_at"].dt.tz_localize(None),
        "streams": session["song_id"].map(streams).fillna(0).astype(int),
        "track": session["track_name"], "artist": session["artist_name"],
        "result": session["skipped"].fillna(False).map({True: "Skipped", False: "Played"}),
    })
    base = alt.Chart(df).encode(
        x=alt.X("start:T", title=None, axis=alt.Axis(format="%H:%M", grid=False, tickCount=8)),
        y=alt.Y("streams:Q", title="Streams of this track", axis=alt.Axis(tickCount=4, domain=False)),
        color=alt.Color("result:N", scale=alt.Scale(domain=["Played", "Skipped"], range=[ACCENT, INK]),
                        legend=alt.Legend(title=None, orient="top", symbolType="stroke", symbolOpacity=1,
                                          symbolStrokeWidth=3)),
        tooltip=[alt.Tooltip("track:N", title="Track"), alt.Tooltip("artist:N", title="Artist"),
                 alt.Tooltip("start:T", format="%H:%M", title="Started"),
                 alt.Tooltip("streams:Q", format=",", title="Streams"),
                 alt.Tooltip("result:N", title="Result")],
    )
    played = base.transform_filter("datum.result == 'Played'")
    body = played.mark_rect(opacity=0.14, stroke="white", strokeWidth=1.5).encode(x2="end:T", y2=alt.datum(0))
    roof = played.mark_rule(strokeWidth=3).encode(x2="end:T")
    # A skip lasts seconds, too thin to see at this scale, so it gets a fixed-width line.
    skip = base.transform_filter("datum.result == 'Skipped'").mark_rule(strokeWidth=2).encode(y2=alt.datum(0))
    return _style(alt.layer(body, roof, skip).properties(height=220))


def skip_histogram(seconds: pd.Series, median: float, limit: int = 60) -> alt.TopLevelMixin:
    bins = pd.cut(seconds[seconds < limit], range(0, limit + 1, 2), right=False)
    counts = bins.value_counts(sort=False)
    df = pd.DataFrame({"start": [b.left for b in counts.index], "end": [b.right for b in counts.index],
                       "range": [f"{b.left} to {b.right} s" for b in counts.index],
                       "skips": counts.to_numpy()})
    bars = alt.Chart(df).mark_rect(color=ACCENT, cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
        x=alt.X("start:Q", title="Seconds into the track", scale=alt.Scale(domain=[0, limit], nice=False),
                axis=alt.Axis(grid=False, values=list(range(0, limit + 1, 15)))),
        x2="stop:Q",
        y=alt.Y("skips:Q", title="Skips", axis=alt.Axis(tickCount=4, domain=False)), y2=alt.datum(0),
        tooltip=[alt.Tooltip("skips:Q", format=",", title="Skips"), alt.Tooltip("range:N", title="After")],
    ).transform_calculate(stop="datum.end - 0.15")
    line = alt.Chart(pd.DataFrame({"x": [median]})).mark_rule(color=INK, strokeDash=[6, 4], strokeWidth=1.5)
    text = alt.Chart(pd.DataFrame({"x": [median], "label": [f"Median {median:.0f} s"]})).mark_text(
        align="left", dx=6, dy=8, baseline="top", color=INK, fontSize=12)
    return _style(alt.layer(bars, line.encode(x="x:Q"),
                            text.encode(x="x:Q", y=alt.value(0), text="label:N")).properties(height=220))


def rotation(weekly: pd.DataFrame, order: list[str]) -> alt.TopLevelMixin:
    """A barcode per artist: one stripe per week, darker for more minutes."""
    df = weekly.assign(week_end=weekly["week"] + pd.Timedelta(days=7))
    return _style(
        alt.Chart(df).mark_rect(height=18).encode(
            x=alt.X("week:T", title=None, scale=alt.Scale(nice=False),
                    axis=alt.Axis(grid=False, format="%b %Y", tickCount=8, domain=False)),
            x2="week_end:T",
            y=alt.Y("artist_name:N", sort=order, title=None,
                    axis=alt.Axis(labelColor=INK, labelFontSize=13, domain=False, labelLimit=200)),
            color=alt.Color("minutes:Q", scale=alt.Scale(range=WEEKS, interpolate="lab"),
                            legend=_scale_legend("Minutes in the week")),
            tooltip=[alt.Tooltip("minutes:Q", format=",.0f", title="Minutes"),
                     alt.Tooltip("artist_name:N", title="Artist"),
                     alt.Tooltip("week:T", format="%-d %b %Y", title="Week of")],
        ).properties(height=alt.Step(28))
    )
