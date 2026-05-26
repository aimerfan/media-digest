# media-digest

把一支媒體變成可讀的 Markdown 摘要 — Claude Code skill。

支援輸入:YouTube URL、其他 web URL、本機 video、本機 audio(單支,不收
playlist / 目錄)。

## Pipeline 組成

條件式,每個 stage 自己決定要不要進下一步:

1. **分類輸入** — 判 YouTube / web / 本機 video / 本機 audio
2. **字幕** — web 輸入時嘗試 yt-dlp 抓字幕
3. **Whisper 轉錄** — 沒可用字幕、或本機檔輸入時
4. **Gate A** — 判讀逐字稿,決定哪些區段需要視覺
5. **Keyframe 抽幀** — 只在 Gate A 判為「中 / 高 / 極高」的段執行
6. **Digest** — 寫成 Markdown,有抽幀就嵌入
7. **Round 2(條件觸發)** — Whisper 路徑且品質不佳時,Claude 主動建議
   用新關鍵字再跑一輪

## 是什麼 / 不是什麼

- **是**:封裝為 Claude Code skill 的 pipeline。Repo 即 skill 本體
- **不是**:獨立 CLI 工具。觸發方式為 Claude Code 內 `/media-digest <input>`,
  使用者不自行呼叫 `scripts/`

## 快速開始

1. 依 `SETUP.md` 跑完安裝(對話式引導 / 自行對 phase 跑指令)
2. 把 repo 掛到 Claude Code skills 目錄(Windows junction / Unix symlink)
3. 在你的 project / scratch 目錄 cwd 下,於 Claude Code 輸入
   `/media-digest <URL 或檔案路徑>`
4. 輸出落在當前 CWD 下的 `outputs/<key>/digest.md`

## 文檔導引

| 你要做的事 | 該讀 |
|---|---|
| 第一次安裝 | `SETUP.md` |
| 看設計理由 / 凍結決策 | `pipeline-spec.md` |
| 修改 skill 本身 | `CONTRIBUTOR.md` |
| 用 Claude Code 在此 repo 工作 | `CLAUDE.md`(Claude 會自動載入) |
| 看執行流程(Claude 跑 skill 時讀的) | `SKILL.md` |

## 輸出 layout

CWD 下產生兩個 top-level 目錄(設計上不放進 skill repo,跟著使用者
project 走):

**`outputs/<key>/`** — 交付物,要看 / 要分享 / 要備份的是這裡

| 檔 | 用途 |
|---|---|
| `digest.md` | 最終 Markdown 摘要 |
| `gate-a.json` | 視覺重要性判讀結果 |
| `metadata.json` | 跑時參數(device / model / round / domain_hint 等) |
| `img/` | 嵌入幀的副本(video 輸入時才有) |

**`cache/<key>/`** — 中介產物,可隨時清掉,清掉不會斷鏈 digest

| 檔 | 用途 |
|---|---|
| `transcript.txt` | 字幕或 Whisper 產出 |
| `audio.m4a` | 抽出的音訊(web / local_video 才有) |
| `frames/` | 抽幀(Gate A 非全低才有) |

**`<key>` 推導**:YouTube → video_id;其他 web URL → URL sha1[:8];
本機檔 → 檔名 + 路徑 sha1[:8]。重跑同一輸入會覆寫 `digest.md`,cache
命中跳過下載與轉錄。
