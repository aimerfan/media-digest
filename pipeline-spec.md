# Media Digest Pipeline — Spec

## 目標

建立一條在 Claude Code 上可重複使用的 pipeline,將任意網路視訊 URL 或本機
視訊 / 音訊檔案,轉換為 Claude 可分析的素材,輸出結構化 Markdown 摘要。

## 執行環境

- Claude Code 編排
- 工具:yt-dlp / ffmpeg(含 ffprobe) / faster-whisper / Python venv
- 硬體偵測:跑時偵測 CUDA;偵測到則走 GPU,否則 CPU。compute_type 隨之

## 候選路線(術語依據,參考)

條件式設計是下列四條的組合,保留作為術語依據。

### 路線 A:純 transcript

```
yt-dlp 抓 subtitle(.vtt/.srt) → 清理 → 給 Claude
```

適用:web 輸入且有官方字幕,或自動字幕品質可接受。本機輸入無此路徑。

### 路線 B:Whisper 轉錄

```
取得音訊 → faster-whisper → 給 Claude
```

音訊來源依輸入型態:web 為 yt-dlp 抓 m4a/opus、本機 video 為 ffmpeg 抽音、
本機 audio 直接使用該檔。

### 路線 C:Keyframe 抽幀

```
取得視訊 → ffmpeg 抽場景切換幀 → Claude 視覺分析
```

視訊來源依輸入型態:web 為 yt-dlp 抓、本機 video 直接使用該檔。本機 audio
無此路徑。

### 路線 D:混合(transcript + keyframe 時間對齊)

逐字稿(A 或 B)與抽幀(C)以時間戳對齊。視覺資訊重要的內容可走此路線,
由 Gate A 分段判定是否升級。

## 技術組件清單

| 用途 | 工具 | 備註 |
|------|------|------|
| 下載 | `yt-dlp` | 對 web URL 必需;本機輸入不使用 |
| 媒體探測 / 抽音 | `ffmpeg` + `ffprobe` | 本機 video 抽音、Stage 3 抽幀、本機檔型別判定 |
| 音訊轉錄 | `faster-whisper`(CTranslate2) | GPU/CPU 自動偵測,compute_type 隨之 |
| 字幕清理 | Python 小腳本 | 去時間軸雜訊、合併過短行 |
| 結構化輸出 | Claude(CC 本身) | 摘要、要點、Markdown |

## Skill 邊界與路徑契約

Skill 本體為純工具,runtime 產出落在使用者觸發時的 CWD,兩者完全分離:

| 層 | 位置 | 性質 |
|---|---|---|
| Skill 本體 | symlink / junction 目標(repo) | read-only 工具 |
| `.venv` | skill 目錄內 | skill 自帶 toolchain |
| Runtime 產出 | 觸發時 CWD | 該 project 的素材 |
| Whisper model cache | HuggingFace 預設 cache(由 `HF_HOME` / 系統預設決定) | 跨 skill 共用 |

CWD 下兩個 top-level 目錄:

```
<CWD>/
  outputs/<key>/     # digest.md, gate-a.json, metadata.json, img/
  cache/<key>/       # raw 媒體, transcript.txt, frames/
```

兩者不包進 `.media-digest/` 容器,理由是 digest 路徑乾淨;使用者 project 若
為 git repo,需自行 gitignore 這兩個目錄。

`scripts/common.py` 內 `cache_dir()` / `outputs_dir()` 一律解析成 CWD-relative,
不再以 skill 根為基準。

## 條件式 Pipeline 設計

核心理念:不預設走某條路線,讓內容在每個 gate 自己決定下一步,逐級升級,
只在必要時付視覺的 token 成本。判讀者是 Claude(CC 本身)。

### Stage 0 — 輸入分類 + 語言確認 + preflight

順序:preflight → 分類 → 語言確認。

**preflight**(`scripts/run.sh preflight`):

- 依分級檢查工具:yt-dlp / ffmpeg / faster-whisper / Python
- 偵測 CUDA(`ctranslate2.get_cuda_device_count()`),回報將用 device 與
  compute_type(僅 info,不影響成敗)
