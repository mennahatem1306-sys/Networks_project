"""Exercise Aya's actual C++ application over loopback, never a physical ESP32.

Requires the native executable built by tools/build-aya-native.ps1. Its MQTT
functions are stubbed; only TCP, UDP and Modbus are exposed here.
"""

import hashlib
import json
import os
from pathlib import Path
import queue
import select
import shutil
import socket
import struct
import subprocess
from threading import Thread
from time import perf_counter_ns

from esp32_b_inspection.tools.test_gateway import Peer, receive
from ..atr import validate_atr
from ..framing import TCPDecoder, tcp_encode
from . import Response, SendReceipt

ROOT = Path(__file__).resolve().parents[3]
NATIVE_LOGS = ("native-control.jsonl", "native-wire.jsonl", "native-station.log")


def native_executable():
    return Path(os.environ.get("MCT431_AYA_NATIVE_EXE", str(ROOT / "build/aya-native/aya_loop.exe")))


class AyaNativeAdapter:
    evidence_kind = "NATIVE_ESP32B"

    def __init__(self, executable=None, directory=None):
        self.executable = Path(executable or native_executable()).resolve()
        self.directory = Path(directory or ROOT / "results/aya-native")
        self.process = self.connection = self.control = self.listener = None
        self.control_listener = self.peer = None
        self.handles = []
        self.threads = []
        self.output = bytearray()
        self.decoder = TCPDecoder()
        self.ready = False
        self.interrupted = False
        self.next_connect = 0
        self.connecting = None
        self.mb = None

    def trace(self, event, **fields):
        self.wire.write(json.dumps(dict(monotonic_ns=perf_counter_ns(), event=event, **fields)) + "\n")
        self.wire.flush()

    def _listener(self):
        # Windows create_server's reuse setting can allow an overlapping bind.
        sock = socket.socket()
        self.handles.append(sock)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        sock.settimeout(5)
        return sock

    def prepare(self, config, test_id):
        if config.protocol not in ("tcp", "udp", "modbus"):
            raise ValueError("Aya's desktop harness supports TCP, UDP and Modbus only; MQTT is stubbed")
        if not self.executable.is_file():
            raise ValueError("Build Aya's native harness first; see tools/build-aya-native.ps1")
        self.config, self.test_id = config, test_id
        self.log_directory = self.directory / f"native-{test_id:05d}"
        self.log_directory.mkdir(parents=True, exist_ok=True)
        self.wire = (self.log_directory / "native-wire.jsonl").open("w", encoding="utf-8")
        self.station = (self.log_directory / "native-station.log").open("w", encoding="utf-8")
        self.control_log = (self.log_directory / "native-control.jsonl").open("w", encoding="utf-8")
        self.control_listener = self._listener()
        env = dict(os.environ, MCT431_HOST_CONTROL_PORT=str(self.control_listener.getsockname()[1]))
        if config.protocol == "tcp":
            self.listener = self._listener()
            self.port = self.listener.getsockname()[1]
        else:
            kind = socket.SOCK_DGRAM if config.protocol == "udp" else socket.SOCK_STREAM
            with socket.socket(socket.AF_INET, kind) as reservation:
                reservation.bind(("127.0.0.1", 0))
                self.port = reservation.getsockname()[1]
        env[{"tcp": "MCT431_HOST_TCP_PORT", "udp": "MCT431_HOST_UDP_PORT",
             "modbus": "MCT431_HOST_MODBUS_PORT"}[config.protocol]] = str(self.port)
        self.process = subprocess.Popen([str(self.executable)], env=env,
            cwd=str(self.log_directory), stdout=self.station, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.control, address = self.control_listener.accept()
        if address[0] != "127.0.0.1":
            raise ValueError("Native harness must use loopback")
        self.control.settimeout(5)
        hello = receive(self.control)
        if hello.get("msg_type") != "HELLO" or hello.get("device_id") != 2:
            raise ValueError("Native harness returned an invalid HELLO")
        self.peer = Peer(self.control, self.control_log)
        self.peer.record("RX", hello)
        for target in (self.peer.reader, self.peer.heartbeats):
            thread = Thread(target=target, daemon=True)
            thread.start()
            self.threads.append(thread)
        self.peer.send("SYNC_SESSION", cmd_id=100, target_device_id=2, target_boot_id=hello["boot_id"])
        self._stages(100)
        self.peer.send("SET_MODE", cmd_id=101, operating_mode="BENCHMARKING",
                       protocol=config.protocol, test_id=test_id,
                       fault_profile="FAULT" if config.condition == "fault" else "NORMAL")
        self._stages(101)
        if config.protocol == "tcp":
            self.connection, _ = self.listener.accept()
            self.listener.setblocking(False)
        elif config.protocol == "udp":
            self.connection = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.connection.bind(("127.0.0.1", 0))
            self.connection.connect(("127.0.0.1", self.port))
        else:
            self.connection = socket.create_connection(("127.0.0.1", self.port), timeout=5)
            from .aya_modbus import ModbusSession
            self.mb = ModbusSession(self)
        self._configure_socket()
        self.ready = True
        return dict(responder="Aya native C++ station", hardware=False,
                    protocol_exercised=True, mqtt_stubbed=True, host="127.0.0.1", port=self.port,
                    executable_sha256=hashlib.sha256(self.executable.read_bytes()).hexdigest(),
                    evidence_directory=str(self.log_directory),
                    fault_origin="C++ firmware FAULT profile" if config.condition == "fault" else "none")

    def _stages(self, command):
        for stage in ("DELIVERY_ACK", "ACCEPTED", "COMPLETED"):
            response = self.peer.wait(stage, cmd_id=command, timeout=12)
            if stage == "COMPLETED" and response.get("result") != "READY":
                raise ValueError("Native mode/session handshake did not report READY")

    def _configure_socket(self):
        if self.config.protocol != "udp":
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.connection.setblocking(False)

    def inject_fault(self, fault):
        # Firmware was armed once in SET_MODE. Never inject a second Python fault.
        if self.config.condition != "fault":
            raise ValueError("Native faults require a designated fault run")
        self.trace("FIRMWARE_FAULT_TRIGGER_EXPECTED", seq=fault.seq, fault=fault.fault_type)

    def _drop(self):
        if self.connection:
            self.connection.close()
        self.connection = None
        self.output.clear()
        self.decoder = TCPDecoder()
        if self.mb:
            self.mb.reset()
        self.trace("TRANSPORT_DISCONNECTED", retry_policy="reconnect only; no ATR retransmission")

    def _reconnect(self, now):
        if self.connection is not None:
            return
        if self.config.protocol == "tcp":
            try:
                self.connection, _ = self.listener.accept()
            except BlockingIOError:
                return
        else:
            if self.connecting:
                if not select.select([], [self.connecting], [], 0)[1]:
                    return
                if self.connecting.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR):
                    self.connecting.close()
                    self.connecting = None
                    self.next_connect = now + 50_000_000
                    return
                self.connection, self.connecting = self.connecting, None
            elif now >= self.next_connect:
                self.connecting = socket.socket()
                self.connecting.setblocking(False)
                self.connecting.connect_ex(("127.0.0.1", self.port))
                return
            else:
                return
        self._configure_socket()
        self.trace("TRANSPORT_RECONNECTED")

    def _flush(self):
        if not self.connection or not self.output:
            return
        try:
            count = self.connection.send(self.output)
            if not count:
                self._drop()
                return
            self.trace("TCP_TX_CHUNK", raw_hex=bytes(self.output[:count]).hex())
            del self.output[:count]
        except BlockingIOError:
            pass
        except (ConnectionResetError, ConnectionAbortedError):
            self._drop()

    def send_atr(self, record, correlation_key):
        result = validate_atr(record, self.test_id)
        if not result.valid or correlation_key != (result.test_id, result.seq):
            raise ValueError("Invalid native benchmark request")
        if self.config.protocol != "udp":
            self._reconnect(perf_counter_ns())
        transmitted = self.connection is not None
        if transmitted:
            if self.mb:
                self.mb.submit(record)
            elif self.config.protocol == "tcp":
                self.output.extend(tcp_encode(record))
                self._flush()
            else:
                try:
                    self.connection.send(record)
                    self.trace("UDP_TX", raw_hex=record.hex())
                except ConnectionResetError:
                    transmitted = False
        self.trace("ATR_SUBMITTED", seq=result.seq, record_hex=record.hex(), transport_available=transmitted)
        return SendReceipt(dict(responder="Aya native C++", host="127.0.0.1", port=self.port,
                                transport_available=transmitted, source_log_ref="native-wire.jsonl"))

    def poll(self, now_ns):
        if self.process.poll() is not None:
            raise OSError("Aya's native responder exited; inspect native-station.log")
        while True:
            try:
                message = self.peer.inbox.get_nowait()
            except queue.Empty:
                break
            if isinstance(message, Exception):
                raise OSError("Native control channel failed: " + str(message))
        if self.config.protocol != "udp":
            self._reconnect(now_ns)
            self._flush()
        replies = []
        while self.connection:
            try:
                data = self.connection.recv(8192)
            except BlockingIOError:
                break
            except ConnectionResetError:
                if self.config.protocol != "udp":
                    self._drop()
                break
            if not data:
                self._drop()
                break
            self.trace("UDP_RX" if self.config.protocol == "udp" else "TCP_RX_CHUNK", raw_hex=data.hex())
            if self.mb:
                replies.extend(self.mb.feed(data, now_ns))
            else:
                records = [data] if self.config.protocol == "udp" else self.decoder.feed(data)
                replies.extend(Response(record, {"source_log_ref": "native-wire.jsonl", "hardware": False})
                               for record in records)
        if self.mb and self.connection:
            self.mb.poll(now_ns)
            self._flush()
        return replies

    def copy_evidence(self, target):
        if hasattr(self, "log_directory"):
            for name in NATIVE_LOGS:
                source = self.log_directory / name
                if source.exists():
                    shutil.copy2(source, Path(target) / name)

    def close(self):
        error = None
        try:
            if self.ready and self.peer and self.process.poll() is None:
                self.peer.send("SET_MODE", cmd_id=102, operating_mode="PRODUCTION", drained=True)
                self._stages(102)
                self.trace("PRODUCTION_MODE_RESTORED")
        except Exception as exc:
            error = exc
        finally:
            if self.peer:
                self.peer.stopped.set()
            for sock in (self.control, self.connection, self.connecting, *self.handles):
                if sock:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    sock.close()
            if self.process:
                if self.process.poll() is None:
                    self.process.terminate()
                self.process.wait(timeout=5)
            for thread in self.threads:
                thread.join(timeout=2)
            for handle in (getattr(self, name, None) for name in ("wire", "station", "control_log")):
                if handle:
                    handle.close()
        if error:
            raise OSError("Could not verify return to production: " + str(error)) from error
