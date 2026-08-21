"""
Align WMS (~1-min) data to the Active Power 15-min timeline.

CRITICAL LEAKAGE RULE:
For the 15-min block labeled with timestamp T (representing the interval
[T, T+15min) in this plant's convention — verify this against the Time
Block definition before trusting it blindly), we must only aggregate WMS
readings from within that same interval [T, T+15min). We must NOT use
data from T+15min onward when building features "as of" T, and we must
NOT use a centered or backward-past-the-label window that accidentally
pulls in future minutes relative to when a real-time forecast would be
issued.

This module aggregates WMS data into the SAME interval as the power
label it's paired with (i.e., "what did the weather do during this
15-min generation block"), which is appropriate for a same-block
correlation model. If you intend the day-ahead/hour-ahead forecast to
use only *prior* blocks' weather to predict a *future* block's power
(a true forecasting setup rather than nowcasting), the lag/rolling
features built in features.py are what implement that — this module's
15-min aggregates are the base signal those lags are built from.
"""
import logging
from typing import Dict

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

WMS_AGG_MAP = {
    "ghi": "mean",
    "poa": "mean",
    "diffuse_radiation": "mean",
    "ambient_temp_c": "mean",
    "humidity_pct": "mean",
    "wind_speed_ms": "mean",
    "wind_direction_deg": "mean",  # NOTE: circular mean would be more correct;
                                     # flagged as a known simplification, see below
    "rain_mm": "sum",
}


def _circular_mean_deg(angles_deg: pd.Series) -> float:
    """Proper circular mean for wind direction to avoid the 359/1 degree
    averaging-to-180 artifact of a naive arithmetic mean."""
    angles_deg = angles_deg.dropna()
    if angles_deg.empty:
        return np.nan
    rad = np.deg2rad(angles_deg)
    mean_sin = np.sin(rad).mean()
    mean_cos = np.cos(rad).mean()
    mean_rad = np.arctan2(mean_sin, mean_cos)
    return float(np.rad2deg(mean_rad) % 360)


def aggregate_wms_to_15min(wms_df: pd.DataFrame) -> pd.DataFrame:
    """
    Bucket 1-min WMS rows into 15-min blocks labeled by the LEFT edge of
    the interval (i.e., label 06:00 covers [06:00, 06:15)), matching the
    convention implied by the Actual Power 'Time Slot' example in the spec.
    """
    df = wms_df.dropna(subset=["timestamp"]).copy()
    df["block_start"] = df["timestamp"].dt.floor("15min")

    # Real-world sensor exports sometimes contain corrupted/non-numeric
    # cells (e.g. a literal "NAN" string repeated many times, error codes,
    # blank placeholders) in columns that should be purely numeric. A
    # groupby().agg('mean') on an object-dtype column raises rather than
    # skipping these, so coerce every numeric WMS column explicitly here
    # and record how many values were unparseable per column.
    numeric_wms_cols = [
        c for c in WMS_AGG_MAP if c in df.columns and c != "wind_direction_deg"
    ] + (["wind_direction_deg"] if "wind_direction_deg" in df.columns else [])

    coercion_counts = {}
    for col in numeric_wms_cols:
        before_na = df[col].isna().sum()
        df[col] = pd.to_numeric(df[col], errors="coerce")
        after_na = df[col].isna().sum()
        n_newly_coerced = int(after_na - before_na)
        if n_newly_coerced:
            coercion_counts[col] = n_newly_coerced
            logger.warning(
                "%d non-numeric WMS '%s' values found and coerced to NaN "
                "before aggregation (e.g. corrupted cells, error codes, "
                "stray text).", n_newly_coerced, col,
            )

    agg_cols = {k: v for k, v in WMS_AGG_MAP.items() if k in df.columns and k != "wind_direction_deg"}
    grouped = df.groupby("block_start").agg(agg_cols)

    if "wind_direction_deg" in df.columns:
        wind_dir = df.groupby("block_start")["wind_direction_deg"].apply(_circular_mean_deg)
        grouped["wind_direction_deg"] = wind_dir

    # Track how many raw 1-min samples fed each 15-min block — low counts
    # indicate a data gap and should lower confidence in that block's features.
    grouped["n_wms_samples_in_block"] = df.groupby("block_start").size()

    grouped.rename_axis("timestamp", inplace=True)
    grouped.reset_index(inplace=True)

    if coercion_counts:
        grouped.attrs["wms_non_numeric_coercions"] = coercion_counts

    return grouped


def align_wms_and_power(wms_df: pd.DataFrame, power_df: pd.DataFrame) -> Dict:
    """
    Returns a dict with:
      - 'aligned': the merged 15-min DataFrame (power timeline is the
        master timeline — every power timestamp is preserved; WMS gaps
        become NaN feature rows rather than silently dropped rows)
      - 'report': alignment diagnostics
    """
    wms_15min = aggregate_wms_to_15min(wms_df)

    power_clean = power_df.dropna(subset=["timestamp"]).copy()

    merged = power_clean.merge(
        wms_15min, on="timestamp", how="left", indicator=True, suffixes=("", "_wms")
    )

    n_power_rows = len(power_clean)
    n_matched = int((merged["_merge"] == "both").sum())
    n_power_only = int((merged["_merge"] == "left_only").sum())

    merged.drop(columns=["_merge"], inplace=True)

    report = {
        "n_power_rows": n_power_rows,
        "n_wms_15min_blocks": int(len(wms_15min)),
        "n_matched_blocks": n_matched,
        "n_power_blocks_missing_wms": n_power_only,
        "pct_power_blocks_missing_wms": round(100 * n_power_only / max(n_power_rows, 1), 4),
        "power_time_range": [str(power_clean["timestamp"].min()), str(power_clean["timestamp"].max())],
        "wms_time_range": [str(wms_15min["timestamp"].min()), str(wms_15min["timestamp"].max())],
    }

    return {"aligned": merged, "report": report}