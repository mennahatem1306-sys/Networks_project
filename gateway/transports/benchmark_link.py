"""One benchmark adapter per run. Device control and the shared UART stay on the gateway loop."""

import asyncio
import logging
import os
from queue import Empty, Full, Queue
import socket
from time import monotonic

from ..benchmark.adapters import Response, SendReceipt
from ..benchmark.atr import validate_atr
from ..benchmark.faults import DEFAULT_FAULTS
from ..benchmark.framing import TCPDecoder, tcp_encode
from .gateway_serial import encode_benchmark_frame
from .modbus_link import ModbusLink
from .mqtt_link import BenchmarkMQTT

LOG = logging.getLogger("uvicorn.error")


class DeviceAdapter:
    evidence_kind = "HARDWARE"

    def __init__(self, gateway, loop, protocol):
        self.gateway = gateway
        self.loop = loop
        self.protocol = protocol
        self.device = 1 if protocol == "usb" else 2
        self.failure = None
        self.responses = Queue(64)
        self.transport = None
        self.armed = False
        self.test_id = None

    def check(self):
        if self.failure or self.gateway.failed:
            raise RuntimeError(self.failure or "Gateway stopped")

    async def _mode(self, run):
        self.check()
        gw = self.gateway
        if gw.adapter is not self:
            raise RuntimeError("Run no longer owns the device")
        result = gw.core.prepare_transport(self.device, run, self.protocol,
                                           self.profile if run else "NORMAL")
        if not result.success:
            raise RuntimeError(result.reason)
        gw._dispatch(result.outbound[0])
        until = monotonic() + 17
        while monotonic() < until:
            self.check()
            row = gw.core.get_command_status(result.data["cmd_id"])
            if row["status"] == "COMPLETED" and row["final_result"] == "READY":
                return
            if row["status"] in {"REJECTED", "UNRESOLVED"}:
                raise RuntimeError(row["error_code"] or "Mode rejected")
            await asyncio.sleep(.025)
        gw.fault(self.device, "Device mode confirmation timed out")
        raise TimeoutError("SET_MODE READY timeout")

    async def _claim(self):
        gw = self.gateway
        gw.require_ready()
        if gw.adapter is not None:
            raise RuntimeError("Transport already owned")
        gw.adapter = self
        if self.device == 2:
            # B requires an explicit drain of the readiness probe/previous protocol.
            await self._mode(None)
        return gw.tcp.connection.getpeername()[0] if self.device == 2 else None

    def wait(self, operation):
        future = asyncio.run_coroutine_threadsafe(operation, self.loop)
        try:
            return future.result(timeout=20)
        except TimeoutError:
            future.cancel()
            raise

    def prepare(self, config, test_id):
        self.test_id = test_id
        self.profile = config.condition.upper()
        self.length = config.payload_len
        peer = self.wait(self._claim())
        if self.protocol == "tcp":
            host = self.gateway.tcp.listener.getsockname()[0]
            self.transport = TCPServer(host, peer, int(os.getenv("MCT431_TCP_BENCHMARK_PORT", "5003")))
        elif self.protocol == "udp":
            self.transport = UDPLink(peer, int(os.getenv("MCT431_UDP_PORT", "5002")))
        elif self.protocol == "modbus":
            self.transport = ModbusLink(peer, int(os.getenv("MCT431_MODBUS_PORT", "502")))
        elif self.protocol in ("mqtt_q0", "mqtt_q1"):
            self.transport = BenchmarkMQTT(int(self.protocol[-1]))
        elif self.protocol != "usb":
            raise ValueError("Unsupported protocol")
        if self.transport:
            self.transport.open()
        self.wait(self._mode(test_id))
        self.armed = True
        if self.transport:
            self.transport.ready()
        return dict(protocol=self.protocol, test_id=test_id, fault_profile=self.profile,
                    peer=peer or self.gateway.serial.port_name, session=self.gateway.links[self.device].session)

    def receive_usb(self, record):
        if not self.armed:
            return
        try:
            self.responses.put_nowait(Response(record, {"transport_name": "usb"}))
        except Full:
            self.failure = "USB response queue full"

    def _write(self, frame):
        if self.gateway.adapter is not self or not self.armed or self.failure:
            return
        try:
            link = self.gateway.serial
            if not link.ready or link.port.write(frame) != len(frame):
                raise OSError("Incomplete USB benchmark write")
        except OSError as error:
            self.gateway.fault(1, str(error))

    @property
    def can_dispatch(self):
        return self.protocol != "modbus" or len(self.transport.slots) < 8

    def send_atr(self, record, correlation_key):
        self.check()
        value = validate_atr(record, self.test_id)
        if (not self.armed or not value.valid or value.seq >= 500 or len(value.payload) != self.length
                or correlation_key != (self.test_id, value.seq)):
            raise ValueError("Invalid outbound record or correlation key")
        if self.transport:
            return SendReceipt(self.transport.send(record, correlation_key))
        wire = encode_benchmark_frame(record)
        self.loop.call_soon_threadsafe(self._write, wire)
        return SendReceipt({"slip_hex": wire.hex()})

    def poll(self, now_ns):
        self.check()
        if self.transport:
            return self.transport.poll()
        replies = []
        while True:
            try:
                replies.append(self.responses.get_nowait())
            except Empty:
                return replies

    def inject_fault(self, fault):
        # Hooks are armed once by SET_MODE. Never double-inject at the gateway.
        if not self.armed or self.profile != "FAULT" or fault not in DEFAULT_FAULTS:
            raise ValueError("Fault outside agreed firmware schedule")

    async def _release(self):
        if self.gateway.adapter is self:
            try:
                if self.armed and not self.gateway.failed and not self.failure:
                    await self._mode(None)
            finally:
                self.armed = False
                self.gateway.adapter = None

    def close(self):
        try:
            self.wait(self._release())
        finally:
            if self.transport:
                self.transport.close()


