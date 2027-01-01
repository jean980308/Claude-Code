#!/usr/bin/env python3
"""Knowledge Update gate (Claude Code SessionStart + Stop hook).

SessionStart records a content snapshot of the work tree. Stop compares against
it and, if the work looks worth recording but is not, asks Claude (at most
MAX_BLOCKS times) to settle it. The hook only detects *signals*; Claude makes
the final call by writing a record or ending its reply with one line:

    Knowledge-Update: done - <record path or URL>
    Knowledge-Update: none - <reason>
    Knowledge-Update: blocked - <reason>

Any internal error lets the turn end: a broken gate must not trap a session.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KU_DIR = "docs/ai/knowledge-updates"
NOT_RECORDS = {"README.md", "TEMPLATE.md"}
METADATA = ("Task ID", "Date", "AI Platform", "Project", "RDD Version", "Status")
SECTIONS = ("Research Findings", "Verified Design Patterns",
            "Technical Decisions", "Failed Approaches", "Testing Results",
            "New Knowledge", "Corrected Knowledge", "Unverified Hypotheses",
            "References & Evidence", "Protocol Improvement Proposals",
            "Next Actions")

MAX_BLOCKS = 2         # reminders per piece of unsettled work
MIN_CODE_LINES = 40    # added + deleted, non-document files
MIN_CODE_FILES = 4
MIN_DOC_LINES = 80
MIN_RESEARCH = 3       # web lookups since the last settled stop
MIN_TERMS = 2          # distinct decision/finding terms in the final message
STATE_TTL = 30 * 86400

DOC_EXT = {".md", ".txt", ".rst", ".adoc"}
LOCKFILES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
             "uv.lock", "Cargo.lock", "go.sum"}
TERMS = (r"根因|root cause", r"決定採用|技術決策|design decision|we decided",
         r"實測|驗證結果|benchmark(?:ed|s)? show", r"失敗原因|踩坑|pitfall",
         r"workaround|繞過方法")
MARKER = re.compile(
    r"^[\s>*_`-]*Knowledge-Update[*_`]*\s*[:：][\s*_`]*(done|none|blocked)\b"
    r"[\s*_`]*(?:[-–—:：]+\s*(.*))?$", re.I | re.M)


def git(root, *args, **env):
    run = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.quotePath=false",
         "-c", "core.safecrlf=false", *args],
        cwd=root, env={**os.environ, **env}, stdin=subprocess.DEVNULL,
        capture_output=True, timeout=20)
    if run.returncode:
        raise RuntimeError(run.stderr.decode(errors="replace").strip())
    return run.stdout.decode(errors="surrogateescape")


def snapshot(root):
    """Tree id of tracked + untracked (non-ignored) content, index untouched."""
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp, "index")
        real = Path(root, git(root, "rev-parse", "--git-path", "index").strip())
        if real.exists():
            index.write_bytes(real.read_bytes())
        env = {"GIT_INDEX_FILE": str(index)}
        git(root, "add", "-A", "--", ".", **env)
        return git(root, "write-tree", **env).strip()


def head_tree(root):
    try:
        return git(root, "rev-parse", "--verify", "HEAD^{tree}").strip()
    except RuntimeError:  # no commit yet
        return git(root, "hash-object", "-t", "tree", "-w",
                   "--stdin").strip()


def state_path(root, session):
    folder = Path(root, git(root, "rev-parse", "--git-path",
                            "knowledge-update").strip())
    return folder / (re.sub(r"[^\w-]", "_", session or "unknown") + ".json")


def load(path):
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, state):
    """True only if the state really reached disk; the loop guard relies on it."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        for old in path.parent.glob("*.json"):
            if time.time() - old.stat().st_mtime > STATE_TTL:
                old.unlink()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
        tmp.replace(path)
        return True
    except OSError:
        return False


