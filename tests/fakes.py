import json
import threading

from obd import OBDStatus


class FakeBroker:
    """Stands in for the RabbitMQ server behind pika.BlockingConnection"""

    def __init__(self):
        self.up = True
        self.rejecting = False
        self.delivered = []
        self.connection_attempts = 0
        self.publishing_threads = set()

    def connect(self, parameters):
        self.connection_attempts += 1
        if not self.up:
            raise ConnectionError("broker down")
        return FakeConnection(self)


class FakeConnection:
    def __init__(self, broker):
        self.broker = broker
        self.is_closed = False
        self.confirms = False

    def channel(self):
        return self

    def confirm_delivery(self):
        self.confirms = True

    def queue_declare(self, queue, durable):
        pass

    def basic_publish(self, exchange, routing_key, body, properties, mandatory=False):
        self.broker.publishing_threads.add(threading.current_thread())
        if not self.broker.up:
            raise ConnectionError("broker down")
        # without confirms a real broker could drop a message unnoticed
        if self.broker.rejecting and self.confirms:
            raise RuntimeError("nacked")
        self.broker.delivered.append(json.loads(body))

    def process_data_events(self, time_limit=0):
        if not self.broker.up:
            raise ConnectionError("broker down")

    def close(self):
        self.is_closed = True


class _Quantity:
    def __init__(self, value):
        self.magnitude = value


class _Response:
    def __init__(self, value):
        self.value = None if value is None else _Quantity(value)

    def is_null(self):
        return self.value is None


class FakeOBD:
    """The car: set ignition and readings, then connections behave to match"""

    def __init__(self):
        self.ignition = True
        self.adapter_present = True  # False: the USB adapter is gone, opens fail
        self.readings = {"RPM": 2000.0, "ENGINE_LOAD": 50.0, "SPEED": 40.0, "ELM_VOLTAGE": 12.6}
        self.connections = []

    def open(self, port, fast=True):
        connection = FakeOBDConnection(self)
        self.connections.append(connection)
        return connection


class FakeOBDConnection:
    def __init__(self, car):
        self.car = car
        # like python-obd, the status is fixed at connect time
        if not car.adapter_present:
            self._status = OBDStatus.NOT_CONNECTED
        else:
            self._status = OBDStatus.CAR_CONNECTED if car.ignition else OBDStatus.OBD_CONNECTED
        self.supported_commands = set()
        self.closed = False

    def status(self):
        return self._status

    def is_connected(self):
        return self._status == OBDStatus.CAR_CONNECTED

    def query(self, command):
        if command.name == "ELM_VOLTAGE":
            return _Response(self.car.readings["ELM_VOLTAGE"])
        if not (self.car.ignition and self.is_connected()):
            return _Response(None)
        return _Response(self.car.readings.get(command.name))

    def close(self):
        self.closed = True
        self._status = OBDStatus.NOT_CONNECTED
