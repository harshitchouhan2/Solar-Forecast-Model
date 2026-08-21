#!/usr/bin/env python3
"""
PHASE 1 — Data Inspection, Validation, and 15-min Alignment

Run this from the project root:
    python -m scripts.phase1_validate_and_align

It will:
  1. Load the 3-part WMS dataset and the Actual Power dataset
  2. Run full validation (missing timestamps/values, invalid values,
     sampling frequency, duplicates) and save JSON reports
  3. Aggregate WMS to 15-min blocks and align to the Power timeline
  4. Save the aligned dataset + alignment report

DOES NOT train any models. Per project spec, that only happens after
this output is reviewed and confirmed.

If your files live somewhere other than data/raw/, edit config/paths.py
(RAW_DATA_DIR) or pass --raw-dir on the command line.
"""
import argparse
import json
import logging
import sys
from pathlib import Path

# Allow running as a script from the project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
from config import paths
from data_pipeline.clean import correct_out_of_bounds_active_power
from config.plant_config import VALIDATION
from data_pipeline.load_wms import load_wms_data
from data_pipeline.load_power import load_power_data
from data_pipeline.validate import build_wms_validation_report, build_power_validation_report
from data_pipeline.align import align_wms_and_power

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(paths.LOG_DIR / "phase1.log", mode="w"),
    ],
)
logger = logging.getLogger("phase1")


def _save_json(obj: dict, path: Path):
    path.write_text(json.dumps(obj, indent=2, default=str))
    logger.info("Saved report -> %s", path)


def _print_summary(title: str, report: dict):
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")
    print(f"  Rows total              : {report.get('n_rows_total')}")
    print(f"  Unparsed timestamps     : {report.get('n_unparsed_timestamps')}")
    tr = report.get("time_range", {})
    print(f"  Time range              : {tr.get('start')} -> {tr.get('end')}")

    mt = report.get("missing_timestamps", {})
    print(f"  Missing timestamps      : {mt.get('n_missing_timestamps')} "
          f"({mt.get('pct_missing')}%) across {mt.get('n_gap_blocks')} gap block(s)")

    sf = report.get("sampling_frequency", {})
    print(f"  Modal sampling interval : {sf.get('modal_observed_freq_minutes')} min "
          f"(expected {sf.get('expected_freq_minutes')} min, "
          f"{sf.get('pct_matching_expected_freq')}% match)")

    dt = report.get("duplicate_timestamps", {})
    print(f"  Duplicate timestamps    : {dt.get('n_duplicate_timestamp_rows')} rows")

    print("  Missing values by column:")
    for col, stats in report.get("missing_values", {}).items():
        if "error" in stats:
            print(f"    - {col}: {stats['error']}")
        else:
            print(f"    - {col}: {stats['n_missing']} missing ({stats['pct_missing']}%)")

    print("  Invalid (out-of-range) values by column:")
    for col, stats in report.get("invalid_values", {}).items():
        if "error" in stats:
            print(f"    - {col}: {stats['error']}")
        else:
            print(f"    - {col}: {stats['n_invalid_total']} invalid "
                  f"({stats['pct_invalid']}%), "
                  f"observed range [{stats['actual_min']}, {stats['actual_max']}], "
                  f"bounds {stats['bounds_used']}")

    if "time_block_consistency" in report:
        tbc = report["time_block_consistency"]
        if "error" not in tbc:
            print(f"  Time Block consistency  : {tbc['n_mismatches']} mismatches "
                  f"({tbc['pct_mismatch']}%) out of {tbc['n_checked']} checked")


