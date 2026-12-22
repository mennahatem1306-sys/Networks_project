"""Run the native Windows test app with the Python Gateway on localhost."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[1]
exe = Path(sys.argv[1]).resolve(strict=True)
host = "127.0.0.1"
cases = [
    ["m2_smoke.py", host, "tcp"],
    ["m2_smoke.py", host, "tcp", "--faults"],
    ["m2_smoke.py", host, "udp"],
    ["m2_smoke.py", host, "modbus"],
    *[["test_gateway.py", "--host", host, "--scenario", scenario]
      for scenario in ("normal", "heartbeat-loss", "result-retries")],
]
with tempfile.TemporaryDirectory() as tmp:
    for script, *args in cases:
        print(script, *args, flush=True)
        gateway = subprocess.Popen([sys.executable, root / "tools" / script, *args], cwd=tmp)
        board = None
        try:
            time.sleep(0.5)
            board = subprocess.Popen([exe], cwd=tmp, stdout=subprocess.DEVNULL)
            if gateway.wait(timeout=45):
                raise SystemExit("Gateway test failed")
        finally:
            for proc in (board, gateway):
                if proc is not None:
                    if proc.poll() is None:
                        proc.terminate()
                    proc.wait()
