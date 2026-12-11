import pytest

from helpers.log_throttle import LogThrottle

DRIVING = dict(obd_speed=40.0, gps_speed=11.0)
STOPPED = dict(obd_speed=0.0, gps_speed=0.2)  # GPS drifts while parked
NO_DATA = dict(obd_speed=None, gps_speed=None)


@pytest.fixture
def run(clock):
    throttle = LogThrottle(clock=clock)

    def run(seconds, fuel=None, **readings):
        """Feed one reading a second; return the records that would be logged"""
        records = []
        for _ in range(seconds):
            clock.now += 1
            record = throttle.filter({"obd_fuel_used_ml": fuel, **readings})
            if record is not None:
                records.append(record)
        return records

    return run


def test_logs_every_reading_while_driving(run):
    assert len(run(600, **DRIVING)) == 600


def test_slows_to_one_in_thirty_seconds_after_three_minutes_stopped(run):
    run(60, **DRIVING)
    assert len(run(180, **STOPPED)) == 180
    assert len(run(600, **STOPPED)) == 20


def test_resumes_on_the_first_moving_reading(run):
    run(60, **DRIVING)
    run(600, **STOPPED)
    assert len(run(5, **DRIVING)) == 5


@pytest.mark.parametrize(
    "readings",
    [
        dict(obd_speed=5.0, gps_speed=None),
        dict(obd_speed=None, gps_speed=1.0),
    ],
)
def test_either_speed_source_counts_as_movement(run, readings):
    assert len(run(600, **readings)) == 600


def test_startup_without_movement_slows_down(run):
    assert len(run(180, **NO_DATA)) == 180
    assert len(run(600, **NO_DATA)) == 20


def test_losing_both_sources_while_driving_does_not_slow(run):
    run(60, **DRIVING)
    assert len(run(600, **NO_DATA)) == 600


def test_no_fuel_is_lost_by_skipping_readings(run):
    records = (
        run(60, fuel=2.0, **DRIVING) + run(900, fuel=0.3, **STOPPED) + run(1, fuel=2.0, **DRIVING)
    )

    assert sum(r["obd_fuel_used_ml"] for r in records) == pytest.approx(60 * 2.0 + 900 * 0.3 + 2.0)


def test_missing_fuel_stays_missing_rather_than_zero(run):
    assert run(1, **DRIVING)[0]["obd_fuel_used_ml"] is None


def test_does_not_modify_the_live_readings(clock):
    values = {"obd_speed": 40.0, "obd_fuel_used_ml": 1.0}
    record = LogThrottle(clock=clock).filter(values)

    record["_id"] = "added by the logger"

    assert "_id" not in values
