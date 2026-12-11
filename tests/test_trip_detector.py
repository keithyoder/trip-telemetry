from datetime import datetime, timedelta, UTC

import pytest

from trip_detector import TripDetector

START = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
DAY = (START - timedelta(hours=12), START + timedelta(hours=12))
METERS_PER_DEGREE = 111_195  # of latitude, for the radius the detector uses


class Drive:
    """Builds a log of a car driving north"""

    def __init__(self):
        self.logs = []
        self.time = START
        self.latitude = -8.0

    def move(self, seconds, speed=10.0, every=1):
        for _ in range(seconds // every):
            self.time += timedelta(seconds=every)
            self.latitude += speed * every / METERS_PER_DEGREE
            self._log(speed)
        return self

    def stop(self, seconds, every=1):
        for _ in range(seconds // every):
            self.time += timedelta(seconds=every)
            self._log(0.0)
        return self

    def silence(self, seconds):
        self.time += timedelta(seconds=seconds)
        return self

    def _log(self, speed):
        self.logs.append(
            {
                "timestamp": self.time,
                "gps_latitude": self.latitude,
                "gps_longitude": -35.0,
                "gps_speed": speed,
            }
        )


def detect(database, drive, **kwargs):
    database["logs"].insert_many(drive.logs)
    return TripDetector().detect_trips(*DAY, use_cache=False, **kwargs)


def distances(trips):
    return [round(trip["total_distance_meters"]) for trip in trips]


def test_measures_a_single_trip(database):
    trips = detect(database, Drive().move(600))

    assert len(trips) == 1
    assert distances(trips)[0] == pytest.approx(5990, abs=10)
    assert trips[0]["max_speed_ms"] == 10.0


@pytest.mark.parametrize(
    "pause",
    [
        pytest.param(lambda d: d.stop(360), id="stopped, every second"),
        pytest.param(lambda d: d.stop(180).stop(180, every=30), id="stopped, throttled"),
        pytest.param(lambda d: d.silence(360), id="no records"),
    ],
)
def test_a_stop_over_five_minutes_splits_the_trip(database, pause):
    drive = pause(Drive().move(120)).move(120)

    assert len(detect(database, drive)) == 2


def test_a_short_stop_does_not_split(database):
    assert len(detect(database, Drive().move(120).stop(200).move(120))) == 1


def test_ignores_trips_that_are_too_short(database):
    assert detect(database, Drive().move(15).stop(400)) == []


def test_ignores_records_without_a_position(database):
    drive = Drive().move(120)
    drive.logs.insert(
        60,
        {
            "timestamp": drive.logs[59]["timestamp"] + timedelta(milliseconds=500),
            "gps_latitude": None,
            "gps_longitude": None,
            "gps_speed": None,
        },
    )
    drive.move(1)

    assert distances(detect(database, drive))[0] == pytest.approx(1200, abs=10)


def test_following_a_drive_live_gives_the_same_trips_as_reading_it_at_once(database):
    drive = Drive().move(120).stop(180).stop(180, every=30).move(120).stop(60).move(60).stop(400)
    live = TripDetector()
    for log in drive.logs:
        database["logs"].insert_one(dict(log))
        trips = live.detect_trips(*DAY)

    at_once = TripDetector().detect_trips(*DAY, use_cache=False)

    assert len(trips) == len(at_once) == 2
    assert distances(trips) == pytest.approx(distances(at_once), abs=15)


def test_exports_a_trip_to_kml(database, tmp_path):
    trip = detect(database, Drive().move(120))[0]

    path = TripDetector().export_trip_to_kml(trip, output_dir=str(tmp_path))

    assert "LineString" in open(path).read()
