"""Run one TLS lab gateway and a private Mosquitto process, without installing a service."""
import argparse
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
from time import sleep

import uvicorn


def launch(directory, executable, port):
    directory = directory.resolve()
    settings = json.loads((directory / "gateway.json").read_text(encoding="utf-8"))
    for name in ("M2_CA_FILE", "M2_BROKER", "M2_MQTT_PORT", "MCT431_INSPECTION_HOST",
                 "M2_GATEWAY_USER", "M2_GATEWAY_PASSWORD", "M2_BENCHMARK_USER",
                 "M2_BENCHMARK_PASSWORD"):
        os.environ[name] = settings[name]
    host = settings["M2_BROKER"]
    context = ssl.create_default_context(cafile=settings["M2_CA_FILE"])
    process = subprocess.Popen([str(executable.resolve()), "-c", "mosquitto.conf"], cwd=directory,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        for _ in range(50):
            if process.poll() is not None:
                raise RuntimeError("Mosquitto exited. Inspect broker.log in the private directory.")
            try:
                with socket.create_connection((host, int(settings["M2_MQTT_PORT"])), timeout=1) as sock:
                    with context.wrap_socket(sock, server_hostname=host):
                        break
            except ConnectionRefusedError:
                sleep(.1)
        else:
            raise TimeoutError("Mosquitto listener did not start")
        uvicorn.run("gateway.main:app", host=host, port=port, workers=1,
                    ssl_keyfile=str(directory / "server.key"), ssl_certfile=str(directory / "server.pem"))
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--mosquitto", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    launch(args.directory, args.mosquitto, args.port)
