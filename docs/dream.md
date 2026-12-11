# Dreaming

Every night at 04:00, `dream run` reads that day's Claude Code and Codex sessions from every
machine and every project. It looks for the moments Art corrected an agent, repeated himself or
got annoyed, and proposes at most 5 small edits to the rules those agents load, each one quoting
his exact words. Nothing is applied until he approves it.

```
dream run [--days 1] [--local-only]   collect, scrub, propose, judge, write the morning note
dream show [--date YYYY-MM-DD]        print a night's proposals (default: latest)
dream approve 1 3                     one PR per repo touched, one commit per edit, quotes in each commit
dream deny 2 --reason "..."           remember it; it never comes back
```

A T3 scheduled task on jarvis ("Nightly dream", 04:00) runs `dream run` and posts the note to
its thread. Art replies `approve 1 3` / `deny 2 <why>` there, and the agent runs the commands.
State (`<date>/proposals.json`, `corpus.md`, `denied.jsonl`, `approved.jsonl`) lives in
`~/.local/state/dream/` on the machine that runs it, never in a repo.

## What it can edit

- `global:AGENTS.md` = this repo's `agents/AGENTS.md`. `sync-skills` installs it hourly as
  `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md` on every machine, so every agent in every
  project loads it. It is for rules about working with Art in general. It doesn't exist until
  the first approved global rule creates it.
- In each project with a checkout in `~/Documents/projects/<name>` that showed up in that day's
  sessions: `AGENTS.md`/`CLAUDE.md` (not symlinks), `docs/handbook/*.md`, and
  `.agents/skills/*/SKILL.md` or `.claude/skills/*/SKILL.md`, except skills pinned in
  `skills-lock.json` (upstream copies a sync would overwrite). Each file is read from the
  project's default branch on origin.

A session's project comes from its working directory (`~/.t3/worktrees/<project>/…` or
`…/projects/<project>/…`). A session with no project can still produce a global rule.

## Why it's built this way

- **It lives in box, not in a product repo,** because it covers all of Art's agent work: every
  project, every machine, and the global rules. The first version was `bun dream` in revnu2
  (2026-12-11, PR #6531, closed); that version only saw revnu sessions and could only edit
  revnu's files.
- **Collection:** `dream/collect.py` is stdlib-only Python 3.9, so `dream` can pipe it to
  `python3 -` over ssh on every machine in `machines` (except windows), and the Mac doesn't need
  a checkout. It keeps only what Art typed, plus the end of the agent reply he was answering.
  Sessions started by another agent (delegated tasks) are skipped, and so is the dream's own
  thread (its prompt starts "Nightly dream run").
- **Scrubbing** happens before either model sees anything: every value in
  `~/Documents/projects/*/.env*` and `apps/*/.env*`, the ntfy topic, secret-named env vars, and
  the token and header patterns ported from revnu2's `packages/core/src/secret-redaction.ts`.
  Only the scrubbed corpus is written to disk.
- **The quote check is code, not a prompt.** Each quote has to appear, after whitespace and
  curly-quote normalisation, in one of Art's typed turns. The agent's text doesn't count.
  `old_string` has to occur exactly once in the file on the default branch; an empty
  `old_string` is only accepted when the file is empty. Anything that fails is listed under
  "Dropped" in the note, so Art can see what the filter caught.
- **The proposer and the judge come from different vendors.** Claude Opus proposes; Codex judges
  with the brief "an empty morning beats a noisy one". Only scores of 6 or more are kept.
- **The proposer runs bare:** no tools, MCP, skills or settings beyond auth, and its session
  isn't saved. A plain `claude -p` loaded 432k tokens of user context ($1.73) for a one-line
  answer; this way the overhead is about 1k tokens, and its own session can't be read back the
  next night.
- **Denials are remembered twice.** Both models see every denial with Art's reason, and code
  drops any proposal whose added words overlap a denied edit to the same file by 50% or more.
  Approved edits are in the same list, so a rule still waiting in an open PR isn't proposed
  again.

## Left out

- Applying anything automatically, even a 10/10. Art said no.
- Customer-facing product agents (for example revnu's `apps/sandbox`). Their behaviour belongs to
  the customer's Memory, not to Art's dev rules.
- Rules a lint or hook could enforce. The proposer skips them; they belong in that repo's checks.
