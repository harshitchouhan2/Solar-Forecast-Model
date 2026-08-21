"""
Load the 15-minute Actual Power dataset.

Actual headers: Date, Time Slot, Time Block, Active Power
Example row:    01-Aug-22, 06:00, 25, 0

Per project spec: construct the real timestamp from Date + Time Slot.
Do NOT assume Date alone carries time info, and do NOT assume this
timeline already matches the WMS timeline.
"""
import logging
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

EXPECTED_COLUMNS = ["Date", "Time Slot", "Time Block", "Active Power"]

COLUMN_RENAME_MAP = {
    "Date": "date_raw",
    "Time Slot": "time_slot_raw",
    "Time Block": "time_block",
    "Active Power": "active_power_mw",
}


def load_power_data(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Actual Power file not found: {path}")

    logger.info("Reading Actual Power file: %s", path.name)
    df = pd.read_excel(path, engine="openpyxl")

    missing_cols = set(EXPECTED_COLUMNS) - set(df.columns)
    if missing_cols:
        raise ValueError(
            f"{path.name}: missing expected columns {sorted(missing_cols)}. "
            f"Found columns: {list(df.columns)}"
        )

    extra_cols = set(df.columns) - set(EXPECTED_COLUMNS)
    if extra_cols:
        logger.warning("%s: unexpected extra columns, dropping: %s",
                        path.name, sorted(extra_cols))

    df = df[EXPECTED_COLUMNS].copy()
    df.rename(columns=COLUMN_RENAME_MAP, inplace=True)

    # --- Construct real timestamp from Date + Time Slot -------------------
    # Excel can hand these back as several different underlying types
    # depending on how the source file was authored/exported:
    #   - date_raw as a real datetime64 (date only, time=00:00) OR a string
    #   - time_slot_raw as a real datetime64 ANCHORED TO AN ARBITRARY EXCEL
    #     "zero date" (commonly 1899-12-30 or, as seen here, 1900-01-29)
    #     with only the time-of-day component meaningful, OR a "HH:MM"
    #     string, OR a datetime.time object.
    # String-concatenating date_raw and time_slot_raw is only correct when
    # BOTH are plain strings — it silently produces garbage (e.g.
    # "2022-08-01 1900-01-29 00:00:00") when either is a real datetime.
    # We therefore extract the DATE part from date_raw and the TIME-OF-DAY
    # part from time_slot_raw separately, using each column's actual dtype,
    # then combine them as proper date/time objects (never as strings).
    logger.info(
        "Sample raw date_raw/time_slot_raw dtypes: %s / %s. First 5 raw values:\n%s",
        df["date_raw"].dtype, df["time_slot_raw"].dtype,
        df[["date_raw", "time_slot_raw"]].head(5).to_string(),
    )

    def _extract_date_part(col: pd.Series) -> pd.Series:
        if pd.api.types.is_datetime64_any_dtype(col):
            return col.dt.date
        return pd.to_datetime(col.astype(str).str.strip(), format="%d-%b-%y", errors="coerce").dt.date

    def _extract_time_part(col: pd.Series) -> pd.Series:
        if pd.api.types.is_datetime64_any_dtype(col):
            # Only the time-of-day is meaningful; the date component is an
            # Excel serial-date artifact and must be discarded, not parsed.
            return col.dt.time
        sample = col.dropna().iloc[0] if col.notna().any() else None
        if hasattr(sample, "hour"):  # already a time/datetime-like object
            return col.map(lambda v: v if pd.isna(v) else (v.time() if hasattr(v, "time") else v))
        return pd.to_datetime(col.astype(str).str.strip(), format="%H:%M", errors="coerce").dt.time

    date_part = _extract_date_part(df["date_raw"])
    time_part = _extract_time_part(df["time_slot_raw"])

    def _combine(d, t):
        if pd.isna(d) or pd.isna(t):
            return pd.NaT
        return pd.Timestamp.combine(d, t)

    df["timestamp"] = [
        _combine(d, t) for d, t in zip(date_part, time_part)
    ]
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")

    n_unparsed = int(df["timestamp"].isna().sum())
    if n_unparsed:
        sample_bad = df.loc[df["timestamp"].isna(), ["date_raw", "time_slot_raw"]].head(10)
        logger.error(
            "%d Actual Power rows failed timestamp construction from the "
            "extracted date/time parts. Sample unparseable date_raw/"
            "time_slot_raw values:\n%s",
            n_unparsed, sample_bad.to_string(),
        )

    df.sort_values("timestamp", inplace=True, kind="mergesort")

    n_before = len(df)
    df.drop_duplicates(subset=["timestamp"], keep="first", inplace=True)
    n_dupes = n_before - len(df)
    if n_dupes:
        logger.warning("%d duplicate Actual Power timestamps found (kept first).", n_dupes)

    df.reset_index(drop=True, inplace=True)
    return df