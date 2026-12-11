"""dream: nightly proposals for the rules Art's coding agents load, from what he told them that day."""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import collect  # noqa: E402
from lib import GLOBAL, SECRET_KEY, apply_edit, matches_decision, pick_best, project_of, scrub, verify  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = Path(os.environ.get("DREAM_PROJECTS", Path.home() / "Documents/projects"))
STATE = Path(os.environ.get("DREAM_HOME", Path.home() / ".local/state/dream"))
DENIED = STATE / "denied.jsonl"
APPROVED = STATE / "approved.jsonl"
GLOBAL_PATH = "agents/AGENTS.md"
NOT_SECRET = re.compile(r"^(true|false|\d+|https?://[^/]*/?)$", re.I)

PROPOSER = """You read a day of Art's messages to his coding agents (Claude Code and Codex, across all his projects and machines) and propose small edits to the rule files those agents load, so Art never has to say the same thing twice.

Find the moments where Art corrected an agent, repeated something he had already told an agent, or was annoyed (terse pushback, "no", "again", "i said", "why did you", caps, swearing). Group them into patterns. For each pattern a standing rule would have prevented, propose ONE small edit to ONE of the files given.

Where a rule goes:
- `global:AGENTS.md` is loaded by every agent in every project on every machine. Put a rule there when it is about how Art works with agents in general (how to reply, when to ask, what "done" means), whichever project it came up in. If it is empty, start it with old_string "".
- `<project>:<path>` files belong to one codebase. Its AGENTS.md or CLAUDE.md is loaded by every session in that project, so only put near-universal rules for that codebase there; otherwise use the handbook page or skill the task reaches.
- Don't put the same rule in two places. If a project file already says it, and it applies everywhere, a proposal can move it: one edit to global (old_string "" only when global is empty) is better than duplicating.

Rules:
- Quote Art's exact words as evidence, copied verbatim from an [Art] turn (a full phrase, not a fragment). [agent] text is the agent: never quote it. Code checks every quote; a paraphrase drops the proposal. No quote, no proposal.
- old_string is copied byte-for-byte from the file as given and appears in it exactly once; new_string replaces it. Keep the edit small: a line or two. Sharpening or replacing an existing line beats adding one; a net-shorter edit is best.
- Skip one-off feedback on a single task (a specific bug, taste on one screen); things a file already says clearly, unless that line evidently isn't working, in which case rewrite it; rules a lint or hook could enforce; anything matching the denied or already-accepted lists.
- Match the files' voice: plain, short, direct. No em dashes, no emojis.
- At most 10 proposals, best first. None is a fine answer for a quiet day."""

JUDGE = """You are the second reviewer for "dreaming": another model read a day of Art's coding-agent sessions and proposed edits to the rule files his agents load. Code has already checked that each quote is Art's own words and each edit applies cleanly. Judge each proposal; Art sees only the best few and approves or denies each by hand.

Score 1-10 on: is it a real pattern Art would recognise (repeated, or a sharp correction) rather than a one-off; would this exact edit change what an agent does next time; is it in the right file (global:AGENTS.md reaches every agent everywhere, so only rules about working with Art in general belong there; a project's AGENTS.md is loaded by every session in that project); is it small and not a duplicate of what a file already says; does it avoid anything Art already denied (denials and his reasons are listed). keep=false for anything you would not put in front of him. Be strict: an empty morning beats a noisy one."""

_STR = {"type": "string"}
PROPOSAL_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["proposals"],
    "properties": {"proposals": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["title", "pattern", "quotes", "file", "old_string", "new_string", "why"],
        "properties": {
            "title": _STR, "pattern": _STR, "file": _STR, "old_string": _STR, "new_string": _STR, "why": _STR,
            "quotes": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                  "required": ["text"], "properties": {"text": _STR}}},
        }}}},
}
VERDICT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["verdicts"],
    "properties": {"verdicts": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["index", "score", "keep", "reason"],
        "properties": {"index": {"type": "integer"}, "score": {"type": "integer"}, "keep": {"type": "boolean"}, "reason": _STR},
    }}},
}


class DreamError(Exception):
    pass


