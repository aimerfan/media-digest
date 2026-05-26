# CONTRIBUTOR.md — 修改 skill 用的 dev 文檔

此檔給「想動手改 skill」的人讀。end-user 安裝請看 `SETUP.md`;設計理由
請看 `pipeline-spec.md`。

## Repo 結構

```
media-digest/                    # repo 即 skill,symlink/junction 掛到 CC skills 目錄
  SKILL.md                       # skill 執行契約(frontmatter + orchestration)
  pipeline-spec.md               # 設計理由 + 凍結決策 + open questions
  SETUP.md                       # end-user Windows 安裝指令
  README.md                      # GitHub 首頁
  CLAUDE.md                      # Claude 工作在本 repo 時 always-on
  CONTRIBUTOR.md                 # 本檔
  scripts/
    run.sh                       # venv launcher,所有 script 經此呼叫
    common.py                    # 共用 helper(路徑、device detect、classify)
    preflight.py                 # 依賴體檢
    classify_input.py            # Stage 0 輸入分類 CLI
    fetch_subs.py                # Stage 1 字幕
    fetch_audio.py               # Stage 2 音訊取得(URL or 本機 video 抽音)
    fetch_video.py               # Stage 3 影片下載(web 輸入)
    transcribe.py                # Stage 2 Whisper
    clean_vtt.py                 # 字幕清理
    sample_transcript.py         # 字幕品質判讀取樣
    keyframes.py                 # Stage 3 抽幀
  .venv/                         # 不入 git
  outputs/ cache/                # 不入 git(測試用)
```

## Dev 環境

安裝步驟與 end-user 相同,跑 `SETUP.md` 即可。注意:

- 修改 skill 時可直接拿 repo 當測試 CWD(`outputs/` `cache/` 已被
  `.gitignore` 涵蓋)
- `scripts/run.sh` 每次 fresh 鎖定 `.venv/Scripts/python.exe`,不需要
  activate venv
- 手動分件除錯時可在 PowerShell 內 `.\.venv\Scripts\Activate.ps1`,
  與 `run.sh` 互不干擾

## 測試流程

整條 pipeline 沒有自動化測試 framework;測試靠 manual smoke 跑。

### Per-script smoke

```powershell
bash scripts/run.sh preflight
bash scripts/run.sh classify_input "<URL or path>"
.venv\Scripts\python.exe -m py_compile scripts\*.py
```

### 端到端測試 backlog

以下 v1 整合測試尚未全跑過,新貢獻者改動 pipeline 行為前建議先補:

- web 輸入(YouTube)— CUDA 路徑(歷史 `tE8M3jpwOIk` 走字幕路徑驗過,
  Whisper 端到端未驗)
- 本機 video → ffmpeg 抽音 → Whisper → digest 全流程
- 本機 audio → Whisper(無 Stage 1/3)→ digest(force-low Gate A)—
  **2026-05-26 用 Iris 檔案驗過(medium model),其他 audio source 未驗**
- 非 YouTube web URL(yt-dlp 對非 YT 站的字幕 metadata 行為)
- 對話式安裝引導在新機器跑一輪
- Stage 5 round 3+(round 2 已驗,round 3+ 未驗)

建議測試順序(對風險最高的先打):
1. YouTube CUDA 路徑(走完 Gate A + Stage 3 ffmpeg + Stage 4 digest)
2. 本機 video(找一支 mp4)
3. 非 YouTube web URL
4. 對話式安裝引導(回頭驗在另一台機器)

## 修改規範

### 文檔同步約束

- 改 Stage 行為、metadata schema、AskUserQuestion 選項、Gate A 規則 →
  `SKILL.md` 與 `pipeline-spec.md` **兩檔都要動**
- 改 `scripts/*.py` CLI 參數 → `SKILL.md` 對應的 `bash scripts/run.sh ...`
  範例要對齊
