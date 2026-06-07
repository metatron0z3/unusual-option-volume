from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def main() -> int:
    log_dir = ROOT / "output" / "process_logs"
    status_dir = ROOT / "results" / "job_status"
    log_dir.mkdir(parents=True, exist_ok=True)
    status_dir.mkdir(parents=True, exist_ok=True)

    stdout_path = log_dir / "continuous_trade_backlog_ingest.daemon.log"
    launcher_status_path = status_dir / "continuous_trade_backlog_ingest_launcher.json"
    command = [
        sys.executable,
        "scripts/continuous_trade_backlog_ingest.py",
        "--batch-size",
        "50",
        "--heartbeat-seconds",
        "900",
    ]
    stdout = stdout_path.open("ab", buffering=0)
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        close_fds=True,
    )
    launcher_status_path.write_text(
        json.dumps(
            {
                "launched_at": iso_now(),
                "pid": process.pid,
                "command": command,
                "stdout_path": str(stdout_path.relative_to(ROOT)),
                "worker_status_path": "results/job_status/continuous_trade_backlog_ingest.json",
            },
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    print(process.pid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
