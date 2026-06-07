# Unusual Option Volume Pipeline

## Install

**Prerequisites:** Python 3.11+, `ffmpeg` on `PATH`.

```bash
python -m venv venv && source venv/bin/activate
pip install -e .
```

The last step registers the `uov` command inside the venv.

## Docker CLI workflow

The local container workflow builds a CPU-first CLI image. Generated artifacts stay visible on the host through bind mounts for `input/`, `output/`, `z2LLM/`, and `results/`.

```bash
docker compose build cli
docker compose run --rm cli uov --help
docker compose run --rm cli uov ingest <youtube_playlist_url>
docker compose run --rm cli uov notebook
```

The image includes `ffmpeg` for video/audio processing and uses `faster-whisper` with the current CPU `int8` transcription settings. The Compose service also mounts `./.cache/huggingface` so repeated transcription runs can reuse downloaded model files.

This image is for the CLI pipeline. A future option-data webpage should be added as a separate Compose service after its web runtime and data interface are defined.

## Using `uov`

Run the ingest pipeline:

```bash
uov ingest <youtube_playlist_url>
```

Or run individual steps:

```bash
uov download <youtube_playlist_url>   # download MP4s
uov extract                           # extract audio
uov transcribe                        # transcribe audio → JSON
uov frames                            # extract video frames
uov rename                            # rename folders to TICKER-DD-MM-YYYY
uov consolidate                       # merge transcripts into one JSON
uov archive                           # archive raw MP4s and MP3s
uov notebook                          # build analysis notebook
```

```bash
uov --help             # list all commands
uov ingest --help      # help for a specific command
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



Turns a YouTube playlist of unusual-options-volume videos into structured trade data and a Jupyter analysis notebook.

## How it works

`uov ingest` runs `run_ingest.py`, which orchestrates these steps:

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
consolidate.py         — merges all transcripts → output/consolidated/consolidated-<date>-<time>.json
      │
      ▼
archive.py             — moves raw MP4s and MP3s to output/archive/
```

A timestamped log is written to `output/process_logs/`.

## Analysis

After the pipeline, use Claude Code (or any LLM) with `prompts/prompt.md` to analyze each `z2LLM/` folder and produce a structured `<TICKER-DATE>-analysis.json` per video.

Then generate a Jupyter notebook with payoff charts and trade summaries:

```bash
python build_analysis_notebook.py
```

The notebook is saved to `results/` and executed automatically.
