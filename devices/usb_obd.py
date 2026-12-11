###
# Useful OBD-II commands:
# ETHANOL_PERCENT   - not supported on this vehicle (no dedicated flex-fuel sensor)
# FUEL_LEVEL        - not supported on this vehicle
# FUEL_RATE         - not supported on this vehicle
# SPEED
# COOLANT_TEMP
# RPM
# THROTTLE_POS
# ENGINE_LOAD
# INTAKE_PRESSURE
# TIMING_ADVANCE
# INTAKE_TEMP


import logging
import threading
import time

from devices.device import Device
from obd import OBD, OBDStatus
from sensors.obd.speed import Speed
from sensors.obd.rpm import RPM
from sensors.obd.coolant_temp import CoolantTemp
from sensors.obd.engine_load import EngineLoad
from sensors.obd.intake_manifold_pressure import IntakeManifoldPressure
from sensors.obd.throttle_position import ThrottlePosition
from sensors.obd.timing_advance import TimingAdvance
from sensors.obd.intake_air_temp import IntakeAirTemp
from sensors.obd.battery_voltage import BatteryVoltage
from sensors.obd.fuel_used import FuelUsed


class USBOBD(Device):
    RECONNECT_INTERVAL_SECONDS = 30
    ECU_SILENCE_SECONDS = 30    # no RPM answer for this long means the car is gone

    def __init__(self, port):
        super().__init__("OBD")
        self.port = port
        self._reconnect_thread = None
        self._silent_since = None
        self._last_attempt = time.monotonic()
        self.obd = self._open()
        self.sensors = [
            Speed(self),
            RPM(self),
            CoolantTemp(self),
            EngineLoad(self),
            IntakeManifoldPressure(self),
            ThrottlePosition(self),
            TimingAdvance(self),
            IntakeAirTemp(self),
            BatteryVoltage(self),
            FuelUsed(self),
        ]

    def read(self):
        """
        Read all sensors, reconnecting in the background when the car stops
        answering. python-obd never upgrades a connection made with the
        ignition off, so a fresh one is the only way to pick the car up.

        Unread sensors are set to None so old values (and fuel deltas) are
        not logged again.
        """
        values = {sensor.key: None for sensor in self.sensors}
        now = time.monotonic()

        if self.is_connected():
            super().read()
            if self.values.get("obd_rpm") is not None:
                self._silent_since = None
            elif self._silent_since is None:
                self._silent_since = now
            elif now - self._silent_since >= self.ECU_SILENCE_SECONDS:
                self._start_reconnect()
            return

        # the adapter can still measure battery voltage with the car off
        if self.obd is not None and self.obd.status() != OBDStatus.NOT_CONNECTED:
            battery = self.sensor("obd_battery_voltage")
            values[battery.key] = battery.value()
        self.values = values

        if now - self._last_attempt >= self.RECONNECT_INTERVAL_SECONDS:
            self._start_reconnect()

    def _open(self):
        try:
            return OBD(self.port, fast=False)
        except Exception as e:
            logging.warning(f"[OBD] connection failed: {e}")
            return None

    def _start_reconnect(self):
        # connecting takes several seconds, so keep it off the sensor loop
        if self._reconnect_thread and self._reconnect_thread.is_alive():
            return
        old, self.obd = self.obd, None
        self._silent_since = None
        self._reconnect_thread = threading.Thread(
            target=self._reconnect, args=(old,), daemon=True)
        self._reconnect_thread.start()

    def _reconnect(self, old):
        if old is not None:
            try:
                old.close()
            except Exception as e:
                logging.warning(f"[OBD] close failed: {e}")
        new = self._open()
        self._last_attempt = time.monotonic()
        self.obd = new

    def close(self):
        if self.obd is not None:
            self.obd.close()

    def is_connected(self):
        return self.obd is not None and self.obd.is_connected()

    def supported_commands(self):
        return self.obd.supported_commands if self.obd is not None else set()

    def query(self, cmd):
        response = self.obd.query(cmd)
        if not response.is_null():
            try:
                return float(response.value.magnitude)
            except Exception:
                return None