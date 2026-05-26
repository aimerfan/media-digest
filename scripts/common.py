"""Shared helpers for the media-digest pipeline scripts.

Responsibilities:
- Resolve `outputs/` and `cache/` relative to the *invocation CWD*, so the
  skill stays read-only and runtime artifacts live with the user's project.
  `skill_root()` is still available for locating sibling scripts and the venv.
- Classify the input: YouTube URL / other web URL / local video / local audio.
  Derive a stable per-input `key` for `outputs/<key>/` and `cache/<key>/`.
- Detect the runtime device (CUDA vs CPU) and matching compute_type.
- Provide a subprocess wrapper that fails loudly (no swallowed exceptions,
  no silent fallback) per project preference for visible failures.

Stdlib only: this module must import cleanly before any third-party
dependency (yt-dlp, faster-whisper) is installed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# Windows consoles default to a legacy codepage (cp950 on zh-TW Windows),
# which raises UnicodeEncodeError the moment a script prints a CJK title or
# path. Forcing UTF-8 on the standard streams here fixes the whole pipeline
# at the root. A Python str is always UTF-8 encodable, so this introduces no
# silent fallback — it only changes the byte encoding of our own output.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

# Exit codes shared across scripts (mirrored in SKILL.md branching).
EXIT_OK = 0
EXIT_USAGE = 1          # bad arguments / internal usage error
EXIT_NOT_SINGLE = 2     # playlist / channel / multi-entry URL
EXIT_RESTRICTED = 3     # age / members / login / region / deleted / live / unavailable
EXIT_DEP_MISSING = 4    # required external dependency missing (preflight)

_VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")


class PipelineError(Exception):
    """Raised for explicit, actionable pipeline failures.

    Carries an exit code so the calling script can propagate it; the message
    is intended to be shown to the user verbatim.
    """

    def __init__(self, message: str, code: int = EXIT_USAGE) -> None:
        super().__init__(message)
        self.code = code


def log(msg: str) -> None:
    """Diagnostics go to stderr so stdout stays clean for JSON manifests."""
    print(msg, file=sys.stderr, flush=True)


def die(message: str, code: int = EXIT_USAGE) -> "NoReturn":  # type: ignore[name-defined]
    """Print an actionable error to stderr and exit with the given code."""
    log(f"ERROR: {message}")
    sys.exit(code)


# --- paths ---------------------------------------------------------------------

def skill_root() -> Path:
    """Repo root == skill root. scripts/ lives directly under it.

    Use for locating sibling scripts, the venv, or the spec — NEVER as the
    base for cache/outputs (those follow the invocation CWD instead).
    """
    return Path(__file__).resolve().parent.parent


def _cwd() -> Path:
    return Path(os.getcwd())


def cache_dir(key: str, create: bool = True) -> Path:
    d = _cwd() / "cache" / key
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def outputs_dir(key: str, create: bool = True) -> Path:
    d = _cwd() / "outputs" / key
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


# --- device detection ---------------------------------------------------------

def detect_device() -> tuple[str, str]:
    """Return (device, compute_type) for faster-whisper.

    GPU path (`cuda`, `float16`) if CTranslate2 sees at least one CUDA device.
    Otherwise CPU fallback (`cpu`, `int8`). Never raises — probe failures
    silently default to CPU so the pipeline still runs.
    """
    try:
        import ctranslate2  # type: ignore[import-not-found]
    except ImportError:
        return ("cpu", "int8")
    try:
        if ctranslate2.get_cuda_device_count() >= 1:
            return ("cuda", "float16")
    except Exception:  # noqa: BLE001 — defensive
        pass
    return ("cpu", "int8")


# --- input classification ------------------------------------------------------

@dataclass
class UrlInfo:
    kind: str          # "video" | "playlist" | "channel" | "unknown"
    video_id: str | None


def classify_url(url: str) -> UrlInfo:
    """Classify a YouTube URL and extract the 11-char video id when present.

    Single-video forms supported: watch?v=, youtu.be/, /shorts/, /embed/,
    /live/, /v/. A bare ?list= (no v=), /playlist, or channel path returns
    a non-video kind.
    """
    u = url.strip()
    low = u.lower()

    if re.search(r"youtube\.com/(channel/|@|c/|user/)", low):
        return UrlInfo("channel", None)
    if "youtube.com/playlist" in low:
        return UrlInfo("playlist", None)

    m = re.search(r"[?&]v=([A-Za-z0-9_-]{11})", u)
    if m:
        return UrlInfo("video", m.group(1))

    m = re.search(
        r"(?:youtu\.be/|youtube\.com/(?:shorts|embed|live|v)/)([A-Za-z0-9_-]{11})",
        u,
    )
    if m:
        return UrlInfo("video", m.group(1))

    if re.search(r"[?&]list=", u):
        return UrlInfo("playlist", None)

    if _VIDEO_ID_RE.fullmatch(u):
        return UrlInfo("video", u)

    return UrlInfo("unknown", None)


def require_single_video(url: str) -> str:
    """Return the YouTube video id or raise PipelineError with the right code.

    Kept for callers that only ever handle YouTube URLs (fetch_subs). General
    input handling should use `classify_input` instead.
    """
    info = classify_url(url)
    if info.kind == "video" and info.video_id:
        return info.video_id
    if info.kind == "playlist":
        raise PipelineError(
            "URL points to a playlist. This skill processes a single video; "
            "pass a watch?v= / youtu.be link instead.",
            EXIT_NOT_SINGLE,
        )
    if info.kind == "channel":
        raise PipelineError(
            "URL points to a channel. This skill processes a single video.",
            EXIT_NOT_SINGLE,
        )
    raise PipelineError(
        f"Could not extract a YouTube video id from: {url}", EXIT_USAGE
    )


@dataclass
class InputInfo:
    """Classified input ready for downstream stages.

    kind   : "youtube" | "web" | "local_video" | "local_audio"
    key    : stable identifier for cache/<key>/ and outputs/<key>/
    source : canonical URL (web) or absolute file path (local)
    label  : human-readable hint (file basename); None for URLs
    """

    kind: str
    key: str
    source: str
    label: str | None = None


def _sha1_short(s: str, n: int = 8) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:n]


def _sanitize_basename(name: str, max_len: int = 50) -> str:
    # Deny-list approach: strip only path-unsafe characters (Windows reserved
    # set, control chars, whitespace). Keep CJK and other Unicode letters so
    # `outputs/<key>/` stays human-recognisable for non-ASCII filenames.
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", name)
    name = re.sub(r"_+", "_", name).strip("._")
    return (name[:max_len] or "media")


def _ffprobe_streams(path: str) -> list[dict]:
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", path],
            check=False, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise PipelineError(
            f"ffprobe not found ({exc}). Install ffmpeg (which includes "
            f"ffprobe); see SETUP.md.",
            EXIT_DEP_MISSING,
        ) from exc
    if proc.returncode != 0:
        raise PipelineError(
            f"ffprobe failed for {path}:\n{(proc.stderr or '').strip()}",
            EXIT_USAGE,
        )
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise PipelineError(
            f"ffprobe returned non-JSON output: {exc}", EXIT_USAGE
        ) from exc
    return data.get("streams") or []


def classify_input(raw: str, name_override: str | None = None) -> InputInfo:
    """Classify the user-supplied input string.

    Order: URL (http/https) → existing local file → reject. For URLs,
    YouTube playlists/channels raise EXIT_NOT_SINGLE. For local files,
    ffprobe decides video vs audio; files with neither raise EXIT_USAGE.
    `name_override` short-circuits key derivation when the caller wants a
    custom directory name.
    """
    s = (raw or "").strip()
    if not s:
        raise PipelineError("Empty input", EXIT_USAGE)

    low = s.lower()
    if low.startswith(("http://", "https://")):
        url_info = classify_url(s)
        if url_info.kind == "video" and url_info.video_id:
            return InputInfo(
                kind="youtube",
                key=name_override or url_info.video_id,
                source=s,
            )
        if url_info.kind in {"playlist", "channel"}:
            # Reuse the YouTube-specific failure paths for consistent codes.
            require_single_video(s)
        # Non-YouTube URL (or YouTube URL we could not parse). If the host
        # is a YouTube domain we treat the parse failure as a usage error so
        # the user fixes it; otherwise treat as a generic web URL.
        if "youtube.com" in low or "youtu.be" in low:
            raise PipelineError(
                f"Could not extract a YouTube video id from: {s}", EXIT_USAGE
            )
        key = name_override or f"web-{_sha1_short(s)}"
        return InputInfo(kind="web", key=key, source=s)

    # Treat as local file path.
    p = Path(s).expanduser()
    if not p.exists() or not p.is_file():
        raise PipelineError(
            f"Not a URL and not an existing file: {s}", EXIT_USAGE,
        )
    abs_path = str(p.resolve())
    streams = _ffprobe_streams(abs_path)
    has_video = any(
        st.get("codec_type") == "video"
        and (st.get("disposition") or {}).get("attached_pic") != 1
        for st in streams
    )
    has_audio = any(st.get("codec_type") == "audio" for st in streams)
    if has_video and has_audio:
        kind = "local_video"
    elif has_audio:
        kind = "local_audio"
    elif has_video:
        raise PipelineError(
            f"File has a video stream but no audio; transcription requires "
            f"audio: {abs_path}",
            EXIT_USAGE,
        )
    else:
        raise PipelineError(
            f"File has no usable video or audio stream: {abs_path}",
            EXIT_USAGE,
        )
    base = _sanitize_basename(p.stem)
    key = name_override or f"{base}-{_sha1_short(abs_path)}"
    return InputInfo(kind=kind, key=key, source=abs_path, label=p.name)


# --- subprocess ----------------------------------------------------------------

def run(cmd: list[str], capture: bool = True) -> str:
    """Run a command, fail loudly on non-zero exit.

    capture=True  -> stdout returned as text, stderr captured into the error.
    capture=False -> child inherits this process's stdio (use for long-running
                     downloads / transcription so the user sees progress).
    """
    try:
        if capture:
            proc = subprocess.run(
                cmd, check=False, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
        else:
            proc = subprocess.run(cmd, check=False, text=True)
    except FileNotFoundError as exc:
        raise PipelineError(
            f"Executable not found: {cmd[0]} ({exc}). Run preflight / SETUP.md.",
            EXIT_DEP_MISSING,
        ) from exc

    if proc.returncode != 0:
        detail = (proc.stderr or "").strip() if capture else "(see output above)"
        raise PipelineError(
            f"Command failed (exit {proc.returncode}): {' '.join(cmd)}\n{detail}",
            EXIT_USAGE,
        )
    return (proc.stdout or "") if capture else ""


def which(name: str) -> str | None:
    """Resolve an executable on PATH without running it (read-only probe)."""
    from shutil import which as _which

    return _which(name)