def main():
    parser = argparse.ArgumentParser(description="Phase 1: validate and align solar plant data")
    parser.add_argument("--raw-dir", type=str, default=None,
                         help="Override the raw data directory (default: config/paths.py RAW_DATA_DIR)")
    args = parser.parse_args()

    raw_dir = Path(args.raw_dir) if args.raw_dir else paths.RAW_DATA_DIR
    wms_files = [raw_dir / f.name for f in paths.WMS_FILES]
    power_file = raw_dir / paths.POWER_FILE.name

    logger.info("Raw data directory: %s", raw_dir)
    missing_files = [f for f in wms_files + [power_file] if not f.exists()]
    if missing_files:
        logger.error("Missing input file(s): %s", [str(f) for f in missing_files])
        logger.error(
            "Place the .xlsx files in %s (or pass --raw-dir), then re-run.", raw_dir
        )
        sys.exit(1)

    # --- Load ---------------------------------------------------------
    logger.info("Loading WMS data (3 parts)...")
    wms_df = load_wms_data(wms_files)

    logger.info("Loading Actual Power data...")
    power_df = load_power_data(power_file)

        # --- Correct abnormal Active Power values (out-of-bounds -> nearby avg) ---
    logger.info("Checking for out-of-bounds Active Power values to correct...")
    power_df, power_correction_report = correct_out_of_bounds_active_power(
        power_df,
        min_mw=VALIDATION.active_power_min_mw,
        max_mw=VALIDATION.active_power_max_mw,
    )
    _save_json(power_correction_report, paths.PROCESSED_DATA_DIR / "power_correction_report.json")
    if power_correction_report["n_flagged_out_of_bounds"]:
        print(f"\n{'=' * 70}\nACTIVE POWER CORRECTION\n{'=' * 70}")
        print(f"  Flagged out-of-bounds : {power_correction_report['n_flagged_out_of_bounds']}")
        print(f"  Corrected (nearby avg): {power_correction_report['n_corrected']}")
        print(f"  Unresolved -> NaN     : {power_correction_report['n_unresolved_set_to_nan']}")

    # --- Validate -------------------------------------------------------
    logger.info("Validating WMS data...")
    wms_report = build_wms_validation_report(wms_df, VALIDATION)
    _save_json(wms_report, paths.WMS_VALIDATION_REPORT)
    _print_summary("WMS DATA VALIDATION REPORT", wms_report)

    logger.info("Validating Actual Power data...")
    power_report = build_power_validation_report(power_df, VALIDATION)
    _save_json(power_report, paths.POWER_VALIDATION_REPORT)
    _print_summary("ACTUAL POWER DATA VALIDATION REPORT", power_report)

    # --- Align ------------------------------------------------------------
    logger.info("Aggregating WMS to 15-min blocks and aligning to Power timeline...")
    result = align_wms_and_power(wms_df, power_df)
    aligned_df = result["aligned"]
    alignment_report = result["report"]

    _save_json(alignment_report, paths.ALIGNMENT_REPORT)

    print(f"\n{'=' * 70}\nALIGNMENT REPORT\n{'=' * 70}")
    for k, v in alignment_report.items():
        print(f"  {k}: {v}")

    # --- Persist clean intermediates ---------------------------------------
    wms_df.to_parquet(paths.WMS_CLEAN_1MIN, index=False)
    power_df.to_parquet(paths.POWER_CLEAN_15MIN, index=False)
    aligned_df.to_parquet(paths.ALIGNED_15MIN_DATASET, index=False)

    logger.info("Saved clean WMS (1-min)      -> %s", paths.WMS_CLEAN_1MIN)
    logger.info("Saved clean Power (15-min)   -> %s", paths.POWER_CLEAN_15MIN)
    logger.info("Saved aligned 15-min dataset -> %s", paths.ALIGNED_15MIN_DATASET)

    print(f"\n{'=' * 70}")
    print("PHASE 1 COMPLETE.")
    print("Review the reports above and the JSON files in data/processed/")
    print("before proceeding to Phase 2 (feature engineering + models).")
    print("Do NOT proceed if missing-data % or invalid-value % looks high —")
    print("share the printed output back and we'll decide on a fix strategy")
    print("(e.g. imputation policy, gap thresholds) BEFORE it's baked into")
    print("training data.")
    print(f"{'=' * 70}\n")


if __name__ == "__main__":
    main()
