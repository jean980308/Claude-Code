"""Runs the hook command from settings.json against throwaway repositories."""
import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOKS = json.loads((REPO / ".claude/settings.json").read_text())["hooks"]
KU = "docs/ai/knowledge-updates"
TEMPLATE = (REPO / KU / "TEMPLATE.md").read_text(encoding="utf-8")
# Filling the shipped template must satisfy the hook.
RECORD = re.sub(r"^(- .*:)$", r"\1 N/A", TEMPLATE, flags=re.M)
RECORD = re.sub(r"^(## \d.*)$", r"\1\n\n無", RECORD, flags=re.M)
BIG = "".join(f"x{i} = {i}\n" for i in range(60))


class GateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name, "repo with space")
        hook = ".claude/hooks/knowledge_update_gate.py"
        self.write(hook, (REPO / hook).read_text())
        self.write("app.py", "a = 1\nb = 2\n")
        self.git("init", "-q")
        self.commit()
        self.transcript = Path(tmp.name, "t.jsonl")
        self.transcript.write_text("")
        self.fire("SessionStart")

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
             "-c", "commit.gpgsign=false", *args],
            cwd=self.root, check=True, capture_output=True, text=True).stdout

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "c")

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def fire(self, name, message="ok", active=False, env=None, **extra):
        event = {"hook_event_name": name, "session_id": "s1",
                 "cwd": str(self.root), "stop_hook_active": active,
                 "transcript_path": str(self.transcript),
                 "last_assistant_message": message, **extra}
        run = subprocess.run(
            HOOKS[name][0]["hooks"][0]["command"], shell=True, text=True,
            input=json.dumps(event), capture_output=True,
            env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.root),
                 **(env or {})})
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return json.loads(run.stdout) if run.stdout else None

    def stop(self, *args, **kw):
        return self.fire("Stop", *args, **kw)

    def assertBlocked(self, result):
        self.assertEqual((result or {}).get("decision"), "block", result)

    def assertSilent(self, result):
        self.assertIsNone(result)

    def assertWarned(self, result, text):
        self.assertNotIn("decision", result)
        self.assertIn(text, result["systemMessage"])

    # Scenario 1: new feature
    def test_feature_blocks_until_recorded(self):
        self.write("feature.py", BIG)
        self.assertBlocked(self.stop())
        self.write(f"{KU}/2027-01-01-x.md", RECORD)
        self.assertSilent(self.stop(active=True))
        self.assertSilent(self.stop())

    def test_committed_feature_is_still_seen(self):
        self.write("feature.py", BIG)
        self.commit()
        self.assertBlocked(self.stop())

    def test_committing_settled_work_does_not_retrigger(self):
        self.write("feature.py", BIG)
        self.assertSilent(self.stop("Knowledge-Update: none - generated"))
        self.commit()
        self.assertSilent(self.stop())

    def test_new_work_after_record_needs_new_record(self):
        self.write("feature.py", BIG)
        self.write(f"{KU}/2027-01-01-x.md", RECORD)
        self.assertSilent(self.stop())
        self.write("second.py", BIG)
        self.assertBlocked(self.stop())

    def test_incomplete_record_and_false_done_are_rejected(self):
        self.write("feature.py", BIG)
        result = self.stop("Knowledge-Update: done - docs/x.md")
        self.assertBlocked(result)
        self.assertIn("no new or changed record", result["reason"])
        self.write(f"{KU}/2027-01-01-x.md", TEMPLATE)
        result = self.stop(active=True)
        self.assertBlocked(result)
        for name in ("RDD Version", "Research Findings", "Next Actions"):
            self.assertIn(name, result["reason"])

    def test_external_record(self):
        self.write("feature.py", BIG)
        self.assertSilent(self.stop(
            "Knowledge-Update: done - https://example.com/p"))

    # Scenario 2: simple edit
    def test_simple_edit_passes(self):
        self.write("app.py", "a = 1\nb = 3\n")
        self.assertSilent(self.stop())

    def test_small_edits_accumulate(self):
        for count in (15, 30):
            self.write("app.py", "z = 0\n" * count)
            self.assertSilent(self.stop())
        self.write("app.py", "z = 0\n" * 45)
        self.assertBlocked(self.stop())

    # Scenario 3: ordinary question
    def test_question_passes(self):
        self.assertSilent(self.stop("PSRR 是電源抑制比。" * 50))

    def test_question_with_users_dirty_files_passes(self):
        self.write("mine.py", BIG)
        self.fire("SessionStart", session_id="s2")
        self.assertSilent(self.stop(session_id="s2"))

    def test_research_and_decision_without_code_block(self):
        call = {"message": {"content": [{"type": "tool_use",
                                         "name": "WebSearch", "input": {}}]}}
        self.transcript.write_text((json.dumps(call) + "\n") * 3 + "broken\n")
        self.assertBlocked(self.stop())
        self.assertSilent(self.stop("Knowledge-Update: none - lookup only",
                                    active=True))
        self.assertSilent(self.stop())
        self.assertBlocked(self.stop("根因是 X，決定採用 Y。"))

    # Scenario 4: knowledge base not accessible
    def test_unwritable_knowledge_base_passes_with_warning(self):
        self.write("docs/ai", "a file where the folder should be")
        self.write("feature.py", BIG)
        self.assertWarned(self.stop(), "not writable")
        self.assertSilent(self.stop())

    def test_declared_blocked_passes_with_warning(self):
        self.write("feature.py", BIG)
        self.assertWarned(self.stop(
            "**Knowledge-Update: blocked — Write denied**"), "Write denied")

    def test_plan_mode_passes(self):
        self.write("feature.py", BIG)
        self.assertSilent(self.stop(permission_mode="plan"))

    # Loop guard
    def test_gives_up_after_two_reminders(self):
        self.write("feature.py", BIG)
        self.assertBlocked(self.stop())
        self.assertBlocked(self.stop(active=True))
        self.assertWarned(self.stop(active=True), "still missing")
        self.assertSilent(self.stop())

    def test_unwritable_state_cannot_loop(self):
        self.write("feature.py", BIG)
        state = self.root / ".git/knowledge-update"
        for file in state.iterdir():
            file.unlink()
        state.rmdir()
        state.write_text("not a folder")
        self.assertBlocked(self.stop())
        self.assertWarned(self.stop(active=True), "cannot store")

    def test_marker_needs_reason_and_ignores_code_fence(self):
        self.write("feature.py", BIG)
        self.assertBlocked(self.stop("Knowledge-Update: none"))
        self.assertBlocked(self.stop(
            "```\nKnowledge-Update: none - example\n```"))

    def test_fails_open(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        hook = str(self.root / ".claude/hooks/knowledge_update_gate.py")
        for stdin in ("not json", json.dumps({"hook_event_name": "Stop"})):
            run = subprocess.run(
                ["python3", hook], input=stdin, text=True, capture_output=True,
                env={**os.environ, "CLAUDE_PROJECT_DIR": outside.name})
            self.assertEqual(run.returncode, 0)
            self.assertIn("gate skipped", json.loads(run.stdout)["systemMessage"])

    def test_off_switch_and_index_untouched(self):
        self.write("feature.py", BIG)
        self.assertSilent(self.stop(env={"KNOWLEDGE_UPDATE_GATE": "off"}))
        self.stop()
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_repository_without_commits(self):
        subprocess.run(["rm", "-rf", str(self.root / ".git")], check=True)
        self.git("init", "-q")
        self.assertBlocked(self.stop(session_id="new"))


if __name__ == "__main__":
    unittest.main()