- 任一硬需求缺失印出安裝指令並非零退出
- yt-dlp 過舊為 warning;對 web 輸入若 fetch 階段才發現失敗,仍以該階段
  的顯式錯誤為準

**輸入分類**:單一參數 `$INPUT`,分以下三類:

1. `http://` / `https://` 開頭 → web 輸入
   - 細分 YouTube vs 其他站(僅影響 Stage 1 字幕路徑是否可走;非 YouTube
     站多半無人工字幕 metadata,可直接視同無字幕走 Stage 2)
2. 路徑指向實存本機檔案 → 用 `ffprobe` 判定 video / audio
   - 同時含 video stream 與 audio stream → 視為 video
   - 僅 audio stream → 視為 audio
   - 兩者皆無 → 顯式失敗
3. 三種都不是 → 顯式失敗,回報「無法分類為 URL 或本機檔案」

**輸入 key 推導**:供 `outputs/<key>/`、`cache/<key>/` 命名。

- YouTube URL → 維持 video_id
- 其他 web URL → canonical URL 的 sha1 前 8 字
- 本機檔案 → `<sanitized-basename>-<sha1[:8] of absolute path>`
- 使用者可 `--name <label>` 覆寫(避免 hash 目錄不好辨識)

**語言確認**:以 AskUserQuestion 詢問本支主體語言,無預設。

- English → `en`
- 中文(含夾雜英文名詞)→ `zh`
- 英中長段交替 → `auto`
- other → 由使用者輸入碼

此 `LANG` 同時供 Stage 1 字幕語系選擇與 Stage 2 Whisper 語言參數。

`zh` vs `auto` 的分野:中文為主、夾雜英文專有名詞 / 縮寫的素材歸 `zh`,
Whisper 中文 mode 對 inline code-switching 處理良好;`auto` 適用於英中
**長段交替**(例:英文 presentation + 中文 QA),此時 per-window 語言
偵測才有意義。majority 中文素材走 `auto` 反而多了單一窗格被誤判語種的
風險,無益處。

**輸入驗證與失敗策略**:

- 僅接受單支(URL 或單檔)。playlist URL、頻道 URL、目錄路徑、glob 一律 reject
- 已刪除、私人、地區封鎖、年齡限制 / 會員限定 / 登入才能看:顯式失敗,
  回報 yt-dlp 的原因。不碰 cookies / cookies-from-browser
- 本機檔案路徑無讀取權限、不存在、被識別為 video+audio 皆無:顯式失敗

### Stage 1 — 字幕取得(僅 web 輸入)

本機輸入跳過本 Stage,直接進 Stage 2。

`bash scripts/run.sh fetch_subs "$INPUT" --lang LANG`

yt-dlp 查可用字幕。「人工字幕」嚴格定義為 Stage 0 確認語言的原生人工字幕;
他國語言人工字幕、YouTube auto-translated 一律不算可直接用,視同無人工字幕。

分支(確定性與判讀兩層):

- 有目標語言原生人工字幕 → 取用 → Gate A
- 只有目標語言原生自動字幕 → 取頭/中/尾各 1–2 分鐘交 Claude 判術語辨識;
  可靠 → Gate A;不可靠 → Stage 2
- 只有他國語言 / auto-translated / 無字幕 → Stage 2

非 YouTube 站常無上述 metadata,通常直接退到 Stage 2,屬正常。

### Stage 2 — Whisper 轉錄(條件式)

進入條件:Stage 1 判定不可用 / 本機 audio / 本機 video。

音訊取得:

- web 輸入 → `bash scripts/run.sh fetch_audio "$INPUT" <key>`
- 本機 video → `bash scripts/run.sh fetch_audio "<file>" <key>`(內部以 ffmpeg 抽音)
- 本機 audio → 直接使用該檔,跳過抽音

**Domain hint(轉錄前必經,由 Claude 以 AskUserQuestion 詢問使用者)**:

Whisper `initial_prompt` 對專有名詞、領域術語、罕用詞辨識影響大。轉錄前
顯式向使用者詢問本支媒體的領域或關鍵字,合成為 `initial_prompt`。

問題形式:單題,選項由 Claude 依本次可見的輸入線索(URL / 標題 / 檔名 /
使用者先前訊息)動態提案;使用者可選提案、可走 Other 自訂關鍵字、可選
「不知道 / 不確定」。

