"""The parts of dreaming that decide what is allowed through: secret scrub, quote check, denial match."""
from __future__ import annotations

import re

MASK = "[redacted]"
GLOBAL = "global"
MIN_QUOTE = 8

_NAME = r"[\w-]{0,40}(?:token|secret|passw(?:or)?d|pass(?:code|phrase)|api[-_]?key|apikey|private[-_]?key|credential|authorization|cookie)"
_PLAIN_WORD = re.compile(r"^[A-Za-z][a-z]*(?:[-.][a-z]+)*[.]?$")


def _keep_quotes(m: re.Match) -> str:
    v = m.group(2)
    return m.group(1) + (f"{v[0]}{MASK}{v[0]}" if v[:1] in ("'", '"') else MASK)


def _auth(m: re.Match) -> str:
    return m.group(0) if _PLAIN_WORD.match(m.group(2)) else f"{m.group(1)} {MASK}"


# Ported from revnu2's packages/core/src/secret-redaction.ts.
_SECRET_TEXT = [
    (re.compile(r"\b((?:proxy-)?authorization|set-cookie|cookie|x-api-key)(\s*:\s*)[^\"'\n]+", re.I), rf"\1\2{MASK}"),
    (re.compile(r"\b(bearer|basic)\s+([\w.~+/=-]{8,})", re.I), _auth),
    (re.compile(rf"(\"?{_NAME}\"?\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|[^\s\"',}}&]+)", re.I), _keep_quotes),
    (re.compile(rf"(--{_NAME}\s+)(?!-\D)(\S+)", re.I), _keep_quotes),
    (re.compile(rf"(\"?{_NAME}[\w-]{{0,40}}\"?\s*[:=]\s*)(?!\d+\b)(\"[^\"]*\"|'[^']*'|[^\s\"',}}&]+)", re.I), _keep_quotes),
    (re.compile(rf"(--{_NAME}[\w-]{{0,40}}\s+)(?![-\d])(\S+)", re.I), _keep_quotes),
    (re.compile(r"\b(passw(?:or)?d|passcode)(\s+(?:is|was)\s+)(?:\"[^\"]*\"|'[^']*'|\S+)", re.I), rf"\1\2{MASK}"),
    (re.compile(r"\bsk-[\w-]{16,}"), MASK),
    (re.compile(r"\b(?:rvp|rvc|whk)_[\w-]{32,}"), MASK),
    (re.compile(r"\b(?:gh[pousr]_|github_pat_)\w{20,}"), MASK),
    (re.compile(r"\bxox[abposr]-[\w-]{10,}"), MASK),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), MASK),
    (re.compile(r"\bAIza[\w-]{30,}"), MASK),
    (re.compile(r"\b(?:sk|rk)_(?:live|test)_\w{10,}"), MASK),
    (re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}"), MASK),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"), MASK),
]
SECRET_KEY = re.compile(r"token|secret|passw(or)?d|passcode|passphrase|api[-_]?key|private[-_]?key|credential|cookie|authorization", re.I)


def scrub(text: str, values: list[str]) -> str:
    for v in sorted(values, key=len, reverse=True):
        if len(v) >= 8:
            text = text.replace(v, MASK)
    for pattern, to in _SECRET_TEXT:
        text = pattern.sub(to, text)
    return text


_PROJECT = [re.compile(r"/\.t3/worktrees/([^/]+)/"), re.compile(r"/projects/([^/]+)")]


def project_of(cwd: str) -> str | None:
    for r in _PROJECT:
        m = r.search(cwd)
        if m:
            return m.group(1)
    return None


_CURLY = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})
_SPACES = re.compile(r"\s+")


def normalize(s: str) -> str:
    return _SPACES.sub(" ", s.translate(_CURLY)).strip()


def find_quote(text: str, sessions: list[dict]) -> dict | None:
    q = normalize(text)
    if len(q) < MIN_QUOTE:
        return None
    for s in sessions:
        if any(q in normalize(t["user"]) for t in s["turns"]):
            return s
    return None


def verify(p: dict, sessions: list[dict], files: dict[str, str]) -> tuple[dict | None, str]:
    """Returns (proposal with quotes pinned to their session, "") or (None, why it was dropped)."""
    content = files.get(p["file"])
    if content is None:
        return None, f"{p['file']} is not a rule file it may edit"
    if p["old_string"] == p["new_string"]:
        return None, "the edit changes nothing"
    if p["old_string"] == "":
        if content.strip():
            return None, "empty old_string only starts an empty file"
    elif content.count(p["old_string"]) != 1:
        return None, f"old_string found {content.count(p['old_string'])} times in {p['file']}"
    if not p["quotes"]:
        return None, "no quote"
    quotes = []
    for q in p["quotes"]:
        hit = find_quote(q["text"], sessions)
        if not hit:
            return None, f"quote is not something Art typed: \"{q['text'][:80]}\""
        quotes.append({"session": hit["id"], "machine": hit["machine"], "text": q["text"]})
    return {**p, "quotes": quotes}, ""


def apply_edit(content: str, old: str, new: str) -> str:
    if old == "":
        return (content.rstrip("\n") + "\n\n" if content.strip() else "") + new.rstrip("\n") + "\n"
    return content.replace(old, new, 1)


_WORD = re.compile(r"[a-z0-9']+")


def _added(old: str, new: str) -> set[str]:
    before = set(_WORD.findall(old.lower()))
    return {w for w in _WORD.findall(new.lower()) if w not in before}


def matches_decision(p: dict, past: list[dict], threshold: float = 0.5) -> dict | None:
    mine = _added(p["old_string"], p["new_string"])
    for d in past:
        if normalize(d["new_string"]) == normalize(p["new_string"]):
            return d
        theirs = _added(d["old_string"], d["new_string"])
        if d["file"] == p["file"] and mine and theirs:
            if len(mine & theirs) / len(mine | theirs) >= threshold:
                return d
    return None


def pick_best(verdicts: list[dict], count: int, min_score: int) -> list[dict]:
    kept = [v for v in verdicts if v["keep"] and v["score"] >= min_score]
    return sorted(kept, key=lambda v: -v["score"])[:count]
