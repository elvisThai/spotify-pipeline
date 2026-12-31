from __future__ import annotations

import streamlit as st

from dashboard import data, metrics
from dashboard.ui import facts

RESULT = {"error": "Quarantined", "warning": "Warning", "info": "Note"}

runs = st.session_state["runs"]
run = runs.iloc[0]
rows = metrics.ledger(run)

if run["status"] == "failed":
    st.title("The last run was stopped before loading")
    st.error(run["details"].get("error", "See logs/pipeline.log"))
else:
    st.title(f"{rows['clean'] / rows['read']:.1%} of rows made it into the warehouse")
st.caption(f"Run {run['run_id']}, {run['started_at']:%-d %b %Y %H:%M}, {run['rows_loaded']:,} new plays")

left, right = st.columns([2, 3], gap="large")
with left:
    st.header("Every row accounted for")
    minus = "\N{MINUS SIGN}"
    facts([
        ("Rows read from the export", f"{rows['read']:,}", ""),
        ("Podcasts and other non-music", f"{minus}{rows['non_music']:,}", ""),
        ("Quarantined by an error check", f"{minus}{rows['quarantined']:,}", ""),
        ("Duplicates, once names are merged", f"{minus}{rows['duplicates']:,}", ""),
        ("Clean plays", f"{rows['clean']:,}", ""),
    ], kind="ledger")
with right:
    st.header("Runs")
    st.dataframe(
        runs[["run_id", "started_at", "status", "rows_quarantined", "rows_loaded"]], hide_index=True,
        column_config={
            "run_id": st.column_config.NumberColumn("Run", width="small"),
            "started_at": st.column_config.DatetimeColumn("Started", format="D MMM YYYY, HH:mm"),
            "status": "Status",
            "rows_quarantined": st.column_config.NumberColumn("Quarantined", format="localized"),
            "rows_loaded": st.column_config.NumberColumn("New plays", format="localized"),
        },
    )

st.header("Checks")
checks = data.checks(int(run["run_id"])).sort_values("failed_rows", ascending=False, kind="stable")
checks["check"] = checks["table_name"] + "." + checks["check_name"]
checks["result"] = checks["severity"].map(RESULT).where(checks["failed_rows"] > 0, "Passed")
st.dataframe(
    checks[["check", "result", "failed_rows", "total_rows", "message"]],
    hide_index=True, height="content",
    column_config={
        "check": "Check", "result": "Result",
        "failed_rows": st.column_config.NumberColumn("Rows caught", format="localized"),
        "total_rows": st.column_config.NumberColumn("Rows checked", format="localized"),
        "message": st.column_config.TextColumn("Detail", width="large"),
    },
)
