"""Stage 1 — subtitle fetch, input validation, and classification.

Given a single-video URL and the Stage 0 confirmed language, this:
  1. Validates the URL is a single, accessible video (rejects playlists,
     channels, age/members/region/deleted/live with explicit exit codes;
     never touches cookies per project decision).
  2. Classifies the available subtitles for the target language as:
        native_manual       uploader-provided subs in the target language
        native_auto         YouTube auto-generated subs in target language
        other_or_translated only foreign / auto-translated tracks exist
        none                no usable subtitle track
     Only native_* are downloaded for direct use. other_or_translated / none
     mean the orchestrator must escalate to Stage 2 (Whisper).
  3. Downloads the chosen track as .vtt into cache/<id>/ and emits a JSON
     manifest on stdout.

Re-run: if cache/<id>/manifest.json exists it is reused (cache hit) unless
--force, so a re-run skips re-downloading.

Usage:
    py scripts/fetch_subs.py <url> --lang <code> [--force]

Exit codes: 0 ok; 2 not a single video; 3 restricted/unavailable; 1 usage.
"""

from __future__ import annotations

import argparse
import json
import sys

from common import (
    EXIT_RESTRICTED,
    PipelineError,
    cache_dir,
    die,
    log,
    require_single_video,
    run,
)

# Substrings yt-dlp emits for the restrictions we explicitly do not support.
_RESTRICTION_MARKERS = (
    "Private video",
    "members-only",
    "This video is available to this channel's members",
    "Join this channel",
    "Sign in to confirm your age",
    "age-restricted",
    "confirm you're not a bot",
    "video is not available",
    "not available in your country",
    "blocked it in your country",
    "removed by the uploader",
    "account associated with this video has been terminated",
    "This live event will begin",
    "Premieres in",
)


def _lang_base(code: str | None) -> str:
    return (code or "").split("-")[0].lower()


def _match_lang_key(table: dict, target_base: str) -> str | None:
    """Return the subtitle key whose base language matches the target.

    Prefer an exact base match; tolerate region variants (en, en-US, en-GB)
    and yt-dlp's '<lang>-orig' original-track marker.
    """
    if not isinstance(table, dict):
        return None
    # Exact base or '<base>-orig' first, then any '<base>-*' variant.
    for key in table:
        if key.lower() == target_base or key.lower() == f"{target_base}-orig":
            return key
    for key in table:
        if _lang_base(key) == target_base:
            return key
    return None


def _probe_metadata(url: str) -> dict:
    """yt-dlp -J (no download). Map known restriction errors to exit 3."""
    try:
        raw = run(["yt-dlp", "-J", "--no-warnings", "--skip-download", url])
    except PipelineError as exc:
        msg = str(exc)
        for marker in _RESTRICTION_MARKERS:
            if marker.lower() in msg.lower():
                raise PipelineError(
                    f"Video is restricted/unavailable and cookies are not "
                    f"supported by design.\nyt-dlp said: {marker}",
                    EXIT_RESTRICTED,
                ) from exc
        # Unknown yt-dlp failure: surface verbatim, do not retry/bypass.
        raise
    try:
        info = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PipelineError(
            f"Could not parse yt-dlp metadata JSON: {exc}", EXIT_RESTRICTED
        ) from exc
    return info


def _reject_if_not_single_accessible(info: dict) -> None:
    if info.get("_type") == "playlist" or "entries" in info:
        raise PipelineError(
            "URL resolved to a playlist/multi-entry. Pass a single video.", 2
        )
    if info.get("live_status") == "is_live" or info.get("is_live"):
        raise PipelineError("Live streams are not supported.", EXIT_RESTRICTED)
    availability = info.get("availability")
    if availability in {
        "private", "premium_only", "subscriber_only",
        "needs_auth", "needs_payment",
    }:
        raise PipelineError(
            f"Video availability='{availability}'. Restricted videos are not "
            f"supported (no cookies by design).",
            EXIT_RESTRICTED,
        )
    if (info.get("age_limit") or 0) >= 18:
        raise PipelineError(
            "Video is age-restricted; downloading it needs login/cookies "
            "which are not supported by design.",
            EXIT_RESTRICTED,
        )


def _classify(info: dict, target_base: str) -> tuple[str, str | None, str]:
    """Return (classification, sub_table_kind, lang_key)."""
    subs = info.get("subtitles") or {}
    autos = info.get("automatic_captions") or {}
    video_lang = info.get("language")

    manual_key = _match_lang_key(subs, target_base)
    if manual_key:
        return "native_manual", "manual", manual_key

    auto_key = _match_lang_key(autos, target_base)
    if auto_key:
        # If the video's known audio language differs from the target, the
        # target-language automatic track is a machine translation -> unusable.
        if video_lang and _lang_base(video_lang) != target_base:
            return "other_or_translated", None, ""
        return "native_auto", "auto", auto_key

    return ("other_or_translated" if (subs or autos) else "none"), None, ""


def _download_track(url: str, video_id: str, kind: str, lang_key: str) -> str:
    cdir = cache_dir(video_id)
    out_tmpl = str(cdir / "%(id)s.%(ext)s")
    flag = "--write-subs" if kind == "manual" else "--write-auto-subs"
    run([
        "yt-dlp", "--no-warnings", "--skip-download",
        flag, "--sub-langs", lang_key,
        "--sub-format", "vtt", "--convert-subs", "vtt",
        "-o", out_tmpl, url,
    ])
    vtts = sorted(cdir.glob(f"{video_id}*.vtt"))
    if not vtts:
        raise PipelineError(
            "yt-dlp reported success but no .vtt was written "
            f"(lang={lang_key}).", EXIT_RESTRICTED
        )
    return str(vtts[0])


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 1 subtitle fetch")
    ap.add_argument("url")
    ap.add_argument("--lang", required=True,
                    help="Stage 0 confirmed language code, e.g. en / zh")
    ap.add_argument("--force", action="store_true",
                    help="ignore cached manifest and refetch")
    args = ap.parse_args()

    try:
        video_id = require_single_video(args.url)
    except PipelineError as exc:
        die(str(exc), exc.code)

    cdir = cache_dir(video_id)
    manifest_path = cdir / "manifest.json"
    if manifest_path.exists() and not args.force:
        log(f"[cache] reusing {manifest_path}")
        print(manifest_path.read_text(encoding="utf-8"))
        return 0

    target_base = _lang_base(args.lang)
    try:
        info = _probe_metadata(args.url)
        _reject_if_not_single_accessible(info)
        classification, kind, lang_key = _classify(info, target_base)

        sub_path = None
        if kind in {"manual", "auto"}:
            sub_path = _download_track(args.url, video_id, kind, lang_key)
    except PipelineError as exc:
        die(str(exc), exc.code)

    manifest = {
        "video_id": video_id,
        "title": info.get("title"),
        "duration": info.get("duration"),
        "uploader": info.get("uploader") or info.get("channel"),
        "video_language": info.get("language"),
        "target_language": args.lang,
        "classification": classification,
        "sub_kind": kind,
        "sub_lang_key": lang_key or None,
        "sub_path": sub_path,
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    log(f"[ok] classification={classification} -> {manifest_path}")
    print(json.dumps(manifest, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