def sh(*args: str, cwd: Path | None = None, input: str | None = None, timeout: int = 2400) -> str:
    r = subprocess.run(args, cwd=cwd, input=input, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise DreamError(f"{' '.join(args[:3])} failed ({r.returncode}): {(r.stderr or r.stdout)[-2000:]}")
    return r.stdout


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(row) + "\n")


# ---- collect --------------------------------------------------------------------------------


def machines() -> list[str]:
    out = []
    for line in (ROOT / "machines").read_text().splitlines():
        cols = line.split()
        if cols and not line.startswith("#") and "windows" not in (cols[3] if len(cols) > 3 else ""):
            out.append(cols[0])
    return out


def gather(days: float, local_only: bool) -> tuple[list[dict], list[str]]:
    here = socket.gethostname().split(".")[0]
    sessions, notes = [], []
    for m in [here] if local_only else machines():
        try:
            if m == here:
                got = collect.collect(days, m)
            else:
                out = sh("ssh", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", m,
                         f"python3 - '{json.dumps({'days': days, 'machine': m})}'",
                         input=(Path(collect.__file__)).read_text(), timeout=300)
                got = [json.loads(line) for line in out.splitlines() if line.strip()]
            sessions += got
            notes.append(f"{m} {len(got)}")
        except (DreamError, subprocess.TimeoutExpired) as e:
            notes.append(f"{m} unreachable")
            print(f"{m}: {str(e)[:200]}", file=sys.stderr)
    return sessions, notes


def secret_values() -> list[str]:
    values: set[str] = set()
    paths = [Path.home() / ".config/box/ntfy-topic", Path.home() / ".config/agentbox/ntfy-topic"]
    for repo in PROJECTS.glob("*"):
        paths += [p for p in [*repo.glob(".env*"), *repo.glob("apps/*/.env*")] if not p.name.endswith(".example")]
    for p in paths:
        if not p.is_file():
            continue
        for line in p.read_text(errors="replace").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                values.add(line.split("=", 1)[1].strip().strip("'\""))
            elif p.name == "ntfy-topic":
                values.add(line.strip())
    values |= {v for k, v in os.environ.items() if SECRET_KEY.search(k)}
    return [v for v in values if len(v) >= 8 and not NOT_SECRET.match(v)]


# ---- rule files -----------------------------------------------------------------------------


def default_branch(repo: Path) -> str:
    sh("git", "fetch", "--quiet", "origin", cwd=repo)
    ref = subprocess.run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=repo,
                         capture_output=True, text=True).stdout.strip()
    return ref or "origin/main"


def repo_rule_files(project: str) -> dict[str, str]:
    repo = PROJECTS / project
    if not (repo / ".git").exists():
        return {}
    base = default_branch(repo)
    lock: set[str] = set()
    lock_file = sh("git", "ls-tree", "--name-only", base, "skills-lock.json", cwd=repo).strip()
    if lock_file:
        lock = set(json.loads(sh("git", "show", f"{base}:skills-lock.json", cwd=repo)).get("skills", {}))
    files = {}
    for row in sh("git", "ls-tree", "-r", base, cwd=repo).splitlines():
        meta, path = row.split("\t", 1)
        if not meta.startswith("100644"):
            continue  # symlinks (CLAUDE.md -> AGENTS.md) and binaries
        parts = path.split("/")
        ok = (
            path in ("AGENTS.md", "CLAUDE.md")
            or (len(parts) == 3 and path.startswith("docs/handbook/") and path.endswith(".md"))
            or (len(parts) == 4 and parts[0] in (".agents", ".claude") and parts[1] == "skills"
                and parts[3] == "SKILL.md" and parts[2] not in lock)
        )
        if ok:
            files[f"{project}:{path}"] = sh("git", "show", f"{base}:{path}", cwd=repo)
    return files