固定規則:

- 「不知道 / 不確定」**必須永遠出現為其中一個選項**
- 選此選項不視為錯誤,屬正常路徑;本輪不帶 `initial_prompt`,metadata 標記
  `domain_hint: unknown`,觸發 Stage 5 第二輪詢問
- 選提案或 Other 自訂 → 使用者文字直接(或經 Claude 微整理後)作 `initial_prompt`

**Confidence guardrail**:當 Claude 手上的線索僅是表面訊號(路徑片段、
檔名 token、域名)且無法給出明確的「線索 → 領域」對應,**優先給「不知道 /
不確定」而非自行提案**。錯方向的 `initial_prompt` 會把 Whisper 偏向錯誤
詞彙,劣化 transcript 的程度比沒帶 prompt 更嚴重(空 prompt 中性,錯
prompt 主動誤導)。提案保留給線索強且明確的情境(URL host 是知名出版站、
檔名含可辨識的產品 / 專案名)。介於「提案」與「讓使用者決定」之間有疑慮
時,後者較安全 — Stage 5 round 2 的存在正是為了從「不知道」路徑回補。

轉錄:

`bash scripts/run.sh transcribe "<audio_path>" <key> --lang LANG \
    [--initial-prompt "..."]`

GPU/CPU 策略(自動偵測 + 可覆寫):

- 未指定 `--device`:`common.detect_device()` 偵測 CUDA。
  - `cuda_count >= 1` → `('cuda', 'float16')`
  - else → `('cpu', 'int8')`
- 可用 `--device cuda|cpu`、`--compute-type <type>` 強制覆寫
- preflight 已先回報結果,使用者跑前看得到

Transcript 統一格式 `[H:MM:SS] text`,Gate A 與後續 stage 對來源不可知(來自
字幕或 Whisper 皆同)。

### Gate A — 視覺重要性分級(由 Claude 判讀)

讀完整 `cache/<key>/transcript.txt`,將內容切成不重疊區段,每段給一個等級:

| 等級 | 意義 | Stage 3 動作 |
|---|---|---|
| 低 | 文字自足 | 不抽幀 |
| 中 | 指涉時點附近視覺天生承載 | 模式 1:依 `reference_points` 抽 |
| 高 | 螢幕是連續主體 | 模式 2:該段 scdet |
| 極高 | 密集快速螢幕操作 | 模式 3:該段固定間隔密集抽 |

**輸入型態 awareness**(新):Gate A 入口會收到本次輸入型態。

- `audio-only`:Gate A prompt 明確告知「無視訊源」,全片強制 `level: 低`;
  Stage 3 跳過。理由:沒有視訊可抽,給非「低」毫無作用。
- `video`(web / 本機 video / 字幕路徑):Gate A 維持原判讀邏輯

**判讀保守化**(原版維持):

- 盲判 proxy:Gate A 只看逐字稿,做的是「論述型態是否視覺天生承載」,不是
  「畫面上有沒有圖」。職責是「決定讓哪些幀*可用*」,不是「決定 digest
  顯示什麼」——Stage 4 才是真過濾(extracting ≠ embedding)
- 成本不對稱:多抽一個「中」幀代價有界(一幀,Stage 4 濾掉);漏抽承載論證
  的幀則 digest 永久缺證據、不可逆
- tie-break 不對稱:
  - 低↔中:判不準取「中」,觸發鍵綁論述型態(趨勢、跨期比較、數據結構、
    空間關係、圖形、操作),不綁畫面有無
  - 中↔高/極高:不確定不升級(高/極高 抽幀量大,token 與時間實打實);
    留「中」並增加 `reference_points`
- anti-inflation:單純被唸出的數字不構成「中」;須是視覺能補上句子傳達
  不了的趨勢/關係/結構。多數影片仍以「低」為主,tie-break 只在真正模糊時觸發

**輸出 schema**:

```json
{
  "segments": [
    {"start": "M:SS", "end": "M:SS", "level": "低|中|高|極高",
     "reference_points": ["M:SS", "..."]}
  ]
}
```

