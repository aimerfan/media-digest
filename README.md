# media-digest

把單一媒體輸入(YouTube URL / 其他 web URL / 本機 video / 本機 audio)
轉成結構化 Markdown digest 的 Claude Code skill。整條 pipeline 為條件式:
分類輸入 → 取字幕(可用時)→ Whisper 轉錄(必要時)→ Gate A 視覺重要性判讀
→ 抽 keyframe(必要時)→ 寫 digest → round-2 最佳化(條件符合時主動詢問)。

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

CWD 下會產生兩個 top-level 目錄(設計上不放進 skill repo,跟著使用者 project):

```
<CWD>/
  outputs/<key>/
    digest.md          # 最終產出
    gate-a.json        # Gate A 視覺重要性判讀
    metadata.json      # pipeline 跑時的 device / model / round 等
    img/               # 嵌入幀的副本(video 輸入時)
  cache/<key>/
    transcript.txt     # 字幕或 Whisper 產出
    audio.m4a          # 抽出的音訊(web / local_video)
    frames/            # 抽幀(非低段才有)
```

`<key>` 由 Stage 0 從輸入推導(YouTube video_id / web URL 短 sha1 /
檔名 + 路徑 sha1)。重跑同一輸入會覆寫 `digest.md`,cache 命中跳過下載
與轉錄。

## 授權

(視 repo 持有者決定;此處未指定。)
