"""Stage 3 — per-segment keyframe extraction driven by Gate A output.

Gate A JSON contract (produced by Claude in SKILL.md):

    {
      "segments": [
        {"start": <sec|"H:MM:SS">, "end": <sec|"H:MM:SS">,
         "level": "低|中|高|極高",
         "reference_points": [<ts>, ...]   # required for level 中
        }, ...
      ]
    }

Per-segment mode (matches the spec table):
    低  -> skip (text is self-sufficient)
    中  -> extract one frame at each reference_point (semantic, not scene)
    高  -> ffmpeg scene detection within the segment
    極高 -> fixed-interval dense sampling within the segment

A per-segment frame cap guards against runaway token cost on long
visual-heavy segments. Output frames land in cache/<id>/frames/ with a
frames/index.json mapping timestamp -> path for Stage 4 alignment.

Usage:
    py scripts/keyframes.py <video_path> <key> --gate-a <json>
        [--scdet 0.4] [--interval 5] [--refwin 0]
        [--max-frames 60]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from common import cache_dir, die, log

_LOW = {"低", "low"}
_MED = {"中", "medium", "med"}
_HIGH = {"高", "high"}
_CRIT = {"極高", "critical", "very high", "veryhigh"}

_PTS_RE = re.compile(r"pts_time:([0-9]+\.?[0-9]*)")


def _to_seconds(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if ":" in s:
        parts = [float(p) for p in s.split(":")]
        sec = 0.0
        for p in parts:
            sec = sec * 60 + p
        return sec
    return float(s)


def _fmt_ts(sec: float) -> str:
    total = int(sec)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}{m:02d}{s:02d}" if h else f"{m:02d}{s:02d}"


def _ffmpeg(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *cmd],
        check=False, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )


def _extract_point(video: str, t: float, dest: Path) -> bool:
    r = _ffmpeg(["-ss", f"{t:.3f}", "-i", video,
                 "-frames:v", "1", "-q:v", "3", str(dest)])
    return r.returncode == 0 and dest.exists()


def _extract_interval(video: str, start: float, end: float, interval: float,
                       tmp: Path) -> list[tuple[float, Path]]:
    r = _ffmpeg(["-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", video,
                 "-vf", f"fps=1/{interval}", "-vsync", "vfr",
                 "-q:v", "3", str(tmp / "f_%05d.jpg")])
    if r.returncode != 0:
        log(f"[warn] interval ffmpeg failed [{start:.0f}-{end:.0f}]: "
            f"{r.stderr.strip()[:200]}")
    out = []
    for i, f in enumerate(sorted(tmp.glob("f_*.jpg"))):
        out.append((start + i * interval, f))
    return out


def _extract_scene(video: str, start: float, end: float, thr: float,
                    tmp: Path) -> list[tuple[float, Path]]:
    meta = tmp / "meta.txt"
    r = _ffmpeg([
        "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", video, "-copyts",
        "-vf", f"select='gt(scene\\,{thr})',metadata=print:file={meta}",
        "-vsync", "vfr", "-q:v", "3", str(tmp / "f_%05d.jpg"),
    ])
    if r.returncode != 0:
        log(f"[warn] scene ffmpeg failed [{start:.0f}-{end:.0f}]: "
            f"{r.stderr.strip()[:200]}")
    times: list[float] = []
    if meta.exists():
        for ln in meta.read_text(errors="replace").splitlines():
            m = _PTS_RE.search(ln)
            if m:
                times.append(float(m.group(1)))
    files = sorted(tmp.glob("f_*.jpg"))
    out = []
    for i, f in enumerate(files):
        ts = times[i] if i < len(times) else start
        out.append((ts, f))
    return out


def _level_of(raw: str) -> str:
    r = (raw or "").strip().lower()
    if r in {x.lower() for x in _LOW}:
        return "low"
    if r in {x.lower() for x in _MED}:
        return "med"
    if r in {x.lower() for x in _HIGH}:
        return "high"
    if r in {x.lower() for x in _CRIT}:
        return "crit"
    log(f"[warn] unknown level '{raw}', treating as 中/med")
    return "med"


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 3 keyframe extraction")
    ap.add_argument("video_path")
    ap.add_argument("key")
    ap.add_argument("--gate-a", required=True)
    ap.add_argument("--scdet", type=float, default=0.4)
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--refwin", type=float, default=0.0,
                    help="seconds around each reference_point (0 = single)")
    ap.add_argument("--max-frames", type=int, default=60,
                    help="per-segment cap (runaway-cost guard)")
    args = ap.parse_args()

    if shutil.which("ffmpeg") is None:
        die("ffmpeg not found; needed for Stage 3. "
            "Install: winget install --id=Gyan.FFmpeg -e", 4)

    try:
        gate = json.loads(Path(args.gate_a).read_text(encoding="utf-8"))
        segments = gate["segments"]
    except (OSError, ValueError, KeyError) as exc:
        die(f"cannot read Gate A json ({args.gate_a}): {exc}")

    frames_dir = cache_dir(args.key) / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    index: list[dict] = []

    for si, seg in enumerate(segments):
        level = _level_of(seg.get("level", ""))
        if level == "low":
            continue
        start = _to_seconds(seg["start"])
        end = _to_seconds(seg["end"])

        produced: list[tuple[float, Path, str]] = []
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            if level == "med":
                pts = [_to_seconds(p) for p in seg.get("reference_points", [])]
                if not pts:
                    log(f"[warn] seg {si} is 中 but has no reference_points; "
                        f"skipping")
                for t in pts:
                    dst = tmp / f"p_{_fmt_ts(t)}.jpg"
                    if _extract_point(args.video_path, t, dst):
                        produced.append((t, dst, "ref_point"))
            elif level == "high":
                for ts, f in _extract_scene(
                    args.video_path, start, end, args.scdet, tmp
                ):
                    produced.append((ts, f, "scene"))
            else:  # crit
                for ts, f in _extract_interval(
                    args.video_path, start, end, args.interval, tmp
                ):
                    produced.append((ts, f, "interval"))

            if len(produced) > args.max_frames:
                log(f"[warn] seg {si} produced {len(produced)} frames; "
                    f"capping at {args.max_frames}")
                step = len(produced) / args.max_frames
                produced = [produced[int(i * step)]
                            for i in range(args.max_frames)]

            for ts, src, mode in produced:
                name = f"seg{si:02d}_{level}_{_fmt_ts(ts)}.jpg"
                final = frames_dir / name
                shutil.move(str(src), str(final))
                index.append({
                    "timestamp": round(ts, 2),
                    "path": str(final),
                    "segment_index": si,
                    "level": seg.get("level"),
                    "mode": mode,
                })

    index.sort(key=lambda e: e["timestamp"])
    index_path = frames_dir / "index.json"
    index_path.write_text(
        json.dumps({"frames": index}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log(f"[ok] {len(index)} frames -> {index_path}")
    print(str(index_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
