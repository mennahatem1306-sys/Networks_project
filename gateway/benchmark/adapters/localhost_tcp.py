"""Real TCP sockets with a local ESP-role echo peer; no ESP32 hardware."""

import socket
from threading import Event, Thread

from ..atr import validate_atr
from ..framing import TCPDecoder, tcp_encode
from . import Response, SendReceipt


class LocalhostTCPAdapter:
    evidence_kind = "LOCALHOST_TCP"

    def __init__(self):
        self.stop = Event()
        self.connection = None
        self.listener = None
        self.peer_thread = None
        self.peer_errors = []
        self.output = bytearray()
        self.decoder = TCPDecoder()

    def prepare(self, config, test_id):
        if config.protocol != "tcp" or config.condition != "normal":
            raise ValueError("Localhost TCP demonstration supports the normal TCP case only")
        self.test_id = test_id
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(3)
        self.address = self.listener.getsockname()
        self.peer_thread = Thread(target=self._echo_peer, daemon=True)
        self.peer_thread.start()
        self.connection, _ = self.listener.accept()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.connection.setblocking(False)
        return {"responder": "localhost ESP-role simulator", "gateway_listener": self.address,
                "protocol_exercised": True, "hardware": False}

    def _echo_peer(self):
        try:
            with socket.create_connection(self.address, timeout=3) as peer:
                peer.settimeout(0.1)
                peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                decoder = TCPDecoder()
                while not self.stop.is_set():
                    try:
                        data = peer.recv(8192)
                    except TimeoutError:
                        continue
                    if not data:
                        return
                    for record in decoder.feed(data):
                        if not validate_atr(record, self.test_id).valid:
                            raise ValueError("Peer rejected malformed ATR")
                        frame = tcp_encode(record)
                        # Exercise partial prefix reads and binary frame reassembly.
                        peer.sendall(frame[:2])
                        peer.sendall(frame[2:7])
                        peer.sendall(frame[7:])
        except OSError as error:
            if not self.stop.is_set():
                self.peer_errors.append(str(error))
        except ValueError as error:
            self.peer_errors.append(str(error))

    def send_atr(self, record, correlation_key):
        self.output.extend(tcp_encode(record))
        self._flush()
        return SendReceipt({"host": "127.0.0.1", "port": self.address[1], "framing": "length-prefix"})

    def _flush(self):
        if self.output:
            try:
                count = self.connection.send(self.output)
            except BlockingIOError:
                return
            if count == 0:
                raise OSError("Local TCP connection stopped accepting data")
            del self.output[:count]

    def poll(self, now_ns):
        if self.peer_errors:
            raise OSError(self.peer_errors[0])
        self._flush()
        replies = []
        while True:
            try:
                data = self.connection.recv(8192)
            except BlockingIOError:
                break
            if not data:
                raise OSError("Local echo peer disconnected")
            replies.extend(Response(record, {"host": "127.0.0.1", "source_log_ref": "benchmark_events"})
                           for record in self.decoder.feed(data))
        return replies

    def inject_fault(self, fault):
        raise ValueError("Use the simulated adapter for offline deterministic faults")

    def close(self):
        self.stop.set()
        if self.connection is not None:
            self.connection.close()
        if self.listener is not None:
            self.listener.close()
        if self.peer_thread is not None:
            self.peer_thread.join(timeout=1)
