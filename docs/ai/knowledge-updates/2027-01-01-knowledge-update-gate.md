# Knowledge Update Stop hook

- 日期：2027-01-01
- 範圍：`.claude/hooks/knowledge_update_gate.py`

## 新發現

- Claude Code 內建的連續 block 上限（8 次）在 Claude 呼叫工具後歸零（來自官方文件摘要，未實測），不能單靠它防迴圈。
- 環境若另有 Stop hook 在 `stop_hook_active=true` 時直接放行，補寫的紀錄可能漏 commit；因此提醒文字明示要一併 commit。

## 成功方法

- 用暫存 index 執行 `git add -A` 與 `git write-tree` 取得內容快照，再比對兩個 tree：涵蓋 untracked 與已 commit 的變動，且不動使用者的 index。
- 以實際寫入暫存檔探測知識庫權限；root 執行時 `os.access()` 無參考價值。

## 失敗經驗

- 在 session 中途新增 `.claude/settings.json`，Stop hook 於同一 session 即生效，但 SessionStart 已錯過、沒有基線。此時改以 HEAD 為基線，已 commit 的紀錄不會被看見，最終回覆的決策用語因而觸發一次多餘提醒。

## 技術決策

- hook 只偵測訊號，是否值得記錄由 Claude 以紀錄檔或 `Knowledge-Update:` 標記回答。純規則無法判斷語意；每回合另呼叫 LLM 則增加成本與延遲。
- SessionStart 加掛基線：只靠 Stop 無法區分既有的未提交變動與本次工作。
- 內部錯誤一律放行並顯示警告，避免 hook 故障困住 session。

## 驗證結果

- `python3 -m unittest discover -s tests`：20 項通過。
- Claude Code 2.1.358 實機（`claude -p`，Haiku）：新增功能提醒 1 次後結清；簡單修改與一般問答無提醒；知識庫不可寫時警告並放行；含技術決策的任務主動寫出合格紀錄。

## 後續改善

- 累積實際使用紀錄後，依誤報率調整門檻。
- transcript 為內部格式，升級 Claude Code 後需確認研究次數仍能計算。
