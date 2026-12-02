"""Транспорт Paho MQTT загружается и запускается явно. Импорт приложения его не запускает."""
import json
from uuid import uuid4
from ..diagnostics import StateLog


class MQTTTransport:
    def __init__(self, config, credentials, receiver):
        import paho.mqtt.client as mqtt
        self.mqtt, self.config, self.receiver = mqtt, config, receiver
        self.diagnostics = StateLog()
        self.stopping = False
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
            client_id='homelan-'+uuid4().hex, clean_session=True)
        self.client.connect_timeout=5
        self.client.reconnect_delay_set(min_delay=1,max_delay=30)
        if credentials.get('username'):
            self.client.username_pw_set(credentials['username'],credentials.get('password',''))
        if config['tls']:self.client.tls_set()
        self.client.on_connect=self._connect
        self.client.on_disconnect=self._disconnected
        self.client.on_connect_fail=self._disconnected
        self.client.on_message=lambda c,u,m:receiver.message(m.topic,m.payload,m.retain)
        self.client.on_subscribe=self._subscribed

    def _disconnected(self, client=None, userdata=None, disconnect_flags=None, reason=None, properties=None):
        detail = str(reason) if reason is not None else 'Connection failed'
        self.diagnostics.changed('mqtt-transport','stopped' if self.stopping else 'error',
                                 '' if self.stopping else detail)
        try:self.receiver.disconnected()
        except Exception:
            self.receiver.mqtt=False
            self.receiver.error='Ошибка сохранения состояния после потери MQTT'

    def _connect(self, client, userdata, flags, reason, properties):
        if reason.is_failure:
            self._disconnected(reason=reason);return
        result, _ = client.subscribe(self.config['base_topic']+'/#',qos=0)
        if result != self.mqtt.MQTT_ERR_SUCCESS:self._disconnected(reason='Subscribe failed: '+str(result))

    def _subscribed(self, client, userdata, mid, reasons, properties):
        if any(r.is_failure for r in reasons):self._disconnected(reason='Subscription rejected')
        else:
            try:
                self.receiver.connected()
                self.diagnostics.changed('mqtt-transport','connected')
            except Exception:self._disconnected(reason='Connection state processing failed')

    def start(self):
        self.stopping = False
        self.client.connect_async(self.config['host'],self.config['port'],keepalive=30)
        self.client.loop_start()

    def stop(self):
        self.stopping = True
        self.client.disconnect()
        self.client.loop_stop()

    def publish(self, topic, payload):
        if not self.client.is_connected():raise ConnectionError('MQTT unavailable')
        # QoS 0 без retain. Команды не повторяются после переподключения.
        result=self.client.publish(topic,json.dumps(payload,ensure_ascii=False,allow_nan=False),qos=0,retain=False)
        if result.rc != self.mqtt.MQTT_ERR_SUCCESS:raise ConnectionError('MQTT publish failed')

    def refresh(self):
        # Подписываемся заново для получения текущего сохранённого реестра и снимков Z2M.
        self.client.subscribe(self.config['base_topic']+'/#',qos=0)
