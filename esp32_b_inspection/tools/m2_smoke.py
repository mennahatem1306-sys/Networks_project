"""Bench-only Gateway substitute. Run on the configured Gateway IPv4 host."""
import argparse
import os
import queue
import binascii
import socket
import struct
import threading
from contextlib import ExitStack
from test_gateway import Peer, receive, exact


def record(run, seq, size):
    data = struct.pack("!HIH", run, seq, size)
    data += bytes((seq + i) % 256 for i in range(size))
    return data + struct.pack("!H", binascii.crc_hqx(data, 0xFFFF))


def listener(stack, host, port):
    sock = stack.enter_context(socket.socket())
    sock.bind((host, port))
    sock.listen(1)
    sock.settimeout(90)
    return sock


def modbus(sock, records):
    tid = 0

    def call(fc, address, value, data=b""):
        nonlocal tid
        tid += 1
        pdu = struct.pack("!BHH", fc, address, value)
        if data:
            pdu += bytes([len(data)]) + data
        sock.sendall(struct.pack("!HHHB", tid, 0, len(pdu)+1, 1) + pdu)
        tx, proto, length, unit = struct.unpack("!HHHB", exact(sock, 7))
        assert (tx, proto, unit) == (tid, 0, 1) and 2 <= length <= 254
        body = exact(sock, length-1)
        assert body[0] == fc, body.hex()
        if fc == 3:
            assert body[1] == 2*value and len(body) == 2+2*value
            return body[2:]
        assert body == pdu[:5]

    for slot, data in enumerate(records):
        call(16, slot*160, len(data)//2, data)
        call(6, slot*160+69, 1)
    for slot in reversed(range(8)):
        base = slot*160
        assert call(3, base+70, 1) == b"\x00\x03"
        assert call(3, base+80, len(records[slot])//2) == records[slot]
        call(6, base+149, 1)


def mqtt_echo(records, qos):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv311)
    client.username_pw_set(os.environ["M2_GATEWAY_USER"], os.environ["M2_GATEWAY_PASSWORD"])
    client.tls_set(ca_certs=os.environ["M2_CA_FILE"])
    client.connect(os.environ["M2_BROKER"], 8883)
    root = f"mct431/benchmark/esp32b/q{qos}/"
    ready = threading.Event()
    replies = queue.Queue()

    def connected(c, userdata, flags, reason, properties):
        if not reason.is_failure:
            c.subscribe(root + "response", qos)

    def subscribed(c, userdata, mid, codes, properties):
        if codes and codes[0].value == qos:
            ready.set()

    def message(c, userdata, msg):
        if msg.topic == root + "response" and msg.qos == qos and not msg.retain:
            replies.put(msg.payload)

    client.on_connect, client.on_subscribe, client.on_message = connected, subscribed, message
    client.loop_start()
    try:
        if not ready.wait(5):
            raise TimeoutError("check Gateway credentials and response-topic ACL")
        for data in records:
            client.publish(root + "request", data, qos=qos, retain=False)
        assert sorted(replies.get(timeout=2) for _ in records) == sorted(records)
    finally:
        client.disconnect()
        client.loop_stop()


def tcp_faults(stack, listener_socket, sock, device):
    def frame(seq):
        data = record(12, seq, 16)
        return struct.pack("!I", len(data)) + data

    sock.sendall(frame(100))
    try:
        sock.recv(1)
    except socket.timeout:
        pass
    else:
        raise AssertionError("omission did not cause a timeout")
    sock.sendall(frame(150))
    assert exact(sock, 60) == frame(150)*2
    sock.sendall(frame(200))
    expected = bytearray(frame(200))
    expected[12] ^= 1
    assert exact(sock, 30) == expected
    sock.sendall(frame(300))
    try:
        assert sock.recv(1) == b""
    except ConnectionResetError:
        pass
    listener_socket.settimeout(6)
    new, addr = listener_socket.accept()
    stack.enter_context(new)
    assert addr[0] == device
    new.settimeout(1)
    new.sendall(frame(301))
    assert exact(new, 30) == frame(301)
    print("PASS omission, duplicate, corruption and reconnect")


def smoke(host, protocol, faults=False):
    with ExitStack() as stack:
        server = listener(stack, host, 5001)
        if protocol == "tcp":
            binary = listener(stack, host, 5003)
        log = stack.enter_context(open("m2-"+protocol+".jsonl", "a", encoding="utf-8"))
        print("Waiting for ESP32 B on", host, flush=True)
        conn, address = server.accept()
        stack.enter_context(conn)
        conn.settimeout(5)
        hello = receive(conn)
        assert hello["msg_type"] == "HELLO" and hello["device_id"] == 2
        peer = Peer(conn, log)
        peer.record("RX", hello)
        threading.Thread(target=peer.reader, daemon=True).start()
        peer.send("SYNC_SESSION", cmd_id=100, target_device_id=2, target_boot_id=hello["boot_id"])
        peer.wait("COMPLETED", cmd_id=100, result="READY")
        threading.Thread(target=peer.heartbeats, daemon=True).start()
        try:
            peer.send("SET_MODE", cmd_id=101, operating_mode="BENCHMARKING", protocol=protocol,
                      test_id=12, fault_profile="UNKNOWN")
            peer.wait("REJECTED", cmd_id=101, error_code="INVALID_PROFILE")
            peer.send("SET_MODE", cmd_id=102, operating_mode="BENCHMARKING", protocol=protocol,
                      test_id=12, fault_profile="FAULT" if faults else "NORMAL")
            peer.wait("COMPLETED", cmd_id=102, result="READY", timeout=12)
            peer.send("SET_MODE", cmd_id=103, operating_mode="PRODUCTION", drained=False)
            peer.wait("REJECTED", cmd_id=103, error_code="BUSY")
            peer.send("INSPECT_PART", job_id=77, batch_id=1, part_id=1, config_version=1)
            peer.wait("REJECTED", job_id=77, error_code="BENCHMARK_ACTIVE")
            records = [record(12, i, (16,64,128)[i%3]) for i in (0,499,219,2,3,4,5,6)]
            if protocol == "tcp":
                sock, addr = binary.accept()
                stack.enter_context(sock)
                assert addr[0] == address[0]
                sock.settimeout(1)
                wire = b"".join(struct.pack("!I",len(d))+d for d in records)
                sock.sendall(wire[:2])
                sock.sendall(wire[2:])
                assert exact(sock,len(wire)) == wire
                if faults:
                    tcp_faults(stack, binary, sock, address[0])
            elif protocol == "udp":
                sock = stack.enter_context(socket.socket(socket.AF_INET,socket.SOCK_DGRAM))
                sock.bind((host,0))
                sock.connect((address[0],5002))
                sock.settimeout(1)
                for data in records:
                    sock.send(data)
                assert sorted(sock.recv(256) for _ in records) == sorted(records)
            elif protocol.startswith("mqtt"):
                mqtt_echo(records, int(protocol[-1]))
            else:
                sock = stack.enter_context(socket.create_connection((address[0],502),timeout=1))
                modbus(sock, records)
            peer.send("SET_MODE", cmd_id=104, operating_mode="PRODUCTION", drained=True)
            peer.wait("COMPLETED", cmd_id=104, result="READY")
            print("PASS", protocol, "8 echoes and return to production")
        finally:
            peer.stopped.set()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="Gateway PC LAN IPv4")
    parser.add_argument("protocol", choices=["tcp","udp","modbus","mqtt_q0","mqtt_q1"])
    parser.add_argument("--faults", action="store_true", help="exercise TCP fault positions")
    args = parser.parse_args()
    if args.faults and args.protocol != "tcp":
        parser.error("--faults is only implemented in the TCP smoke test")
    smoke(args.host, args.protocol, args.faults)
