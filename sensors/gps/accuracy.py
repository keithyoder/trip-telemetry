from sensors.sensor import Sensor


class Accuracy(Sensor):
    def __init__(self, device):
        super().__init__(device, "gps_accuracy", "meters", precision=1)

    def value(self):
        try:
            return super().value(max(self.device.report.error["x"], self.device.report.error["y"]))
        except Exception:
            return None