def global_rules() -> str:
    base = default_branch(ROOT)
    r = subprocess.run(["git", "show", f"{base}:{GLOBAL_PATH}"], cwd=ROOT, capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def target(file_id: str) -> tuple[Path, str]:
    """Repo and path a file id edits."""
    project, path = file_id.split(":", 1)
    return (ROOT, GLOBAL_PATH) if project == GLOBAL else (PROJECTS / project, path)


# ---- models ---------------------------------------------------------------------------------


def decisions_text(label: str, rows: list[dict]) -> str:
    if not rows:
        return f"## {label}\n(none)"
    lines = [f"- {d['date']} {d['file']}: {d['title']}" + (f" (Art: {d['reason']})" if d.get("reason") else "")
             + f"\n  +{json.dumps(d['new_string'])[:300]}" for d in rows[-60:]]
    return f"## {label}\n" + "\n".join(lines)


def render_corpus(sessions: list[dict]) -> str:
    out = []
    for s in sessions:
        out.append(f"### session {s['id'][:8]} ({s['machine']}, {s['project'] or 'no project'}, {s['runtime']})")
        for t in s["turns"]:
            if t["prev"]:
                out.append(f"[agent, end of its last reply]: …{t['prev']}")
            out.append(f"[Art]: {t['user']}")
        out.append("")
    return "\n".join(out)


def propose(corpus: str, files: dict[str, str], run_dir: Path) -> list[dict]:
    prompt = "\n\n".join([
        "# Rule files (each project's default branch; global:AGENTS.md is box's agents/AGENTS.md)",
        *[f"=== FILE: {k} ===\n{v}\n=== END FILE ===" for k, v in files.items()],
        decisions_text("Denied before (never propose these again)", read_jsonl(DENIED)),
        decisions_text("Already accepted", read_jsonl(APPROVED)),
        "# Today's sessions (Art's typed turns, secrets scrubbed)",
        corpus,
    ])
    out = sh("claude", "-p", "--no-session-persistence", "--tools", "", "--setting-sources", "user",
             "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--disable-slash-commands",
             "--system-prompt", PROPOSER, "--output-format", "json",
             "--json-schema", json.dumps(PROPOSAL_SCHEMA), "--model", "opus",
             cwd=run_dir, input=prompt)
    parsed = json.loads(out)
    if parsed.get("is_error") or not parsed.get("structured_output"):
        raise DreamError(f"proposer failed: {parsed.get('result') or out[:500]}")
    return parsed["structured_output"]["proposals"]


def judge(candidates: list[dict], sessions: list[dict], files: dict[str, str], run_dir: Path) -> list[dict]:
    def context(q: dict) -> str:
        s = next((x for x in sessions if x["id"] == q["session"]), None)
        t = next((t for t in s["turns"] if q["text"][:40] in t["user"]), None) if s else None
        return f"   (the agent had just said: …{t['prev'][-400:]})" if t and t["prev"] else ""

    touched = sorted({p["file"] for p in candidates})
    prompt = "\n\n".join([
        JUDGE,
        *[f"=== FILE: {f} ===\n{files[f]}\n=== END FILE ===" for f in touched],
        decisions_text("Denied before", read_jsonl(DENIED)),
        "# Proposals",
        *[f"## [{i}] {p['title']}\nfile: {p['file']}\npattern: {p['pattern']}\nwhy: {p['why']}\nArt said:\n"
          + "\n".join(f"> {q['text']}\n{context(q)}" for q in p["quotes"])
          + f"\nold_string:\n{p['old_string']}\nnew_string:\n{p['new_string']}" for i, p in enumerate(candidates)],
    ])
    schema, out = run_dir / "verdict.schema.json", run_dir / "verdicts.json"
    schema.write_text(json.dumps(VERDICT_SCHEMA))
    sh("codex", "exec", "--ephemeral", "--skip-git-repo-check", "-s", "read-only", "--ignore-rules",
       "--output-schema", str(schema), "-o", str(out), "-", cwd=run_dir, input=prompt)
    return json.loads(out.read_text())["verdicts"]


# ---- render ---------------------------------------------------------------------------------


def diff_of(p: dict, before: str) -> str:
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d, "a"), Path(d, "b")
        a.write_text(before)
        b.write_text(apply_edit(before, p["old_string"], p["new_string"]))
        label = p["file"].replace(":", "/", 1)
        return subprocess.run(["diff", "-u", "--label", f"a/{label}", "--label", f"b/{label}", str(a), str(b)],
                              capture_output=True, text=True).stdout


def no_mention(s: str) -> str:
    return re.sub(r"@(?=\w)", "&#64;", s)


