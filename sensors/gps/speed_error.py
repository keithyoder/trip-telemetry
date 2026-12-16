from sensors.sensor import Sensor


class SpeedError(Sensor):
    def __init__(self, device):
        super().__init__(device, "gps_speed_error", "m/s", precision=2)

    def value(self):
        try:
            return super().value(self.device.report.error["s"])
        except Exception:
            return None