- `reference_points`:`level = 中` 必填,其他等級省略
- 區段須覆蓋全片不重疊
- `audio-only` 情境下整份應只有一段 `level = 低`(或極少數低段),Stage 4 在
  metadata 註記 input_kind

### Stage 3 — Keyframe(條件式)

觸發條件:

- 任一段非「低」AND 輸入型態非 audio-only

跳過條件:

- 所有段皆低
- 輸入為本機 audio(無視訊源)

視訊取得:

- web 輸入 → `bash scripts/run.sh fetch_video "$INPUT" <key>`
- 本機 video → 直接使用該檔,跳過下載

抽幀:

`bash scripts/run.sh keyframes "<video_path>" <key> --gate-a outputs/<key>/gate-a.json`

逐段依 `level` 套對應模式;產出 `cache/<key>/frames/index.json`(timestamp → path)。

### Stage 4 — Digest

寫 `outputs/<key>/digest.md`,格式刻意不固定。為 video 輸入時,實際嵌入的幀
從 `cache/<key>/frames/` 複製到 `outputs/<key>/img/`,以相對路徑引用副本。
cache 清除不斷鏈 digest。

**Transcript-quality post-check(僅 Whisper 路徑)**:Claude 在寫 digest
期間順帶判讀 `WHISPER_QUALITY_POSTCHECK ∈ {clean, degraded}`。判讀結果
供 Stage 5 第二輪觸發判斷,不寫進 metadata.json schema(屬 in-flight
推理結果,跟 Gate A 一樣不持久化判讀文字)。判讀基準與 Gate A 同類,
詳細條款見 Stage 5。

`outputs/<key>/metadata.json`:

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

## Stage 5 — 後續輪次最佳化

兩種觸發路徑,行為不同:

**第二輪(Claude 主動詢問)** — 觸發條件分兩層:

base 條件(全須滿足):

- 首輪 transcript 來自 Whisper(非字幕路徑)
- Stage 4 已完成首輪 digest 輸出

品質訊號(任一觸發即可):

- 首輪 `domain_hint = unknown` — 使用者在 Stage 2.2 選了「不知道 / 不確定」,
  Whisper 無領域先驗;round 2 是回補路徑
- Stage 4 step 5 的 `WHISPER_QUALITY_POSTCHECK = degraded` — Claude 寫
  digest 時實地觀察到 transcript 有大規模專有名詞 / 縮寫誤辨,即便該輪有
  帶 `domain_hint`。代表 hint 給了但方向偏(wrong domain)或範圍過窄;
  round 2 是修正方向的機會

base 條件滿足 + 任一品質訊號觸發時,Claude 主動進入「合成候選 → 徵詢
使用者」流程(見下方共用行為)。若品質訊號皆未觸發則 pipeline 結束於
Stage 4,**不主動追問**(使用者仍可顯式要求 round N,見下節)。

關於 `WHISPER_QUALITY_POSTCHECK`:這是 Claude 在 Stage 4 寫 digest 期間
就形成的判讀(非 Stage 5 才回頭做)。標準是「pervasive」非「any」:
同一英文術語被三種寫法亂寫、句意要靠心算替換正確詞才讀得通,屬 degraded;
零星 typo 在可讀句子中,屬 clean。判讀邏輯與 Gate A 同類(由 Claude
依現場判斷,非量化門檻),理由與 Gate A 相同:跨內容的量化門檻 robust
性差,文字判讀題交給 Claude 較穩。

**第三輪及之後(使用者主動要求)** — 不論首輪是否走 Whisper、`domain_hint`
為何,Claude 都不主動詢問;使用者顯式表達「再做一輪 / 用 XX 關鍵字再跑一次」
等意圖時才進入。輪次無上限。

**共用行為**(進入後不論輪次):

1. Claude 讀當前 `cache/<key>/transcript.txt` 與 `outputs/<key>/digest.md`,
   萃取高頻專有名詞、可能誤辨的術語、本輪輸出可見的領域訊號,合成下一輪
   `initial_prompt` 候選文字。第三輪及之後,若使用者已直接提供關鍵字,Claude
   以該關鍵字為主、自身萃取為輔
