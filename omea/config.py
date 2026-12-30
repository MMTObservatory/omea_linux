"""
Configuration, read from a TOML file.

Every default reproduces what the Windows Skywatch installation at the MMTO was
doing (its settings live in the registry under HKCU\\Software\\SkyWatch; see
docs/skywatch.md), so an empty config file gives Skywatch-compatible output.
"""

import dataclasses
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


@dataclass
class SiteConfig:
    name: str = "MMTO"
    latitude: float = 31.6867       # deg; Skywatch registry: 0.55303666 rad
    longitude: float = -110.8842    # deg east; registry: 1.93529380 rad west
    elevation: float = 2600.0       # m
    timezone: str = "America/Phoenix"   # MST all year; file names are local time


@dataclass
class CameraConfig:
    driver: str = "zwo"             # "zwo" or "sim"
    sdk_library: str = ""           # libASICamera2.so; "" = <package>/../lib
    name: str = ""                  # substring of the camera name; "" = first camera
    offset: int = 30                # ASI_OFFSET, as Skywatch (OFFSET_E = 30)
    usb_bandwidth: int = 50         # ASI_BANDWIDTHOVERLOAD, as Skywatch
    readout_timeout: float = 30.0   # s beyond the exposure before giving up
    cooling: bool = True
    target_temperature: float = -5.0     # degC (Skywatch RequiredCCDTemperature)
    cooling_sun_altitude: float = 0.0    # cool only while the Sun is below this
    cooling_ramp: float = 2.0            # degC per minute towards the set point
    max_cooler_power: float = 95.0       # % before the set point is backed off
    cooler_off_power: float = 2.0        # % at which the daytime warm-up switches off
    warm_temperature: float = 25.0       # degC set point at which the warm-up stops regardless
    # simulator: a directory of Skywatch frames to replay (``omea run
    # --simulate``; time compression is ``--speed``)
    sim_archive: str = ""


@dataclass
class ImageConfig:
    """How a RAW16 sensor frame becomes the saved (3, 1411, 1422) cube."""
    crop_x: int = 700               # 0-based; Skywatch X1 = 701
    crop_y: int = 0
    crop_width: int = 2844
    crop_height: int = 2822
    bayer: str = "RGGB"             # pattern at sensor (0, 0)
    mirror_x: bool = True           # Skywatch MX = Yes
    mirror_y: bool = False          # Skywatch MY = No
    adu_scale: float = 1.0          # output = adu_scale * 2x2 mean of RAW16
    clip: int = 32767               # int16 ceiling, as Skywatch


@dataclass
class ExposureConfig:
    min_exposure: float = 32e-6     # s
    max_exposure: float = 20.0      # s (Skywatch MaxExpo)
    min_gain: int = 0
    max_gain: int = 250             # Skywatch MaxGain
    night_gain: int = 250           # fixed at night so frames stay calibrated
    day_target: float = 0.15        # median sky, fraction of (clip - bias)
    night_target: float = 0.25
    # metering circle in output-frame pixels (Skywatch: cx=696 cy=698 r=596)
    meter_x: float = 696.0
    meter_y: float = 698.0
    meter_radius: float = 596.0
    interval_day: float = 15.0      # s between exposure starts
    interval_night: float = 35.0
    start_exposure: float = 0.01    # first exposure after start-up (s)


@dataclass
class ModeConfig:
    """Day/night switching."""
    night_sun_altitude: float = -6.0     # Skywatch SunHeightNightDay
    night_fratio: float = 2.8
    day_fratio: float = 16.0
    focus_position: int = 1320           # encoder steps after homing


@dataclass
class BoardConfig:
    """The Alcor sensor/heater/lens board on the RS232 link."""
    enabled: bool = True
    driver: str = "serial"          # "serial" or "sim"
    port: str = "/dev/ttyUSB0"
    poll_interval: float = 30.0     # s
    rh_factor: float = 157.232704402516
    rh_offset: float = 0.1515
    temp_ext_gain: float = 1.0
    temp_ext_offset: float = 0.0
    # dome heater, written to the board at start-up (it keeps running on them
    # without any software): "auto" heats below heater_temp and above heater_rh;
    # "dew" leaves that as a backstop and heats earlier from the dew_* rules
    # (omea.heater), forcing the heater on while the service runs
    heater_mode: str = "dew"        # "dew", "auto", "on" or "off"
    heater_temp: float = 10.0       # degC, outside temperature
    heater_rh: float = 80.0         # %, outside humidity
    heater_power: int = 50          # % (70 cycled every 2 min while regulating)
    # % while dew mode holds the heater on (fog, humid, ring near the dew point):
    # 50 % kept the ring only ~19 C above a 0 C night and the dome fogged
    # (2026-12-06). 75 % holds it ~28 C above; more could pass the firmware's
    # 35 C cut-out between 30 s polls (up to 1.6 C per poll near 30 C)
    dew_boost_power: int = 75
    # % while the camera sees dome fog: react hard. The ring is then read every
    # few seconds near dew_ring_max (monitor.RING_WATCH_*) so it can't overshoot
    dew_fog_power: int = 100
    dew_rh: float = 60.0            # %, heat above this outside humidity
    dew_margin: float = 4.0         # degC, ...or with the unheated ring this near the dew point
    dew_hysteresis: float = 0.0     # %, stop below dew_rh minus this (for 10 min)
    dew_hold: float = 1800.0        # s, shortest heating spell
    dew_inside_margin: float = 6.0  # degC, while heating hold the inside this far above the dew point
    dew_inside_min: float = 1.0     # degC, ...and at least this warm
    dew_band: float = 0.5           # degC, either side of it
    dew_rh_hold: float = 85.0       # %, heater stays on above this outside humidity, as with dome fog or a ring near the dew point
    dew_ring_max: float = 34.5      # degC, heater ring: off here (firmware cuts out ~35)
    dew_ring_resume: float = 33.0   # degC, ...on again below this (it cools ~2 C/min)
    dew_temp_max: float = 30.0      # degC, no heat with the inside or camera sensor above this


