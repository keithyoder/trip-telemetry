# CLAUDE.md

Python app for a Raspberry Pi mounted in a vehicle (Pajero TR4 2.0, 2014). It reads I2C sensors, a USB GPS and a USB ELM327 OBD-II adapter once a second, stores each reading in local MongoDB, syncs to RabbitMQ when online, and shows a Dash dashboard.

## Commands

Run everything from the repo root: imports are root-relative (`devices.`, `sensors.`, `loggers.`, `helpers.`).

```bash
source .venv/bin/activate
python3 -m pip install -r requirements-dev.txt
ruff check .
ruff format .
pytest                      # needs a local MongoDB; no hardware or RabbitMQ
python3 dashboard.py        # main entry point: sensor loop + Dash on 0.0.0.0:8050
```

There is no build step. GitHub Actions runs `ruff check .`, `ruff format --check .` and `pytest` on each PR. The lint rules (`ruff.toml`) cover errors only.

Tests use fakes for RabbitMQ, OBD and gpsd (`tests/fakes.py`) and a throwaway MongoDB database. A module that imports `MongoClient` by name must be added to the patch list in `tests/conftest.py`.

Running needs MongoDB on `localhost:27017` (database `pi_i2c_logger`, collection `logs`). The sensor hardware exists only on the Pi; elsewhere, missing devices report as disconnected or return `None`, so a clean start on a Mac does not show that sensor code works.

Configuration comes from `.env` (never commit it): `DEVICE`, `ODB_PORT` (spelled "ODB", keep it) and `RABBITMQ_{ENABLED,HOST,PORT,VHOST,USER,PASSWORD,QUEUE,TIMEOUT}`. `RABBITMQ_ENABLED` only affects `MongoDBLogger`; `RabbitMQLogger` ignores it. The consumer is the Rails app in `../trip-planner` (`telemetry_rabbitmq_consumer.rb`).

## Architecture

- `devices/`: one class per piece of hardware, subclassing `Device`. It owns the driver handle and a list of `Sensor`s. `read()` fills `device.values[sensor.key]`.
- `sensors/<device>/`: one class per measurement, subclassing `Sensor`.
- `sensors/calculated/`: values derived from stored logs (`OdometerToday`).
- `loggers/`: `rabbit_mq.RabbitMQLogger` is what `dashboard.py` uses: insert into MongoDB and into the `rabbitmq_queue` collection; a background thread publishes from that queue and deletes each message once the server confirms it. `pika` is not thread safe, so only that thread may touch the connection. `mongodb.MongoDBLogger` is the older logger. `mongodb.py` also holds what both share: the `MongoClient()` helper, which returns `(client, db, collection)`, and `MongoQueries` (`daily_max_min`, `avg_per_minute`; `daily_max_min` needs MongoDB 5.2+ for `$top`).
- `trip_detector.py`: splits logged GPS points into trips (haversine distance, stop and gap thresholds), with incremental caching and KML export.
- `helpers/`: local-day boundaries in UTC (`today.py`), sunrise/sunset (`solar_position.py`).

`dashboard.py` runs a background thread that reads all devices, merges their values into one flat dict, and passes it through `helpers/log_throttle.LogThrottle` before logging: after 3 minutes stopped (startup counts as stopped until something moves) only one record per 30 s is saved, with the skipped `obd_fuel_used_ml` deltas added into it. Don't assume records are 1 s apart. The GPS timestamp replaces the system time when available, and the timestamp is also the Mongo `_id`. Both loggers index `logs.timestamp` at startup. Logs are kept indefinitely. MongoDB holds it as a native UTC datetime (`MongoClient()` is `tz_aware`); only the RabbitMQ message uses ISO strings.

## Conventions

- `Sensor.value()` is overridden: subclasses define `value(self)`, read the hardware, and pass the raw number to `super().value(x)` for rounding. `precision=-1` skips rounding.
- A failed read returns `None` and must never crash the loop. Wrap hardware access in `try/except`.
- Hardware libraries are imported inside the device's `__init__` `try` block where possible.
- Sensor keys (`gps_speed`, `obd_rpm`, ...) are the stored field names, used by `trip_detector.py`, dashboard callbacks and downstream consumers. Renaming one breaks historical data.
- Units: `gps_speed` is m/s, `obd_speed` is km/h.
- `obd_fuel_used_ml` is a per-reading delta, summable over any time range, not a rate or total. See the docstring in `sensors/obd/fuel_used.py` before changing the model or its constants.

To add a sensor: create the class under `sensors/<device>/`, add it to that device's `sensors` list, and, if it goes on the dashboard, add its `dashboard_gauge()` to the layout and an `Output` plus return value to `update_output` in `dashboard.py`.

## Hardware quirks

- BMP581: NORMAL mode never reports data ready, so `BMP581.is_connected()` triggers a FORCED conversion and sleeps 150 ms. It has side effects and runs more than once per loop.
- LTR390: saturated raw counts are reported as `None`. The ceiling depends on the configured resolution (currently 13-bit).
- OBD: `USBOBD.read()` reconnects in a background thread when disconnected or when RPM goes unanswered for 30 s, because python-obd never upgrades a connection made with the ignition off.
- GPS: without a fix `gpsd-py3` reports position, speed and altitude as 0, so `GPS.read()` stores `None` instead (altitude and climb also need a 3D fix).
- OBD: this vehicle does not support `FUEL_LEVEL`, `FUEL_RATE` or `ETHANOL_PERCENT`.

## Known issues

- Records written by older versions of `RabbitMQLogger` hold `timestamp` as an ISO string, which `trip_detector.py` queries don't match.
- `OdometerToday` counts only finished trips; the one in progress is left out until a stop or gap longer than 5 minutes closes it.

## Other files

Reference docs for the sensor libraries are in `SENSORS.md`.
