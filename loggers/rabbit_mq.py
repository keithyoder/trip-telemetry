import pymongo
import pika
import json
import os
from datetime import datetime, UTC
from bson import ObjectId
from dotenv import load_dotenv
import threading
import time
from loggers.mongodb import MongoClient, MongoQueries

load_dotenv()

class RabbitMQLogger(MongoQueries):
    def __init__(self, rabbitmq_config=None, sync_interval=30):
        """
        Offline-first logger that queues to MongoDB and syncs to RabbitMQ when connected

        pika connections are not thread safe, so only the sync thread talks to
        RabbitMQ. write() just queues and wakes it.
        
        Parameters:
        - rabbitmq_config: Dict with RabbitMQ connection settings
        - sync_interval: Seconds between connection attempts while offline (default: 30)
        """
        self.client, self.db, self.collection = MongoClient()
        self.ensure_index()
        
        # Collection for unsent messages queue
        self.queue_collection = self.db['rabbitmq_queue']
        self.queue_collection.create_index('created_at')
        
        # RabbitMQ config
        self.rabbitmq_config = rabbitmq_config or {
            'host': os.getenv('RABBITMQ_HOST', 'trip.tessi.com.br'),
            'port': int(os.getenv('RABBITMQ_PORT', 5672)),
            'vhost': os.getenv('RABBITMQ_VHOST', 'trip_sync'),
            'user': os.getenv('RABBITMQ_USER'),
            'password': os.getenv('RABBITMQ_PASSWORD'),
            'queue': os.getenv('RABBITMQ_QUEUE', 'telemetry_sync'),
            'connection_timeout': int(os.getenv('RABBITMQ_TIMEOUT', 5))
        }
        
        self.rabbitmq_connection = None
        self.rabbitmq_channel = None
        self.is_connected = False
        self.sync_interval = sync_interval
        
        # Start background sync thread
        self.running = True
        self._wake = threading.Event()   # something new to send
        self._stop = threading.Event()
        self.sync_thread = threading.Thread(target=self._sync_loop, daemon=True)
        self.sync_thread.start()
        
        print("[INIT] RabbitMQ Queue Logger initialized")
        print(f"[QUEUE] Queue size: {self.get_queue_size()} messages")

    def _setup_rabbitmq(self):
        """Attempt to connect to RabbitMQ"""
        try:
            user = self.rabbitmq_config.get('user')
            password = self.rabbitmq_config.get('password')
            host = self.rabbitmq_config.get('host')
            
            if not user or not password or not host:
                return False
            
            credentials = pika.PlainCredentials(user, password)
            parameters = pika.ConnectionParameters(
                host=host,
                port=self.rabbitmq_config.get('port', 5672),
                virtual_host=self.rabbitmq_config.get('vhost', '/'),
                credentials=credentials,
                heartbeat=600,
                blocked_connection_timeout=self.rabbitmq_config.get('connection_timeout', 5),
                connection_attempts=1,
                socket_timeout=self.rabbitmq_config.get('connection_timeout', 5)
            )
            
            # Close existing connection if any
            if self.rabbitmq_connection and not self.rabbitmq_connection.is_closed:
                self.rabbitmq_connection.close()
            
            self.rabbitmq_connection = pika.BlockingConnection(parameters)
            self.rabbitmq_channel = self.rabbitmq_connection.channel()
            # basic_publish then raises unless the server accepts the message
            self.rabbitmq_channel.confirm_delivery()
            self.rabbitmq_channel.queue_declare(
                queue=self.rabbitmq_config.get('queue', 'telemetry_sync'),
                durable=True
            )
            
            self.is_connected = True
            print(f"[OK] Connected to RabbitMQ at {host}")
            return True
            
        except Exception as e:
            print(f"[ERROR] RabbitMQ connection failed: {type(e).__name__}: {e}")
            self.is_connected = False
            if self.rabbitmq_connection and not self.rabbitmq_connection.is_closed:
                try:
                    self.rabbitmq_connection.close()
                except:
                    pass
            return False

    def _clean_value(self, value):
        """Convert a value to JSON-serializable format"""
        if isinstance(value, datetime):
            return value.isoformat()
        elif isinstance(value, ObjectId):
            return str(value)
        elif isinstance(value, dict):
            return self._clean_document(value)
        elif isinstance(value, list):
            return [self._clean_value(v) for v in value]
        elif isinstance(value, bytes):
            return value.decode('utf-8', errors='ignore')
        else:
            return value

    def _clean_document(self, document):
        """Convert MongoDB document to plain JSON"""
        clean = {}
        for key, value in document.items():
            clean[key] = self._clean_value(value)
        return clean

    def _publish_message(self, message):
        """Publish a single message to RabbitMQ"""
        if not self.is_connected or not self.rabbitmq_channel:
            return False
        
        try:
            if self.rabbitmq_connection.is_closed:
                return False
            
            self.rabbitmq_channel.basic_publish(
                exchange='',
                routing_key=self.rabbitmq_config.get('queue', 'telemetry_sync'),
                body=json.dumps(message),
                mandatory=True,
                properties=pika.BasicProperties(
                    delivery_mode=2,  # Make message persistent
                )
            )
            return True
            
        except Exception as e:
            print(f"[ERROR]  Publish failed: {e}")
            self.is_connected = False
            return False

    def _sync_queue(self):
        """Send everything queued, oldest first. Only the sync thread calls this."""
        total = 0
        while self.running:
            batch = list(self.queue_collection.find().sort('created_at', 1).limit(100))
            sent = 0
            for queued_msg in batch:
                if not self.running or not self._publish_message(queued_msg.get('message')):
                    break
                # confirmed by the server, so it is safe to forget
                self.queue_collection.delete_one({'_id': queued_msg['_id']})
                sent += 1
            total += sent
            if len(batch) == 100 and sent == 100:
                print(f"[OK] Synced {total} messages so far")
                continue
            break

        if total > 0:
            print(f"[OK] Synced {total} messages to RabbitMQ")
        return total

    def _service_connection(self):
        """Let pika answer heartbeats and notice a dropped connection"""
        try:
            self.rabbitmq_connection.process_data_events(time_limit=0)
        except Exception as e:
            print(f"[ERROR] RabbitMQ connection lost: {e}")
            self.is_connected = False

    def _sync_loop(self):
        """Background thread that owns the RabbitMQ connection"""
        print(f"[QUEUE] Sync loop started (retry interval: {self.sync_interval}s)")

        while self.running:
            try:
                # cleared before reading the queue, so a write during the send
                # still wakes the next pass
                self._wake.clear()

                if self.is_connected:
                    self._service_connection()
                elif self.get_queue_size() > 0:
                    self._setup_rabbitmq()

                if self.is_connected:
                    self._sync_queue()
            except Exception as e:
                print(f"[ERROR] Sync loop error: {e}")
                self.is_connected = False

            if self.is_connected:
                self._wake.wait(self.sync_interval)
            else:
                # new readings must not trigger a connection attempt each second
                self._stop.wait(self.sync_interval)

    def write(self, data):
        """Write data to MongoDB and queue for RabbitMQ"""
        try:
            # MongoDB keeps a native datetime so it can be queried by range;
            # only the RabbitMQ copy below is converted to ISO strings
            if 'timestamp' not in data:
                data['timestamp'] = datetime.now(UTC)
            
            data['_id'] = data['timestamp']
            
            # Save to MongoDB logs
            self.collection.insert_one(data)
            print(f"[OK] Saved to MongoDB: {data['_id']}")
            
            # Prepare message for RabbitMQ
            clean_doc = self._clean_document(data)
            message = {
                'collection': 'logs',
                'document': clean_doc,
                'timestamp': clean_doc.get('timestamp')
            }
            
            self.queue_collection.insert_one({
                'message': message,
                'created_at': datetime.now(),
                'log_id': data['_id']
            })
            self._wake.set()
                
        except Exception as e:
            print(f"[ERROR] Write error: {e}")

    def get_queue_size(self):
        """Get number of messages waiting to be synced"""
        return self.queue_collection.count_documents({})

    def get_connection_status(self):
        """Check if connected to RabbitMQ"""
        return self.is_connected

    def force_sync(self):
        """Wake the sync thread now, if connected"""
        print("[SYNC] Manual sync triggered")
        self._wake.set()

    def clear_queue(self):
        """Clear all queued messages (use with caution!)"""
        count = self.get_queue_size()
        self.queue_collection.delete_many({})
        print(f"[CLEAR]  Cleared {count} messages from queue")

    def close(self):
        """Close connections and stop sync thread"""
        print("[STOP] Shutting down logger...")
        self.running = False
        self._stop.set()
        self._wake.set()

        # unsent messages stay queued for the next start
        if self.sync_thread.is_alive():
            self.sync_thread.join(timeout=5)

        # only touch the connection once its thread has let go of it
        if (not self.sync_thread.is_alive()
                and self.rabbitmq_connection and not self.rabbitmq_connection.is_closed):
            try:
                self.rabbitmq_connection.close()
                print("[CLOSE] RabbitMQ connection closed")
            except Exception:
                pass

        print(f"[QUEUE] Final queue size: {self.get_queue_size()}")
        self.client.close()
        print("[CLOSE] MongoDB connection closed")