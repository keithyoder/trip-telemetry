import time


class LogThrottle:
    """
    Decides which readings get logged. Every reading is logged until the car
    has been stopped for STOP_AFTER_SECONDS, then one every
    STOPPED_INTERVAL_SECONDS until it moves again. At startup the car counts
    as stopped until something shows movement.

    obd_fuel_used_ml is a delta since the previous reading, so the deltas of
    skipped readings are added into the next logged record.
    """

    STOP_AFTER_SECONDS = 180
    STOPPED_INTERVAL_SECONDS = 30
    MOVING_GPS_SPEED_MPS = 1.0   # below this is drift from a parked car
    FUEL_KEY = "obd_fuel_used_ml"

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._stopped_since = None
        self._has_moved = False
        self._last_logged = None
        self._pending_fuel = None

    def filter(self, values):
        """Return the record to log for this reading, or None to skip it"""
        now = self.clock()

        fuel = values.get(self.FUEL_KEY)
        if fuel is not None:
            self._pending_fuel = (self._pending_fuel or 0) + fuel

        moving = self._is_moving(values)
        if moving:
            self._stopped_since = None
            self._has_moved = True
        elif self._stopped_since is None and (moving is False or not self._has_moved):
            self._stopped_since = now

        slowed = (self._stopped_since is not None
                  and now - self._stopped_since >= self.STOP_AFTER_SECONDS)
        if slowed and now - self._last_logged < self.STOPPED_INTERVAL_SECONDS:
            return None

        record = dict(values)
        if self._pending_fuel is not None:
            record[self.FUEL_KEY] = round(self._pending_fuel, 3)
        self._pending_fuel = None
        self._last_logged = now
        return record

    def _is_moving(self, values):
        """True or False, or None when neither OBD nor GPS can tell"""
        obd_speed = values.get("obd_speed")
        gps_speed = values.get("gps_speed")

        if obd_speed is None and gps_speed is None:
            return None
        return ((obd_speed or 0) > 0
                or (gps_speed or 0) >= self.MOVING_GPS_SPEED_MPS)
