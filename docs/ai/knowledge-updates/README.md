# Knowledge Updates

每項可重複利用的知識一個檔案：`YYYY-MM-DD-<slug>.md`，由 `TEMPLATE.md` 複製。
何時需要寫，見根目錄 `AGENTS.md`。

## Stop hook 判斷

| 訊號（自上次結清後） | 門檻 |
|---|---|
| 非文件檔變動 | 40 行（增＋刪）或 4 個檔案 |
| 文件變動 | 80 行 |
| 網路研究 | 3 次查詢 |
| 最終回覆的決策／驗證用語 | 2 類 |

- 訊號只決定是否提醒，是否值得記錄由 Claude 判斷。
- 同一批工作最多提醒 2 次，之後放行並向使用者顯示警告。
- 門檻是 `.claude/hooks/knowledge_update_gate.py` 開頭的常數。
- 暫時停用：啟動 Claude Code 前設定 `KNOWLEDGE_UPDATE_GATE=off`。
- 狀態存於 `.git/knowledge-update/`，不進版控。
