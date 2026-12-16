from sensors.sensor import Sensor


class AccuracyVertical(Sensor):
    def __init__(self, device):
        super().__init__(device, "gps_accuracy_v", "meters", precision=1)

    def value(self):
        try:
            return super().value(self.device.report.error["v"])
        except Exception:
            return None