def changes(root, base, now):
    """[(path, changed_lines, still_exists)] between two trees."""
    gone = set(git(root, "diff", "--no-renames", "--name-only", "-z",
                   "--diff-filter=D", base, now).split("\0"))
    out = []
    for row in git(root, "diff", "--no-renames", "--numstat", "-z",
                   base, now).split("\0"):
        if row:
            add, rem, path = row.split("\t", 2)
            lines = sum(int(n) for n in (add, rem) if n.isdigit())
            out.append((path, lines, path not in gone))
    return out


def is_record(path):
    return path.startswith(KU_DIR + "/") and path.endswith(".md") \
        and Path(path).name not in NOT_RECORDS


def record_problem(root, path):
    try:
        text = Path(root, path).read_text(encoding="utf-8", errors="replace")
    except OSError as err:
        return f"{path}: unreadable ({err.strerror})"
    heads = [m.start() for m in re.finditer(r"^#{1,6}\s", text, re.M)]
    bodies = {}
    for start, end in zip(heads, heads[1:] + [len(text)]):
        head, _, body = text[start:end].partition("\n")
        for name in SECTIONS:
            if name in head:
                bodies[name] = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
    bad = [name for name in METADATA if not re.search(
        rf"^- {re.escape(name)}:[ \t]*\S", text, re.M)]
    bad += [name for name in SECTIONS if not bodies.get(name)]
    return f"{path}: missing or empty: {', '.join(bad)}" if bad else None


def kb_problem(root):
    """Real write probe; os.access() is meaningless for root and ACLs."""
    target = Path(root, KU_DIR)
    while not target.exists() and target != Path(root):
        target = target.parent
    try:
        with tempfile.NamedTemporaryFile(dir=target, prefix=".ku-probe-"):
            return None
    except OSError as err:
        return f"{target}: {err.strerror}"


def research_calls(transcript, offset):
    """Web lookups after byte offset. The format is internal: best effort."""
    count = 0
    try:
        with open(transcript, "rb") as handle:
            handle.seek(offset)
            for raw in handle:
                try:
                    content = json.loads(raw)["message"]["content"]
                    for block in content:
                        if block.get("type") == "tool_use" and (
                                block.get("name") in ("WebSearch", "WebFetch")
                                or (block.get("input") or {}).get(
                                    "subagent_type") == "web-fetch"):
                            count += 1
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
    except (OSError, TypeError):
        pass
    return count


def size(path):
    try:
        return os.path.getsize(path)
    except (OSError, TypeError):
        return 0


def signals(files, research, message):
    found = []
    files = [f for f in files if not f[0].startswith(KU_DIR + "/")
             and Path(f[0]).name not in LOCKFILES]
    docs = [f for f in files if Path(f[0]).suffix.lower() in DOC_EXT]
    code = [f for f in files if f not in docs]
    code_lines, doc_lines = (sum(f[1] for f in g) for g in (code, docs))
    if code_lines >= MIN_CODE_LINES or len(code) >= MIN_CODE_FILES:
        found.append(f"code: {len(code)} file(s), {code_lines} changed line(s)")
    if doc_lines >= MIN_DOC_LINES:
        found.append(f"documents: {len(docs)} file(s), {doc_lines} changed line(s)")
    if research >= MIN_RESEARCH:
        found.append(f"research: {research} web lookups")
    if sum(bool(re.search(t, message, re.I)) for t in TERMS) >= MIN_TERMS:
        found.append("reply states decisions / verified findings")
    return found


def verdict(message):
    """Last marker line outside fenced code; it must carry a reason."""
    plain = re.sub(r"^\s*```.*?^\s*```", "", message, flags=re.S | re.M)
    hits = MARKER.findall(plain)
    if not hits:
        return None, ""
    kind, note = hits[-1]
    note = (note or "").strip(" \t*_`")
    return (kind.lower(), note) if note else (None, "")


