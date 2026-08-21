"""
Central configuration for the Chalisgaon solar forecasting system.
Nothing plant-specific, DSM-specific, or path-specific should be
hardcoded anywhere else in the codebase — import from here instead.
"""
from dataclasses import dataclass, field
from typing import List
import zoneinfo


# ---------------------------------------------------------------------------
# PLANT / SITE PARAMETERS
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PlantConfig:
    name: str = "Chalisgaon 80MW Solar Plant"
    latitude: float = 20.46
    longitude: float = 75.01
    timezone: str = "Asia/Kolkata"
    altitude_m: float = 550.0  # approx elevation for Chalisgaon, Maharashtra — verify against site survey

    ac_capacity_mw: float = 80.0
    dc_capacity_mwp: float = 108.0

    tilt_deg: float = 15.0
    azimuth_deg: float = 180.0  # South-facing

    commissioning_year: int = 2018

    # Annual DC degradation rate used to derate the physical (pvlib) model.
    # 0.55%/yr is a common crystalline-silicon industry default (NREL/IEC
    # guidance range is roughly 0.5-0.8%/yr for c-Si). REPLACE with the
    # plant's actual O&M-measured degradation curve if available — this
    # materially affects Model 1 (physical) forecast accuracy for a plant
    # commissioned in 2018.
    annual_degradation_pct: float = 0.55

    @property
    def tz(self):
        return zoneinfo.ZoneInfo(self.timezone)


# ---------------------------------------------------------------------------
# FORECAST / TIME-BLOCK PARAMETERS
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ForecastConfig:
    resolution_minutes: int = 15
    day_ahead_blocks: int = 96
    intraday_blocks: int = 4
    train_fraction: float = 0.80  # chronological split, NOT random


# ---------------------------------------------------------------------------
# DATA VALIDATION THRESHOLDS
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ValidationConfig:
    wms_expected_freq_minutes: int = 1
    power_expected_freq_minutes: int = 15

    # Physically implausible value bounds — used to flag (not silently drop)
    # suspect rows during validation. Confirm against sensor spec sheets.
    ghi_min: float = -5.0        # small negative allowed for sensor noise at night
    ghi_max: float = 1500.0      # W/m^2, extreme clear-sky ceiling
    poa_min: float = -5.0
    poa_max: float = 1600.0
    ambient_temp_min: float = -5.0   # deg C
    ambient_temp_max: float = 55.0
    humidity_min: float = 0.0
    humidity_max: float = 100.0
    wind_speed_min: float = 0.0
    wind_speed_max: float = 40.0     # m/s, generous cyclone-adjacent ceiling

    active_power_min_mw: float = -0.5   # small negative tolerance (parasitic/aux load at night)
    active_power_max_mw: float = 85.0   # AC capacity + generous headroom for spec/measurement variance

    # Gap tolerance before a missing-timestamp block is flagged as a
    # material outage vs. a minor logging hiccup.
    max_tolerable_gap_minutes_wms: int = 5
    max_tolerable_gap_minutes_power: int = 30


# ---------------------------------------------------------------------------
# DSM DEFAULTS
#
# IMPORTANT: These are project-stated defaults, not verified current MERC
# solar-specific figures. As of the most recent check, Maharashtra solar/
# wind DSM continues to reference the 2018 MERC DSM regulations (the 2025
# MERC draft explicitly excludes wind/solar), while CERC has separately
# proposed tightening the national solar tolerance band from +/-10% to
# +/-5% and other states (e.g. Karnataka, June 2026) have already adopted
# +/-5% with graded per-unit charges. CONFIRM the currently applicable
# MERC order for this plant before using this in production billing.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DSMConfig:
    available_capacity_mw: float = 80.0
    ppa_rate_inr_per_kwh: float = 4.43
    safe_zone_error_pct: float = 10.0  # VERIFY against current MERC solar order
    block_duration_hr: float = 0.25    # 15-min block

    # Deviation charge slabs as (lower_bound_pct, upper_bound_pct, rate_inr_per_unit).
    # Placeholder graded structure — REPLACE with the actual MERC 2018
    # (or superseding) slab table before production use.
    deviation_slabs: List[tuple] = field(default_factory=lambda: [
        (0.0, 10.0, 0.0),
        (10.0, 12.0, 0.25),
        (12.0, 15.0, 0.50),
        (15.0, 100.0, 0.75),
    ])


PLANT = PlantConfig()
FORECAST = ForecastConfig()
VALIDATION = ValidationConfig()
DSM = DSMConfig()
