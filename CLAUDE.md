# CLAUDE.md

@AGENTS.md

## Claude Code

`.claude/settings.json` runs `.claude/hooks/knowledge_update_gate.py` on
SessionStart (baseline) and Stop (check). When it asks for a Knowledge Update,
settle it as AGENTS.md describes; a false alarm is answered with
`Knowledge-Update: none - <reason>`, not with a filler record.

After changing the hook, run `python3 -m unittest discover -s tests`.