def reminder(found, problems):
    text = ("Knowledge Update gate (Definition of Done). Signals: "
            + "; ".join(found) + ".\n")
    if problems:
        text += "Record problem: " + "; ".join(problems) + "\n"
    return text + (
        "Before ending, settle it in one of these ways:\n"
        f"1. Reusable knowledge: write {KU_DIR}/YYYY-MM-DD-<slug>.md from "
        "TEMPLATE.md. If this work was already committed, commit (and push, "
        "where that was already asked for) the record too.\n"
        "2. Nothing reusable: end the reply with "
        "'Knowledge-Update: none - <reason>'.\n"
        "3. Saving is denied or unavailable: end the reply with "
        "'Knowledge-Update: blocked - <reason>'. Do not work around "
        "permissions.\n"
        "Your last message must still contain the full answer for the user.")


def stop(root, event):
    message = event.get("last_assistant_message") or ""
    transcript = event.get("transcript_path")
    if event.get("permission_mode") == "plan":
        return None  # read-only mode; judged once work resumes

    path = state_path(root, event.get("session_id"))
    state = load(path)
    now = snapshot(root)
    try:
        files = changes(root, state.get("tree") or head_tree(root), now)
    except RuntimeError:  # baseline object was garbage collected
        files = changes(root, head_tree(root), now)
    end = size(transcript)
    offset = state.get("offset", 0)
    found = signals(files, research_calls(transcript, offset), message)

    def settle(note=None):
        save(path, {"tree": now, "offset": end, "blocks": 0})
        return {"systemMessage": note} if note else None

    records = [p for p, _, exists in files if exists and is_record(p)]
    problems = [p for p in (record_problem(root, r) for r in records) if p]
    kind, note = verdict(message)

    if records and not problems:
        return settle()
    if kind == "done" and re.search(r"https?://\S+", note):
        return settle()  # external knowledge base; the URL cannot be checked
    if kind == "done":
        problems = problems or [f"no new or changed record under {KU_DIR}/"]
        found = found or ["reply claims a Knowledge Update"]
    if kind == "none":
        return settle()
    if kind == "blocked":
        return settle(f"Knowledge Update not saved: {note}")
    if problems:
        found = found or ["incomplete record"]
    if not found:
        # Keep the old tree so that small edits add up across turns.
        save(path, {**state, "tree": state.get("tree") or head_tree(root),
                    "offset": end, "blocks": 0})
        return None

    denied = kb_problem(root)
    if denied:
        return settle(f"Knowledge Update not saved, knowledge base is not "
                      f"writable ({denied}). Signals: {'; '.join(found)}")
    blocks = state.get("blocks", 0)
    if blocks >= MAX_BLOCKS:
        return settle(f"Knowledge Update still missing after {blocks} "
                      f"reminders; letting the turn end. "
                      f"Signals: {'; '.join(found)}")
    saved = save(path, {"tree": state.get("tree") or head_tree(root),
                        "offset": offset, "blocks": blocks + 1})
    if not saved and event.get("stop_hook_active"):
        return {"systemMessage": "Knowledge Update gate cannot store its "
                                 "state; letting the turn end."}
    return {"decision": "block", "reason": reminder(found, problems)}


def main():
    if os.environ.get("KNOWLEDGE_UPDATE_GATE", "").lower() == "off":
        return
    try:
        event = json.load(sys.stdin)
        root = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or "."
        root = git(root, "rev-parse", "--show-toplevel").strip()
        if event.get("hook_event_name") == "SessionStart":
            path = state_path(root, event.get("session_id"))
            if not load(path):  # resume and compact keep the first baseline
                save(path, {"tree": snapshot(root), "blocks": 0,
                            "offset": size(event.get("transcript_path"))})
            return
        result = stop(root, event)
    except Exception as err:  # fail open, visibly
        result = {"systemMessage": f"Knowledge Update gate skipped: {err}"}
    if result:
        print(json.dumps(result))


if __name__ == "__main__":
    main()
