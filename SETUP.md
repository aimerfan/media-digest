# SETUP — 安裝指引(Windows)

本文件是 spec「對話式安裝引導」的書面對照與離線 fallback。實際安裝流程
預期由 Claude 對話引導跑;此處列 Windows 平台的具體指令、known-good 版本、
與已知坑。

跨平台(macOS / Linux)指令待補,見尾段「跨平台支援」。

## 觸發引導

兩種入口(見 spec「對話式安裝引導」):

- 被動:`/media-digest <input>` 時 preflight 偵測到關鍵缺項,Claude 提議切引導
- 主動:`/media-digest install`(或同義 sub-command)直接進引導

引導以 phase 為單位,每個 phase 開頭 detect → 滿足 skip、不滿足互動。
全程 idempotent,可重跑當修復。

## Phase 對照(Windows 指令)

### 1. OS / shell 確認

預期 Windows + PowerShell(主)或 Git Bash(`run.sh` 經由此跑)。
Claude 可從環境變數判斷;若不確定直接問使用者。

### 2. Python 3.12+

detect:

```powershell
py --version
```

不滿足:

```powershell
winget install --id=Python.Python.3.12 -e
```

(或從 python.org 下載 installer。安裝完重開 shell。)

known-good 3.12.10;3.13.13 實測全套通(2026-05-26,Win11 + uv 路徑)。
若 detect 到 3.13.x 可直接沿用,不必降版。

### 3. Python manager 二選一

引導期以 AskUserQuestion 問使用者「uv 還是 pip / venv?」。

**pip / venv 路徑**:無需額外安裝,Python 內建。

**uv 路徑**:uv 本身需先裝:

```powershell
winget install --id=astral-sh.uv -e
```

(或 `pipx install uv`;若無 pipx 可 `py -m pip install --user pipx` 先裝。)

### 4. 建立 venv + 寫 manager marker

`.venv` 永遠落在 repo 根。同時寫 `.venv/.manager` 純文字檔記錄此次選擇,
後續安裝 / 更新 / 修復沿用。

**pip 路徑**:

```powershell
py -m venv .venv
'pip' | Set-Content -Path .venv\.manager -NoNewline
```

**uv 路徑**:

```powershell
uv venv .venv
'uv' | Set-Content -Path .venv\.manager -NoNewline
```

衝突處理:若 `.venv/` 已存在且既有 `.manager` 與本次選擇不同,引導必須
顯式詢問是否砍掉重建,不靜默覆蓋。

### 5. ffmpeg(含 ffprobe)

detect:

```powershell
ffmpeg -version
ffprobe -version
```

不滿足:

```powershell
winget install --id=Gyan.FFmpeg -e
```

裝完重開 shell 讓 PATH 生效。ffprobe 隨 ffmpeg 一起來,不需單獨裝。

### 6. GPU 路徑 opt-in

僅當機器有 NVIDIA GPU 才進入此 phase。

detect:

```powershell
nvidia-smi
```

有輸出 → AskUserQuestion 問「要走 GPU(CUDA)路徑嗎?」。

**已知坑(必須在引導對話中顯式警示)**:

- **CTranslate2 4.x 只支援 CUDA 12.x**(截至 4.7.2)。NVIDIA 下載頁
  預設給最新版(目前 13.x),需手動切到 **12.6 或 12.8**。CUDA 13 支援的
  issue 開了但未實作,裝錯會在 transcribe 時撞牆
- **Custom 安裝只勾 CUDA > Runtime + Development**。Nsight Compute /
  Nsight Systems / Nsight VSE / Visual Studio Integration / Documentation
  全不需要
- **不勾 Driver components**。driver 通常已是新版,讓 installer 降版會出問題
- `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` 由 Phase 7 顯式 pip 裝(不依賴
  faster-whisper 自動拉),但仍需本 phase 的 CUDA 12.x toolkit 提供 runtime
- **Blackwell sm_120(compute capability 12.0)實測**:RTX PRO 500 Blackwell
  Laptop + CUDA 12.8.61 + CT2 4.7.2 + faster-whisper 1.2.1 + small/medium
  model 均可跑(2026-05-26),wheel 內含可用 PTX 或 sm_120 kernel,無
  JIT 警告。其他 Blackwell 卡未測但預期同樣可行

選擇不走 GPU(或無 NVIDIA)→ 直接 CPU(int8),跳過 CUDA 互動。

### 7. Python 套件

一次裝 yt-dlp、faster-whisper(後者帶 ctranslate2),GPU 路徑加裝
cuBLAS / cuDNN wheel(faster-whisper 是否自動拉視 wheel 與 resolver
而定,顯式列出比較穩)。

**pip 路徑(GPU)**:

```powershell
.venv\Scripts\python.exe -m pip install -U yt-dlp faster-whisper nvidia-cublas-cu12 nvidia-cudnn-cu12
```

**uv 路徑(GPU)**:

