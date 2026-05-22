import json
from datetime import datetime
from pathlib import Path

Z2LLM_DIR = Path(__file__).parent / "z2LLM"
OUTPUT_DIR = Path(__file__).parent / "output" / "consolidated"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

date_str = datetime.today().strftime("%d-%m-%Y")
timestamp = datetime.now().strftime("%H%M%S")
output_path = OUTPUT_DIR / f"consolidated-{date_str}-{timestamp}.json"

consolidated = {}

for folder in sorted(Z2LLM_DIR.iterdir()):
    if not folder.is_dir():
        continue

    transcript = folder / "transcript.json"
    if not transcript.exists():
        print(f"No transcript found, skipping: {folder.name}")
        continue

    with open(transcript) as f:
        consolidated[folder.name] = json.load(f)

    print(f"Added: {folder.name}")

with open(output_path, "w") as f:
    json.dump(consolidated, f, indent=2)

print(f"\nSaved: {output_path.name}")
