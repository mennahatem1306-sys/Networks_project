"""MQTT 3.1.1 clients. Only the ACL-bound operator may publish on the control topic."""

import json
import logging
import os
from queue import Empty, Full, Queue
import re
import ssl
from threading import Event
from time import monotonic
from uuid import uuid4

import paho.mqtt.client as mqtt
from pydantic import ValidationError

from ..benchmark.adapters import Response
from ..bridge import CommandError
from ..core.database import log_event, now_text
from ..core.messages import canonical

LOG = logging.getLogger("uvicorn.error")
COMMANDS = "mct431/operator/commands"
EVENTS = "mct431/operator/events"
STATUS = "mct431/gateway/status"


def new_client(role):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=role + "-" + uuid4().hex[:12],
                         protocol=mqtt.MQTTv311, clean_session=True)
    client.username_pw_set(os.environ[f"M2_{role}_USER"], os.environ[f"M2_{role}_PASSWORD"])
    client.tls_set_context(ssl.create_default_context(cafile=os.environ["M2_CA_FILE"]))
    client.max_queued_messages_set(128)
    return client


class Subscription:
    def __init__(self, role, topic, qos):
        self.client = new_client(role)
        self.topic = topic
        self.qos = qos
        self.subscribed = Event()
        self.queue = Queue(128)
        self.overflow = False
        self.client.on_connect = self._connect
        self.client.on_disconnect = lambda *_: self.subscribed.clear()
        self.client.on_subscribe = self._subscribed
        self.client.on_message = self._message

    def _connect(self, client, userdata, flags, reason, properties):
        if not reason.is_failure:
            client.subscribe(self.topic, qos=self.qos)
        else:
            LOG.error("MQTT login refused for %s: %s", self.topic, reason)

    def _subscribed(self, client, userdata, mid, reasons, properties):
        if len(reasons) == 1 and reasons[0].value == self.qos:
            self.subscribed.set()
        else:
            LOG.error("MQTT subscription denied or wrong QoS: %s", self.topic)

    def _message(self, client, userdata, message):
        try:
            self.queue.put_nowait(message)
        except Full:
            self.overflow = True

    def open(self):
        self.client.connect_async(os.environ["M2_BROKER"], int(os.getenv("M2_MQTT_PORT", "8883")))
        self.client.loop_start()

    def ready(self):
        if not self.subscribed.wait(10):
            raise TimeoutError("MQTT subscription not confirmed")

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()


class BenchmarkMQTT(Subscription):
    def __init__(self, qos):
        base = f"mct431/benchmark/esp32b/q{qos}"
        self.request = base + "/request"
        super().__init__("BENCHMARK", base + "/response", qos)

    def open(self):
        super().open()
        self.ready()

    def send(self, record, key):
        if not self.subscribed.is_set():
            raise ConnectionError("MQTT subscription lost")
        receipt = self.client.publish(self.request, record, qos=self.qos, retain=False)
        if receipt.rc != mqtt.MQTT_ERR_SUCCESS:
            raise OSError(mqtt.error_string(receipt.rc))
        return {"topic": self.request, "qos": self.qos, "mid": receipt.mid}

    def poll(self):
        if self.overflow:
            raise RuntimeError("MQTT response queue full")
        result = []
        for _ in range(64):
            try:
                message = self.queue.get_nowait()
            except Empty:
                break
            if message.topic == self.topic and not message.retain and message.qos == self.qos:
                result.append(Response(message.payload, {"topic": self.topic, "mid": message.mid}))
        return result


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate keys")
    return fields


