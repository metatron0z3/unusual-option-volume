import re
import sys
from pathlib import Path

Z2LLM_DIR = Path(__file__).parent / "z2LLM"

parens_re = re.compile(r'\(([A-Z]{1,5})\)')
allcaps_re = re.compile(r'\b([A-Z]{3,4})\b')
date_re = re.compile(r'-(\d{2}-\d{2}-\d{4})-audio-')

skipped = 0

for folder in sorted(Z2LLM_DIR.iterdir()):
    if not folder.is_dir():
        continue

    name = folder.name

    ticker_match = parens_re.search(name) or allcaps_re.search(name)
    date_match = date_re.search(name)

    if not ticker_match:
        print(f"SKIP (no ticker): {name}", file=sys.stderr)
        skipped += 1
        continue

    if not date_match:
        print(f"SKIP (no date):   {name}", file=sys.stderr)
        skipped += 1
        continue

    ticker = ticker_match.group(1).upper()
    date = date_match.group(1)
    new_name = f"{ticker}-{date}"
    new_path = Z2LLM_DIR / new_name

    if new_path.exists():
        print(f"SKIP (conflict): {new_name} already exists", file=sys.stderr)
        skipped += 1
        continue

    folder.rename(new_path)
    print(f"Renamed: {name} -> {new_name}")

if skipped:
    sys.exit(1)