def render(night: dict, files: dict[str, str], dropped: list[str], stats: str) -> str:
    parts = [f"# Dream {night['date']}", stats, ""]
    if not night["proposals"]:
        parts.append("Nothing worth your time tonight.")
    for i, p in enumerate(night["proposals"], 1):
        where = "every agent, every project" if p["file"].startswith(f"{GLOBAL}:") else p["file"].split(":")[0]
        parts += [f"## {i}. {p['title']}", f"`{p['file']}` ({where}) · judge {p['score']}/10: {p['judge']}", "",
                  p["pattern"], ""]
        parts += [f"> {no_mention(q['text'])}".replace("\n", "\n> ") + f"\n> <sub>{q['machine']} {q['session'][:8]}</sub>\n"
                  for q in p["quotes"]]
        parts += [f"Why: {p['why']}", "", "```diff", diff_of(p, files.get(p["file"], "")).rstrip(), "```", ""]
    if dropped:
        parts += ["<details><summary>Dropped</summary>", "", *[f"- {d}" for d in dropped], "", "</details>"]
    parts += ["", "Reply `approve 1 3`, `deny 2 <why>`. Denials are remembered."]
    return "\n".join(parts)


# ---- commands -------------------------------------------------------------------------------


def cmd_run(args) -> None:
    day = date.today().isoformat()
    run_dir = STATE / day
    run_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    raw, reach = gather(args.days, args.local_only)
    values = secret_values()
    sessions = []
    for s in raw:
        s["turns"] = [{**t, "user": scrub(t["user"], values), "prev": scrub(t["prev"], values)} for t in s["turns"]]
        if any("Nightly dream run" in t["user"] for t in s["turns"]):
            continue  # the dream's own thread
        s["project"] = project_of(s["cwd"])
        sessions.append(s)
    corpus = render_corpus(sessions)
    (run_dir / "corpus.md").write_text(corpus)
    turns = sum(len(s["turns"]) for s in sessions)
    projects = sorted({s["project"] for s in sessions if s["project"]})
    print(f"{len(sessions)} sessions, {turns} turns, {len(corpus) // 1000} KB scrubbed ({', '.join(reach)})")

    files = {f"{GLOBAL}:AGENTS.md": global_rules()}
    for project in projects:
        files.update(repo_rule_files(project))
    past = read_jsonl(DENIED) + read_jsonl(APPROVED)
    dropped, verified = [], []
    for p in propose(corpus, files, run_dir) if turns else []:
        v, why = verify(p, sessions, files)
        if not v:
            dropped.append(f"{p['title']}: {why}")
            continue
        seen = matches_decision(v, past)
        if seen:
            dropped.append(f"{p['title']}: too close to \"{seen['title']}\" ({'denied' if seen.get('reason') else 'accepted'} {seen['date']})")
            continue
        verified.append(v)
    print(f"{len(verified)} passed the checks, {len(dropped)} dropped")

    verdicts = [v for v in (judge(verified, sessions, files, run_dir) if verified else [])
                if 0 <= v["index"] < len(verified)]
    best = pick_best(verdicts, args.keep, args.min_score)
    proposals = [{**verified[v["index"]], "score": v["score"], "judge": v["reason"]} for v in best]
    chosen = {v["index"] for v in best}
    dropped += [f"{verified[v['index']]['title']}: judge {v['score']}/10, {v['reason']}" for v in verdicts if v["index"] not in chosen]
    night = {"date": day, "proposals": proposals}
    (run_dir / "proposals.json").write_text(json.dumps(night, indent=2))
    stats = (f"{len(sessions)} sessions across {', '.join(reach)}; {turns} of Art's turns; projects: "
             f"{', '.join(projects) or 'none'}. {int(time.time() - started)}s.")
    md = render(night, files, dropped, stats)
    (run_dir / "proposals.md").write_text(md)
    print(f"\n{md}\n\n{run_dir / 'proposals.md'}")


def load_night(day: str | None) -> dict:
    if not day:
        nights = sorted(p.parent.name for p in STATE.glob("*/proposals.json"))
        if not nights:
            raise DreamError(f"no dream yet in {STATE}; run `dream run`")
        day = nights[-1]
    path = STATE / day / "proposals.json"
    if not path.exists():
        raise DreamError(f"no proposals for {day}")
    return json.loads(path.read_text())


