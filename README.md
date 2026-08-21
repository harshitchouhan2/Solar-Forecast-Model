# Chalisgaon 80MW Solar Forecasting System

Modular Python system for day-ahead / hour-ahead generation forecasting
and DSM cost optimization.

## Status: Phase 1 (data validation + 15-min alignment) — ready to run
## Not started: Phase 2 (features/models), Phase 3 (DSM optimizer wiring), Phase 4 (intraday)

## Project layout

```
config/
  plant_config.py    Plant, forecast, validation, and DSM parameters (all in one place)
  paths.py            File paths — EDIT RAW_DATA_DIR here if your files aren't in data/raw/
data_pipeline/
  load_wms.py         Loads + concatenates the 3-part WMS file, parses timestamps, sorts, dedupes
  load_power.py        Loads Actual Power, builds timestamp from Date + Time Slot
  validate.py          Missing timestamps / values / invalid values / sampling-freq checks
  align.py              Aggregates 1-min WMS -> 15-min blocks, joins to Power timeline
scripts/
  phase1_validate_and_align.py   <-- RUN THIS
data/
  raw/                Put your 4 .xlsx files here
  processed/          Validation reports (JSON) + cleaned parquet files land here
logs/
  phase1.log          Full run log
```

## How to run Phase 1

1. Put your 4 files in `data/raw/`:
   - `Combined_Data_Part_1.xlsx`
   - `Combined_Data_Part_2.xlsx`
   - `Combined_Data_Part_3.xlsx`
   - `Actual Power.xlsx`

   (Or point elsewhere with `--raw-dir /path/to/your/data`.)

2. From the project root:
   ```bash
   pip install -r requirements.txt
   python -m scripts.phase1_validate_and_align
   ```

3. Read the console output. It prints, for both datasets:
   - Missing timestamp count + largest gaps
   - Missing value % per column
   - Invalid/out-of-range value % per column (bounds are in `config/plant_config.py`, adjust if a real sensor spec disagrees)
   - Sampling frequency check (is it really 1-min / 15-min throughout?)
   - Duplicate timestamps
   - Time Block vs constructed-timestamp consistency check (Actual Power only) — this is a sanity check that the Date+Time Slot timestamp construction matches the file's own Time Block numbering

4. Full JSON reports are also saved to `data/processed/*.json` and the run log to `logs/phase1.log`.

5. **Paste the console output (or the JSON reports) back to me.** Do not proceed to Phase 2 until we've looked at real numbers — if missing-data % or invalid-value % is high, we need to pick an explicit gap-handling / imputation policy together rather than have one silently baked into the training set.

## What Phase 1 deliberately does NOT do

- Does not drop or impute any bad/missing data — it only reports on it.
- Does not train anything.
- Does not guess at ambiguous conventions it can verify from the data (e.g. whether "Time Slot 06:00, Time Block 25" means the block starts or ends at 06:00) — the `time_block_consistency` check exists specifically to catch a wrong assumption there before it propagates.

## Known open items (need your input / real data to resolve)

- **Degradation rate**: using a 0.55%/yr placeholder for the physical (pvlib) model in `config/plant_config.py`. Replace with actual O&M-measured degradation if you have it.
- **DSM slab rates & tolerance band**: `config/plant_config.py` DSMConfig has placeholder values based on your stated ₹4.43/kWh and ±10% safe zone. As of the latest check, Maharashtra solar DSM still nominally sits under the 2018 MERC regulations (the 2025 MERC draft excludes wind/solar), but CERC has proposed a national tightening to ±5% and at least one other state has already adopted it — **confirm the currently-applicable MERC order before using this for real billing decisions.**
- **Block labeling convention**: the aligner assumes a 15-min block timestamp labels the *start* of its interval (e.g. `06:00` = `[06:00, 06:15)`), based on the spec's own example (`06:00` -> block 25). If your SCADA/billing system actually uses end-of-interval labeling, this needs to flip — the `time_block_consistency` check in the validation report will surface a mismatch if so.
