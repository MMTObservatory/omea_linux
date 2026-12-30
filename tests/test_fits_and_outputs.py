from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from astropy.io import fits

from omea import board, outputs
from omea.camera import RawFrame
from omea.config import CameraConfig, Config, OutputConfig, load_config
from omea.ephem import Site
from omea.camera import SimCamera
from omea.fitsout import build_header, frame_suffix, read_frame, write_frame


@pytest.fixture
def frame():
    start = datetime(2026, 10, 10, 3, 15, 0, 250000, tzinfo=timezone.utc)
    return RawFrame(data=np.zeros((2, 2), np.uint16), start=start,
                    end=start + timedelta(seconds=21.9), exposure=20.0, gain=250,
                    offset=30, sensor_temp=-5.3, cooler_power=41.0,
                    camera="ZWO ASI294MC Pro")


def test_header_keeps_skywatch_conventions(tmp_path, frame):
    cfg = Config()
    site = Site(cfg.site)
    cube = np.full((3, 1411, 1422), 1930, np.int16)
    extra = {"fratio": 2.8, "focus": 1320, "temp_ext": 11.2, "rh_ext": float("nan"),
             "sun_alt": -40.0, "moon_alt": 12.0, "moon_az": 100.0}
    hdr = build_header(cube, frame, site, cfg.image, extra)
    stem = site.stem(frame.end)
    path = tmp_path / f"{stem}.fits.bz2"
    write_frame(path, cube, hdr)

    with fits.open(path) as hdul:
        h = hdul[0].header
        assert hdul[0].data.shape == (3, 1411, 1422)
        assert hdul[0].data.dtype.kind == "i" and h["BITPIX"] == 16
    # DATE is UT readout time; DATE-OBS is LOCAL exposure start (Skywatch's quirk)
    assert h["DATE"] == "2026-10-10T03:15:22.150000"
    assert h["DATE-OBS"] == "2026-10-09T20:15:00.250000"
    assert stem == "2026_10_09__20_15_22"
    assert (h["X1"], h["X2"], h["Y1"], h["Y2"]) == (701, 3544, 1, 2822)
    assert h["EXPOSURE"] == 20.0 and h["GAIN_ELE"] == 250 and h["OFFSET_E"] == 30
    assert h["SITELAT"] == "+31:41:12:00" and h["SITELONG"] == "-110:53:03:00"
    assert "Iris F2.8" in str(h["COMMENT"])
    assert h["HUMIDITY"] == 0.0                     # NaN never reaches the header
    assert h["DATE-BEG"] == "2026-10-10T03:15:00.250000"


def test_skycam_utils_reads_our_frames(tmp_path, frame):
    """The file name and DATE must give skycam_utils the same frame time."""
    pytest.importorskip("skycam_utils")
    from skycam_utils.alcor.timeutils import _alcor_frame_time, _frame_time
    cfg = Config()
    site = Site(cfg.site)
    cube = np.full((3, 1411, 1422), 1930, np.int16)
    path = tmp_path / f"{site.stem(frame.end)}.fits.bz2"
    write_frame(path, cube, build_header(cube, frame, site, cfg.image, {}))
    t_name = _alcor_frame_time(path).datetime
    t_date = _frame_time(path).datetime
    assert abs((t_name - t_date).total_seconds()) < 1.0


def test_fz_frame_is_lossless_and_keeps_the_header(tmp_path, frame):
    cfg = Config()
    site = Site(cfg.site)
    rng = np.random.default_rng(1)
    cube = rng.normal(1930, 40, (3, 1411, 1422)).astype(np.int16)
    cube[:, 0, 0] = 32767, -32768, 0
    hdr = build_header(cube, frame, site, cfg.image, {"fratio": 2.8})
    old, new = tmp_path / "a.fits.bz2", tmp_path / "a.fits.fz"
    write_frame(old, cube, hdr)
    write_frame(new, cube, hdr)
    (d_old, h_old), (d_new, h_new) = read_frame(old), read_frame(new)
    assert d_new.dtype.kind == "i"
    np.testing.assert_array_equal(d_new, cube)
    np.testing.assert_array_equal(d_old, cube)
    skip = {"SIMPLE", "XTENSION", "EXTEND", "PCOUNT", "GCOUNT", "EXTNAME", "COMMENT", ""}
    keys = [k for k in h_old if k not in skip]
    assert "DATE-OBS" in keys and "EXPOSURE" in keys
    assert {k: h_new[k] for k in keys} == {k: h_old[k] for k in keys}
    assert set(h_old["COMMENT"]) <= set(h_new["COMMENT"])
    with pytest.raises(ValueError):
        write_frame(tmp_path / "a.jpg", cube, hdr)


def test_skycam_utils_reads_fz_frames(tmp_path, frame):
    """Exposure and time come from the extension; an empty primary would read as 20 s."""
    frames = pytest.importorskip("skycam_utils.alcor.frames",
                                 reason="skycam_utils without .fits.fz support")
    from skycam_utils.alcor.io import load_alcor_fits
    from skycam_utils.alcor.timeutils import _alcor_frame_time, _frame_time, _read_frame_settings
    frame.exposure, frame.gain = 7.5, 120
    cfg = Config()
    site = Site(cfg.site)
    cube = np.full((3, 1411, 1422), 1930, np.int16)
    path = tmp_path / f"{site.stem(frame.end)}.fits.fz"
    write_frame(path, cube, build_header(cube, frame, site, cfg.image, {}))
    assert _read_frame_settings(path) == (7.5, 120.0)
    assert abs((_alcor_frame_time(path) - _frame_time(path)).sec) < 1.0
    np.testing.assert_array_equal(load_alcor_fits(path, badpix=None)[0], cube)
    assert frames.find_alcor_frames(tmp_path) == [path]


