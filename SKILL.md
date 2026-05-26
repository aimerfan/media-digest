---
name: media-digest
description: Turn a single media input (YouTube URL, other web URL, local video, or local audio file) into a structured Markdown digest via a conditional subtitle / Whisper / keyframe pipeline. Explicit invocation only — the user runs /media-digest <input>.
disable-model-invocation: true
allowed-tools: Bash, Read, Write, AskUserQuestion
---

# media-digest

Conditional pipeline: classify input → (subtitles when available) → (Whisper
fallback) → Gate A visual-importance judging → (keyframes only where warranted)
→ free-form Markdown digest → (round-2 optimisation when warranted). Design
rationale and frozen decisions live in `pipeline-spec.md`;
this file is the executable orchestration.

The mechanical steps are Python scripts under `scripts/`. The judgement steps
(subtitle quality, domain hint, Gate A segmentation, prompt synthesis) are
done by you, here. Always invoke scripts through the launcher:

```
bash scripts/run.sh <name> [args...]
```

`run.sh` selects the skill's venv interpreter and puts the venv on PATH, rebuilt
from its own location each call — no activation, no persisted shell state.

**Path contract**: scripts resolve `outputs/<key>/` and `cache/<key>/` relative
to the *invocation CWD*, NOT the skill directory. Run the skill from the
project / scratch directory you want artifacts to land in. `<key>` is derived
in Stage 0.

Input: the user-supplied source is `$ARGUMENTS` (single URL or single file path).

## Stage 0 — preflight + input classification + language

### 0.1 preflight

Run `bash scripts/run.sh preflight`.

- exit 0 → continue.
- non-zero → AskUserQuestion: "進入安裝引導 / 自行處理(STOP)"。
  - 進入引導 → switch into conversational install guide. The phase protocol
    lives in `pipeline-spec.md`「對話式安裝引導」; the
    Windows commands for each phase live in `SETUP.md`. Re-run preflight at
    the end of every fixed phase until it is green, then continue.
  - 自行處理 → show preflight output verbatim and STOP. Do not silently
    work around a missing dependency.

### 0.2 input classification

Run `bash scripts/run.sh classify_input "$ARGUMENTS"` (probes ffprobe for
local files, classifies URLs). It prints a one-line JSON:

```json
{"kind": "youtube|web|local_video|local_audio", "key": "...", "source": "...", "label": "..."}
```

- Exit 2 (playlist/channel) or non-zero → show the message verbatim and STOP.
- Save `KIND`, `KEY`, `SOURCE` for the rest of the pipeline.

### 0.3 language

AskUserQuestion: confirm the input's primary spoken language (no default).
Options: English / 中文(含夾雜英文名詞) / 英中長段交替 / other.
Map to `LANG`: English→`en`, 中文(含夾雜英文名詞)→`zh`,
英中長段交替→`auto`, other→ask for the code.

Distinction: `zh` decodes the whole audio in Chinese mode and handles inline
English proper nouns / acronyms fine. `auto` is for content with substantial
runs in each language (e.g. an English presentation followed by a Chinese
QA) where per-window language detection actually helps; for majority-Chinese
content with sprinkled English terms, `auto` adds mis-detection risk without
upside.

## Stage 1 — subtitles (web inputs only)

If `KIND` is `local_video` or `local_audio`: skip Stage 1 entirely, go to Stage 2.

Otherwise run `bash scripts/run.sh fetch_subs "$SOURCE" --lang LANG`.

- Exit 2 (playlist/channel) or 3 (restricted/unavailable/live/age/members):
  report the script's message verbatim and STOP. No cookies, no bypass.
- On success parse the JSON manifest. Branch on `classification`:
  - `native_manual` → clean it: `bash scripts/run.sh clean_vtt "<sub_path>"
    "$KEY"`. Transcript source = `subtitles`. Go to Gate A.
  - `native_auto` → run the quality gate (below).
  - `other_or_translated` / `none` → go to Stage 2.

