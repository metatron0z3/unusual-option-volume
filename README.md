# Unusual Option Volume Pipeline

Turns a YouTube playlist of unusual-options-volume videos into structured trade data and a Jupyter analysis notebook.

## How it works

```
YouTube playlist
      │
      ▼
download_playlist.py   — downloads MP4s via yt-dlp → input/
      │
      ▼
extract_audio.py       — extracts MP3s via ffmpeg → output/audio/
      │
      ▼
transcribe.py          — transcribes with faster-whisper → z2LLM/<name>/transcript.json
      │
      ▼
build_frames.py        — extracts 1 frame/5 s via ffmpeg → z2LLM/<name>/frames/
      │
      ▼
rename_folders.py      — renames folders to TICKER-DD-MM-YYYY
      │
      ▼
consolidate.py         — merges all transcripts → output/consolidated/consolidated-<date>.json
      │
      ▼
archive.py             — moves raw MP4s and MP3s to output/archive/
```

Run the full pipeline with a single command:

```bash
python run_pipeline.py <youtube_playlist_url>
```

A timestamped log is written to `output/process_logs/`.

## Analysis

After the pipeline, use Claude Code (or any LLM) with `prompts/prompt.md` to analyze each `z2LLM/` folder and produce a structured `<TICKER-DATE>-analysis.json` per video.

Then generate a Jupyter notebook with payoff charts and trade summaries:

```bash
python build_analysis_notebook.py
```

The notebook is saved to `results/` and executed automatically.

## Requirements

- Python 3.11+
- `ffmpeg` on `PATH`
- Python packages: `yt-dlp`, `faster-whisper`, `nbformat`, `yfinance`, `mplfinance`, `matplotlib`

```bash
python -m venv venv && source venv/bin/activate
pip install yt-dlp faster-whisper nbformat yfinance mplfinance matplotlib nbconvert
```

## Directory layout

```
input/          raw MP4 downloads
output/
  audio/        extracted MP3s
  consolidated/ merged transcript JSON
  process_logs/ pipeline run logs
  archive/      post-run archival of MP4s and MP3s
z2LLM/          per-video folders (transcript + frames + analysis JSON)
results/        generated Jupyter notebooks
prompts/        LLM analysis prompt
```
