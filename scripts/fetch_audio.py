"""Stage 2 helper — obtain an audio file for Whisper transcription.

Two source modes, decided by the first positional arg:
  - URL (http/https): yt-dlp downloads best audio without re-encoding.
  - Existing local file: if the file already has an audio stream, ffmpeg
    extracts a single audio track (re-encoded to AAC m4a for uniformity).
    For local-audio inputs the orchestrator should skip this script entirely
    and pass the file straight to transcribe.

Output: cache/<key>/audio.<ext>  (yt-dlp picks the container; local-extract
uses .m4a). Re-run skips work if a cached audio file is already present.

Usage:
    py scripts/fetch_audio.py <source> <key> [--force]
Prints the cached audio file path.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from common import (
    EXIT_DEP_MISSING,
    PipelineError,
    cache_dir,
    die,
    log,
    run,
)


def _existing_audio(key: str):
    cdir = cache_dir(key, create=False)
    if not cdir.exists():
        return None
    hits = sorted(p for p in cdir.glob("audio.*") if p.suffix != ".part")
    return hits[0] if hits else None


def _is_url(s: str) -> bool:
    return s.startswith("http://") or s.startswith("https://")


def _extract_local_audio(src: Path, key: str) -> Path:
    cdir = cache_dir(key)
    dest = cdir / "audio.m4a"
    log(f"[info] extracting audio from {src} -> {dest}")
    try:
        run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                "-i", str(src),
                "-vn", "-acodec", "aac", "-b:a", "192k",
                str(dest),
            ],
            capture=False,
        )
    except PipelineError as exc:
        die(str(exc), exc.code)
    if not dest.exists():
        die("ffmpeg finished but no audio.m4a was produced", EXIT_DEP_MISSING)
    return dest


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 2 audio acquisition")
    ap.add_argument("source", help="URL or local media file path")
    ap.add_argument("key")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if not args.force:
        cached = _existing_audio(args.key)
        if cached:
            print(str(cached))
            return 0

    if _is_url(args.source):
        cdir = cache_dir(args.key)
        out_tmpl = str(cdir / "audio.%(ext)s")
        try:
            run([
                "yt-dlp", "--no-warnings",
                "-f", "bestaudio/best",
                "-o", out_tmpl, args.source,
            ], capture=False)
        except PipelineError as exc:
            die(str(exc), exc.code)
        cached = _existing_audio(args.key)
        if not cached:
            die("yt-dlp finished but no audio.* file was produced")
        print(str(cached))
        return 0

    src = Path(args.source).expanduser()
    if not src.exists() or not src.is_file():
        die(f"Source is neither a URL nor an existing file: {args.source}")
    dest = _extract_local_audio(src, args.key)
    print(str(dest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
