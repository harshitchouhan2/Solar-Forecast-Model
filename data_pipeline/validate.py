"""
Data validation module.

Produces a structured report (dict, JSON-serializable) for both WMS and
Actual Power datasets. Deliberately does NOT drop or impute anything —
validation is read-only diagnostics. Cleaning/imputation decisions are
made explicitly and separately in clean.py, informed by this report.
"""
import logging
from typing import Dict, List

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def _expected_timeline(df: pd.DataFrame, freq_minutes: int) -> pd.DatetimeIndex:
    """Build the expected complete timeline at freq_minutes resolution,
    spanning from the first to the last valid timestamp in the data."""
    valid_ts = df["timestamp"].dropna()
    if valid_ts.empty:
        return pd.DatetimeIndex([])
    start, end = valid_ts.min(), valid_ts.max()
    return pd.date_range(start=start, end=end, freq=f"{freq_minutes}min")


def check_missing_timestamps(df: pd.DataFrame, freq_minutes: int) -> Dict:
    expected = _expected_timeline(df, freq_minutes)
    actual = pd.DatetimeIndex(df["timestamp"].dropna().unique())
    missing = expected.difference(actual)

    # Group missing timestamps into contiguous gap blocks for readability
    gaps: List[Dict] = []
    if len(missing) > 0:
        missing_sorted = missing.sort_values()
        gap_start = missing_sorted[0]
        prev = missing_sorted[0]
        step = pd.Timedelta(minutes=freq_minutes)
        for ts in missing_sorted[1:]:
            if ts - prev > step:
                gaps.append({
                    "gap_start": str(gap_start),
                    "gap_end": str(prev),
                    "n_missing_blocks": int((prev - gap_start) / step) + 1,
                })
                gap_start = ts
            prev = ts
        gaps.append({
            "gap_start": str(gap_start),
            "gap_end": str(prev),
            "n_missing_blocks": int((prev - gap_start) / step) + 1,
        })

    return {
        "expected_timeline_points": int(len(expected)),
        "actual_unique_timestamps": int(len(actual)),
        "n_missing_timestamps": int(len(missing)),
        "pct_missing": round(100 * len(missing) / max(len(expected), 1), 4),
        "n_gap_blocks": len(gaps),
        "largest_gaps": sorted(gaps, key=lambda g: -g["n_missing_blocks"])[:20],
    }


def check_missing_values(df: pd.DataFrame, value_columns: List[str]) -> Dict:
    report = {}
    for col in value_columns:
        if col not in df.columns:
            report[col] = {"error": "column not present"}
            continue
        n_null = int(df[col].isna().sum())
        report[col] = {
            "n_missing": n_null,
            "pct_missing": round(100 * n_null / max(len(df), 1), 4),
        }
    return report


def check_invalid_values(df: pd.DataFrame, bounds: Dict[str, tuple]) -> Dict:
    """bounds: {column_name: (min_val, max_val)}"""
    report = {}
    for col, (lo, hi) in bounds.items():
        if col not in df.columns:
            report[col] = {"error": "column not present"}
            continue

        raw_series = df[col]
        # Real-world exports sometimes mix numeric values with stray text
        # (blank placeholders, sensor error codes, etc.) in a column that
        # should be purely numeric. Coerce explicitly so a comparison never
        # crashes — and report how many values were non-numeric, since
        # that's itself a data-quality finding worth surfacing.
        numeric_series = pd.to_numeric(raw_series, errors="coerce")
        n_non_numeric = int(numeric_series.isna().sum() - raw_series.isna().sum())
        n_non_numeric = max(n_non_numeric, 0)

        series = numeric_series
        below = series < lo
        above = series > hi
        n_invalid = int((below | above).sum())
        report[col] = {
            "n_below_min": int(below.sum()),
            "n_above_max": int(above.sum()),
            "n_invalid_total": n_invalid,
            "pct_invalid": round(100 * n_invalid / max(len(df), 1), 4),
            "n_non_numeric_values": n_non_numeric,
            "bounds_used": [lo, hi],
            "actual_min": float(series.min()) if series.notna().any() else None,
            "actual_max": float(series.max()) if series.notna().any() else None,
        }
    return report

