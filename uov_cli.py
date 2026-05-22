import subprocess
import sys
from pathlib import Path

import typer

app = typer.Typer(help="Unusual Option Volume pipeline CLI.")

ROOT = Path(__file__).parent
VENV_PYTHON = ROOT / "venv" / "bin" / "python"


def _run(script: str, *args: str) -> None:
    result = subprocess.run(
        [str(VENV_PYTHON), str(ROOT / script), *args],
        cwd=ROOT,
    )
    if result.returncode != 0:
        raise typer.Exit(result.returncode)


@app.command()
def ingest(url: str = typer.Argument(..., help="YouTube playlist URL")):
    """Run the ingest pipeline (download → extract → transcribe → frames → rename → consolidate → archive)."""
    _run("run_ingest.py", url)


@app.command()
def download(url: str = typer.Argument(..., help="YouTube playlist URL")):
    """Download videos from a YouTube playlist."""
    _run("download_playlist.py", url)


@app.command()
def extract():
    """Extract audio from downloaded MP4 files."""
    _run("extract_audio.py")


@app.command()
def transcribe():
    """Transcribe extracted audio files to JSON."""
    _run("transcribe.py")


@app.command()
def frames():
    """Extract video frames into z2LLM folders."""
    _run("build_frames.py")


@app.command()
def rename():
    """Rename z2LLM folders to TICKER-DD-MM-YYYY format."""
    _run("rename_folders.py")


@app.command()
def consolidate():
    """Merge all transcripts into a single dated JSON."""
    _run("consolidate.py")


@app.command()
def archive():
    """Archive raw MP4 and MP3 files."""
    _run("archive.py")


@app.command()
def notebook():
    """Generate and execute the analysis Jupyter notebook."""
    _run("build_analysis_notebook.py")


if __name__ == "__main__":
    app()
