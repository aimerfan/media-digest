"""Stage 2 — faster-whisper transcription into the unified transcript format.

Output matches clean_vtt.py ("[H:MM:SS] text" per line) so Gate A and later
stages are agnostic to whether the transcript came from subtitles or Whisper.

Defaults:
  - model        : small  (>= small recommended for accuracy on multilingual
                   / domain-heavy content; users can override)
  - device       : auto-detected by `common.detect_device()` — CUDA when
                   available, else CPU. Override with --device.
  - compute_type : paired with device (float16 / int8); override with
                   --compute-type.
  - language     : the Stage 0 confirmed code; pass "auto" for code-switching
                   content to let Whisper detect.
  - initial_prompt: optional domain hint, supplied by Stage 2's user-facing
                    AskUserQuestion (see SKILL.md / spec Stage 2).

Re-run: if cache/<key>/transcript.txt exists it is reused unless --force.

Usage:
    py scripts/transcribe.py <audio_path> <key> --lang <code|auto>
                             [--model small] [--device cuda|cpu]
                             [--compute-type ...] [--initial-prompt "..."]
                             [--force]
Prints the transcript path.
"""

from __future__ import annotations

import argparse
import sys

from common import cache_dir, detect_device, die, log


def _fmt_ts(total_seconds: float) -> str:
    total = int(total_seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 2 Whisper transcription")
    ap.add_argument("audio_path")
    ap.add_argument("key")
    ap.add_argument("--lang", required=True,
                    help="language code, or 'auto' for mixed/unknown")
    ap.add_argument("--model", default="small")
    ap.add_argument("--device", default=None,
                    help="cuda|cpu; auto-detected when omitted")
    ap.add_argument("--compute-type", default=None,
                    help="paired with device when omitted (float16 / int8)")
    ap.add_argument("--initial-prompt", default=None,
                    help="optional Whisper initial_prompt (domain hint)")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    dest = cache_dir(args.key) / "transcript.txt"
    if dest.exists() and not args.force:
        log(f"[cache] reusing {dest}")
        print(str(dest))
        return 0

    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        die(
            "faster-whisper not installed. Install with:\n"
            "  py -m pip install faster-whisper\n"
            f"(import error: {exc})",
            4,
        )

    # Resolve device/compute_type: explicit args win; otherwise auto-detect.
    if args.device and args.compute_type:
        device, compute_type = args.device, args.compute_type
    elif args.device or args.compute_type:
        # Partial override: detect the missing half from the detected pair.
        det_device, det_compute = detect_device()
        device = args.device or det_device
        compute_type = args.compute_type or det_compute
    else:
        device, compute_type = detect_device()

    language = None if args.lang.lower() == "auto" else args.lang
    log(f"[info] loading model={args.model} device={device} "
        f"compute={compute_type} (first run downloads the model)")
    model = WhisperModel(args.model, device=device, compute_type=compute_type)

    if args.initial_prompt:
        log(f"[info] initial_prompt: {args.initial_prompt!r}")
    log("[info] transcribing...")
    segments, info = model.transcribe(
        args.audio_path,
        language=language,
        vad_filter=True,
        initial_prompt=args.initial_prompt,
    )
    log(f"[info] detected language={info.language} "
        f"(p={info.language_probability:.2f})")

    lines: list[str] = []
    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue
        lines.append(f"[{_fmt_ts(seg.start)}] {text}")
        if len(lines) % 50 == 0:
            log(f"[info] {len(lines)} segments, t={_fmt_ts(seg.end)}")

    if not lines:
        die("Whisper produced no segments (silent / undecodable audio?)")

    dest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"[ok] {len(lines)} segments -> {dest}")
    print(str(dest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
