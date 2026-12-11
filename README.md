# TripTelemetry

A Python app for a Raspberry Pi installed in a vehicle. It records data from I2C sensors, a USB GPS and an OBD-II adapter, stores it in a local MongoDB, sends it to a server over RabbitMQ when there is a connection, and shows a live dashboard.

## How it works

- Sensors are read once a second.
- Each reading is saved to MongoDB and queued for RabbitMQ. A message leaves the queue only after the server confirms it, so readings taken offline are sent later.
- After 3 minutes without movement, one reading is saved every 30 seconds. The fuel used in between is added into the next saved reading.
- A dashboard on port 8050 shows temperature, humidity, pressure, light and today's distance.

## Hardware

- Raspberry Pi with a [Qwiic hat](SENSORS.md#qwiic-hat-for-raspberry-pi)
- BMP581 temperature and pressure sensor (I2C)
- SHTC3 temperature and humidity sensor (I2C)
- LTR390 light and UV sensor (I2C)
- USB GPS receiver, read through `gpsd`
- ELM327 USB OBD-II adapter

Library and driver links are in [SENSORS.md](SENSORS.md). Any device that is missing is skipped or recorded as empty.

The fuel estimate is specific to one car, a 2.0 L Pajero TR4 running on E30. For another vehicle, change the constants in [`sensors/obd/fuel_used.py`](sensors/obd/fuel_used.py).

## Installation

You need Python 3.11 or newer, [MongoDB](https://www.mongodb.com/docs/manual/installation/) 5.2 or newer on `localhost:27017`, and `gpsd` for the GPS. On the Pi, also enable I2C with `sudo raspi-config`.

```bash
sudo apt install gpsd gpsd-clients
git clone https://github.com/keithyoder/trip-telemetry.git
cd trip-telemetry
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
```

## Configuration

Create a `.env` file in the project folder. It is ignored by git.

| Variable | Default | Purpose |
|---|---|---|
| `DEVICE` | `pi` | Name stored with each reading |
| `ODB_PORT` | `/dev/ttyUSB0` | Serial port of the OBD-II adapter |
| `RABBITMQ_HOST` | `trip.tessi.com.br` | RabbitMQ server |
| `RABBITMQ_PORT` | `5672` | |
| `RABBITMQ_VHOST` | `trip_sync` | |
| `RABBITMQ_QUEUE` | `telemetry_sync` | |
| `RABBITMQ_USER` | none | |
| `RABBITMQ_PASSWORD` | none | |
| `RABBITMQ_TIMEOUT` | `5` | Connection timeout in seconds |

Without a user and password, readings stay queued on the Pi.

## Running

```bash
python3 dashboard.py
```

Open `http://<pi-hostname>:8050`. The dashboard has no password, so anyone on the same network can open it.

### Start at boot

Save this as `/etc/systemd/system/gps.service`, adjusting the paths:

```ini
[Unit]
Description=GPS Logging Service
After=multi-user.target

[Service]
Type=idle
ExecStart=/home/<user>/trip-telemetry/.venv/bin/python /home/<user>/trip-telemetry/dashboard.py
WorkingDirectory=/home/<user>/trip-telemetry/

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now gps.service
```

### Updating

```bash
git pull
sudo systemctl restart gps.service
```

Run `pip install -r requirements.txt` in the virtual environment first if the requirements changed.

### Checking on it

```bash
journalctl -u gps.service -f                 # live log
mongosh pi_i2c_logger --eval 'db.rabbitmq_queue.countDocuments({})'   # readings waiting to be sent
```

## Recorded data

Readings are stored in the `logs` collection of the `pi_i2c_logger` database. Each has a UTC `timestamp` and a `device` name. A value is `null` when it could not be read; fields from an I2C sensor that is not connected are left out.

| Source | Field (unit) |
|---|---|
| GPS | `gps_timestamp`, `gps_latitude`, `gps_longitude` (degrees), `gps_altitude` (m), `gps_speed`, `gps_climb` (m/s), `gps_heading` (degrees), `gps_satellites` |
| OBD-II | `obd_speed` (km/h), `obd_rpm`, `obd_coolant_temp`, `obd_intake_air_temp` (°C), `obd_engine_load`, `obd_throttle_position` (%), `obd_intake_manifold_pressure` (kPa), `obd_timing_advance` (degrees), `obd_battery_voltage` (V), `obd_fuel_used_ml` (mL since the previous record) |
| BMP581 | `bmp581_temperature` (°C), `bmp581_pressure` (hPa) |
| SHTC3 | `shtc3_temperature`, `shtc3_dewpoint` (°C), `shtc3_humidity` (%) |
| LTR390 | `ltr390_ambient_light`, `ltr390_uv_raw` (raw counts), `ltr390_lux`, `ltr390_uv_index` |

## Development

```bash
python3 -m pip install -r requirements-dev.txt
ruff check .
ruff format .
pytest            # needs a local MongoDB; no hardware or RabbitMQ
```

GitHub Actions runs the lint, format check and tests on each pull request.
