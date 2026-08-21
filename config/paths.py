"""
Path configuration. Adjust RAW_DATA_DIR to wherever the .xlsx files
actually sit in your Codespace — everything else derives from it.
"""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DATA_DIR = PROJECT_ROOT / "data" / "processed"
LOG_DIR = PROJECT_ROOT / "logs"

# Expected raw filenames (edit if yours differ)
WMS_FILES = [
    RAW_DATA_DIR / "Combined_Data_Part_1.xlsx",
    RAW_DATA_DIR / "Combined_Data_Part_2.xlsx",
    RAW_DATA_DIR / "Combined_Data_Part_3.xlsx",
]
POWER_FILE = RAW_DATA_DIR / "Actual Power.xlsx"

# Phase 1 outputs
WMS_VALIDATION_REPORT = PROCESSED_DATA_DIR / "wms_validation_report.json"
POWER_VALIDATION_REPORT = PROCESSED_DATA_DIR / "power_validation_report.json"
WMS_CLEAN_1MIN = PROCESSED_DATA_DIR / "wms_clean_1min.parquet"
POWER_CLEAN_15MIN = PROCESSED_DATA_DIR / "power_clean_15min.parquet"
ALIGNED_15MIN_DATASET = PROCESSED_DATA_DIR / "aligned_15min_dataset.parquet"
ALIGNMENT_REPORT = PROCESSED_DATA_DIR / "alignment_report.json"

for d in (RAW_DATA_DIR, PROCESSED_DATA_DIR, LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)
