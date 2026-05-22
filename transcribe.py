from faster_whisper import WhisperModel
from datetime import datetime
from pathlib import Path
import json

AUDIO_DIR = Path(__file__).parent / "output" / "audio"
Z2LLM_DIR = Path(__file__).parent / "z2LLM"

model = WhisperModel("base", device="cpu", compute_type="int8")

audio_files = list(AUDIO_DIR.glob("*.mp3"))
if not audio_files:
    print("No mp3 files found in output/audio/")
    exit(1)

date_str = datetime.today().strftime("%d-%m-%Y")

for audio_path in audio_files:
    print(f"Transcribing {audio_path.name}...")

    segments, info = model.transcribe(str(audio_path), beam_size=5)

    results = []
    for segment in segments:
        results.append(
            {
                "start": round(segment.start, 2),
                "end": round(segment.end, 2),
                "text": segment.text.strip(),
            }
        )

    folder = Z2LLM_DIR / f"{audio_path.stem}-{date_str}"
    folder.mkdir(parents=True, exist_ok=True)

    with open(folder / "transcript.json", "w") as f:
        json.dump(results, f, indent=2)

    print(f"Saved: {folder}/transcript.json")

print("Done.")
