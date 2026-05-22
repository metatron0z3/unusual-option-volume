import shutil
import subprocess
import sys
from pathlib import Path

INPUT_DIR = Path(__file__).parent / "input"
Z2LLM_DIR = Path(__file__).parent / "z2LLM"

FRAME_INTERVAL = 5  # seconds between frames
MATCH_CHARS = 30


def find_z2llm_folder(video_stem: str) -> Path | None:
    prefix = video_stem[:MATCH_CHARS].lower()
    for folder in Z2LLM_DIR.iterdir():
        if folder.is_dir() and folder.name[:MATCH_CHARS].lower() == prefix:
            return folder
    return None


def extract_frames(video_path: Path, frames_dir: Path) -> None:
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True)
    # Escape % in the directory path so ffmpeg doesn't treat it as a pattern
    escaped_dir = str(frames_dir).replace("%", "%%")
    output_pattern = f"{escaped_dir}/frame_%04d.jpg"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(video_path),
            "-vf", f"fps=1/{FRAME_INTERVAL}",
            output_pattern,
        ],
        check=True,
    )


videos = list(INPUT_DIR.glob("*.mp4"))
if not videos:
    print("No mp4 files found in input/")
    sys.exit(1)

for video in videos:
    folder = find_z2llm_folder(video.stem)
    if folder is None:
        print(f"No matching z2LLM folder for: {video.name} — skipping")
        continue

    frames_dir = folder / "frames"
    print(f"Extracting frames: {video.name} -> {frames_dir}")
    extract_frames(video, frames_dir)
    print(f"Done: {frames_dir}")

print("All complete.")
