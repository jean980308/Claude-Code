# Knowledge Update: Knowledge Update Stop hook

## Metadata

- Task ID: PR #1
- Date: 2027-01-01
- AI Platform: Claude Code 2.1.358
- Project: Claude-Code
- RDD Version: 未採用 RDD 流程（環境已安裝 1.1.0，RDD-1.1.0-20270101，待使用者核准）
- Status: 已實作並測試，PR 待審閱

## 1. Research Findings

- Claude Code 內建的連續 block 上限（8 次）在 Claude 呼叫工具後歸零，不能單靠它防迴圈 [R1][R2]。
- Stop hook 在使用者中斷時不觸發 [R2]。

## 2. Verified Design Patterns

- 內容快照：用暫存 index 執行 `git add -A` 與 `git write-tree`，再比對兩個 tree。涵蓋 untracked 與已 commit 的變動，不動使用者的 index [R3][E1]。
- 以實際寫入暫存檔探測知識庫權限；root 執行時 `os.access()` 無參考價值 [E1]。

## 3. Technical Decisions

- hook 只偵測訊號，是否值得記錄由 Claude 以紀錄檔或 `Knowledge-Update:` 標記回答。純規則無法判斷語意；每回合另呼叫 LLM 則增加成本與延遲。
- 加掛 SessionStart 基線：只靠 Stop 無法區分既有的未提交變動與本次工作。
- 自帶計數器，同一批工作最多提醒 2 次；內部錯誤一律放行並顯示警告。
- 紀錄採用使用者提供的 11 節格式，取代初版的 6 節格式。

## 4. Failed Approaches

- 沒有基線時改以 HEAD 比對：hook 於 session 中途加入、錯過 SessionStart 時，已 commit 的紀錄不會被看見，造成一次多餘提醒 [E3]。

## 5. Testing Results

- PASS：`python3 -m unittest discover -s tests`，20 項 [E1]。
- PASS：Claude Code 2.1.358 實機（Haiku，各 1 次，使用初版 6 節格式）。新增功能提醒 1 次後結清；簡單修改與一般問答無提醒；知識庫不可寫時警告並放行；含技術決策的任務主動寫出合格紀錄 [E2]。
- PASS：決策用語訊號於開發 session 實際觸發 [E3]。
- PASS：11 節格式實機（1 次），Claude 寫出的紀錄通過 hook 檢查 [E2]。
- NOT RUN：研究訊號、提醒 2 次後放行的實機測試（僅以模擬事件驗證）。

## 6. New Knowledge

- 環境若另有 Stop hook 在 `stop_hook_active=true` 時直接放行，補寫的紀錄可能漏 commit；提醒文字因此明示要一併 commit。

## 7. Corrected Knowledge

- 原以為要開新 session，hook 才生效。實際上在 session 中途新增 `.claude/settings.json`，Stop hook 於同一 session 即生效 [E3]。

## 8. Unverified Hypotheses

- 目前門檻（40 行、4 檔、80 行、3 次查詢、2 類用語）在實際使用中的誤報率可接受。
- transcript 為內部格式，升級 Claude Code 後研究次數仍能正確計算。

## 9. References & Evidence

- [R1] https://code.claude.com/docs/en/hooks （取自頁面摘要，未逐字核對）
- [R2] https://code.claude.com/docs/en/hooks-guide （取自頁面摘要，未逐字核對）
- [R3] https://git-scm.com/docs/git-write-tree （未於本次查閱，行為以 E1 驗證）
- [E1] `tests/test_knowledge_update_gate.py`
- [E2] 2027-01-01 以 `claude -p` 執行的 6 次實機測試（原始輸出未保存於 repo）
- [E3] 2027-01-01 開發 session 中的 Stop hook 觸發

## 10. Protocol Improvement Proposals

無。

## 11. Next Actions

- 累積實際使用紀錄後，依誤報率調整門檻。
- 決定關鍵檔案類型（如 `.scs`、`.va`）是否不論行數都觸發。
