"""
Shared fixtures. Nothing here may reach the real database, the real RabbitMQ
server or real hardware, even when run on the Pi with a live .env.
"""

import os
import sys
import time
import uuid

# set before anything calls load_dotenv(), which never overrides these
os.environ.update(
    RABBITMQ_ENABLED="false",
    RABBITMQ_HOST="rabbitmq.invalid",
    RABBITMQ_USER="test",
    RABBITMQ_PASSWORD="test",
    ODB_PORT="/dev/null-obd",
)
sys.modules["board"] = None  # makes `import board` fail, so no I2C access

import gpsd
import pika
import pymongo
import pytest

import devices.usb_obd
import helpers.tail_log
import loggers.mongodb
import loggers.rabbit_mq
import trip_detector
from fakes import FakeBroker, FakeOBD

MONGO_URL = os.environ.get("TEST_MONGO_URL", "mongodb://localhost:27017")
RealMongoClient = pymongo.MongoClient


@pytest.fixture(autouse=True)
def broker(monkeypatch):
    fake = FakeBroker()
    monkeypatch.setattr(pika, "BlockingConnection", fake.connect)
    return fake


@pytest.fixture(autouse=True)
def car(monkeypatch):
    """The fake car behind every OBD connection"""
    fake = FakeOBD()
    monkeypatch.setattr(devices.usb_obd, "OBD", fake.open)
    return fake


@pytest.fixture(autouse=True)
def no_gpsd(monkeypatch):
    def refuse(*args, **kwargs):
        raise ConnectionError("no gpsd in tests")

    monkeypatch.setattr(gpsd, "connect", refuse)
    monkeypatch.setattr(gpsd, "get_current", refuse)


@pytest.fixture(autouse=True)
def database(monkeypatch):
    """
    A throwaway database standing in for pi_i2c_logger. Tests that touch it
    fail, rather than skip, when MongoDB is not running.
    """
    name = f"trip_test_{uuid.uuid4().hex[:12]}"
    clients = []

    def connect():
        client = RealMongoClient(MONGO_URL, tz_aware=True, serverSelectionTimeoutMS=3000)
        clients.append(client)
        return client, client[name], client[name]["logs"]

    # every module that imports the helper by name needs its own patch
    for module in (loggers.mongodb, loggers.rabbit_mq, trip_detector, helpers.tail_log):
        monkeypatch.setattr(module, "MongoClient", connect)

    # and anything missed fails instead of reaching the real database
    def unpatched(*args, **kwargs):
        raise AssertionError("a test tried to open the real database")

    monkeypatch.setattr(pymongo, "MongoClient", unpatched)

    class Database:
        def __getattr__(self, attribute):
            if not clients:
                connect()
            return getattr(clients[0][name], attribute)

        def __getitem__(self, collection):
            if not clients:
                connect()
            return clients[0][name][collection]

    yield Database()

    if clients:
        clients[0].drop_database(name)
        for client in clients:
            client.close()


@pytest.fixture
def rabbit_logger(database, broker):
    """Factory for RabbitMQLogger; every logger is stopped after the test"""
    created = []

    def make(**kwargs):
        kwargs.setdefault("sync_interval", 0.05)
        logger = loggers.rabbit_mq.RabbitMQLogger(**kwargs)
        created.append(logger)
        return logger

    yield make

    for logger in created:
        logger.running = False
        logger._stop.set()
        logger._wake.set()
        logger.sync_thread.join(timeout=5)


@pytest.fixture
def wait_for():
    def wait(condition, timeout=5):
        deadline = time.monotonic() + timeout
        while not condition():
            assert time.monotonic() < deadline, "timed out"
            time.sleep(0.01)

    return wait


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()
