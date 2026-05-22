import subprocess
import sys
from datetime import datetime
from pathlib import Path

VENV_PYTHON = Path(__file__).parent / "venv" / "bin" / "python"
ROOT = Path(__file__).parent
LOG_DIR = ROOT / "output" / "process_logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

date_str = datetime.today().strftime("%d-%m-%Y")
log_path = LOG_DIR / f"process_log-{date_str}.txt"


def log(msg: str, file=None) -> None:
    timestamp = datetime.now().strftime("%H:%M:%S")
    line = f"[{timestamp}] {msg}"
    print(line)
    if file:
        file.write(line + "\n")
        file.flush()


def run_step(name: str, args: list, logfile) -> bool:
    log(f"START — {name}", logfile)
    result = subprocess.run(
        [str(VENV_PYTHON)] + args,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )

    # Write summarised stdout — skip blank lines and long repeated paths
    for line in result.stdout.splitlines():
        stripped = line.strip()
        if stripped:
            logfile.write(f"  {stripped}\n")
    logfile.flush()

    if result.returncode != 0:
        log(f"FAILED — {name} (exit {result.returncode})", logfile)
        for line in result.stderr.splitlines():
            stripped = line.strip()
            if stripped:
                logfile.write(f"  ERR: {stripped}\n")
        logfile.flush()
        return False

    log(f"OK     — {name}", logfile)
    return True


if len(sys.argv) < 2:
    print("Usage: python run_pipeline.py <playlist_url>")
    sys.exit(1)

playlist_url = sys.argv[1]

with open(log_path, "w") as logfile:
    log(f"Pipeline started — {date_str}", logfile)
    logfile.write("-" * 60 + "\n")

    steps = [
        ("Download playlist",  ["download_playlist.py", playlist_url]),
        ("Extract audio",      ["extract_audio.py"]),
        ("Transcribe",         ["transcribe.py"]),
        ("Build frames",       ["build_frames.py"]),
        ("Rename folders",     ["rename_folders.py"]),
        ("Consolidate",        ["consolidate.py"]),
        ("Archive",            ["archive.py"]),
    ]

    failed = []
    for name, args in steps:
        logfile.write("\n")
        ok = run_step(name, args, logfile)
        if not ok:
            failed.append(name)

    logfile.write("\n" + "-" * 60 + "\n")
    if failed:
        log(f"Pipeline finished with errors: {', '.join(failed)}", logfile)
    else:
        log("Pipeline finished successfully", logfile)

    log(f"Log saved to: {log_path}", logfile)
