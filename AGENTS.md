# AGENTS.md

Rules for every AI agent working in this repository.

## Definition of Done

A task is done only when all of these hold:

1. The requested change or answer is complete.
2. It was verified, or the reply says what was not verified.
3. The Knowledge Update below is settled.

## Knowledge Update (mandatory)

Before ending a turn, decide whether the work produced reusable knowledge:
a significant code change, a research result, a technical decision, or a
failure worth not repeating.

| Situation | What to do |
|---|---|
| Reusable knowledge | Add `docs/ai/knowledge-updates/YYYY-MM-DD-<slug>.md` from `TEMPLATE.md` there, committed with the work |
| Significant work, nothing reusable | End the reply with `Knowledge-Update: none - <reason>` |
| Saving is denied or unavailable | End the reply with `Knowledge-Update: blocked - <reason>` and put the content in the reply |
| Saved in another knowledge base the user authorised | End the reply with `Knowledge-Update: done - <URL>` |
| Small edit or ordinary question | Nothing |

- Record what was observed. Mark anything unverified as such.
- Never put credentials, personal data or confidential material in a record.
- Update an existing record on the same subject instead of duplicating it.
- Do not work around a permission denial to save a record.
