import gpsd
import pytest

from devices.gps import GPS

POSITION = ["gps_latitude", "gps_longitude", "gps_speed", "gps_heading"]
VERTICAL = ["gps_altitude", "gps_climb"]


def read_with_fix(monkeypatch, mode):
    # gpsd-py3 leaves zeros in whatever the fix cannot provide
    report = gpsd.GpsResponse()
    report.mode = mode
    report.sats_valid = 4
    if mode >= 2:
        report.lat, report.lon, report.hspeed = -8.05, -34.9, 12.0
        report.time = "2026-01-01T12:00:00.000Z"
    if mode >= 3:
        report.alt = 450.0

    monkeypatch.setattr(gpsd, "get_current", lambda: report)
    device = GPS()
    device.connected = True
    device.read()
    return device.values


@pytest.mark.parametrize("mode", [0, 1])
def test_records_no_position_without_a_fix(monkeypatch, mode):
    values = read_with_fix(monkeypatch, mode)

    assert all(values[key] is None for key in POSITION + VERTICAL)
    assert values["gps_satellites"] == 4


def test_2d_fix_has_a_position_but_no_altitude(monkeypatch):
    values = read_with_fix(monkeypatch, 2)

    assert (values["gps_latitude"], values["gps_longitude"]) == (-8.05, -34.9)
    assert values["gps_speed"] == 12.0
    assert all(values[key] is None for key in VERTICAL)


def test_3d_fix_has_everything(monkeypatch):
    values = read_with_fix(monkeypatch, 3)

    assert values["gps_altitude"] == 450
    assert values["gps_timestamp"].year == 2026


def test_gpsd_failure_leaves_values_empty():
    device = GPS()
    device.connected = True
    device.read()

    assert all(value is None for value in device.values.values())