def check_sampling_frequency(df: pd.DataFrame, expected_minutes: int) -> Dict:
    ts = df["timestamp"].dropna().sort_values()
    if len(ts) < 2:
        return {"error": "insufficient timestamps to infer frequency"}

    diffs = ts.diff().dropna().dt.total_seconds() / 60.0
    mode_freq = diffs.mode()
    value_counts = diffs.value_counts().sort_values(ascending=False).head(10)

    return {
        "expected_freq_minutes": expected_minutes,
        "modal_observed_freq_minutes": float(mode_freq.iloc[0]) if not mode_freq.empty else None,
        "pct_matching_expected_freq": round(
            100 * (diffs == expected_minutes).sum() / len(diffs), 4
        ),
        "top_observed_intervals_minutes": {
            str(k): int(v) for k, v in value_counts.items()
        },
        "n_intervals_checked": int(len(diffs)),
    }


def check_duplicate_timestamps(df: pd.DataFrame) -> Dict:
    dupe_mask = df["timestamp"].duplicated(keep=False)
    n_dupes = int(dupe_mask.sum())
    return {
        "n_duplicate_timestamp_rows": n_dupes,
        "n_unique_duplicated_timestamps": int(df.loc[dupe_mask, "timestamp"].nunique()),
    }


def build_wms_validation_report(df: pd.DataFrame, validation_cfg) -> Dict:
    value_cols = [
        "ghi", "poa", "diffuse_radiation", "ambient_temp_c",
        "humidity_pct", "wind_speed_ms", "wind_direction_deg", "rain_mm",
    ]
    bounds = {
        "ghi": (validation_cfg.ghi_min, validation_cfg.ghi_max),
        "poa": (validation_cfg.poa_min, validation_cfg.poa_max),
        "ambient_temp_c": (validation_cfg.ambient_temp_min, validation_cfg.ambient_temp_max),
        "humidity_pct": (validation_cfg.humidity_min, validation_cfg.humidity_max),
        "wind_speed_ms": (validation_cfg.wind_speed_min, validation_cfg.wind_speed_max),
    }

    report = {
        "dataset": "WMS",
        "n_rows_total": int(len(df)),
        "n_unparsed_timestamps": int(df["timestamp"].isna().sum()),
        "time_range": {
            "start": str(df["timestamp"].min()),
            "end": str(df["timestamp"].max()),
        },
        "missing_timestamps": check_missing_timestamps(df, validation_cfg.wms_expected_freq_minutes),
        "missing_values": check_missing_values(df, value_cols),
        "invalid_values": check_invalid_values(df, bounds),
        "sampling_frequency": check_sampling_frequency(df, validation_cfg.wms_expected_freq_minutes),
        "duplicate_timestamps": check_duplicate_timestamps(df),
    }
    return report


def build_power_validation_report(df: pd.DataFrame, validation_cfg) -> Dict:
    bounds = {
        "active_power_mw": (validation_cfg.active_power_min_mw, validation_cfg.active_power_max_mw),
    }

    report = {
        "dataset": "Actual Power",
        "n_rows_total": int(len(df)),
        "n_unparsed_timestamps": int(df["timestamp"].isna().sum()),
        "time_range": {
            "start": str(df["timestamp"].min()),
            "end": str(df["timestamp"].max()),
        },
        "missing_timestamps": check_missing_timestamps(df, validation_cfg.power_expected_freq_minutes),
        "missing_values": check_missing_values(df, ["active_power_mw"]),
        "invalid_values": check_invalid_values(df, bounds),
        "sampling_frequency": check_sampling_frequency(df, validation_cfg.power_expected_freq_minutes),
        "duplicate_timestamps": check_duplicate_timestamps(df),
        "time_block_consistency": _check_time_block_consistency(df),
    }
    return report


def _check_time_block_consistency(df: pd.DataFrame) -> Dict:
    """Cross-check that the provided 'Time Block' column is internally
    consistent with the constructed timestamp (sanity check on the
    Date+Time Slot -> timestamp construction)."""
    if "time_block" not in df.columns:
        return {"error": "time_block column not present"}

    valid = df.dropna(subset=["timestamp", "time_block"]).copy()
    if valid.empty:
        return {"error": "no valid rows to check"}

    # Expected block number: minutes since local midnight / 15 + 1
    # (matches example: 06:00 -> block 25 means block 1 = 00:00-00:15)
    minutes_since_midnight = (
        valid["timestamp"].dt.hour * 60 + valid["timestamp"].dt.minute
    )
    expected_block = (minutes_since_midnight // 15) + 1
    mismatch = expected_block != valid["time_block"]

    return {
        "n_checked": int(len(valid)),
        "n_mismatches": int(mismatch.sum()),
        "pct_mismatch": round(100 * mismatch.sum() / len(valid), 4),
        "note": (
            "Mismatches suggest either a non-standard block numbering "
            "convention or a timestamp construction issue — inspect "
            "sample mismatched rows before proceeding to alignment."
        ),
    }
