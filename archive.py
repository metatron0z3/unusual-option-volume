import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
CONSOLIDATED_DIR = ROOT / "output" / "consolidated"
INPUT_DIR = ROOT / "input"
AUDIO_DIR = ROOT / "output" / "audio"
ARCHIVE_ROOT = ROOT / "output" / "archive"


def find_consolidated_date() -> str:
    def consolidated_timestamp(path):
        suffix = path.stem.removeprefix("consolidated-")
        for fmt in ("%d-%m-%Y-%H%M%S", "%d-%m-%Y"):
            try:
                return datetime.strptime(suffix, fmt)
            except ValueError:
                continue
        return datetime.min

    files = sorted(CONSOLIDATED_DIR.glob("consolidated-*.json"), key=consolidated_timestamp)
    if not files:
        print("No consolidated file found.")
        sys.exit(1)
    # Extract the filename suffix from consolidated-dd-mm-yyyy[-hhmmss].json.
    return files[-1].stem.replace("consolidated-", "")


def archive() -> None:
    date_str = find_consolidated_date()
    base = ARCHIVE_ROOT / f"archive-{date_str}"
    archive_dir = base
    part = 2
    while archive_dir.exists():
        archive_dir = ARCHIVE_ROOT / f"archive-{date_str}-part-{part}"
        part += 1

    input_dest = archive_dir / "input"
    audio_dest = archive_dir / "output" / "audio"

    input_dest.mkdir(parents=True, exist_ok=True)
    audio_dest.mkdir(parents=True, exist_ok=True)

    # Move videos
    videos = list(INPUT_DIR.glob("*.mp4"))
    for video in videos:
        shutil.move(str(video), input_dest / video.name)
        print(f"Archived video: {video.name}")

    # Move audio files
    audio_files = list(AUDIO_DIR.glob("*.mp3"))
    for audio in audio_files:
        shutil.move(str(audio), audio_dest / audio.name)
        print(f"Archived audio: {audio.name}")

    print(f"\nArchive created: {archive_dir}")
    print(f"  {len(videos)} video(s), {len(audio_files)} audio file(s) moved.")


if __name__ == "__main__":
    archive()
