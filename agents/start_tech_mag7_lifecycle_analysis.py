from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def iso_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def main() -> int:
    parser = argparse.ArgumentParser(description="Start tech/mag7 lifecycle analysis in a detached process.")
    parser.add_argument("--model")
    parser.add_argument("--reasoning-effort", choices=["minimal", "low", "medium", "high"])
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    log_dir = ROOT / "output" / "process_logs"
    status_dir = ROOT / "results" / "job_status"
    log_dir.mkdir(parents=True, exist_ok=True)
    status_dir.mkdir(parents=True, exist_ok=True)
    stdout_path = log_dir / "tech_mag7_lifecycle_analysis.daemon.log"
    launcher_status_path = status_dir / "tech_mag7_lifecycle_analysis_launcher.json"
    command = [sys.executable, "agents/run_tech_mag7_lifecycle_analysis.py"]
    if args.model:
        command.extend(["--model", args.model])
    if args.reasoning_effort:
        command.extend(["--reasoning-effort", args.reasoning_effort])
    if args.limit is not None:
        command.extend(["--limit", str(args.limit)])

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
                "worker_status_path": "results/job_status/tech_mag7_lifecycle_analysis.json",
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