@dataclass
class OutputConfig:
    # <data_dir>/<YYYY-MM-DD>/...; it must exist (the data drive mounted):
    # `omea run` will not create it
    data_dir: str = "/data/skycam"
    write_fits: bool = True
    # first night directory (YYYY-MM-DD) written as Rice-compressed .fits.fz;
    # earlier nights are .fits.bz2, as Skywatch. "" keeps .fits.bz2 for good
    fz_from: str = "2027-01-01"
    write_jpeg: bool = True
    write_unwrap: bool = True
    jpeg_quality: int = 98
    latest_dir: str = "/var/www/html/skycam"   # ImageLastFTP_AllSKY*.jpg
    latest_interval: float = 30.0
    # Skywatch's weather log, with its history (C:\Users\skycam\Documents\... under Windows)
    weather_csv: str = "/home/skycam/Documents/skywatch/Heater/DataOut_Weather.csv"
    telescope_file: str = "/data/skycam/mmt_position.txt"
    unwrap_scale: float = 1.5      # Skywatch Unwrap Scale = 150 (%)

    def __post_init__(self):
        if self.fz_from:
            # compared as text with the night directory's name, so "2027-1-1"
            # would quietly pick the wrong night
            try:
                ok = date.fromisoformat(self.fz_from).isoformat() == self.fz_from
            except ValueError:
                ok = False
            if not ok:
                raise ValueError(f"[output] fz_from should be YYYY-MM-DD or empty, "
                                 f"got {self.fz_from!r}")


@dataclass
class ScienceConfig:
    """Per-frame photometry and sky brightness through skycam_utils."""
    enabled: bool = True
    workers: int = 2
    sun_alt_max: float = -12.0
    photometry: bool = True
    # cloud-extinction map: a running average of the newest frames, rebuilt
    # after every frame (interval 0) or at most every extinction_interval s
    extinction_frames: int = 10
    extinction_interval: float = 0.0
    extinction_file: str = "/data/skycam/alcor_extinction_latest.fits"
    # over this share of stars lost (fog), publish extinction_opaque instead of
    # a median of the few left
    extinction_opaque_fraction: float = 0.9
    extinction_opaque: float = 10.0     # mag
    # dome fog: extinction near the zenith minus low down (science.fog_index),
    # median of the last fog_frames frames; flagged above fog_on (and outside
    # humidity above fog_rh, so cloud over the zenith alone doesn't count),
    # cleared below fog_off. While flagged the dew-mode heater runs. It is only
    # raised while the latest extinction map has lost at most fog_lost_max of
    # its stars: passing cloud loses stars, the onset of dome fog (2026-10-15)
    # lost under 1 %. So that a dome fogged past that point (or fogging under
    # cloud) still gets flagged, an index held above fog_on for fog_persist
    # raises it whatever the stars lost: passing cloud held it up for 15 min
    # at most on 2026-10-16/17, the fog on 2026-10-15 for over an hour.
    fog_on: float = 0.2                 # mag
    fog_off: float = 0.1                # mag
    fog_frames: int = 3
    fog_rh: float = 50.0                # %
    fog_lost_max: float = 0.05          # fraction
    fog_persist: float = 1800.0         # s


@dataclass
class RedisConfig:
    enabled: bool = True
    host: str = "redis.mmto.arizona.edu"
    port: int = 6379
    password_env: str = "REDISPW"


@dataclass
class WebConfig:
    enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 8081


@dataclass
class Config:
    site: SiteConfig = field(default_factory=SiteConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)
    image: ImageConfig = field(default_factory=ImageConfig)
    exposure: ExposureConfig = field(default_factory=ExposureConfig)
    mode: ModeConfig = field(default_factory=ModeConfig)
    board: BoardConfig = field(default_factory=BoardConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    science: ScienceConfig = field(default_factory=ScienceConfig)
    redis: RedisConfig = field(default_factory=RedisConfig)
    web: WebConfig = field(default_factory=WebConfig)


def _fill(cls, values, where):
    known = {f.name: f for f in dataclasses.fields(cls)}
    unknown = set(values) - set(known)
    if unknown:
        raise ValueError(f"unknown key(s) in [{where}]: {', '.join(sorted(unknown))}")
    kwargs = {}
    for name, value in values.items():
        default = getattr(cls(), name)
        if isinstance(default, float) and isinstance(value, int):
            value = float(value)
        elif type(default) is not type(value):
            raise ValueError(f"[{where}] {name} should be {type(default).__name__}, "
                             f"got {type(value).__name__}")
        kwargs[name] = value
    return cls(**kwargs)


def load_config(path=None):
    """Read ``path`` (TOML); missing sections and keys take their defaults."""
    if path is None:
        return Config()
    with open(Path(path), "rb") as f:
        raw = tomllib.load(f)
    sections = {f.name: f.type for f in dataclasses.fields(Config)}
    unknown = set(raw) - set(sections)
    if unknown:
        raise ValueError(f"unknown section(s): {', '.join(sorted(unknown))}")
    kwargs = {}
    for name in sections:
        cls = type(getattr(Config(), name))
        kwargs[name] = _fill(cls, raw.get(name, {}), name)
    return Config(**kwargs)
