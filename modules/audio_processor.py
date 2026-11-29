"""Bounded media ingestion and local Whisper transcription.

Heavy dependencies load only on demand. Downloads run in an isolated worker with
a five-minute wall-clock deadline; raw media lives only in a temporary workspace.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qs, urlsplit

MAX_MEDIA_BYTES = 500 * 1024 * 1024
MAX_MEDIA_SECONDS = 3 * 60 * 60
DOWNLOAD_TIMEOUT_SECONDS = 300
_WHISPER_LOCK = threading.Lock()
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}\Z")


class MediaError(RuntimeError):
    """An ingestion error safe to show in the application."""


@contextmanager
def processing_workspace(base: Path) -> Iterator[Path]:
    """Create one private operation directory and remove it even after failure."""
    try:
        base = Path(base).resolve()
        base.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(prefix="media-", dir=base)
    except OSError as exc:
        raise MediaError("Temporary media storage is unavailable. Check disk space and permissions.") from exc
    try:
        yield Path(temporary.name)
    finally:
        temporary.cleanup()


def save_upload(upload: Any, path: Path, microphone: bool = False) -> Path:
    """Stream a Streamlit UploadedFile to a generated filename, enforcing 500 MB.

    ``path`` is the processing workspace, never an untrusted uploaded filename.
    Native Streamlit audio_input produces WAV and uses the microphone path.
    """
    if upload is None:
        raise MediaError("Record some audio first." if microphone else "Choose an MP3 or MP4 file first.")
    suffix = ".wav" if microphone else Path(str(getattr(upload, "name", ""))).suffix.lower()
    if suffix not in ({".wav"} if microphone else {".mp3", ".mp4"}):
        raise MediaError("Unsupported file type. Upload an MP3 or MP4 file.")
    try:
        reported_size = int(getattr(upload, "size", 0) or 0)
    except (TypeError, ValueError) as exc:
        raise MediaError("The uploaded file could not be read.") from exc
    if reported_size > MAX_MEDIA_BYTES:
        raise MediaError("Media exceeds the 500 MB limit.")
    target = Path(path) / ("microphone.wav" if microphone else "upload" + suffix)
    try:
        upload.seek(0)
        total = 0
        with target.open("wb") as output:
            while chunk := upload.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_MEDIA_BYTES:
                    raise MediaError("Media exceeds the 500 MB limit.")
                output.write(chunk)
        if total == 0:
            raise MediaError("The recording or uploaded file is empty.")
        return target
    except Exception as exc:
        target.unlink(missing_ok=True)
        if isinstance(exc, MediaError):
            raise
        raise MediaError("The uploaded media could not be saved. Check disk space and try again.") from exc


def validate_youtube_url(url: str) -> str:
    """Return a canonical single-video URL; arbitrary hosts and playlists fail."""
    error = "Enter an HTTPS YouTube video link, without a playlist."
    if not isinstance(url, str) or len(url) > 2048:
        raise MediaError(error)
    try:
        parsed = urlsplit(url.strip())
        host = (parsed.hostname or "").lower()
        if (parsed.scheme != "https" or parsed.username or parsed.password
                or parsed.port is not None or host not in {
                    "youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"
                }):
            raise MediaError(error)
        query = parse_qs(parsed.query, keep_blank_values=True)
        if "list" in query:
            raise MediaError(error)
        parts = parsed.path.strip("/").split("/")
        if host == "youtu.be" and len(parts) == 1:
            video_id = parts[0]
        elif host != "youtu.be" and parsed.path == "/watch" and len(query.get("v", [])) == 1:
            video_id = query["v"][0]
        elif host != "youtu.be" and len(parts) == 2 and parts[0] in {"shorts", "embed", "live"}:
            video_id = parts[1]
        else:
            raise MediaError(error)
        if not _VIDEO_ID.fullmatch(video_id):
            raise MediaError(error)
        return f"https://www.youtube.com/watch?v={video_id}"
    except (ValueError, TypeError) as exc:
        raise MediaError(error) from exc


def _require_ffmpeg() -> None:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise MediaError("FFmpeg is required. Install FFmpeg with ffprobe and add both to PATH, then restart EchoMind.")


def _validate_video_info(info: dict[str, Any] | None) -> float:
    if not info or info.get("_type") in {"playlist", "multi_video", "url", "url_transparent"}:
        raise MediaError("This link did not return a single playable video.")
    if info.get("is_live") or info.get("live_status") in {"is_live", "is_upcoming", "post_live"}:
        raise MediaError("Live or upcoming videos cannot be processed. Use a completed video.")
    try:
        duration = float(info.get("duration") or 0)
    except (TypeError, ValueError) as exc:
        raise MediaError("The video duration could not be verified.") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise MediaError("The video duration could not be verified.")
    if duration > MAX_MEDIA_SECONDS:
        raise MediaError("Media must be three hours or shorter.")
    for field in ("filesize", "filesize_approx"):
        if info.get(field) and float(info[field]) > MAX_MEDIA_BYTES:
            raise MediaError("Media exceeds the 500 MB limit.")
    return duration


def _download_worker(url: str, workspace: Path) -> dict[str, Any]:
    """Worker entry point: no UI or cloud credentials are used here."""
    try:
        import yt_dlp
    except ImportError as exc:
        raise MediaError("yt-dlp is not installed. Install requirements.txt and restart EchoMind.") from exc

    def bound_download(progress: dict[str, Any]) -> None:
        if any(float(progress.get(key) or 0) > MAX_MEDIA_BYTES
               for key in ("downloaded_bytes", "total_bytes")):
            raise MediaError("Media exceeds the 500 MB limit.")

    options = {
        "format": "bestaudio/best[acodec!=none]",
        "outtmpl": str(workspace / "youtube.%(ext)s"),
        "noplaylist": True,
        "allowed_extractors": ["youtube"],
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 20,
        "retries": 2,
        "fragment_retries": 2,
        "extractor_retries": 2,
        "max_filesize": MAX_MEDIA_BYTES,
        "restrictfilenames": True,
        "progress_hooks": [bound_download],
        "cachedir": False,
        "concurrent_fragment_downloads": 1,
    }
    with yt_dlp.YoutubeDL(options) as downloader:
        info = downloader.extract_info(url, download=False)
        duration = _validate_video_info(info)
        downloader.process_info(info)
        media = Path(downloader.prepare_filename(info)).resolve()
    if media.parent != workspace.resolve() or not media.is_file():
        raise MediaError("The audio download did not complete. Try another public video.")
    if not 0 < media.stat().st_size <= MAX_MEDIA_BYTES:
        raise MediaError("Downloaded media is empty or exceeds the 500 MB limit.")
    title = " ".join(str(info.get("title") or "YouTube recording").split())[:160]
    return {"file": media.name, "title": title, "duration": duration}


def download_youtube_audio(url: str, workspace: Path) -> tuple[Path, str, float]:
    """Download bounded media with socket retries and a total wall-clock timeout."""
    canonical = validate_youtube_url(url)
    _require_ffmpeg()
    workspace = Path(workspace).resolve()
    try:
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--download", canonical, str(workspace)],
            capture_output=True, text=True, timeout=DOWNLOAD_TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        metadata_path = workspace / "download-result.json"
        if not metadata_path.exists():
            raise MediaError("YouTube download failed. Check your connection and update yt-dlp if necessary.")
        data = json.loads(metadata_path.read_text(encoding="utf-8"))
        if result.returncode or "error" in data:
            raise MediaError(data.get("error", "The YouTube download failed."))
        media = (workspace / data["file"]).resolve()
        if media.parent != workspace or not media.is_file():
            raise MediaError("The downloaded audio file is unavailable.")
        return media, str(data["title"]), float(data["duration"])
    except subprocess.TimeoutExpired as exc:
        raise MediaError("YouTube download timed out after five minutes. Try a shorter video or retry later.") from exc
    except MediaError:
        raise
    except Exception as exc:
        raise MediaError("YouTube download failed. Check the public video link and your connection.") from exc


def _media_duration(path: Path) -> float:
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        duration = float(json.loads(result.stdout)["format"]["duration"])
        if result.returncode or not math.isfinite(duration) or duration <= 0:
            raise ValueError("Invalid duration")
        if duration > MAX_MEDIA_SECONDS:
            raise MediaError("Media must be three hours or shorter.")
        return duration
    except MediaError:
        raise
    except Exception as exc:
        raise MediaError("This file is not readable audio or video. Check that it plays locally and try again.") from exc


@lru_cache(maxsize=1)
def _load_whisper(model_directory: str) -> Any:
    try:
        import whisper
        Path(model_directory).mkdir(parents=True, exist_ok=True)
        return whisper.load_model("base", device="cpu", download_root=model_directory)
    except Exception as exc:
        raise MediaError(
            "Whisper could not load. Install the Python 3.11 dependencies; the base model needs an internet connection on first use."
        ) from exc


def transcribe_audio(path: Path, model_dir: Path) -> dict[str, Any]:
    """Transcribe on the CPU; serialize shared-model access across browser sessions."""
    _require_ffmpeg()
    path = Path(path)
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_MEDIA_BYTES:
        raise MediaError("The media file is missing, empty, or larger than 500 MB.")
    duration = _media_duration(path)
    try:
        with _WHISPER_LOCK:
            model = _load_whisper(str((Path(model_dir) / "whisper").resolve()))
            result = model.transcribe(str(path), fp16=False, verbose=None, condition_on_previous_text=False)
        # Whisper may manufacture text on silence. Ignore segments classified
        # confidently as non-speech instead of indexing them as evidence.
        segments = result.get("segments") or []
        speech_segments = [s for s in segments if float(s.get("no_speech_prob", 0)) < 0.8]
        raw = " ".join(str(s.get("text", "")) for s in speech_segments) if segments else str(result.get("text", ""))
        text = " ".join(raw.split()).strip()
        if len(text) < 3:
            raise MediaError("No clear speech was detected. Try a recording with less background noise.")
        # Proposal scope: English only. Keep automatic detection so other
        # languages are rejected rather than forced into an English transcript.
        if str(result.get("language", "")).lower() != "en":
            raise MediaError("This version supports English recordings only. Choose a recording with clear English speech.")
        return {"text": text, "language": str(result.get("language") or "unknown"), "duration": duration}
    except MediaError:
        raise
    except Exception as exc:
        raise MediaError("Transcription failed. Check that the file contains playable audio and enough memory is available.") from exc


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "--download":
        raise SystemExit(2)
    work = Path(sys.argv[3]).resolve()
    try:
        payload = _download_worker(validate_youtube_url(sys.argv[2]), work)
        code = 0
    except MediaError as error:
        payload, code = {"error": str(error)}, 1
    except Exception:
        payload, code = {"error": "This video could not be downloaded. It may be private, restricted, unavailable, or blocked by YouTube. Check the link and update yt-dlp."}, 1
    (work / "download-result.json").write_text(json.dumps(payload), encoding="utf-8")
    raise SystemExit(code)
