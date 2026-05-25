"""Stage 3 helper — download the video for keyframe extraction.

Only called when Gate A produced at least one non-low segment AND the input
is a URL (local video inputs use the file in place; the orchestrator skips
this script and feeds the path directly to keyframes.py).

A progressive single-file format is preferred so no ffmpeg mux is required
just to fetch.

Usage:
    py scripts/fetch_video.py <url> <key> [--force]
Prints the cached video file path.
"""

from __future__ import annotations

import argparse
import sys

from common import PipelineError, cache_dir, die, run


def _existing_video(key: str):
    cdir = cache_dir(key, create=False)
    if not cdir.exists():
        return None
    hits = sorted(
        p for p in cdir.glob("video.*") if p.suffix not in (".part",)
    )
    return hits[0] if hits else None


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 3 video fetch")
    ap.add_argument("url")
    ap.add_argument("key")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if not args.force:
        cached = _existing_video(args.key)
        if cached:
            print(str(cached))
            return 0

    cdir = cache_dir(args.key)
    out_tmpl = str(cdir / "video.%(ext)s")
    try:
        run([
            "yt-dlp", "--no-warnings",
            "-f", "best[height<=1080]/best",
            "-o", out_tmpl, args.url,
        ], capture=False)
    except PipelineError as exc:
        die(str(exc), exc.code)

    cached = _existing_video(args.key)
    if not cached:
        die("yt-dlp finished but no video.* file was produced")
    print(str(cached))
    return 0


if __name__ == "__main__":
    sys.exit(main())