```powershell
uv pip install --python .venv\Scripts\python.exe -U yt-dlp faster-whisper nvidia-cublas-cu12 nvidia-cudnn-cu12
```

**CPU-only 路徑**:後兩個 nvidia-* 不裝,只跑 `yt-dlp faster-whisper`。

(`uv pip install` 預設用 active venv;明確指定 `--python` 避免歧義。)

驗證:

```powershell
.venv\Scripts\python.exe -m yt_dlp --version
.venv\Scripts\python.exe -c "import faster_whisper; print(faster_whisper.__version__)"
```

### 8. 掛載為 skill

Windows junction 不需管理員權限:

```powershell
mklink /J $env:USERPROFILE\.claude\skills\media-digest D:\repo\media-digest
```

(repo 實際路徑依使用者環境替換。)

驗證:

```powershell
ls $env:USERPROFILE\.claude\skills\media-digest
```

應列出 repo 內容。

### 9. 驗證

```bash
bash scripts/run.sh preflight
```

期望全綠,並顯示 `[info] cuda: ... ` 一行(走 GPU 應為 1 device 以上)。
若有缺,回到對應 phase 修補,不結束引導。

## 第一次跑 Whisper

Whisper model 在第一次正式轉錄時自動下載(`small` 約數百 MB),落
HuggingFace 預設 cache 目錄;跨 skill 共用,junction 不會帶走,屬正常。
此下載**不在安裝引導期發生**,引導結束時 Claude 應提醒「第一次 Stage 2
觸發會多花幾分鐘下載 model」。

要換模型大小:transcribe.py 加 `--model medium` 等。

## known-good 版本表

| 元件 | 版本 |
|------|------|
| Python | 3.12.10(known-good)/ 3.13.13(verified 2026-05-26) |
| yt-dlp | 2026.03.17 |
| ffmpeg | 8.1.1 (Gyan build) |
| faster-whisper | 1.2.1 |
| ctranslate2 | 4.7.2 |
| nvidia-cublas-cu12 | 12.9.2.10(GPU 路徑;pip 顯式裝) |
| nvidia-cudnn-cu12 | 9.22.0.52(GPU 路徑;pip 顯式裝) |
| whisper model | small(default)/ medium(實測通過) |
| CUDA toolkit | 12.6 或 12.8(不裝 13.x);Blackwell sm_120 需 12.8 |
| GPU 實測 | RTX PRO 500 Blackwell Laptop(sm_120)+ CUDA 12.8.61 通過 |

## 運維事實

- yt-dlp 是唯一「latest 才有用」的依賴。YouTube 後端常變,過期會抓不到
- 更新方式(看 `.venv/.manager`):
  - pip:`.venv\Scripts\python.exe -m pip install -U yt-dlp`
  - uv :`uv pip install --python .venv\Scripts\python.exe -U yt-dlp`
- preflight 把版本過舊當 warning,引導可順勢提示更新

## 已知坑與修正紀錄

- **CUDA 12.x not 13.x**:見上方 GPU phase
- **Windows cp950 主控台 + CJK print → UnicodeEncodeError**:已在
  `scripts/common.py` import 時把 stdout/stderr 重設 UTF-8,屬 root-cause 修法
- **preflight `_check_ytdlp` 用 `shutil.which` 找不到 venv 的 yt-dlp**:
  已改用 `sys.executable -m yt_dlp --version` 繞 PATH

## 手動除錯

skill runtime 走 `scripts/run.sh`,每次自行鎖 venv interpreter,不依賴 activate。
但手動分件除錯時可以 activate 該 PowerShell session:

```powershell
.\.venv\Scripts\Activate.ps1
python scripts\preflight.py
python scripts\fetch_subs.py "https://www.youtube.com/watch?v=tE8M3jpwOIk" --lang zh
```

activate 只影響當前 session,與 `run.sh` 互不干擾。關掉 session 即可。

## 跨平台支援(待補)

下列 phase 在 macOS / Linux 的對應指令尚未撰寫,待實際在其他平台上跑時
補入:

- Phase 1:shell 偵測(bash / zsh)
- Phase 2:Python 安裝(brew / apt / dnf / pacman)
- Phase 3:uv 安裝(brew / curl 安裝腳本)
- Phase 4:venv 指令(基本相同,路徑為 `.venv/bin/`)
- Phase 5:ffmpeg(brew / apt / dnf)
- Phase 6:CUDA toolkit(Linux 走發行版 repo;macOS 無 CUDA,直接 CPU)
- Phase 7:`pip` / `uv pip` 指令(路徑為 `.venv/bin/python`)
- Phase 8:symlink(`ln -s` 取代 `mklink /J`)
- Phase 9:`bash scripts/run.sh preflight`(已跨平台,不變)

現階段 spec 與 SKILL.md 已以 OS-agnostic 詞彙撰寫,SETUP.md 的指令層
保留 Windows-only。其他平台支援需求出現時再補。