class OperatorCommands:
    """The supplied broker ACL grants exactly one account write access to COMMANDS.
    MQTT 3.1.1 subscribers cannot infer a publisher username from a payload.
    """
    principal = "operator"

    def __init__(self, gateway, validator):
        self.gateway = gateway
        self.validator = validator
        self.store = gateway.core.storage
        self.requests = {}

    def audit(self, event_type, allowed, event_id):
        # Link to the durable control audit without copying payloads into evidence.
        if self.gateway.benchmarks is None:
            return
        runner = self.gateway.benchmarks.runner
        run_id = getattr(runner, "active_run", None)
        if run_id is not None:
            with runner.store.transaction() as db:
                db.execute("""INSERT INTO security_events
                    (run_id,principal,event_type,topic,allowed,evidence_ref) VALUES (?,?,?,?,?,?)""",
                    (run_id, self.principal, event_type, COMMANDS, int(allowed), f"message_events/{event_id}"))

    def reject(self, code, request_id=None, cmd_id=None):
        with self.store.transaction() as db:
            log_event(db, self.principal, "MQTT_REJECTION", "REJECTED", protocol="MQTT",
                      error_code=code, result=request_id, cmd_id=cmd_id)
            event_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.audit(code, False, event_id)
        return [dict(schema_version=1, msg_type="COMMAND_EVENT", event="REJECTED",
                     request_id=request_id, cmd_id=cmd_id, error_code=code)]

    def process(self, message):
        if message.topic != COMMANDS or message.qos != 1 or message.retain:
            return self.reject("UNAUTHORIZED_ENVELOPE")
        try:
            if len(message.payload) > 4096:
                raise ValueError
            data = json.loads(message.payload.decode("utf-8"), object_pairs_hook=unique_fields)
            if type(data) is not dict or not isinstance(data.get("request_id"), str):
                raise ValueError
            key = data.pop("request_id")
            if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", key):
                raise ValueError
        except (ValueError, RecursionError):
            return self.reject("INVALID_REQUEST")
        with self.store.transaction(write=False) as db:
            saved = db.execute("""SELECT cmd_id,payload FROM message_events
                WHERE source=? AND msg_type='MQTT_REQUEST' AND result=?""",
                               (self.principal, key)).fetchone()
        try:
            if ("cmd_id" in data or "principal" in data or type(data.get("schema_version")) is not int):
                raise ValueError
            checked = self.validator.validate_python(dict(data, cmd_id=1)).model_dump(exclude={"cmd_id"})
        except (ValidationError, ValueError):
            # Give the UI a correlation ID without creating an executable REST reservation.
            return self.reject("INVALID_REQUEST", key, saved["cmd_id"] if saved else self.store.reserve("cmd")[0])
        if saved:
            cmd_id = saved["cmd_id"]
            if saved["payload"] != canonical(checked):
                return self.reject("REQUEST_ID_CONFLICT", key, cmd_id)
            status = self.gateway.command_status(cmd_id)
            if not status:
                return self.reject("INTERRUPTED", key, cmd_id)
            return [self.correlate(event, key) for event in status["events"]]
        try:
            cmd_id = self.gateway.reserve_id()
        except CommandError as error:
            return self.reject(error.code, key)
        with self.store.transaction() as db:
            log_event(db, self.principal, "MQTT_REQUEST", "RECEIVED", protocol="MQTT",
                      result=key, cmd_id=cmd_id, payload=checked)
            event_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.audit("MQTT_REQUEST", True, event_id)
        self.requests[cmd_id] = key
        try:
            self.gateway.submit(dict(checked, cmd_id=cmd_id))
        except CommandError as error:
            self.requests.pop(cmd_id, None)
            return self.reject(error.code, key, cmd_id)
        return []  # The gateway event stream emits new stages, including asynchronous completions.

    def correlate(self, event, key=None):
        key = key or self.requests.get(event.get("cmd_id"))
        if not key or event.get("msg_type") != "COMMAND_EVENT":
            return None
        if event["event"] in ("COMPLETED", "REJECTED", "FAILED"):
            self.requests.pop(event["cmd_id"], None)
        stage = "DELIVERY_ACK" if event["event"] == "DELIVERED" else event["event"]
        return dict(event, request_id=key, event=stage)


class OperatorMQTT(Subscription):
    def __init__(self, gateway, validator):
        super().__init__("GATEWAY", COMMANDS, 1)
        self.commands = OperatorCommands(gateway, validator)
        self.next_status = 0
        self.session = uuid4().hex

    def publish(self, topic, value):
        receipt = self.client.publish(topic, canonical(value), qos=int(topic == EVENTS),
                                      retain=topic == STATUS)
        if receipt.rc:
            LOG.warning("MQTT publish %s failed: %s", topic, mqtt.error_string(receipt.rc))

    def process(self):
        if self.overflow:
            self.overflow = False
            self.commands.reject("MQTT_QUEUE_FULL")
        for _ in range(4):
            try:
                message = self.queue.get_nowait()
            except Empty:
                break
            for event in self.commands.process(message):
                self.publish(EVENTS, event)

    def update(self, events, snapshot):
        for event in events:
            reply = self.commands.correlate(event)
            if reply:
                self.publish(EVENTS, reply)
        now = monotonic()
        if self.subscribed.is_set() and now >= self.next_status:
            self.publish(STATUS, dict(snapshot, timestamp=now_text(), session_id=self.session))
            self.next_status = now + 2