def test_format_changes_with_the_night_not_the_clock():
    site = Site(Config().site)
    fz_from = OutputConfig().fz_from

    def suffix(*utc):
        return frame_suffix(site.day_dir(datetime(*utc, tzinfo=timezone.utc)), fz_from)

    # local noon on 1 January 2027 is 19:00 UT; before it is the night of the 31st
    assert suffix(2027, 1, 1, 7, 30) == ".fits.bz2"        # 00:30 local
    assert suffix(2027, 1, 1, 18, 59, 59) == ".fits.bz2"
    assert suffix(2027, 1, 1, 19, 0, 0) == ".fits.fz"
    assert suffix(2027, 6, 1, 6) == ".fits.fz"
    assert frame_suffix("2027-06-01", "") == ".fits.bz2"


def test_fz_from_must_be_a_date(tmp_path):
    path = tmp_path / "c.toml"
    for text in ('"2027-1-1"', '"soon"', "2027-01-01", '"20270101"'):
        path.write_text(f"[output]\nfz_from = {text}\n")
        with pytest.raises(ValueError, match="fz_from"):
            load_config(path)
    path.write_text('[output]\nfz_from = ""\n')
    assert load_config(path).output.fz_from == ""


def test_simulator_replays_both_formats(tmp_path, frame):
    cfg = Config()
    site = Site(cfg.site)
    cube = np.full((3, 1411, 1422), 2000, np.int16)
    hdr = build_header(cube, frame, site, cfg.image, {})
    for name in ("2026_12_31__20_00_00.fits.bz2", "2027_01_01__21_00_00.fits.fz"):
        write_frame(tmp_path / name, cube, hdr)
    cam = SimCamera(CameraConfig(driver="sim", sim_archive=str(tmp_path)), cfg.image)
    assert len(cam.files) == 2
    for _ in cam.files:
        assert cam.expose(0.001, 250).data.shape == (2822, 4144)


def test_day_directory_runs_noon_to_noon():
    site = Site(Config().site)
    # MST = UT - 7: 18:59:59 UT is 11:59:59 local, still the previous directory
    assert site.day_dir(datetime(2026, 10, 10, 18, 59, 59, tzinfo=timezone.utc)) == "2026-10-09"
    assert site.day_dir(datetime(2026, 10, 10, 19, 0, tzinfo=timezone.utc)) == "2026-10-10"
    # 11:59 local on the 11th is still the 10th's directory; noon starts the 11th
    assert site.day_dir(datetime(2026, 10, 11, 18, 59, tzinfo=timezone.utc)) == "2026-10-10"
    assert site.day_dir(datetime(2026, 10, 11, 19, 0, tzinfo=timezone.utc)) == "2026-10-11"


def test_weather_line_matches_skywatch():
    site = Site(Config().site)
    local = site.local(datetime(2026, 10, 11, 1, 16, 54, tzinfo=timezone.utc))
    d = board.BoardData(time=0, temp_ext=10.9, rh_ext=89.2, temp_int=16.2, rh_int=46.4,
                        temp_hot=12.3, heater_on=False, auto_heat=True, heater_power=50,
                        dew_point=9.2)
    line = outputs.weather_line(local, d, -5.3)
    # a real line from DataOut_Weather.csv, 2026-10-10 6:16:54 PM
    assert line == "46305.76174;10/10/2026 6:16:54 PM;10.9;16.2;12.3;-5.3;89;46;FALSE;-1.00;-1.0;-1;\r\n"


def test_weather_history_round_trips(tmp_path):
    site = Site(Config().site)
    path = tmp_path / "DataOut_Weather.csv"
    d = board.BoardData(time=0, temp_ext=10.9, rh_ext=89.2, temp_int=16.2, rh_int=46.4,
                        temp_hot=12.3, heater_on=True, auto_heat=True, heater_power=50,
                        dew_point=9.2)
    t0 = datetime(2026, 10, 11, 1, 16, 54, tzinfo=timezone.utc)
    for k in range(3):
        outputs.append_weather(path, outputs.weather_line(site.local(t0 + timedelta(minutes=k)),
                                                          d, -5.3))
    rows = outputs.read_weather(path, (t0 + timedelta(seconds=30)).timestamp(), site.tz)
    assert [r["time"] for r in rows] == pytest.approx(
        [(t0 + timedelta(minutes=k)).timestamp() for k in (1, 2)], abs=1)
    assert rows[0]["temp_ext"] == 10.9 and rows[0]["rh_ext"] == 89 and rows[0]["heater_on"]
    assert rows[0]["ccd_temp"] == -5.3


def test_live_csv_round_trips(tmp_path):
    path = tmp_path / "omea_live.csv"
    outputs.append_csv(path, ["time", "file", "exposure", "nstars"],
                       {"time": "2026-10-13T23:25:48+00:00", "file": "a.fits.bz2",
                        "exposure": 0.0048141, "nstars": float("nan")})
    (row,) = outputs.read_csv(path)
    assert row["time"] == "2026-10-13T23:25:48+00:00" and row["file"] == "a.fits.bz2"
    assert row["exposure"] == pytest.approx(0.0048141, rel=1e-4)
    assert np.isnan(row["nstars"])