- 改 `common.py` exit code → `SKILL.md` 的「Exit 2 → ...」分支要對齊
- 改安裝相關(新依賴、Phase 順序)→ `SETUP.md` 與 `pipeline-spec.md`
  「對話式安裝引導」段都要動

### Commit 規範

- commit message 與 code 註解用英文
- 多檔同步修改一次 commit(SKILL + spec mirror 不要拆兩個 commit)
- 不在 commit 內混入 cache / outputs / .venv 路徑變動(理論上 .gitignore
  擋掉,但偶爾會有人 force add,要警覺)

### Session 接續 protocol(取代舊 STATUS.md)

舊版以 `STATUS.md` 紀錄「最後做到哪」。改用以下 3 個 truth source:
- **git log** 看做過什麼(commit message 寫品質要拉滿)
- **`CLAUDE.md`「當前 landmines / 開放工作項」段** 紀錄未完成項與已知坑
- **下一步 / TODO** 直接寫進 issue(GitHub),不另外維護 doc

新一輪 session 開頭應該:
1. 跑 `git log --oneline -10` 看近期動向
2. 看 `CLAUDE.md` landmines 段是否仍適用
3. 若有未完成工作(整合測試 backlog 等),處理完一輪後**回頭更新
   `CLAUDE.md` landmines 段**

## 跨平台支援(待補)

`SETUP.md` 目前只列 Windows 指令。其他平台尚未實機驗證,以下為待補項:

- Phase 1:shell 偵測(bash / zsh)
- Phase 2:Python 安裝(brew / apt / dnf / pacman)
- Phase 3:uv 安裝(brew / curl 安裝腳本)
- Phase 4:venv 指令(基本相同,路徑為 `.venv/bin/`)
- Phase 5:ffmpeg(brew / apt / dnf)
- Phase 6:CUDA toolkit(Linux 走發行版 repo;macOS 無 CUDA,直接 CPU)
- Phase 7:`pip` / `uv pip` 指令(路徑為 `.venv/bin/python`)
- Phase 8:symlink(`ln -s` 取代 `mklink /J`)
- Phase 9:`bash scripts/run.sh preflight`(已跨平台,不變)

spec 與 `SKILL.md` 已以 OS-agnostic 詞彙撰寫,`SETUP.md` 的指令層保留
Windows-only。其他平台支援需求出現時再補。

## 已知坑與修正紀錄

- **CUDA 12.x not 13.x**:CTranslate2 4.x 截至 4.7.2 不支援 CUDA 13.x。
  Blackwell sm_120(compute capability 12.0)需 CUDA 12.8(12.6 太舊)。
  詳見 `SETUP.md` Phase 6
- **Windows cp950 主控台 + CJK print → UnicodeEncodeError**:已在
  `scripts/common.py` import 時把 stdout/stderr 重設 UTF-8,屬 root-cause 修法
- **preflight `_check_ytdlp` 用 `shutil.which` 找不到 venv 的 yt-dlp**:
  已改用 `sys.executable -m yt_dlp --version` 繞 PATH
- **`_sanitize_basename` 砍 CJK**(2026-05-26 修):原本 ASCII allow-list
  把中文檔名整段砍掉,key 變成 `Iris_-20260525-672f6072`(只剩 sha1 可
  辨識)。已改為 deny-list 保留 Unicode 字元

## 手動除錯技巧

skill runtime 走 `scripts/run.sh`,每次自行鎖 venv interpreter。手動分件
除錯時可 activate session:

```powershell
.\.venv\Scripts\Activate.ps1
python scripts\preflight.py
python scripts\fetch_subs.py "https://www.youtube.com/watch?v=tE8M3jpwOIk" --lang zh
```

activate 只影響當前 session,與 `run.sh` 互不干擾。關掉 session 即可
復原。

長時間轉錄背景跑時,進度走 stderr,`run.sh` 包了 `2>&1` 才能在 stdout 看到。
中途 sample 進度:讀 background task 的 output file(Bash tool 會給路徑)。