Non-YouTube web URLs often have no usable subtitle metadata; fetch_subs will
typically return `none` or `other_or_translated` and the pipeline drops to
Stage 2. That is the expected path, not an error.

### Auto-subtitle quality gate (judgement)

1. `bash scripts/run.sh clean_vtt "<sub_path>" "$KEY"` then
   `bash scripts/run.sh sample_transcript cache/$KEY/transcript.txt <duration>`.
2. Read ONLY the printed head/middle/tail samples. Judge whether the
   terminology that matters for this input is recognised well enough to
   analyse on (garbled proper nouns / nonsense for clearly-spoken text = bad).
3. Reliable → transcript source = `subtitles`, go to Gate A.
   Unreliable → record the verdict + reason, go to Stage 2.

## Stage 2 — Whisper (when reached)

Entry conditions: Stage 1 declared subtitles unusable, OR input is
`local_audio`, OR input is `local_video`.

### 2.1 audio acquisition

Decide by `KIND`:

- `youtube` / `web` → `bash scripts/run.sh fetch_audio "$SOURCE" "$KEY"`
- `local_video`   → `bash scripts/run.sh fetch_audio "$SOURCE" "$KEY"`
  (fetch_audio detects the local path and extracts audio via ffmpeg to
  `cache/$KEY/audio.m4a`)
- `local_audio`   → use `$SOURCE` directly; do NOT call fetch_audio.

Call the resulting audio path `AUDIO_PATH`.

### 2.2 domain hint (REQUIRED before transcribe)

Whisper `initial_prompt` materially affects proper-noun and terminology
recognition. Before transcribing, ask the user with AskUserQuestion.

- Propose 2–3 options dynamically from whatever you can see about the input
  (URL host / title / filename / anything the user has said).
- Always include "Other" (free-text for custom keywords).
- Always include "**不知道 / 不確定**" as a distinct option.

**Confidence guardrail**: when your only clues are surface signals (a path
fragment, a filename token, a domain name) and you cannot cite an
unambiguous mapping from clue → domain, prefer "不知道 / 不確定" over your
own proposals. A confidently-wrong `initial_prompt` biases Whisper toward
the wrong vocabulary and degrades the transcript more than no prompt at all
(empty prompt is neutral; wrong prompt is actively misleading). Reserve
proposed options for cases where the clue is strong and unambiguous (e.g.
URL host is a well-known publication, filename contains a recognised
product / project name). If unsure between "propose anyway" and "let user
decide", lean to the latter — Stage 5 round 2 exists precisely to recover
from the unknown path.

Branch on the answer:

- A proposed option → use a brief Claude-composed prompt of that domain's
  common terminology as `INITIAL_PROMPT`.
- Other (free text) → use the user's text directly as `INITIAL_PROMPT`.
- 不知道 / 不確定 → leave `INITIAL_PROMPT` empty (do NOT pass `--initial-prompt`),
  and remember `DOMAIN_HINT = unknown`. This triggers Stage 5 round 2 later.

Selecting "不知道 / 不確定" is not an error. It is a normal path.

### 2.3 transcribe

```
bash scripts/run.sh transcribe "$AUDIO_PATH" "$KEY" --lang LANG \
    [--initial-prompt "$INITIAL_PROMPT"]
```

Device / compute_type are auto-detected (CUDA if available, else CPU). To
force, pass `--device cpu` or `--device cuda --compute-type float16`.

Model size defaults to `small`. Override with `--model medium` or
`--model large-v3` when the content has heavy code-switching, dense
proper nouns, or noisy audio. Rough VRAM costs at `float16`:
small ~0.8GB / medium ~2GB / large-v3 ~3GB plus activations. Record the
chosen value in `metadata.json` `model` field.

Transcript source = `whisper`. The transcript lands at
`cache/$KEY/transcript.txt`, format-compatible with the subtitle path.

