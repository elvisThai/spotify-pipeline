"""The numbers behind each page. Plain pandas, no Streamlit, so all of it is unit tested."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

STREAM_MS = 30_000  # Spotify counts a stream from 30 seconds
SESSION_GAP = pd.Timedelta(minutes=30)


# --- period ---------------------------------------------------------------

ALL_TIME = "All time"
LAST_90 = "Last 90 days"


def periods(plays: pd.DataFrame) -> list[str]:
    years = sorted(plays["day"].dt.year.unique(), reverse=True)
    return [ALL_TIME, *map(str, years), LAST_90]


def in_period(plays: pd.DataFrame, period: str) -> pd.DataFrame:
    if period == ALL_TIME:
        return plays
    if period == LAST_90:
        return plays[plays["day"] > plays["day"].max() - pd.Timedelta(days=90)]
    return plays[plays["day"].dt.year == int(period)]


# --- overview -------------------------------------------------------------

def longest_streak(days: pd.Series) -> int:
    """Longest run of consecutive days with at least one play."""
    unique = pd.Series(sorted(days.unique()))
    islands = unique - pd.to_timedelta(range(len(unique)), unit="D")
    return int(islands.value_counts().max())


def ring_unit(plays: pd.DataFrame) -> str:
    """Time covered by one ring of the record: enough rings to see change, few enough to read."""
    months = (plays["day"].max() - plays["day"].min()).days / 30.4
    if months <= 4:
        return "week"
    if months <= 26:
        return "month"
    return "quarter" if months <= 72 else "year"


def record_grid(plays: pd.DataFrame) -> pd.DataFrame:
    """Minutes per (ring, hour of day), with every hour present. Ring 0 is the oldest."""
    unit = ring_unit(plays)
    freq = {"week": "W-SUN", "month": "M", "quarter": "Q", "year": "Y"}[unit]
    ring = plays["day"].dt.to_period(freq)
    rings = pd.period_range(ring.min(), ring.max(), freq=freq)
    grid = (
        (plays["hours_played"] * 60).groupby([ring.rename("ring"), plays["hour"]]).sum()
        .reindex(pd.MultiIndex.from_product([rings, range(24)], names=["ring", "hour"]), fill_value=0)
        .rename("minutes").reset_index()
    )
    label = {
        "week": lambda p: f"Week of {p.start_time:%-d %b %Y}",
        "month": lambda p: f"{p.start_time:%b %Y}",
        "quarter": lambda p: f"Q{p.quarter} {p.year}",
        "year": lambda p: str(p.year),
    }[unit]
    return grid.assign(index=grid["ring"].map({p: i for i, p in enumerate(rings)}),
                       ring=grid["ring"].map(label))


def with_sessions(plays: pd.DataFrame) -> pd.DataFrame:
    """Number the listening sessions. A new one starts after 30 minutes of silence."""
    df = plays.sort_values("played_at")
    silence = df["started_at"] - df["played_at"].shift()
    return df.assign(session=(silence > SESSION_GAP).cumsum())


def longest_sessions(plays: pd.DataFrame, n: int = 5) -> list[pd.DataFrame]:
    df = with_sessions(plays)
    top = df.groupby("session")["hours_played"].sum().nlargest(n).index
    return [df[df["session"] == s] for s in top]


def record_table(grid: pd.DataFrame) -> pd.DataFrame:
    """The record as a plain table: one row per groove, one column per hour."""
    wide = grid.pivot(index="index", columns="hour", values="minutes").round().astype(int)
    wide.columns = [f"{h:02d}" for h in wide.columns]
    wide.insert(0, "Groove", grid.drop_duplicates("index").set_index("index")["ring"])
    return wide


def seconds_before_skip(plays: pd.DataFrame) -> pd.Series:
    return plays.loc[plays["skipped"].fillna(False), "ms_played"].astype(float) / 1000


# --- artists --------------------------------------------------------------

def artist_table(plays: pd.DataFrame) -> pd.DataFrame:
    return (
        plays.groupby("artist_name")
        .agg(hours=("hours_played", "sum"), plays=("song_id", "size"), tracks=("song_id", "nunique"),
             skip_rate=("skipped", "mean"), first=("day", "min"), last=("day", "max"))
        .sort_values("hours", ascending=False)
    )


def artists_for_half(artists: pd.DataFrame) -> int:
    """How many of the top artists it takes to cover half of all listening."""
    share = artists["hours"].cumsum() / artists["hours"].sum()
    return int((share < 0.5).sum()) + 1


def rotation(plays: pd.DataFrame, artists: list[str]) -> pd.DataFrame:
    """Minutes per artist per week, for the given artists."""
    df = plays[plays["artist_name"].isin(artists)]
    week = df["day"].dt.to_period("W-SUN").dt.start_time.rename("week")
    weekly = (df["hours_played"] * 60).groupby([df["artist_name"], week]).sum()
    return weekly.rename("minutes").reset_index()


def track_table(plays: pd.DataFrame) -> pd.DataFrame:
    return (
        plays.assign(stream=plays["ms_played"] >= STREAM_MS)
        .groupby("song_id")
        .agg(track_name=("track_name", "first"), artist_name=("artist_name", "first"),
             track_uri=("track_uri", "first"), streams=("stream", "sum"), hours=("hours_played", "sum"),
             skip_rate=("skipped", "mean"), last=("day", "max"),
             # Without catalogue data the longest play is the best guess at the length.
             length_ms=("duration_ms", "max"), longest_ms=("ms_played", "max"))
        .assign(length_ms=lambda d: d["length_ms"].fillna(d["longest_ms"]).astype("int64"))
        .drop(columns="longest_ms")
        .sort_values(["streams", "hours"], ascending=False)
    )


# --- mixtape --------------------------------------------------------------

@dataclass
class Side:
    title: str
    note: str
    minutes: int
    tracks: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def length_ms(self) -> int:
        return int(self.tracks["length_ms"].sum()) if len(self.tracks) else 0


def fill_side(ranked: pd.DataFrame, minutes: int, per_artist: int = 2) -> pd.DataFrame:
    """Take tracks in order while they fit, with a cap per artist so nobody owns the side."""
    left, chosen, seen = minutes * 60_000, [], {}
    for song_id, artist, length in zip(ranked.index, ranked["artist_name"], ranked["length_ms"], strict=True):
        if length <= left and seen.get(artist, 0) < per_artist:
            chosen.append(song_id)
            seen[artist] = seen.get(artist, 0) + 1
            left -= length
    return ranked.loc[chosen]


def mixtape(plays: pd.DataFrame, side_minutes: int = 45) -> tuple[Side, Side]:
    """Side A is what you play now; side B is what you used to play and then dropped."""
    tracks = track_table(plays)
    tracks = tracks[(tracks["length_ms"] > 0) & (tracks["streams"] > 0)]
    end = plays["day"].max()
    quiet = min(90, (end - plays["day"].min()).days // 4)
    recent = plays[plays["day"] > end - pd.Timedelta(days=quiet)]
    now = track_table(recent)
    now = now[(now["streams"] > 0) & (now["length_ms"] > 0)]
    dropped = tracks[(tracks["last"] <= end - pd.Timedelta(days=quiet)) & (tracks["streams"] >= 3)]
    return (
        Side("Heavy rotation", f"Most played in the last {quiet} days", side_minutes,
             fill_side(now, side_minutes)),
        Side("Lost and found", f"Old favourites you haven't played for {quiet} days", side_minutes,
             fill_side(dropped, side_minutes)),
    )


# --- data quality ---------------------------------------------------------

def ledger(run: pd.Series) -> dict[str, int]:
    """Account for every extracted row: what came in, what was taken out, what was left."""
    t = run["details"]["transform"]
    removed = {
        "non_music": t["non_music_dropped"],
        "quarantined": int(run["rows_quarantined"]),
        "duplicates": t["duplicates_dropped"],
    }
    return {"read": t["raw_rows"], **removed, "clean": t["raw_rows"] - sum(removed.values())}
