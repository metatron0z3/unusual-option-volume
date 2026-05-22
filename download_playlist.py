import sys
import yt_dlp
from pathlib import Path
from urllib.parse import urlparse, parse_qs

INPUT_DIR = Path(__file__).parent / "input"


def playlist_url(url: str) -> str:
    params = parse_qs(urlparse(url).query)
    if "list" in params:
        return f"https://www.youtube.com/playlist?list={params['list'][0]}"
    return url


def download_playlist(url: str) -> None:
    INPUT_DIR.mkdir(parents=True, exist_ok=True)

    ydl_opts = {
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": str(INPUT_DIR / "%(title)s-%(upload_date>%d-%m-%Y)s.%(ext)s"),
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([playlist_url(url)])


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python download_playlist.py <playlist_url>")
        sys.exit(1)

    download_playlist(sys.argv[1])
