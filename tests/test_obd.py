import pytest

import devices.usb_obd
from devices.usb_obd import USBOBD
from sensors.obd import fuel_used


@pytest.fixture
def adapter(monkeypatch, clock, car):
    monkeypatch.setattr(devices.usb_obd.time, "monotonic", clock)

    def make():
        device = USBOBD("test-port")

        def tick(seconds):
            for _ in range(seconds):
                clock.now += 1
                device.read()
                if device._reconnect_thread:
                    device._reconnect_thread.join(timeout=5)
            return device.values

        return device, tick

    return make


def test_reads_the_car(adapter):
    _, tick = adapter()

    values = tick(2)

    assert values["obd_rpm"] == 2000
    assert values["obd_speed"] == 40
    assert values["obd_fuel_used_ml"] > 0


def test_picks_up_the_car_after_starting_with_ignition_off(adapter, car):
    car.ignition = False
    _, tick = adapter()

    values = tick(5)
    assert values["obd_rpm"] is None
    assert values["obd_battery_voltage"] == 12.6

    car.ignition = True
    assert tick(40)["obd_rpm"] == 2000


def test_recovers_after_the_ignition_is_switched_off_and_on(adapter, car):
    _, tick = adapter()
    tick(5)

    car.ignition = False
    values = tick(90)
    assert values["obd_rpm"] is None
    assert values["obd_fuel_used_ml"] is None, "an old fuel delta would be counted again"

    car.ignition = True
    assert tick(40)["obd_rpm"] == 2000
    assert all(connection.closed for connection in car.connections[:-1])


def test_does_not_reconnect_more_than_every_thirty_seconds(adapter, car):
    car.ignition = False
    _, tick = adapter()

    tick(120)

    assert len(car.connections) <= 5


def test_retries_quickly_after_the_adapter_drops_while_driving(adapter, car):
    _, tick = adapter()
    tick(5)

    car.adapter_present = False
    car.connections[-1].close()  # the USB link dies mid-trip
    tick(20)
    attempts_while_gone = len(car.connections)

    car.adapter_present = True
    assert tick(12)["obd_rpm"] == 2000, "should be back within the 10 s backoff cap"
    assert attempts_while_gone >= 4


def test_backs_off_to_thirty_seconds_when_the_adapter_stays_away(adapter, car):
    _, tick = adapter()
    tick(5)
    car.adapter_present = False
    car.connections[-1].close()

    tick(600)  # past the "just dropped" window

    before = len(car.connections)
    tick(120)
    assert len(car.connections) - before <= 5


def test_fuel_used_matches_a_hand_calculation(monkeypatch, clock):
    # 2.0 L at 2000 rpm and 50% load, E30, for one second:
    #   air  = 2.0 * (2000 / 120) * 1.184 * 0.5        = 19.733 g
    #   fuel = 19.733 / 12.9205 (blended AFR)          = 1.5273 g
    #   volume = 1.5273 / 0.7582 g/mL * 1.685 (calib.) = 3.394 mL
    class Engine:
        def query(self, command):
            return {"RPM": 2000.0, "ENGINE_LOAD": 50.0}[command.name]

    monkeypatch.setattr(fuel_used.time, "monotonic", clock)
    sensor = fuel_used.FuelUsed(Engine())

    assert sensor.value() == 0  # no interval to measure yet
    clock.now += 1
    assert sensor.value() == pytest.approx(3.394, abs=0.002)
    clock.now += 4  # a normal slow read cycle counts in full
    assert sensor.value() == pytest.approx(4 * 3.394, abs=0.005)
    clock.now += 600  # a long gap counts as 10 s at most
    assert sensor.value() == pytest.approx(10 * 3.394, abs=0.01)
