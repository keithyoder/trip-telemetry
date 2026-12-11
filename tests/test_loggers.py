import threading
from datetime import datetime, timedelta, UTC

import pytest

from helpers.tail_log import tail_log
from helpers.today import Today
from loggers.mongodb import MongoDBLogger


def reading(seconds=0, **values):
    """A reading taken `seconds` after the start of today"""
    return {"timestamp": Today.start() + timedelta(seconds=seconds), **values}


@pytest.fixture
def offline(broker):
    broker.up = False


def test_stores_a_datetime_and_publishes_an_iso_string(database, broker, rabbit_logger, wait_for):
    logger = rabbit_logger()
    logger.write(reading(1, gps_speed=3.0))
    wait_for(lambda: broker.delivered)

    assert isinstance(database["logs"].find_one()["timestamp"], datetime)
    message = broker.delivered[0]
    assert message["collection"] == "logs"
    assert message["timestamp"] == (Today.start() + timedelta(seconds=1)).isoformat()


def test_queues_while_offline_and_sends_in_order_later(broker, offline, rabbit_logger, wait_for):
    logger = rabbit_logger()
    for second in range(250):
        logger.write(reading(second, n=second))
    assert logger.get_queue_size() == 250

    broker.up = True
    wait_for(lambda: logger.get_queue_size() == 0)

    assert [m["document"]["n"] for m in broker.delivered] == list(range(250))


def test_keeps_a_message_the_server_rejects(broker, rabbit_logger, wait_for):
    broker.rejecting = True
    logger = rabbit_logger()
    logger.write(reading(1))
    wait_for(lambda: broker.connection_attempts >= 2)

    assert logger.get_queue_size() == 1

    broker.rejecting = False
    wait_for(lambda: logger.get_queue_size() == 0)
    assert len(broker.delivered) == 1


def test_only_the_sync_thread_publishes(broker, rabbit_logger, wait_for):
    logger = rabbit_logger()
    for second in range(50):
        logger.write(reading(second))
    wait_for(lambda: len(broker.delivered) == 50)

    assert broker.publishing_threads == {logger.sync_thread}
    assert threading.current_thread() not in broker.publishing_threads


def test_writing_while_offline_does_not_trigger_reconnects(
    broker, offline, rabbit_logger, wait_for
):
    logger = rabbit_logger(sync_interval=60)
    logger.write(reading(0))
    for second in range(1, 50):
        logger.write(reading(second))

    assert broker.connection_attempts <= 1


def test_daily_max_min_covers_today_only(offline, rabbit_logger):
    logger = rabbit_logger()
    logger.write(reading(-3600, temp=99.0))  # yesterday
    logger.write(reading(10, temp=18.0))
    logger.write(reading(20, temp=31.0))
    logger.write(reading(30, temp=None))

    result = logger.daily_max_min("temp")[0]

    assert result["minReading"]["value"] == 18.0
    assert result["maxReading"]["value"] == 31.0
    assert result["maxReading"]["time"] == Today.start() + timedelta(seconds=20)


def test_daily_max_min_is_empty_without_readings(offline, rabbit_logger):
    assert rabbit_logger().daily_max_min("temp") == []


@pytest.mark.parametrize("make", ["rabbit", "mongo"])
def test_both_loggers_index_timestamp_without_expiry(make, database, offline, rabbit_logger):
    rabbit_logger() if make == "rabbit" else MongoDBLogger(enable_rabbitmq=False)

    index = database["logs"].index_information()["timestamp_1"]

    assert "expireAfterSeconds" not in index


def test_tail_log_prints_the_newest_records(database, capsys):
    database["logs"].insert_many([{"n": n, "timestamp": datetime.now(UTC)} for n in range(5)])

    tail_log(2)

    printed = capsys.readouterr().out
    assert "'n': 4" in printed and "'n': 3" in printed and "'n': 2" not in printed
