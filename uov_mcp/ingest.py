from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import yt_dlp

from .config import UovConfig, yt_dlp_auth_options
from .jsonio import rel, write_json
from .schema import iso_now


def youtube_url_kind(url: str) -> str:
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    if "list" in qs:
        return "playlist"
    if parsed.path.startswith(("/channel/", "/c/", "/@")):
        return "channel"
    return "video"


def safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", value).strip("-") or "unknown"


def _extract_info(url: str, download: bool, output_dir: Path, config: UovConfig) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": str(output_dir / "%(id)s.%(ext)s"),
        "quiet": True,
        "noprogress": True,
        "no_warnings": True,
    }
    opts.update(yt_dlp_auth_options(config))
    archive = config.raw.get("youtube", {}).get("download_archive")
    if archive:
        archive_path = Path(archive)
        if not archive_path.is_absolute():
            archive_path = config.root / archive_path
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        opts["download_archive"] = str(archive_path)
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=download)


def _video_entries(info: dict[str, Any]) -> list[dict[str, Any]]:
    if "entries" not in info:
        return [info]
    return [entry for entry in info.get("entries") or [] if entry]


def extract_audio(video_path: Path, audio_path: Path) -> Path:
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-nostats",
            "-loglevel",
            "error",
            "-i",
            str(video_path),
            "-vn",
            "-acodec",
            "libmp3lame",
            "-q:a",
            "2",
            str(audio_path),
        ],
        check=True,
    )
    return audio_path


def capture_frames(video_path: Path, frames_dir: Path, interval_seconds: int) -> Path:
    if frames_dir.exists():
        shutil.rmtree(frames_dir)
    frames_dir.mkdir(parents=True)
    escaped_dir = str(frames_dir).replace("%", "%%")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-nostats",
            "-loglevel",
            "error",
            "-i",
            str(video_path),
            "-vf",
            f"fps=1/{interval_seconds}",
            f"{escaped_dir}/frame_%04d.jpg",
        ],
        check=True,
    )
    return frames_dir


def transcribe_audio(audio_path: Path, transcript_path: Path, config: UovConfig) -> Path:
    from faster_whisper import WhisperModel

    tcfg = config.raw["transcription"]
    model = WhisperModel(tcfg["model"], device=tcfg["device"], compute_type=tcfg["compute_type"])
    segments, _info = model.transcribe(str(audio_path), beam_size=5)
    transcript = [
        {"start": round(segment.start, 2), "end": round(segment.end, 2), "text": segment.text.strip()}
        for segment in segments
    ]
    return write_json(transcript_path, transcript)


def manifest_from_info(info: dict[str, Any], url: str, run_dir: Path, config: UovConfig) -> dict[str, Any]:
    video_id = str(info.get("id") or safe_id(info.get("title") or url))
    video_path = run_dir / f"{video_id}.mp4"
    audio_path = run_dir / "audio" / f"{video_id}.mp3"
    transcript_path = run_dir / "transcript.json"
    frames_dir = run_dir / "frames"
    release_date = info.get("upload_date")
    if release_date and re.match(r"^\d{8}$", str(release_date)):
        release_date = f"{release_date[:4]}-{release_date[4:6]}-{release_date[6:8]}"
    manifest_path = run_dir / "run_manifest.json"
    manifest = {
        "run_id": video_id,
        "source_type": youtube_url_kind(url),
        "youtube_video_id": video_id,
        "youtube_url": info.get("webpage_url") or url,
        "channel_id": info.get("channel_id"),
        "channel_name": info.get("channel") or info.get("uploader"),
        "video_title": info.get("title"),
        "video_release_date": release_date,
        "ingested_at": iso_now(),
        "artifacts": {
            "video_path": rel(video_path, config.root),
            "audio_path": rel(audio_path, config.root),
            "transcript_path": rel(transcript_path, config.root),
            "frames_dir": rel(frames_dir, config.root),
            "manifest_path": rel(manifest_path, config.root),
        },
        "steps": {
            "downloaded": video_path.exists(),
            "audio_extracted": audio_path.exists(),
            "transcribed": transcript_path.exists(),
            "frames_captured": frames_dir.exists(),
        },
        "limitations": [],
    }
    return manifest


def ingest_youtube_url(url: str, *, config: UovConfig | None = None, transcribe: bool = True, frames: bool = True) -> list[dict[str, Any]]:
    config = config or UovConfig.load()
    ingest_root = config.path("paths", "ingest_dir")
    info = _extract_info(url, download=True, output_dir=ingest_root, config=config)
    manifests: list[dict[str, Any]] = []
    for entry in _video_entries(info):
        video_id = str(entry.get("id") or safe_id(entry.get("title") or url))
        run_dir = ingest_root / video_id
        run_dir.mkdir(parents=True, exist_ok=True)
        downloaded = ingest_root / f"{video_id}.mp4"
        target_video = run_dir / f"{video_id}.mp4"
        if downloaded.exists() and downloaded != target_video:
            shutil.move(str(downloaded), str(target_video))
        manifest = manifest_from_info(entry, url, run_dir, config)
        video_path = config.root / manifest["artifacts"]["video_path"]
        audio_path = config.root / manifest["artifacts"]["audio_path"]
        transcript_path = config.root / manifest["artifacts"]["transcript_path"]
        frames_dir = config.root / manifest["artifacts"]["frames_dir"]
        if video_path.exists() and not audio_path.exists():
            extract_audio(video_path, audio_path)
        if transcribe and audio_path.exists() and not transcript_path.exists():
            transcribe_audio(audio_path, transcript_path, config)
        if frames and video_path.exists():
            capture_frames(video_path, frames_dir, config.frame_interval_seconds)
        manifest = manifest_from_info(entry, url, run_dir, config)
        write_json(config.root / manifest["artifacts"]["manifest_path"], manifest)
        manifests.append(manifest)
    return manifests
