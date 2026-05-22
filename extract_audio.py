import subprocess
import sys
from pathlib import Path

INPUT_DIR = Path(__file__).parent / "input"
OUTPUT_DIR = Path(__file__).parent / "output" / "audio"


def extract_audio(video_path: Path) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / (video_path.stem + "-audio.mp3")
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(video_path),
            "-vn",
            "-acodec", "libmp3lame",
            "-q:a", "2",
            str(output_path),
        ],
        check=True,
    )
    print(f"Saved: {output_path}")
    return output_path


if __name__ == "__main__":
    videos = list(INPUT_DIR.glob("*.mp4"))
    if not videos:
        print("No mp4 files found in input/")
        sys.exit(1)

    for video in videos:
        extract_audio(video)