## Gate A — visual-importance grading (judgement)

Read the full `cache/$KEY/transcript.txt`. This is a *blind* judgement: you
grade from the transcript alone and never see the actual frames here. You are
not deciding what the digest shows — you are deciding what to make *available*.
Stage 4, with the extracted frame in hand, is the real filter: a frame that
turns out to be a talking head simply is not embedded. Extracting ≠ embedding.
A wrongly-extracted 中 frame costs one frame, filtered later; failing to
extract a frame that carried the argument is permanent and unrecoverable.

**Input-kind awareness**:

- `local_audio` → write a single segment covering `0:00` to the input
  duration with `level: 低`. No further judgement. (Reason: no video source
  exists; non-low grades cannot be acted on.)
- All other kinds → grade segments as below.

Segment the input into contiguous, non-overlapping ranges covering the whole
duration; grade each:

| level | meaning | Stage 3 effect |
|---|---|---|
| 低 | the words alone fully carry the point | no frames |
| 中 | specific moments whose argument a visual would naturally carry | frames only at those moments |
| 高 | the screen is the continuous subject (demo / walkthrough) | scene detection over the segment |
| 極高 | dense rapid screen work, scene detection insufficient | dense interval sampling |

Tie-break, by boundary (asymmetric on purpose):

- **低 vs 中 — bias to 中.** If a passage's *argument type* is one a visual
  naturally carries — a trend over time, a cross-period comparison, a data
  structure/table, a spatial relationship, a chart's shape, an on-screen
  operation — mark it 中 *even if the transcript cannot tell you whether a
  graphic is actually on screen*. Key the decision on argument type (knowable
  from the transcript), never on graphic presence (unknowable when blind).
  The extracted frame reveals whether a visual exists; Stage 4 filters it.
- **中 vs 高/極高 — do NOT escalate under uncertainty.** 高/極高 sample many
  frames and cost real tokens and time. Use them only with positive
  transcript evidence that the screen is the *continuous* subject. When
  unsure between 中 and 高, stay 中 and add more `reference_points`.

Anti-inflation: a number or fact merely being *spoken* is NOT grounds for 中
— most spoken statistics are 低. 中 requires that a visual would add a trend
/ relationship / structure the sentence itself cannot convey.

Write `outputs/$KEY/gate-a.json` exactly as:

```json
{
  "segments": [
    {"start": "M:SS", "end": "M:SS", "level": "低|中|高|極高",
     "reference_points": ["M:SS", "..."]}
  ]
}
```

`reference_points` is REQUIRED for every `中` segment and omitted otherwise.
Segments must cover the whole input.

## Stage 3 — keyframes (conditional)

Skip Stage 3 entirely if **either**:

- every segment is 低, OR
- `KIND` is `local_audio` (no video source)

Otherwise:

1. Acquire the video:
   - `youtube` / `web` → `bash scripts/run.sh fetch_video "$SOURCE" "$KEY"`
   - `local_video`   → use `$SOURCE` directly as `VIDEO_PATH`, no fetch.
2. `bash scripts/run.sh keyframes "$VIDEO_PATH" "$KEY"
    --gate-a outputs/$KEY/gate-a.json`
3. Read `cache/$KEY/frames/index.json` (timestamp → path).

## Stage 4 — digest

1. Write `outputs/$KEY/digest.md`. Format is intentionally NOT fixed —
   produce whatever structure best serves this input (summary, key points,
   steps, gotchas, citations to timestamps), using the transcript and, when
   available, the keyframes aligned by timestamp to the narration.
2. For every frame you actually embed: copy it from its `cache/` path into
   `outputs/$KEY/img/` and reference the copy with a relative path
   (`img/<name>.jpg`). Never reference a `cache/` path — cache is
   user-purgeable; outputs must stay self-contained.
