"""
NOT part of the production pipeline. Generates fake data matching the
described schema (including deliberate gaps, duplicates, and bad values)
so Phase 1 can be smoke-tested before running against real 45MB files.
Delete this file once real data validation is confirmed working.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from config import paths

rng = np.random.default_rng(42)


def make_wms_part(start, end, part_name):
    ts = pd.date_range(start, end, freq="1min")
    n = len(ts)
    hour = ts.hour + ts.minute / 60
    daylight = np.clip(np.sin((hour - 6) / 12 * np.pi), 0, 1)
    ghi = daylight * 900 + rng.normal(0, 15, n)
    poa = ghi * 1.05 + rng.normal(0, 10, n)
    df = pd.DataFrame({
        "Date": ts.strftime("%d-%m-%Y %H:%M"),
        "GHI": ghi,
        "POA": poa,
        "Diffuse Radiation": ghi * 0.15 + rng.normal(0, 5, n),
        "Ambient Temperature": 25 + 8 * daylight + rng.normal(0, 1, n),
        "Humidity": np.clip(60 - 20 * daylight + rng.normal(0, 5, n), 0, 100),
        "Wind speed": np.clip(rng.normal(3, 1.5, n), 0, None),
        "Wind Direction": rng.uniform(0, 360, n),
        "Total Rain in One Minute": np.where(rng.random(n) < 0.001, rng.uniform(0, 5, n), 0),
    })
    # Inject a gap (simulate sensor downtime)
    if part_name == "part1":
        drop_start = int(n * 0.3)
        df = df.drop(df.index[drop_start:drop_start + 45])  # 45-min gap
    # Inject a couple of invalid values
    df.loc[df.index[5], "GHI"] = 2500  # implausible spike
    df.loc[df.index[10], "Ambient Temperature"] = 90  # implausible
    return df


def make_power_data(start, end):
    ts = pd.date_range(start, end, freq="15min")
    n = len(ts)
    hour = ts.hour + ts.minute / 60
    daylight = np.clip(np.sin((hour - 6) / 12 * np.pi), 0, 1)
    power = daylight * 78 + rng.normal(0, 2, n)
    power = np.clip(power, 0, None)

    time_block = ((ts.hour * 60 + ts.minute) // 15 + 1)

    df = pd.DataFrame({
        "Date": ts.strftime("%d-%b-%y"),
        "Time Slot": ts.strftime("%H:%M"),
        "Time Block": time_block,
        "Active Power": power,
    })
    # Inject a missing-timestamp gap (drop an hour of rows)
    drop_start = int(n * 0.5)
    df = df.drop(df.index[drop_start:drop_start + 4])
    # Inject a duplicate row
    df = pd.concat([df, df.iloc[[2]]], ignore_index=True)
    return df


if __name__ == "__main__":
    paths.RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)

    wms1 = make_wms_part("2022-08-01 00:00", "2022-08-03 23:59", "part1")
    wms2 = make_wms_part("2022-08-04 00:00", "2022-08-06 23:59", "part2")
    wms3 = make_wms_part("2022-08-07 00:00", "2022-08-09 23:59", "part3")

    wms1.to_excel(paths.RAW_DATA_DIR / "Combined_Data_Part_1.xlsx", index=False, engine="openpyxl")
    wms2.to_excel(paths.RAW_DATA_DIR / "Combined_Data_Part_2.xlsx", index=False, engine="openpyxl")
    wms3.to_excel(paths.RAW_DATA_DIR / "Combined_Data_Part_3.xlsx", index=False, engine="openpyxl")

    power = make_power_data("2022-08-01 00:00", "2022-08-09 23:45")
    power.to_excel(paths.RAW_DATA_DIR / "Actual Power.xlsx", index=False, engine="openpyxl")

    print("Synthetic test files written to", paths.RAW_DATA_DIR)
