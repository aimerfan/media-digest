# STATUS — 接續用工作狀態

最後更新:2026-05-26。本檔為單一真實狀態;矛盾處以最新結論為準。

## 這是什麼

任意媒體分析 pipeline(網路 URL / 本機 video / 本機 audio),封裝為 Claude
Code skill(repo 即 skill)。

- 設計與凍結決策:`pipeline-spec.md`
- 編排:`SKILL.md`
- 安裝:對話引導為主入口,`SETUP.md` 為 Windows 指令對照與離線 fallback
- 此 repo 非 git,狀態僅靠本檔 + spec 保存

## v1 主要設計(此版凍結)

- **輸入**:單支 URL 或單檔。Stage 0 分類為 youtube / web / local_video /
  local_audio,key 各自推導(YouTube video_id、URL sha1[:8]、檔名+路徑 sha1[:8])
- **路徑契約**:scripts 解析 `outputs/<key>/`、`cache/<key>/` 為 *CWD-relative*,
  skill 本體保持 read-only
- **GPU/CPU**:`common.detect_device()` 跑時偵測 CUDA;有則 cuda/float16,
  無則 cpu/int8。`transcribe.py --device` 可覆寫
- **Domain hint**:Stage 2 轉錄前 Claude 必經 AskUserQuestion,選項由
  輸入線索動態提案,「不知道 / 不確定」永遠存在
- **Stage 5 後續輪次**:第二輪 Claude 在條件符合(走 Whisper + unknown)時
  主動詢問;第三輪及之後僅使用者主動要求才進行,輪次無上限
- **本機 audio + Gate A**:Gate A 入口告知 input_kind,`local_audio` 強制全低,
  Stage 3 跳過
- **安裝**:Claude 對話引導為主,phase-based、detection-first、idempotent;
  唯一持久化的使用者選擇是 `.venv/.manager`(`uv` 或 `pip`)

## 架構決定:venv + run.sh wrapper(維持)

依賴一律裝進 skill 目錄根 `.venv`,不污染 system env。skill runtime 不依賴
activate(Bash tool 跨呼叫不保留 shell state),改由 `scripts/run.sh`
每次自行重建環境:鎖定 venv interpreter、把 venv 前置進 PATH。

- `SKILL.md` 所有腳本呼叫為 `bash scripts/run.sh <name> [args]`
- 5 依賴腳本(common/fetch_subs/fetch_audio/fetch_video/preflight)
  繼承此架構,加新腳本(classify_input)同樣可走

## 已完成(此 session)

1. **spec 大改 v1 凍結**:範圍從 YouTube-only 擴至任意媒體;新增 Skill 邊界
   與路徑契約、輸入分類器、GPU/CPU 偵測、Domain hint 詢問、後續輪次最佳化、
   對話式安裝引導;移除所有特定領域 / 環境假設
2. **SETUP.md 重寫**:對話引導的 Windows 指令對照;9 phase 各列 uv 與 pip
   兩條;CUDA 12.x 坑顯式;跨平台支援標記為待補
3. **`scripts/common.py` 重寫**:
   - `cache_dir` / `outputs_dir` 改為 CWD-relative
   - 新增 `detect_device()` 回傳 (device, compute_type)
   - 新增 `classify_input()`、`InputInfo`、`_sha1_short`、`_sanitize_basename`、
     `_ffprobe_streams`
   - 保留 `classify_url` / `require_single_video` 供 fetch_subs 等
     YouTube-only path 沿用
4. **`scripts/preflight.py`**:加 `_check_cuda()` info-level 回報
5. **`scripts/transcribe.py`**:
   - device/compute_type default 改為「未指定走 detect_device()」
   - 新增 `--initial-prompt` 參數,傳給 Whisper
   - 位置參數 `video_id` → `key`
6. **`scripts/fetch_audio.py`** 重寫:首參數為 URL → yt-dlp;為本機檔 →
   ffmpeg 抽音(AAC m4a)。本機 audio 不該走此 script(orchestrator 直接用)
7. **`scripts/fetch_video.py`**:位置參數 `video_id` → `key`;docstring 註明
   本機 video 不走此 script
8. **`scripts/clean_vtt.py`、`keyframes.py`**:位置參數 `video_id` → `key`
9. **`scripts/classify_input.py`** 新增:Stage 0 CLI,印一行 JSON
10. **`SKILL.md` 重寫**:Stage 0 加分類與 install-guide 分支;Stage 1 加
    web-only 限定;Stage 2 加音訊取得分支與 Domain hint AskUserQuestion;
    Gate A 加 input_kind awareness;Stage 3 加跳過條件;Stage 4 metadata
    schema 更新;Stage 5 round 2 vs round 3+ 行為分流

## smoke test 通過

- 全 scripts `py_compile` 過
- `preflight`:全綠,CUDA 1 device 偵測正確,defaults cuda/float16
- `classify_input`:YouTube watch / playlist / 其他 web URL / 本機 audio
  四路徑分類正確,exit code 正確
- `transcribe.py --help`:新參數齊
- `common.detect_device()`:在此機回 `('cuda', 'float16')`
- `common.classify_input()`:Python 直呼測試,YouTube id、web sha1、playlist
  reject、本機 audio 偵測 all pass

## 尚未做(整合測試,顯式延後)

- 整條 Whisper(CUDA 路徑)端到端跑一支
- 本機 video 抽音 → Whisper → 全流程
- 本機 audio → Whisper(無 Stage 1/3)→ digest(force-low Gate A)
- 非 YouTube web URL 端到端(yt-dlp 對非 YT 站的字幕 metadata 行為)
- 對話式安裝引導實機跑一輪(新機器情境)
- Stage 5 round 2 / round 3+ 流程實機跑

## 暫停點 / 下一步

v1 整體骨架到位,等使用者觸發整合測試。建議測試順序(對風險最高的先打):

1. YouTube CUDA 路徑(舊機器已有 tE8M3jpwOIk 字幕;先以此片走完 Gate A 修正版
   + Stage 3 ffmpeg + Stage 4 digest 重整)
2. 本機 audio(找一支 mp3 / m4a → 強制全低 Gate A → digest)
3. 本機 video(找一支 mp4 → ffmpeg 抽音 → Whisper → 全流程)
4. 對話式安裝引導(回頭驗在另一台機器)

## 凍結 runtime 預設

whisper `small`、device/compute auto-detect(此機 cuda/float16)、scdet `0.4`、
interval `5s`、refwin `0`、每段幀上限 `60`。

known-good:Python 3.12.10、yt-dlp 2026.03.17、ffmpeg 8.1.1、
faster-whisper 1.2.1、ctranslate2 4.7.2、CUDA 12.x toolkit。

## 備註

- 上一個 session 的「outputs/tE8M3jpwOIk/ 中 digest.md 與 gate-a.json 不一致」
  問題尚未處理。v1 整合測試的第一步即用此片驗 Stage 3 + Stage 4 重整,
  屆時會自然覆寫
- memory 仍依使用者要求保持精簡;只記人類偏好 / 重要設定,不記專案進度
