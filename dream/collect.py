"""Art's typed turns from this machine's Claude Code and Codex sessions, as JSON lines.

`dream` imports this on the machine it runs on and pipes this same file to `python3 -` on
the others over ssh, so it stays stdlib-only and Python 3.9 (the Mac's).
"""
from __future__ import annotations

import json
import re
import socket
import sys
import time
from pathlib import Path

NOISE = re.compile(
    r"^(<local-command|<system-reminder>|Caveat:|\[Request interrupted|<task-notification>"
    r"|This session is being continued|Note: the T3 server restarted|Update on pull request"
    r"|Continue where you left off|Overnight papercut refill|Nightly dream run"
    r"|# AGENTS\.md instructions|<skill>|<environment_context>|<user_instructions>|<turn_aborted>)"
)
# A session whose first turn is one of these was started by another agent, not Art.
DELEGATED = re.compile(r"^(Delegated task node:|Act as the implementation sub-agent)")
REMINDER = re.compile(r"<system-reminder>[\s\S]*?</system-reminder>")
COMMAND_NAME = re.compile(r"<command-name>([^<]*)</command-name>")
COMMAND_ARGS = re.compile(r"<command-args>([\s\S]*?)</command-args>")
TEXT_TYPES = {"text", "input_text", "output_text"}
USER_MAX = 4000
TAIL = 600


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = []
    for c in content:
        if not isinstance(c, dict):
            continue
        if c.get("type") in TEXT_TYPES and c.get("text"):
            parts.append(c["text"])
        elif c.get("type") == "image":
            parts.append("[image]")
    return "\n".join(parts)


def typed(raw: str) -> str | None:
    name = COMMAND_NAME.search(raw)
    if name and name.group(1).strip():
        args = COMMAND_ARGS.search(raw)
        a = args.group(1).strip() if args else ""
        return f"{name.group(1).strip()} {a}".strip()
    text = REMINDER.sub("", raw).strip()
    if not text or NOISE.match(text) or text.startswith("<command-"):
        return None
    return text


def _lines(path: Path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                continue  # a live session's half-written last line


def _new(path: Path, runtime: str) -> dict:
    return {"id": path.stem, "runtime": runtime, "cwd": "", "start": "", "delegated": False, "turns": []}


def _add(s: dict, ts: str, raw: str, last: str) -> bool:
    text = typed(raw)
    if not text:
        return False
    if DELEGATED.match(text):
        if not s["turns"]:
            s["delegated"] = True
        return False
    s["turns"].append({"ts": ts, "user": text[:USER_MAX], "prev": last[-TAIL:]})
    return True


def parse_claude(path: Path) -> dict:
    s = _new(path, "claude")
    last = ""
    for d in _lines(path):
        if d.get("isSidechain"):
            continue
        if not s["cwd"] and isinstance(d.get("cwd"), str):
            s["cwd"], s["start"] = d["cwd"], str(d.get("timestamp", ""))
        content = (d.get("message") or {}).get("content")
        if d.get("type") == "assistant":
            t = text_of(content)
            if t.strip():
                last = t
        elif d.get("type") == "user" and not d.get("isMeta"):
            if isinstance(content, list) and any(isinstance(c, dict) and c.get("type") == "tool_result" for c in content):
                continue
            if _add(s, str(d.get("timestamp", "")), text_of(content), last):
                last = ""
    return s


def parse_codex(path: Path) -> dict:
    s = _new(path, "codex")
    last = ""
    for d in _lines(path):
        p = d.get("payload") or {}
        if d.get("type") == "session_meta":
            s["id"], s["cwd"] = str(p.get("id") or s["id"]), str(p.get("cwd") or "")
            s["start"] = str(p.get("timestamp") or d.get("timestamp") or "")
        if d.get("type") != "response_item" or p.get("type") != "message":
            continue
        t = text_of(p.get("content")).strip()
        if p.get("role") == "assistant" and t:
            last = t
        elif p.get("role") == "user" and _add(s, str(d.get("timestamp", "")), t, last):
            last = ""
    return s


def _recent(root: Path, cutoff: float, pattern: str) -> list[Path]:
    if not root.is_dir():
        return []
    return [p for p in root.glob(pattern) if p.is_file() and p.stat().st_mtime >= cutoff]


def collect(days: float, machine: str | None = None) -> list[dict]:
    machine = machine or socket.gethostname().split(".")[0]
    cutoff = time.time() - days * 86400
    home = Path.home()
    sessions = [parse_claude(p) for p in _recent(home / ".claude/projects", cutoff, "*/*.jsonl")]
    sessions += [parse_codex(p) for p in _recent(home / ".codex/sessions", cutoff, "**/*.jsonl")]
    out = []
    for s in sessions:
        if s["delegated"] or not s["turns"]:
            continue
        s["machine"] = machine
        out.append(s)
    return out


if __name__ == "__main__":
    opts = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    for s in collect(float(opts.get("days", 1)), opts.get("machine")):
        sys.stdout.write(json.dumps(s) + "\n")
    sys.stdout.flush()
