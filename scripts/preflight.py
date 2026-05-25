"""Dependency doctor for the media-digest pipeline.

yt-dlp is always required (every run needs Stage 1). ffmpeg and faster-whisper
are required only when the conditional pipeline escalates into Stage 2
(Whisper) or Stage 3 (keyframes); since most runs may not, they are reported
as warnings by default rather than hard-failing a transcript-only run. Use
--strict to fail on any missing dependency (when you know the video will need
Whisper / keyframes).

Missing dependencies print the exact Windows install command. Per project
preference the failure is explicit and visible, never a silent fallback.

Usage:
    py scripts/preflight.py [--strict]

Exit codes: 0 ok (warnings allowed); 4 a required dependency is missing.
"""

from __future__ import annotations

import argparse
import subprocess
import sys

from common import EXIT_DEP_MISSING, EXIT_OK, log, which

# yt-dlp uses date-based versions (YYYY.MM.DD). Anything older than this is
# very likely to fail against current YouTube; warn hard and tell them to -U.
STALE_BEFORE = (2025, 1, 1)

INSTALL = {
    "yt-dlp": "py -m pip install -U yt-dlp",
    "ffmpeg": "winget install --id=Gyan.FFmpeg -e   "
              "(then restart shell so it is on PATH)",
    "faster-whisper": "py -m pip install faster-whisper",
}


def _cmd_first_line(cmd: list[str]) -> str | None:
    try:
        out = subprocess.run(
            cmd, check=False, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
    except FileNotFoundError:
        return None
    if out.returncode != 0:
        return None
    return (out.stdout or "").strip().splitlines()[0] if out.stdout else ""


def _check_ytdlp(missing: list[str]) -> None:
    ver = _cmd_first_line([sys.executable, "-m", "yt_dlp", "--version"]) or ""
    if not ver and which("yt-dlp") is None:
        log("[FAIL] yt-dlp: not found (required for every run)")
        missing.append("yt-dlp")
        return
    log(f"[ ok ] yt-dlp: {ver or 'present'}")
    parts = ver.split(".")
    try:
        tup = (int(parts[0]), int(parts[1]), int(parts[2]))
        if tup < STALE_BEFORE:
            log(f"[WARN] yt-dlp {ver} is stale; YouTube breaks old builds. "
                f"Run: {INSTALL['yt-dlp']}")
    except (ValueError, IndexError):
        log("[WARN] could not parse yt-dlp version; "
            "keep it fresh with `yt-dlp -U`.")
    log("       reminder: run `yt-dlp -U` periodically; stale = download fails.")


def _check_ffmpeg(warn: list[str]) -> None:
    if which("ffmpeg") is None:
        log("[WARN] ffmpeg: not found (needed only for Stage 3 keyframes)")
        warn.append("ffmpeg")
        return
    line = _cmd_first_line(["ffmpeg", "-version"]) or "present"
    log(f"[ ok ] ffmpeg: {line}")


def _check_faster_whisper(warn: list[str]) -> None:
    try:
        import importlib.util

        spec = importlib.util.find_spec("faster_whisper")
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        log("[WARN] faster-whisper: not importable "
            "(needed only for Stage 2 transcription)")
        warn.append("faster-whisper")
        return
    log("[ ok ] faster-whisper: importable "
        "(model auto-downloads on first transcription)")


def _check_cuda() -> None:
    # Reports planned transcribe device/compute_type; never blocking.
    # CTranslate2 ships with faster-whisper; if it is missing we already
    # warned above, so just stay silent here.
    try:
        import ctranslate2
    except ImportError:
        return
    try:
        n = ctranslate2.get_cuda_device_count()
    except Exception as exc:  # noqa: BLE001 — defensive, never block preflight
        log(f"[info] cuda: probe failed ({exc}); transcribe will use cpu/int8")
        return
    if n >= 1:
        log(f"[info] cuda: {n} device(s); transcribe defaults to cuda/float16")
    else:
        log("[info] cuda: not available; transcribe defaults to cpu/int8")


def main() -> int:
    ap = argparse.ArgumentParser(description="media-digest dependency doctor")
    ap.add_argument(
        "--strict", action="store_true",
        help="fail if ANY dependency is missing (not just yt-dlp)",
    )
    args = ap.parse_args()

    log(f"[info] python: {sys.version.split()[0]}")

    missing: list[str] = []   # hard failures
    warn: list[str] = []      # stage-conditional, warn by default

    _check_ytdlp(missing)
    _check_ffmpeg(warn)
    _check_faster_whisper(warn)
    _check_cuda()

    blocking = list(missing)
    if args.strict:
        blocking += warn

    if blocking:
        log("")
        log("Missing dependencies. Install on Windows:")
        for name in blocking:
            log(f"  {name:14s} ->  {INSTALL[name]}")
        return EXIT_DEP_MISSING

    if warn:
        log("")
        log(f"OK for transcript path. Deferred ({', '.join(warn)}) will be "
            f"needed if the pipeline escalates to Whisper / keyframes.")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
