import importlib
import sys
from datetime import timedelta

import pytest
from dash import no_update

from helpers.today import Today


@pytest.fixture
def dashboard(broker, rabbit_logger):
    broker.up = False
    sys.modules.pop("dashboard", None)
    module = importlib.import_module("dashboard")
    yield module
    module.logger.close()
    sys.modules.pop("dashboard", None)


def test_updates_before_there_are_any_readings(dashboard):
    temperature, pressure, light, humidity, odometer = dashboard.update_output(0)

    assert temperature is no_update and humidity is no_update
    assert (pressure, light, odometer) == ("0", "0", "000.00")


def test_shows_todays_min_and_max(dashboard):
    for second, temp in enumerate([22.0, 18.0, 31.0]):
        dashboard.logger.write(
            {
                "timestamp": Today.start() + timedelta(seconds=second),
                "shtc3_temperature": temp,
                "shtc3_humidity": 50.0 + second,
            }
        )

    temperature = dashboard.update_output(1)[0]

    labels = [annotation.text for annotation in temperature.layout.annotations]
    assert labels[0].startswith("Min: 18.0C") and labels[1].startswith("Max: 31.0C")
