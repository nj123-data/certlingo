"""Download a YouTube video and sample one frame every N seconds with ffmpeg."""

import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from config import FFMPEG_CMD

MIN_INTERVAL_SECS = 1
MAX_INTERVAL_SECS = 300
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}


def is_youtube_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and parsed.netloc.lower() in YOUTUBE_HOSTS


def _find_ffmpeg() -> str:
    exe = FFMPEG_CMD or shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError(
            "ffmpeg was not found. Install it (https://ffmpeg.org) or set "
            "FFMPEG_CMD in backend/.env to the full path of ffmpeg."
        )
    return exe


def download_video(url: str, dest_dir: Path) -> Path:
    """Download a single-file stream (<= 720p) so no merge step is needed."""
    import yt_dlp

    dest_dir.mkdir(parents=True, exist_ok=True)
    options = {
        "format": "best[height<=720][ext=mp4]/best[height<=720]/best",
        "outtmpl": str(dest_dir / "source.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.download([url])

    candidates = [
        p for p in dest_dir.glob("source.*")
        if p.is_file() and p.suffix not in {".part", ".ytdl"}
    ]
    if not candidates:
        raise RuntimeError("Video download finished but no file was found.")
    return max(candidates, key=lambda p: p.stat().st_size)


def extract_frames(video_path: Path, out_dir: Path, interval_secs: float,
                   prefix: str = "yt") -> list[str]:
    """
    Write one JPEG every `interval_secs`. Files are named by timestamp,
    e.g. yt-00-02-30.jpg, so they sort in video order and show where
    each frame came from. Returns the saved file names.
    """
    if not (MIN_INTERVAL_SECS <= interval_secs <= MAX_INTERVAL_SECS):
        raise ValueError(
            f"interval must be between {MIN_INTERVAL_SECS} and {MAX_INTERVAL_SECS} seconds"
        )

    ffmpeg = _find_ffmpeg()
    out_dir.mkdir(parents=True, exist_ok=True)

    # Write sequential frames first, then rename them to their timestamps.
    staging = out_dir / "_staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir()

    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(video_path),
        "-vf", f"fps=1/{interval_secs},scale=1280:-2",
        "-q:v", "3",
        str(staging / "frame_%06d.jpg"),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {result.stderr.strip()[-500:]}")

    frames = sorted(staging.glob("frame_*.jpg"))
    saved = []
    for index, frame in enumerate(frames):
        seconds = int(round(index * interval_secs))
        h, rem = divmod(seconds, 3600)
        m, s = divmod(rem, 60)
        name = f"{prefix}-{h:02d}-{m:02d}-{s:02d}.jpg"
        target = out_dir / name
        if target.exists():
            target.unlink()
        frame.replace(target)
        saved.append(name)

    shutil.rmtree(staging, ignore_errors=True)
    return saved
