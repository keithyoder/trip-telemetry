import gpsd
from devices.device import Device
from sensors.gps.latitude import Latitude
from sensors.gps.longitude import Longitude
from sensors.gps.altitude import Altitude
from sensors.gps.speed import Speed
from sensors.gps.time import Time
from sensors.gps.climb import Climb
from sensors.gps.satellites import Satellites
from sensors.gps.heading import Heading
from sensors.gps.accuracy import Accuracy
from sensors.gps.accuracy_vertical import AccuracyVertical
from sensors.gps.speed_error import SpeedError
from sensors.gps.fix_mode import FixMode
from helpers.solar_position import SolarPosition


class GPS(Device):
    def __init__(self):
        super().__init__("GPS")
        try:
            gpsd.connect()
            self.connected = True
        except Exception:
            self.connected = False
        self.values = {}
        self.report = None
        self.device = None
        self.sensors = [
            Time(self),
            Latitude(self),
            Longitude(self),
            Altitude(self),
            Speed(self),
            Climb(self),
            Satellites(self),
            Heading(self),
            Accuracy(self),
            AccuracyVertical(self),
            SpeedError(self),
            FixMode(self),
        ]

    def read(self):
        try:
            self.report = gpsd.get_current()
        except Exception:
            self.report = None
        super().read()
        self._blank_without_fix()

    def _blank_without_fix(self):
        # gpsd-py3 fills in zeros for whatever the current fix can't provide,
        # which would be logged as a real position at 0,0
        mode = self.report.mode if self.report else 0
        missing = []
        if mode < 2:
            missing += ["gps_latitude", "gps_longitude", "gps_speed", "gps_heading"]
            missing += ["gps_accuracy", "gps_speed_error"]
        if mode < 3:
            missing += ["gps_altitude", "gps_climb", "gps_accuracy_v"]
        for key in missing:
            self.values[key] = None

    def solar_position(self):
        if not self.report:
            return None
        coords = {"latitude": self.report.lat, "longitude": self.report.lon}
        sp = SolarPosition(self.report.get_time(), coords, timezone="America/Recife")
        return sp

    def is_connected(self):
        return self.connected