2. 以 AskUserQuestion 顯示候選 prompt,徵詢:
   - 採用此候選
   - 修改候選(Other → 使用者編輯)
   - 中止本輪(維持上一輪輸出)
3. 採用 / 修改:重跑 `transcribe --force --initial-prompt "..."` 覆寫 transcript,
   接續重跑 Gate A、Stage 3(若觸發)、Stage 4。metadata 更新 `round: N`、
   `domain_hint: <採用文字>`
4. 中止 → 維持上一輪輸出,pipeline 結束

行為分流的設計理由:第二輪是 Claude 在已知資訊不足時自動補一輪,屬於 pipeline
內建的安全網;第三輪及之後是使用者基於自己判斷下的決定,Claude 不應反覆詢問
形成噪音或誘導使用者一直跑。

## 失敗策略

每 stage 顯式失敗,訊息可操作。不 silent fallback、不繞限制、不憑空生成
未由 transcript 或幀支撐的內容。

例外:GPU 偵測失敗(無 CUDA)→ 顯式 fallback 至 CPU,並在 log / metadata
留 `device_used`,使用者可由 metadata 與 preflight 輸出確認跑時實際路徑。
此處 fallback 不違反「顯式失敗」原則,因為「無 GPU」是已知的次優運行路徑,
不是錯誤狀態。

## 交付物與封裝

交付物 = 一個 project-level Skill,整個 repo 即 skill 本體。
使用時以 symlink / junction 掛到 Claude Code 的 skills 目錄
(`<skills>/media-digest`)。

```
<repo>/                        # repo == skill;symlink/junction 到 <skills>/media-digest
  SKILL.md                       # name: media-digest;disable-model-invocation: true
  scripts/                       # 機械步驟,可單測
  SETUP.md                       # 安裝指引
  pipeline-spec.md                   # 本檔
  STATUS.md                      # 工作狀態
  .venv/                         # toolchain;.gitignore
```

`outputs/` 與 `cache/` 不在 skill 目錄,落在使用者觸發時的 CWD,
見上方「Skill 邊界與路徑契約」。

SKILL.md frontmatter:

```yaml
---
name: media-digest
description: ...
disable-model-invocation: true
allowed-tools: Bash, Read, Write, AskUserQuestion
---
```

`disable-model-invocation: true`:僅使用者 `/media-digest <input>` 觸發。

## 安裝指引

三層:

- **Claude 對話引導(主入口)**:見下一節「對話式安裝引導」。新機從 0 到
  可跑由 Claude 互動帶過,使用者只回答 Y/N 與必要選擇
- **`SETUP.md`(committed)**:對話流程的書面對照與離線 fallback;
  記錄各依賴的安裝指令、known-good 版本、坑與排錯
- **內建 preflight**:每次正式跑前 Stage 0 doctor 一輪;對話引導也以
  preflight 全綠收尾

運維事實:yt-dlp 是唯一「latest 才有用」的依賴,過期會抓不到;
preflight 把版本過舊當 warning,引導模式可順勢提示更新。

## 對話式安裝引導

### 入口

兩種觸發:

1. **被動**:使用者跑 `/media-digest <input>`,preflight 偵測到關鍵缺項(無
   `.venv`、無 ffmpeg、無 faster-whisper 等),Claude 不直接失敗,而是
   提議「現在進入安裝引導?還是先讀 SETUP.md 自行處理?」
2. **主動**:使用者顯式 `/media-digest install`(或同義 sub-command)直接進
   引導模式;用於主動修復、變更 Python manager、補裝 GPU 路徑等情境

### Detection-first 原則

引導**不維持自己的安裝狀態檔**。所有「裝過沒」由現成訊號即時偵測,引導
每個 phase 開頭做 detect,滿足就 skip 並印 `[ok] <phase>`,不滿足才互動。
重跑引導即修復,完全 idempotent。理由:檔案系統就是 truth source,自帶
state 檔有 stale 風險(使用者手動移除外部依賴,state 檔仍說「裝過」)。

唯一例外:**使用者選擇**值得記憶,而非「裝過沒」。具體只有一個 marker:

- `.venv/.manager`:純文字 `uv` 或 `pip`。決定後續 `pip install -U yt-dlp`
  該走哪個工具。建 venv 當下寫入

