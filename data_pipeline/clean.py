"""
Explicit, auditable data-cleaning transformations.

Deliberately kept separate from validate.py (which is read-only
diagnostics) — every function here actually MODIFIES data, so each one
logs exactly what it changed and returns a report alongside the cleaned
frame. Nothing here runs automatically as part of loading; it's called
explicitly from the Phase 1 script so the correction is visible and
reviewable, not silently baked into the loader.
"""
import logging
from typing import Dict, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def correct_out_of_bounds_active_power(
    df: pd.DataFrame,
    min_mw: float,
    max_mw: float,
    column: str = "active_power_mw",
    max_neighbor_search: int = 4,
) -> Tuple[pd.DataFrame, Dict]:
    """
    Replace Active Power values outside [min_mw, max_mw] with the average
    of the nearest preceding and following IN-BOUNDS values in the
    (already chronologically sorted) timeline.

    This does NOT use a simple single-neighbor copy — it looks up to
    `max_neighbor_search` blocks in each direction for a valid value and
    averages the nearest valid one found on each side. If only one side
    has a valid neighbor within the search window (e.g. an outage at the
    very start/end of the series), that single side's value is used. If
    neither side has a valid neighbor within the window, the value is
    left as NaN and flagged for manual review rather than guessed at.

    Every correction is logged individually (original value, replacement
    value, timestamp) so this is fully auditable — this is a data
    correction, not a silent transformation.
    """
    df = df.copy()
    out_of_bounds_mask = (df[column] < min_mw) | (df[column] > max_mw)
    n_flagged = int(out_of_bounds_mask.sum())

    if n_flagged == 0:
        return df, {"n_corrected": 0, "n_unresolved": 0, "corrections": []}

    values = df[column].to_numpy(dtype=float, copy=True)
    valid_mask = ~out_of_bounds_mask.to_numpy()
    idx_out_of_bounds = np.where(out_of_bounds_mask.to_numpy())[0]

    corrections = []
    unresolved_idx = []

    for i in idx_out_of_bounds:
        original_value = values[i]

        prev_val, prev_dist = None, None
        for step in range(1, max_neighbor_search + 1):
            j = i - step
            if j < 0:
                break
            if valid_mask[j]:
                prev_val, prev_dist = values[j], step
                break

        next_val, next_dist = None, None
        for step in range(1, max_neighbor_search + 1):
            j = i + step
            if j >= len(values):
                break
            if valid_mask[j]:
                next_val, next_dist = values[j], step
                break

        if prev_val is not None and next_val is not None:
            replacement = (prev_val + next_val) / 2.0
        elif prev_val is not None:
            replacement = prev_val
        elif next_val is not None:
            replacement = next_val
        else:
            unresolved_idx.append(i)
            continue

        values[i] = replacement
        corrections.append({
            "timestamp": str(df.iloc[i]["timestamp"]) if "timestamp" in df.columns else None,
            "original_value_mw": round(float(original_value), 4),
            "replacement_value_mw": round(float(replacement), 4),
            "prev_neighbor_used": prev_val is not None,
            "next_neighbor_used": next_val is not None,
        })

    df[column] = values

    n_corrected = len(corrections)
    n_unresolved = len(unresolved_idx)

    logger.warning(
        "Active Power correction: %d value(s) outside [%s, %s] MW found. "
        "%d corrected via nearby-valid-value averaging, %d left as NaN "
        "(no valid neighbor within %d blocks — flagged for manual review).",
        n_flagged, min_mw, max_mw, n_corrected, n_unresolved, max_neighbor_search,
    )
    for c in corrections:
        logger.info(
            "  Corrected %s: %s MW -> %s MW",
            c["timestamp"], c["original_value_mw"], c["replacement_value_mw"],
        )

    if unresolved_idx:
        df.loc[df.index[unresolved_idx], column] = np.nan
        unresolved_timestamps = df.iloc[unresolved_idx]["timestamp"].astype(str).tolist() \
            if "timestamp" in df.columns else []
        logger.error(
            "%d out-of-bounds Active Power value(s) could not be corrected "
            "(no valid neighbor within %d blocks) and were set to NaN: %s",
            n_unresolved, max_neighbor_search, unresolved_timestamps,
        )

    report = {
        "n_flagged_out_of_bounds": n_flagged,
        "n_corrected": n_corrected,
        "n_unresolved_set_to_nan": n_unresolved,
        "bounds_used_mw": [min_mw, max_mw],
        "corrections": corrections,
    }
    return df, report