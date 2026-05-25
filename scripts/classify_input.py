"""Stage 0 — classify the user-supplied input and emit a one-line JSON.

Output (stdout):
    {"kind": "youtube|web|local_video|local_audio",
     "key": "...", "source": "...", "label": "..."}

Exit codes:
    0  ok
    1  usage / unclassifiable input
    2  playlist / channel URL (not a single video)
    3  restricted (currently only set by the YouTube path)
    4  ffprobe missing (local file classification needs ffmpeg)

Usage:
    py scripts/classify_input.py <input> [--name <override>]
"""

from __future__ import annotations

import argparse
import json
import sys

from common import PipelineError, classify_input, die


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 0 input classifier")
    ap.add_argument("input", help="URL or local file path")
    ap.add_argument("--name", default=None,
                    help="override the derived key (directory name)")
    args = ap.parse_args()

    try:
        info = classify_input(args.input, name_override=args.name)
    except PipelineError as exc:
        die(str(exc), exc.code)

    print(json.dumps(
        {
            "kind": info.kind,
            "key": info.key,
            "source": info.source,
            "label": info.label,
        },
        ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