def pick(night: dict, numbers: list[int]) -> list[tuple[int, dict]]:
    if not numbers:
        raise DreamError("name the proposals by number, e.g. `dream approve 1 3`")
    out = []
    for n in numbers:
        if not 1 <= n <= len(night["proposals"]):
            raise DreamError(f"no proposal {n} on {night['date']} (has {len(night['proposals'])})")
        out.append((n, night["proposals"][n - 1]))
    return out


def decision(night: dict, p: dict, **extra) -> dict:
    keep = ("title", "file", "old_string", "new_string", "quotes")
    return {"date": night["date"], **{k: p[k] for k in keep}, **extra}


def cmd_approve(args) -> None:
    night = load_night(args.date)
    chosen = pick(night, args.numbers)
    by_repo: dict[Path, list[tuple[int, dict]]] = {}
    for n, p in chosen:
        by_repo.setdefault(target(p["file"])[0], []).append((n, p))
    for repo, items in by_repo.items():
        base = default_branch(repo)
        branch = f"dream/{night['date']}-{'-'.join(str(n) for n, _ in items)}"
        wt = STATE / night["date"] / f"wt-{repo.name}-{int(time.time())}"
        sh("git", "worktree", "add", "--quiet", "-b", branch, str(wt), base, cwd=repo)
        try:
            for _, p in items:
                path = wt / target(p["file"])[1]
                content = path.read_text() if path.exists() else ""
                if p["old_string"] and content.count(p["old_string"]) != 1:
                    raise DreamError(f"{p['file']} changed since the dream; \"{p['title']}\" no longer applies")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(apply_edit(content, p["old_string"], p["new_string"]))
                quotes = "\n".join("> " + q["text"].replace("\n", "\n> ") for q in p["quotes"])
                sh("git", "add", str(path), cwd=wt)
                sh("git", "commit", "--quiet", "-m", f"{p['title']}\n\nArt said:\n{quotes}", cwd=wt)
            sh("git", "push", "--quiet", "-u", "origin", branch, cwd=wt)
            body = "\n".join([f"Rule edits from the {night['date']} dream, each approved by Art.", ""] + [
                line for _, p in items for line in
                [f"### {p['title']}", f"`{p['file']}`: {p['why']}", "",
                 *["> " + no_mention(q["text"]).replace("\n", "\n> ") for q in p["quotes"]], ""]])
            title = items[0][1]["title"] if len(items) == 1 else f"Agent rules from the {night['date']} dream ({len(items)} edits)"
            url = sh("gh", "pr", "create", "--base", base.split("/", 1)[1], "--head", branch,
                     "--title", title, "--body", body, cwd=wt).strip()
            for _, p in items:
                append_jsonl(APPROVED, decision(night, p, pr=url))
            print(url)
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", str(wt)], cwd=repo, capture_output=True)


def cmd_deny(args) -> None:
    night = load_night(args.date)
    for n, p in pick(night, args.numbers):
        append_jsonl(DENIED, decision(night, p, reason=args.reason or "denied"))
        print(f"denied {n}: {p['title']}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="dream", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="collect, scrub, propose, judge; write the morning note")
    r.add_argument("--days", type=float, default=1)
    r.add_argument("--local-only", action="store_true")
    r.add_argument("--keep", type=int, default=5)
    r.add_argument("--min-score", type=int, default=6)
    s = sub.add_parser("show", help="print a night's proposals (default: latest)")
    s.add_argument("--date")
    a = sub.add_parser("approve", help="apply proposals on a branch per repo and open the PRs")
    a.add_argument("numbers", type=int, nargs="*")
    a.add_argument("--date")
    d = sub.add_parser("deny", help="remember a denial so it never comes back")
    d.add_argument("numbers", type=int, nargs="*")
    d.add_argument("--reason")
    d.add_argument("--date")
    args = ap.parse_args()
    try:
        if args.cmd == "run":
            cmd_run(args)
        elif args.cmd == "show":
            print((STATE / load_night(args.date)["date"] / "proposals.md").read_text())
        elif args.cmd == "approve":
            cmd_approve(args)
        else:
            cmd_deny(args)
    except DreamError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
