"""
Load and concatenate the 3-part WMS (weather monitoring station) dataset.

Actual headers (per project spec):
    Date, GHI, POA, Diffuse Radiation, Ambient Temperature,
    Humidity, Wind speed, Wind Direction, Total Rain in One Minute

`Date` already contains a full datetime string, e.g. "06-04-2020 06:45".
This module does NOT assume the three parts are pre-sorted or
non-overlapping — it sorts and deduplicates explicitly after concat.
"""
import difflib
import logging
from pathlib import Path
from typing import List

import pandas as pd

logger = logging.getLogger(__name__)

EXPECTED_COLUMNS = [
    "Date",
    "GHI",
    "POA",
    "Diffuse Radiation",
    "Ambient Temperature",
    "Humidity",
    "Wind speed",
    "Wind Direction",
    "Total Rain in One Minute",
]

# Standardized internal column names (snake_case) used everywhere downstream
COLUMN_RENAME_MAP = {
    "Date": "timestamp",
    "GHI": "ghi",
    "POA": "poa",
    "Diffuse Radiation": "diffuse_radiation",
    "Ambient Temperature": "ambient_temp_c",
    "Humidity": "humidity_pct",
    "Wind speed": "wind_speed_ms",
    "Wind Direction": "wind_direction_deg",
    "Total Rain in One Minute": "rain_mm",
}

# Known real-world spelling variants seen in actual plant export files.
# Add to this map as new variants turn up rather than hardcoding a fix
# in the loader logic — keeps the tolerance list auditable in one place.
KNOWN_COLUMN_ALIASES = {
    "Ambiant Temperature": "Ambient Temperature",
    "Ambient Temp": "Ambient Temperature",
    "Windspeed": "Wind speed",
    "Wind Speed": "Wind speed",
    "WindDirection": "Wind Direction",
    "Rain": "Total Rain in One Minute",
    "Rainfall": "Total Rain in One Minute",
}


def _resolve_columns(found_columns: list, path_name: str) -> dict:
    """
    Map each expected column to whatever it's actually called in this file.
    Order of resolution: exact match -> known alias -> fuzzy match (close
    spelling) -> unresolved (raises). Every substitution is logged so a
    silent typo-driven data-quality issue never slips through unnoticed.
    Returns {expected_name: actual_column_name_in_file}.
    """
    found_set = list(found_columns)
    resolved = {}
    unresolved = []

    for expected in EXPECTED_COLUMNS:
        if expected in found_set:
            resolved[expected] = expected
            continue

        if expected in KNOWN_COLUMN_ALIASES.values():
            alias_hits = [k for k, v in KNOWN_COLUMN_ALIASES.items() if v == expected and k in found_set]
            if alias_hits:
                resolved[expected] = alias_hits[0]
                logger.warning(
                    "%s: column '%s' not found; using known alias '%s' instead.",
                    path_name, expected, alias_hits[0],
                )
                continue

        # fuzzy fallback — catches typos not yet in KNOWN_COLUMN_ALIASES
        close = difflib.get_close_matches(expected, found_set, n=1, cutoff=0.75)
        if close:
            resolved[expected] = close[0]
            logger.warning(
                "%s: column '%s' not found exactly; using closest fuzzy match "
                "'%s'. Verify this is correct — add to KNOWN_COLUMN_ALIASES "
                "once confirmed to silence this warning.",
                path_name, expected, close[0],
            )
            continue

        unresolved.append(expected)

    if unresolved:
        raise ValueError(
            f"{path_name}: could not resolve expected column(s) {unresolved} "
            f"(no exact, alias, or close-spelling match). "
            f"Found columns: {found_set}"
        )

    return resolved


def _load_single_wms_file(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"WMS file not found: {path}")

    logger.info("Reading WMS file: %s", path.name)
    df = pd.read_excel(path, engine="openpyxl")

    col_map = _resolve_columns(list(df.columns), path.name)  # expected -> actual
    extra_cols = set(df.columns) - set(col_map.values())
    if extra_cols:
        logger.warning("%s: unexpected extra columns found, will be dropped: %s",
                        path.name, sorted(extra_cols))

    df = df[[col_map[c] for c in EXPECTED_COLUMNS]].copy()
    df.columns = EXPECTED_COLUMNS  # normalize to expected names before renaming
    df.rename(columns=COLUMN_RENAME_MAP, inplace=True)
    df["source_file"] = path.name
    return df


def load_wms_data(file_paths: List[Path]) -> pd.DataFrame:
    """
    Load, concatenate, timestamp-parse, sort, and deduplicate the
    multi-part WMS dataset. Does NOT drop rows with bad values —
    that's the job of the validation module, which needs to see
    everything first to report accurately.
    """
    frames = [_load_single_wms_file(p) for p in file_paths]
    df = pd.concat(frames, ignore_index=True)
    logger.info("Concatenated %d WMS rows from %d files", len(df), len(file_paths))

    df["timestamp"] = pd.to_datetime(
        df["timestamp"], dayfirst=True, errors="coerce"
    )

    n_unparsed = df["timestamp"].isna().sum()
    if n_unparsed:
        logger.warning(
            "%d WMS rows failed timestamp parsing and will be flagged "
            "(not silently dropped) in the validation report.", n_unparsed
        )

    df.sort_values("timestamp", inplace=True, kind="mergesort")

    n_before = len(df)
    df.drop_duplicates(subset=["timestamp"], keep="first", inplace=True)
    n_dupes = n_before - len(df)
    if n_dupes:
        logger.warning(
            "%d duplicate WMS timestamps found across the 3 parts "
            "(kept first occurrence). Review alignment_report for detail.",
            n_dupes,
        )

    df.reset_index(drop=True, inplace=True)

    # Ensure numeric WMS columns are actually numeric dtype (not object)
    # before returning — corrupted-cell strings (e.g. "NAN" repeated) must
    # not leak into the persisted clean file even though aggregate_wms_to_15min()
    # already coerces its own working copy; downstream consumers of this
    # raw-but-timestamp-clean frame (e.g. to_parquet) need real numeric dtypes.
    numeric_cols = [
        "ghi", "poa", "diffuse_radiation", "ambient_temp_c",
        "humidity_pct", "wind_speed_ms", "wind_direction_deg", "rain_mm",
    ]
    for col in numeric_cols:
        if col in df.columns and df[col].dtype == object:
            before_na = df[col].isna().sum()
            df[col] = pd.to_numeric(df[col], errors="coerce")
            n_coerced = int(df[col].isna().sum() - before_na)
            if n_coerced:
                logger.warning(
                    "%d non-numeric WMS '%s' values coerced to NaN while "
                    "finalizing the clean WMS frame.", n_coerced, col,
                )

    return df