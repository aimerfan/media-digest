"""Clean a .vtt subtitle file into the unified transcript format.

Unified format (also produced by transcribe.py so downstream is uniform):
    one line per cue, "[H:MM:SS] text" (hour omitted when zero).

YouTube auto-generated VTT is noisy: a WEBVTT header, cue settings on the
timestamp line, inline timing/colour tags (<00:00:01.234><c> word</c>), and
heavy rolling-caption duplication where each cue repeats the previous text
plus one more word. This strips the markup and drops duplicate / contained
cues. Perfect de-duplication is not required (Claude reads the result); the
goal is to remove gross repetition and markup.

Usage:
    py scripts/clean_vtt.py <vtt_path> <key>
Writes cache/<key>/transcript.txt and prints its path.
"""

from __future__ import annotations

import argparse
import re
import sys

from common import cache_dir, die, log

_TS_LINE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})\.\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}\.\d{3}"
)
_INLINE_TAG = re.compile(r"<[^>]+>")
_SKIP_BLOCK_PREFIXES = ("WEBVTT", "NOTE", "STYLE", "Region:")


def _fmt_ts(total_seconds: int) -> str:
    h, rem = divmod(total_seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _clean_text(lines: list[str]) -> str:
    text = " ".join(lines)
    text = _INLINE_TAG.sub("", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _dedupe(cues: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Collapse YouTube rolling captions, keeping the fullest version.

    Auto-subs emit a growing run: "A", "A B", "A B C", then the next caption
    resets. A cue is dropped when it is wholly contained in the *next* cue
    (an intermediate growth step superseded by a fuller line) or when it
    repeats the last emitted line. The final, fullest line of each run and
    each distinct caption survive.
    """
    out: list[tuple[int, str]] = []
    n = len(cues)
    for i, (start, text) in enumerate(cues):
        if not text:
            continue
        nxt = cues[i + 1][1] if i + 1 < n else ""
        if nxt and text in nxt:          # superseded by rolling growth
            continue
        if out and text == out[-1][1]:   # exact repeat of what we kept
            continue
        out.append((start, text))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="VTT -> unified transcript")
    ap.add_argument("vtt_path")
    ap.add_argument("key")
    args = ap.parse_args()

    try:
        raw = open(args.vtt_path, encoding="utf-8", errors="replace").read()
    except OSError as exc:
        die(f"cannot read vtt: {exc}")

    blocks = re.split(r"\n\s*\n", raw)
    cues: list[tuple[int, str]] = []
    for block in blocks:
        block = block.strip()
        if not block or block.startswith(_SKIP_BLOCK_PREFIXES):
            continue
        block_lines = block.splitlines()
        ts_match = None
        text_lines: list[str] = []
        for ln in block_lines:
            m = _TS_LINE.search(ln)
            if m and ts_match is None:
                ts_match = m
                continue
            if ts_match is not None:
                text_lines.append(ln)
        if ts_match is None:
            continue
        start = (
            int(ts_match.group(1)) * 3600
            + int(ts_match.group(2)) * 60
            + int(ts_match.group(3))
        )
        cues.append((start, _clean_text(text_lines)))

    deduped = _dedupe(cues)
    if not deduped:
        die("no cues extracted from vtt (unexpected format?)")

    out = [f"[{_fmt_ts(s)}] {t}" for s, t in deduped]
    dest = cache_dir(args.key) / "transcript.txt"
    dest.write_text("\n".join(out) + "\n", encoding="utf-8")
    log(f"[ok] {len(out)} cues -> {dest}")
    print(str(dest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