3. Write `outputs/$KEY/metadata.json`:
   ```json
   {"key": "...", "input_kind": "youtube|web|local_video|local_audio",
    "source": "<url or original file path>",
    "title": "...", "duration": 0,
    "classification": "native_manual|native_auto|other_or_translated|none|n/a",
    "transcript_source": "subtitles|whisper",
    "quality_verdict": "reliable|unreliable|n/a",
    "device_used": "cuda:float16|cpu:int8|n/a",
    "model": "small|medium|large-v3|...|n/a",
    "domain_hint": "<text used as initial_prompt>|unknown|n/a",
    "round": 1,
    "gate_a_levels": {"低": 0, "中": 0, "高": 0, "極高": 0},
    "stage3_run": true}
   ```
4. Tell the user the digest path and a one-line summary of what the
   pipeline did (transcript source, whether keyframes ran, any notable
   judgement calls, the resolved device).
5. **Transcript-quality post-check** (Whisper path only). Having just used
   the transcript to write the digest, you have first-hand evidence of how
   it reads. Decide `WHISPER_QUALITY_POSTCHECK ∈ {clean, degraded}`:
   - **degraded** when you saw pervasive mis-recognition of what should be
     proper nouns / technical terms / acronyms — e.g. the same English term
     rendered three different garbled ways, or a sentence whose meaning only
     became clear after you mentally substituted a corrected word. The bar
     is *pervasive*, not "I spotted one typo".
   - **clean** otherwise. A few isolated errors in an otherwise readable
     transcript stay `clean`.
   This verdict feeds the Stage 5 trigger; record it inline in the user
   summary when `degraded` so the user knows why round 2 is being offered.

## Stage 5 — round-2 optimisation (conditional, you ask)

**Trigger this round if both base conditions hold AND at least one quality
signal fires**:

Base conditions (both required):

- `transcript_source = whisper` (subtitles path is already authoritative
  for terminology)
- Stage 4 first round just completed

Quality signals (any one is enough):

- `domain_hint = unknown` — user picked "不知道 / 不確定" in Stage 2.2, so
  Whisper had no terminology prior. Round 2 is the recovery path.
- `WHISPER_QUALITY_POSTCHECK = degraded` — Stage 4 step 5 saw pervasive
  mis-recognition during digest writing, even though a `domain_hint` was
  given. The hint may have been off-target (wrong domain) or too narrow;
  round 2 is the chance to redirect it.

If neither signal fires the pipeline ends at Stage 4. The user can still
invoke round N manually (see below).

If all hold:

1. Read `cache/$KEY/transcript.txt` and `outputs/$KEY/digest.md`. Extract
   high-frequency proper nouns, likely misrecognitions, and domain signals
   visible in the first-round output. Synthesise a candidate `INITIAL_PROMPT`.
2. AskUserQuestion, presenting the candidate prompt verbatim:
   - 採用此候選做第二輪
   - 修改候選(Other → user edits)
   - 不做第二輪(維持首輪輸出)
3. If adopted / edited:
   - `bash scripts/run.sh transcribe "$AUDIO_PATH" "$KEY" --lang LANG \
      --initial-prompt "<adopted text>" --force`
   - Re-run Gate A, Stage 3 (if triggered), Stage 4. Overwrite digest /
     metadata. Set `round: 2`, `domain_hint: <adopted text>`.
4. Declined → keep the first-round output; pipeline ends.

**Do NOT prompt for round 3 or beyond.** Subsequent rounds happen only if the
user explicitly asks ("再做一輪", "用 XX 關鍵字再跑一次"). When they do, run the
same flow with `round: N` set accordingly; no upper limit on rounds.

## Failure policy

Every stage fails loudly with an actionable message. Never silently
fall back, never bypass restrictions, never invent content not supported
by transcript or frames. The sole permitted "fallback" is CUDA → CPU device
selection, which is logged in metadata and surfaced in preflight output;
this is a known second-best run path, not an error.