GPU 偏好、語言、領域等都不持久化,由 runtime 各自偵測或當次詢問。

### 引導 Phase

順序如下,每個 phase 開頭 detect → 滿足 skip / 不滿足互動:

1. **OS / shell 確認**
   - Claude 問或自行偵測(從環境變數、PowerShell vs bash 線索)
   - 影響後續安裝指令與 symlink / junction 指令

2. **Python**
   - detect:`python --version` / `py --version`
   - 不滿足:給對應 OS 的安裝指令,使用者自跑

3. **Python manager 選擇(uv vs pip)**
   - detect:`.venv/.manager` 存在 → 沿用記錄值,跳過詢問
   - 不存在 → AskUserQuestion 問「uv 還是 pip / venv?」
     - uv:更快、lock 友善,但 uv 本身需先裝(`pipx install uv` /
       Homebrew / scoop 等;Claude 給對應指令)
     - pip:沿用 Python 內建 venv,無額外工具

4. **建立 venv**
   - detect:`.venv/` 已存在 → skip(若使用者選了與既有 `.manager` 不同的
     manager,顯式問是否砍重建,不靜默)
   - 不存在 → 用步驟 3 選的工具建立,並寫 `.venv/.manager`

5. **ffmpeg**(含 ffprobe)
   - detect:`ffmpeg -version` 與 `ffprobe -version` 是否成功
   - 不滿足:給對應 OS 安裝指令(Windows winget、macOS brew、Linux 套件管理)
   - 這是系統層、不在 venv

6. **GPU 路徑 opt-in**(僅當機器有 NVIDIA GPU)
   - detect:`nvidia-smi` 是否存在 → 有就問「要走 GPU(CUDA)路徑嗎?」
   - 走 GPU:確認 CUDA 12.x toolkit 已裝(**注意**:CTranslate2 不支援
     13.x,這條坑必須在對話中顯式警示)
   - 不走 GPU / 無 NVIDIA → 直接 CPU,跳過 CUDA 互動

7. **Python 套件**
   - detect:`.venv/<bin>/python -m yt_dlp --version`、
     `python -c "import faster_whisper"` 各自是否成功
   - 缺則用步驟 3 選的 manager 裝;一次裝齊 yt-dlp + faster-whisper

8. **掛載為 skill**
   - detect:CC skills 目錄下是否已有指向本 repo 的 symlink / junction
   - 不存在:給對應指令(Unix `ln -s`、Windows `mklink /J`)讓使用者跑
   - 此步是「現實 install 動作」,需明確使用者授權

9. **驗證**
   - 跑 `bash scripts/run.sh preflight`,期望全綠
   - 若仍有缺,回到對應 phase 修補,不結束引導

### 第一次跑 Whisper

Model 在第一次正式轉錄時自動下載(數百 MB,落 HuggingFace 預設 cache,
跨 skill 共用);**不在安裝引導期下載**。引導期不要求網路上的 ML 模型先就位,
減少新機友善度的阻力。引導結束時 Claude 應提醒「第一次 Stage 2 觸發會多花
幾分鐘下載 model」。

## 已定的設計決策(累積)

- 處理範圍:單支(單一 URL 或單檔)。批次留到單支驗證後再包一層
- 起手 Phase:最短路徑 Stage 0 → 1 →(品質夠就)→ 4,以 `tE8M3jpwOIk` 驗
  自動字幕與 Gate A 判讀(已通過字幕路徑;Stage 2/3 待驗)
- 輸出去處:本機 Markdown。Notion 等管線穩定後再接
- 執行位置:本機 + CC 編排
- 語言:runtime 由使用者確認,不寫死
- 封裝形式:project-level Skill,repo 即 skill,symlink / junction 掛載,
  `disable-model-invocation: true` 顯式專用
- gitignore:黑名單排除 `.venv/`;`outputs/` 與 `cache/` 因落在 CWD,
  由使用者該 project 自行 gitignore(skill 自身不再含這兩個目錄為產出)
