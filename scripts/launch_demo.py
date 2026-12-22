"""One-command local launcher: sets up demo users, starts the API and the Streamlit UI.

Both servers bind to 127.0.0.1 only. Ctrl+C stops both."""

import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = "http://127.0.0.1:8000/api/v1/health"


def main() -> int:
    py = sys.executable
    subprocess.run(
        [py, str(ROOT / "scripts" / "setup_demo.py"), "--with-evaluation"], check=True, cwd=ROOT
    )
    api = subprocess.Popen([py, "-m", "loanflow.api.server", "--port", "8000"], cwd=ROOT)
    ui = None
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(API, timeout=1).read()  # noqa: S310 - fixed localhost URL
                break
            except OSError:
                time.sleep(0.5)
        else:
            print("API did not start", file=sys.stderr)
            return 1
        ui = subprocess.Popen(
            [py, "-m", "streamlit", "run", str(ROOT / "src" / "loanflow" / "ui" / "app.py"),
             "--server.address", "127.0.0.1", "--server.port", "8501",
             "--server.headless", "true", "--browser.gatherUsageStats", "false"],
            cwd=ROOT,
        )  # fmt: skip
        print(
            "\nLoanFlow AI (SIMULATED demo)\n  UI:  http://127.0.0.1:8501\n  API: http://127.0.0.1:8000/api/v1/docs"
        )
        print("  Credentials: data/local/demo_credentials.txt\n")
        api.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for p in (ui, api):
            if p and p.poll() is None:
                p.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