class UDPLink:
    def __init__(self, host, port):
        self.address = host, port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def open(self):
        self.sock.connect(self.address)
        self.sock.setblocking(False)

    def ready(self):
        pass

    def send(self, record, key):
        if self.sock.send(record) != len(record):
            raise OSError("Short UDP datagram")
        return {"port": self.address[1]}

    def poll(self):
        result = []
        for _ in range(32):
            try:
                result.append(Response(self.sock.recv(1024)))
            except (BlockingIOError, ConnectionResetError, ConnectionRefusedError):
                break
        return result

    def close(self):
        self.sock.close()


class TCPServer:
    def __init__(self, host, peer, port):
        self.peer = peer
        self.listener = socket.create_server((host, port))
        self.sock = None
        self.pending = bytearray()

    def open(self):
        self.listener.setblocking(False)

    def ready(self):
        # B reports READY only after connecting.
        self._accept()
        if not self.sock:
            raise ConnectionError("No TCP benchmark peer after READY")

    def _accept(self):
        if self.sock:
            return
        try:
            sock, address = self.listener.accept()
        except BlockingIOError:
            return
        if address[0] != self.peer:
            sock.close()
            return
        sock.setblocking(False)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock = sock
        self.decoder = TCPDecoder()

    def send(self, record, key):
        self._accept()
        if not self.sock or len(self.pending) > 4096:
            raise ConnectionError("TCP benchmark peer unavailable")
        self.pending.extend(tcp_encode(record))
        self._flush()
        return {"port": self.listener.getsockname()[1]}

    def _flush(self):
        if self.pending:
            try:
                count = self.sock.send(self.pending)
            except BlockingIOError:
                return
            if not count:
                raise ConnectionError("Disconnected during TCP write")
            del self.pending[:count]

    def poll(self):
        self._accept()
        if not self.sock:
            return []
        try:
            self._flush()
            data = self.sock.recv(8192)
            if data:
                return [Response(record) for record in self.decoder.feed(data)]
        except BlockingIOError:
            return []
        except OSError as error:
            LOG.warning("Benchmark TCP interrupted: %s", error)
        self.sock.close()
        self.sock = None
        self.pending.clear()
        return []

    def close(self):
        if self.sock:
            self.sock.close()
        self.listener.close()
