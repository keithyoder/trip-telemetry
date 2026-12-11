from dash import Dash, html, dcc, Input, Output, callback, no_update
import dash_daq as daq
import time
import asyncio
import threading
from datetime import datetime, UTC
from devices.bmp581 import BMP581
from devices.ltr390 import LTR390
from devices.usb_obd import USBOBD
from devices.shtc3 import SHTC3
from devices.gps import GPS
#from loggers.mongodb import MongoDBLogger
from loggers.rabbit_mq import RabbitMQLogger

from sensors.calculated.odometer_today import OdometerToday
from helpers.log_throttle import LogThrottle
from dotenv import load_dotenv
import os

LOG_FILE = "dashboard_log.json"
load_dotenv()

DEVICE = os.environ.get('DEVICE', 'pi')

bmp581 = BMP581(1019)
ltr390 = LTR390()
shtc3 = SHTC3()
usb_gps = GPS()
usb_odb = USBOBD(os.environ.get('ODB_PORT', '/dev/ttyUSB0'))
odometer_today = OdometerToday()

devices = [bmp581, ltr390, usb_odb, shtc3, usb_gps]
values = {}

#logger = MongoDBLogger()
logger = RabbitMQLogger()
log_throttle = LogThrottle()
app = Dash()

app.layout = html.Div(
    style={
        "display": "grid",
        "gridTemplateColumns": "repeat(4, 1fr)",  # 4 columns
        "gridTemplateRows": "repeat(3, auto)",   # 3 rows
        "gap": "20px",
        "padding": "20px"
    },
    children=[
        bmp581.sensor("bmp581_pressure").dashboard_gauge(),
        ltr390.sensor("ltr390_ambient_light").dashboard_gauge(),
        shtc3.sensor("shtc3_temperature").dashboard_gauge(),
        shtc3.sensor("shtc3_humidity").dashboard_gauge(),
        odometer_today.dashboard_gauge(),
        dcc.Interval(
            id='interval-component',
            interval=1*1000, # in milliseconds
            n_intervals=0
        )
    ]
)

def gauge_figure(key):
    daily_range = logger.daily_max_min(key)
    if not daily_range:  # no readings stored yet today
        return no_update
    return shtc3.sensor(key).figure(
        current=values.get(key, 0),
        daily_range=daily_range[0]
    )

@callback(
    [
        Output('shtc3_temperature', 'figure'),
        Output('bmp581_pressure', 'value'),
        Output('ltr390_ambient_light', 'value'),
        Output('shtc3_humidity', 'figure'),
        Output('odometer_today', 'value'),
    ],
    Input('interval-component', 'n_intervals')
)

def update_output(n):
    figure = gauge_figure("shtc3_temperature")
    humidity = gauge_figure("shtc3_humidity")
    if 'bmp581_pressure' not in values:    
        pressure = '0' 
    else:
        pressure = f"{values['bmp581_pressure']:.1f}"

    if 'ltr390_lux' not in values:    
        light = '0' 
    else:
        light = f"{values['ltr390_lux']:.0f}"

    return [figure, pressure, light, humidity, f"{odometer_today.value() or 0:0>6.2f}"]

def read_sensors():
    while True:
        values["timestamp"] = datetime.now(UTC).replace(microsecond=0)
        values["device"] = DEVICE
        for device in devices:
            # read() checks the connection itself; OBD uses it to reconnect
            try:
                device.read()
            except Exception as e:
                print(f"[ERROR] {device.name} read failed: {e}")
        time.sleep(1)
        for device in devices:
            values.update(device.values)
        gps_timestamp = values.get("gps_timestamp")
        values["timestamp"] = gps_timestamp if gps_timestamp is not None else values["timestamp"]
        record = log_throttle.filter(values)
        if record is not None:
            logger.write(record)

def run_async_loop(loop):
    asyncio.set_event_loop(loop)
    loop.run_forever(read_sensors())

if __name__ == '__main__':
    new_loop = asyncio.new_event_loop()
    
    # Start the async sensor reading in a separate thread
    async_thread = threading.Thread(target=run_async_loop, args=(new_loop,))
    async_thread.daemon = True # Allow the main program to exit even if this thread is running
    async_thread.start()

    app.run(host='0.0.0.0', debug=False, use_reloader=False)
