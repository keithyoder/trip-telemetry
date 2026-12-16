from sensors.sensor import Sensor


class FixMode(Sensor):
    def __init__(self, device):
        super().__init__(device, "gps_fix_mode", "0=unknown 1=no fix 2=2D 3=3D", precision=-1)

    def value(self):
        try:
            return super().value(self.device.report.mode)
        except Exception:
            return None