- 安裝指引:Claude 對話引導為主入口,SETUP.md 為書面對照,preflight 為驗證(三層)
- digest 格式:刻意不固定。Stage 4 自由產出
- Gate A 粒度:分段分級,非全片單一等級
- Gate A 輸出:含 `reference_points`(中段時點清單)
- Gate A 判讀保守化:盲判 proxy;職責是「決定讓什麼可用」非「決定 digest
  顯示什麼」;tie-break 不對稱(低↔中 取中綁論述型態,中↔高 不升級);
  含 anti-inflation 防中膨脹。代價已接受(中段與抽幀/過濾量上升)
- 截圖持久性:嵌入幀複製進 `outputs/<key>/img/`,digest 引用副本;
  cache 清除不影響已留 digest
- 人工字幕認定:僅目標語言原生人工字幕;他國語言 / auto-translated 視同無字幕
- 品質 gate 取樣:頭/中/尾各 1–2 分鐘,不讀全文
- 命名與重跑:`outputs/<key>/`、`cache/<key>/` 以 key 為分子目錄;
  重跑覆寫 digest,cache 命中跳過下載/轉錄
- 受限影片:不支援 cookies;playlist / 已刪除 / 封鎖 / 年齡 / 會員一律顯式失敗
- **輸入範圍(此版新增)**:支援 YouTube URL / 其他 web URL / 本機 video / 本機 audio
- **Skill 邊界(此版新增)**:skill 本體 read-only,runtime 產出落 CWD;
  `common.py` 解析 CWD-relative
- **GPU/CPU 策略(此版新增)**:自動偵測 + 可覆寫;有 CUDA 走 `cuda/float16`,
  無 GPU fallback `cpu/int8`,metadata 留紀錄
- **本機 audio + Gate A(此版新增)**:Gate A 入口告知輸入型態,
  `audio-only` 強制全低,Stage 3 跳過
- **輸入分類器(此版新增)**:Stage 0 內,URL vs 本機檔以 `ffprobe` 區分
- **Domain hint 詢問(此版新增)**:Whisper 前以 AskUserQuestion 取得領域 /
  關鍵字,合成 `initial_prompt`;選項由 Claude 依輸入線索動態提案,
  「不知道 / 不確定」永遠為其中一個選項,選中不視為錯誤,觸發 Stage 5 第二輪
- **後續輪次最佳化(此版新增)**:第二輪由 Claude 在條件符合時主動詢問
  (走 Whisper 且 `domain_hint = unknown`);第三輪及之後改為使用者主動要求才進行,
  輪次無上限
- **安裝引導(此版新增)**:Claude 對話引導為主入口,被動(preflight 失敗)
  或主動(`/media-digest install`)觸發;phase-based、detection-first、idempotent
- **Python manager 二選一(此版新增)**:引導期讓使用者選 uv 或 pip / venv,
  記錄於 `.venv/.manager`(唯一持久化的使用者選擇);兩條路徑 runtime 等價,
  差異僅在安裝與更新工具
- **安裝狀態不持久化(此版新增)**:除 `.venv/.manager` 外,所有「裝過沒」
  由檔案系統與工具自身回應即時偵測,無 install state 檔

## 開放問題

- yt-dlp 字幕參數要怎麼設才能「人工字幕優先,沒有才退到自動字幕」,
  且 metadata 能可靠區分人工 vs 自動?(沿用,已驗證 YouTube;其他站待測)
- faster-whisper GPU 路徑實機效能與 quality(small / float16);CPU fallback 在
  使用者真有需要時的可接受度
- Gate A 判讀穩定性:保守化 prompt 已落地,但仍是盲判 proxy;
  跨次一致性待累積多支實測。升級備案:盲判後低速率取樣讓判讀者實看,
  廢掉條件式快路徑,現階段不做
- ffmpeg 場景偵測閾值要設多少?
- 長影片(>30 分鐘)要不要分段?分段策略?
- CC skill 探索能否正確跟隨 symlink / junction,待實作時實際掛上驗證
- 本機 video 若帶 embedded subtitles(mkv 等),要不要走字幕路徑?目前
  視為「跳過 Stage 1」一律 Whisper,日後再評估
- 非 YouTube web URL 在 yt-dlp 支援站清單外的失敗 UX(目前依賴 yt-dlp 自身錯誤訊息)
