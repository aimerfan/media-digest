"""Emit head / middle / tail windows of a unified transcript.

Used by the auto-subtitle quality gate: Claude judges OT-term reliability
from samples instead of reading the whole transcript, so a long transcript
that turns out unreliable does not burn tokens before being discarded.

Usage:
    py scripts/sample_transcript.py <transcript_path> [duration_seconds]
                                    [--window 90]
Prints the three windows with section markers to stdout.
"""

from __future__ import annotations

import argparse
import re
import sys

from common import die

_LINE = re.compile(r"^\[(?:(\d+):)?(\d{1,2}):(\d{2})\]\s?(.*)$")


def _parse(path: str) -> list[tuple[int, str]]:
    rows: list[tuple[int, str]] = []
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError as exc:
        die(f"cannot read transcript: {exc}")
    for ln in text.splitlines():
        m = _LINE.match(ln.strip())
        if not m:
            continue
        h = int(m.group(1)) if m.group(1) else 0
        secs = h * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        rows.append((secs, ln.strip()))
    return rows


def _window(rows: list[tuple[int, str]], lo: int, hi: int) -> str:
    return "\n".join(t for s, t in rows if lo <= s <= hi) or "(empty)"


def main() -> int:
    ap = argparse.ArgumentParser(description="Sample head/mid/tail")
    ap.add_argument("transcript_path")
    ap.add_argument("duration", nargs="?", type=int, default=None)
    ap.add_argument("--window", type=int, default=90,
                    help="window length in seconds (default 90)")
    args = ap.parse_args()

    rows = _parse(args.transcript_path)
    if not rows:
        die("transcript has no parseable timestamped lines")

    duration = args.duration or rows[-1][0]
    w = args.window
    mid = duration // 2

    print("=== HEAD ===")
    print(_window(rows, 0, w))
    print(f"\n=== MIDDLE (~{mid}s) ===")
    print(_window(rows, max(0, mid - w // 2), mid + w // 2))
    print(f"\n=== TAIL (~{duration}s) ===")
    print(_window(rows, max(0, duration - w), duration))
    return 0


if __name__ == "__main__":
    sys.exit(main())
