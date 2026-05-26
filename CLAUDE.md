# CLAUDE.md — 在此 repo 內工作時的 always-on context

此檔由 Claude Code 進入 repo 時自動載入。內容只放「掃 repo 看不出來」
的協作規範與當前狀態。其餘事實請現場讀檔。

## 此 repo 的本質

repo 即 skill。修檔時注意:`SKILL.md` 的 frontmatter 是與 Claude Code
skill 系統的契約,結構與檔名不可破壞。skill 被觸發時 CWD 是**使用者
專案**(不是本 repo),`outputs/` `cache/` 一律 CWD-relative。

## Sync 約束(改一處必動另一處)

- **`SKILL.md` ↔ `pipeline-spec.md`**:Stage 行為、metadata schema、
  AskUserQuestion 選項、Gate A 規則。改任一檔必須 mirror
- **`scripts/*.py` CLI 參數 ↔ `SKILL.md`**:`bash scripts/run.sh ...`
  範例要對齊
- **`common.py` exit code 常數 ↔ `SKILL.md`** 的「Exit 2 → ...」分支

## 當前 landmines / 開放工作項

整合測試 backlog(尚未做):

- web 輸入 Whisper CUDA 路徑端到端(YouTube 字幕路徑驗過,Whisper 未驗)
- 本機 video → 抽音 → Whisper → 全流程
- 非 YouTube web URL(yt-dlp 對非 YT 站的 metadata 行為)
- 對話式安裝引導在新機器跑一輪
- Stage 5 round 3+(round 2 已驗 2026-05-26)

已知遺留:

- 舊 session 的 `outputs/tE8M3jpwOIk/` 中 digest.md 與 gate-a.json 不一致;
  重跑該片時自然覆寫,目前不主動處理

## 其他事實的查詢入口

- 設計理由 / 凍結決策 / 預設值 → `pipeline-spec.md`
- 安裝指令 → `SETUP.md`
- dev 流程 / 已知坑紀錄 / 手動除錯 / 跨平台補完 → `CONTRIBUTOR.md`
- 全域協作規範(語言、tone、操作授權)→ `~/.claude/CLAUDE.md`
