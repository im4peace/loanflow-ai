"""Container entrypoint (SIMULATED demo, synthetic data). Not used outside the container image.

* First start creates demo users with RANDOM passwords inside the data volume (never in the image).
* The API binds to loopback INSIDE the container and is not published; only the UI is reachable,
  and the compose file publishes it on the host's 127.0.0.1 only.
* The UI binds to 0.0.0.0 inside the container because a published port cannot reach a loopback-only
  listener. That is safe only because compose publishes it on host loopback. Do not publish it elsewhere.
* The LLM provider is the offline mock. No key is read or required.
"""

import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API_HEALTH = "http://127.0.0.1:8000/api/v1/health"


def main() -> int:
    py = sys.executable
    os.environ.setdefault("LOANFLOW_LOCAL_DIR", "/data")
    os.environ["LOANFLOW_API_URL"] = "http://127.0.0.1:8000/api/v1"
    os.environ.pop("LLM_API_KEY", None)  # the container never uses an external model
    subprocess.run(
        [py, str(ROOT / "scripts" / "setup_demo.py"), "--with-evaluation"], check=True, cwd=ROOT
    )
    api = subprocess.Popen(
        [py, "-m", "loanflow.api.server", "--host", "127.0.0.1", "--port", "8000"], cwd=ROOT
    )
    for _ in range(120):
        try:
            urllib.request.urlopen(API_HEALTH, timeout=1).read()  # noqa: S310 - fixed loopback URL
            break
        except OSError:
            time.sleep(0.5)
    else:
        api.terminate()
        print("API did not start", file=sys.stderr)
        return 1
    ui = subprocess.Popen(
        [py, "-m", "streamlit", "run", str(ROOT / "src/loanflow/ui/app.py"), "--server.address", "0.0.0.0",
         "--server.port", "8501", "--server.headless", "true", "--browser.gatherUsageStats", "false"],
        cwd=ROOT,
    )  # fmt: skip

    def stop(*_):
        for p in (ui, api):
            if p.poll() is None:
                p.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    while api.poll() is None and ui.poll() is None:
        time.sleep(1)
    stop()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
