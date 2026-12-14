"""Isolated Mosquitto TLS/WSS test with disposable lab accounts and a software echo."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from queue import Queue
import ssl
import tempfile
from threading import Event, Thread
from time import monotonic, sleep
from unittest.mock import patch
from urllib.request import urlopen

import paho.mqtt.client as mqtt
import uvicorn
from websockets.sync.client import connect as websocket

from gateway import main
from gateway.secure import launch
from gateway.benchmark.adapters import SendReceipt
from gateway.benchmark.atr import create_atr
from gateway.benchmark.config import RunConfig
from gateway.benchmark.runner import BenchmarkRunner
from gateway.provision import provision
from gateway.transports.mqtt_link import BenchmarkMQTT, COMMANDS, EVENTS, STATUS


def connect(stack, directory, role, topic, *, wss=False, denied=False):
    credentials = json.loads((directory / (role + ".json")).read_text())
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311,
                         transport="websockets" if wss else "tcp")
    client.username_pw_set(role, "invalid-test" if denied else credentials["password"])
    client.tls_set_context(ssl.create_default_context(cafile=str(directory / "ca.pem")))
    connected, subscribed = Queue(), Event()
    messages = Queue()
    client.on_connect = lambda c, u, f, reason, props: connected.put(not reason.is_failure)
    client.on_subscribe = lambda *_: subscribed.set()
    client.on_message = lambda c, u, message: messages.put(message)
    if wss:
        client.ws_set_options(path="/mqtt")
    client.connect("127.0.0.1", credentials["port"], keepalive=10)
    client.loop_start()
    stack.callback(client.loop_stop)
    stack.callback(client.disconnect)
    assert connected.get(timeout=6) == (not denied)
    if not denied:
        client.subscribe(topic, 1)
        assert subscribed.wait(5)
    return client, messages


class BrokerEcho(BenchmarkMQTT):
    """Exercise the actual MQTT transport without claiming device readiness."""
    evidence_kind = "SIMULATED"

    def prepare(self, config, test_id):
        self.open()
        return {"peer": "software-echo"}

    def send_atr(self, record, correlation_key):
        return SendReceipt(self.send(record, correlation_key))

    def poll(self, now_ns):
        return super().poll()


def full_echo(directory, board):
    def respond(client, userdata, packet):
        if not packet.retain:
            client.publish(packet.topic.removesuffix("/request") + "/response",
                           packet.payload, qos=packet.qos, retain=False)

    board.on_message = respond
    runner = BenchmarkRunner(directory / "echo.sqlite")
    try:
        for qos in (0, 1):
            config = RunConfig(protocol=f"mqtt_q{qos}", payload_len=128, request_rate=50)
            job = runner.start_run(config, BrokerEcho(qos))
            result = runner.wait(job, timeout=100)
            assert result["status"] == "COMPLETED", result
            count = result["statistics"]["valid_count"]
            print("Software MQTT QoS", qos, count, "valid of", config.request_count, flush=True)
            assert count == config.request_count
    finally:
        if runner.active_run is not None:
            runner.cancel_run(job)
            runner.wait(job)
        runner.close()


def check(directory, full):
    with ExitStack() as stack:
        connect(stack, directory, "esp32b", STATUS, denied=True)
        board, incoming = connect(stack, directory, "esp32b", "mct431/benchmark/esp32b/+/request")
        operator, replies = connect(stack, directory, "operator", "mct431/#", wss=True)
        status = replies.get(timeout=6)
        assert status.topic == STATUS and json.loads(status.payload)["session_id"]
        print("TLS login denial and WSS status passed", flush=True)
        request = dict(schema_version=1, request_id="pilot-1", msg_type="START_BATCH", target_parts=10)
        board.publish(COMMANDS, json.dumps(request), 1).wait_for_publish(5)
        sleep(.3)
        store = main.gateway.core.storage
        with store.transaction(write=False) as db:
            assert not db.execute("SELECT 1 FROM commands").fetchone()

        def event():
            until = monotonic() + 6
            while monotonic() < until:
                message = replies.get(timeout=6)
                if message.topic == EVENTS:
                    return json.loads(message.payload)
            raise TimeoutError("No command event")

        operator.publish(COMMANDS, b"{", 1)
        assert event()["error_code"] == "INVALID_REQUEST"
        operator.publish(COMMANDS, json.dumps(request), 1)
        delivery, rejection = event(), event()
        assert delivery["event"] == "DELIVERY_ACK" and rejection["error_code"] == "NOT_READY"
        operator.publish(COMMANDS, json.dumps(request), 1)
        assert event() == delivery and event() == rejection
        operator.publish(COMMANDS, json.dumps(dict(request, target_parts=9)), 1)
        assert event()["error_code"] == "REQUEST_ID_CONFLICT"
        with store.transaction(write=False) as db:
            assert db.execute("SELECT count(*) FROM commands").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM message_events WHERE msg_type='MQTT_REJECTION'").fetchone()[0] >= 2
        print("ACL, invalid JSON, command correlation, replay and conflict passed", flush=True)
        for qos in (0, 1):
            adapter = BenchmarkMQTT(qos)
            try:
                adapter.open()
                wire = create_atr(12, 2, 64)
                adapter.send(wire, (12, 2))
                packet = incoming.get(timeout=5)
                assert packet.payload == wire and packet.qos == qos and not packet.retain
                board.publish(adapter.topic, wire, qos=qos).wait_for_publish(5)
                end = monotonic() + 5
                while monotonic() < end:
                    received = adapter.poll()
                    if received:
                        assert received[0].record == wire
                        break
                    sleep(.01)
                else:
                    raise TimeoutError("Missing MQTT echo")
                print("MQTT QoS", qos, "binary echo passed", flush=True)
            finally:
                adapter.close()
        if full:
            full_echo(directory, board)


def run(folder, full):
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp) / "tls"
        provision(directory, "127.0.0.1", folder / "mosquitto_passwd.exe", 18883, 19002)
        settings = json.loads((directory / "gateway.json").read_text())
        settings.update(MCT431_DATABASE=str(directory/"production.db"), MCT431_SERIAL_PORT="mock-offline",
                        MCT431_BENCHMARK_DIR=str(directory/"tests"), MCT431_INSPECTION_PORT="0")

        def run_server(app, **options):
            server = uvicorn.Server(uvicorn.Config(app, log_level="error", **options))
            thread = Thread(target=server.run, daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    assert thread.is_alive()
                    sleep(.05)
                assert server.started
                context = ssl.create_default_context(cafile=str(directory / "ca.pem"))
                with urlopen("https://127.0.0.1:18001/api/status", context=context, timeout=5) as response:
                    assert json.load(response)["operating_mode"] == "PRODUCTION"
                with websocket("wss://127.0.0.1:18001/ws/status", ssl=context, open_timeout=5) as ws:
                    assert json.loads(ws.recv(timeout=5))["mock"] is False
                print("HTTPS and gateway WSS with lab CA passed", flush=True)
                check(directory, full)
            finally:
                server.should_exit = True
                thread.join(10)
                assert not thread.is_alive()

        with patch.dict(os.environ, settings), patch.object(uvicorn, "run", run_server):
            launch(directory, folder / "mosquitto.exe", 18001)
        log = (directory / "broker.log").read_text(encoding="utf-8", errors="replace").lower()
        assert "denied publish" in log, "Broker did not log denied publish"
        assert "puback" in log, "Missing broker delivery evidence"
        print("Broker audit log verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mosquitto_directory", type=Path)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    run(args.mosquitto_directory.resolve(), args.full)
