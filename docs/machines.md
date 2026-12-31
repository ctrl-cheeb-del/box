# Agent box (skynet)

Renamed from art-M6-Ultra on 2026-10-02 (hostname, mDNS, Tailscale). Same machine, same T3 environment ID.

Art's always-on Linux box for running coding agents. Set up 2026-09-25.
Everything here is reachable from the Mac with the `box` script (`~/.local/bin/box`).

## The machine

- GMKtec M6 Ultra: Ryzen, 12 cores, 39 GB RAM, 937 GB NVMe
- Ubuntu 26.04.1 LTS Desktop, user `art`, hostname `skynet`
- Lives headless (no keyboard or monitor). **Wired** to the Hyperoptic router (enp3s0, 1 Gbps) since
  2026-09-25; Wi-Fi "MineShock Labs" stays connected as a fallback route.
- avahi only advertises the wired interface (`allow-interfaces=enp3s0,eno1`), so `skynet.local`
  never resolves to the Wi-Fi address. Wi-Fi jitter was what kept dropping RDP (0x200d).

## Reaching it

| From | How |
|---|---|
| Home network | `skynet.local` (mDNS; the IP changes, the name doesn't) |
| Anywhere | Tailscale, box IP `100.85.99.101`. Tailscale runs 24/7 on the box; on the Mac turn it on only when away |
| T3 Code (any network) | T3 Connect, account art@revnu.com, environment "skynet" |

`ssh agentbox` picks the right one automatically (see `~/.ssh/config`: a `Match exec` tries the
LAN name, otherwise Tailscale). SSH is key-only from this Mac (`~/.ssh/id_ed25519`).
`art` has passwordless sudo (`/etc/sudoers.d/art-nopasswd`) so agents can administer it.

## The `box` script (every machine)

**Fleet, since 2026-10-11:** every machine can SSH to every other and has `box`. Each one has its own key at
`~/.ssh/id_ed25519` (comment `art@<host> fleet`), and every machine's `authorized_keys` lists the other machines' keys.
`~/.ssh/config` on each box has aliases for the others (`skynet`, `jarvis`, `mac`): the home network first,
then Tailscale, with `StrictHostKeyChecking accept-new`. On the boxes, `box` is this repo cloned at
`~/Documents/projects/box` and symlinked into `~/.local/bin` (on PATH in login shells only; `box update` also
pulls it). `box` knows which machine it's on, so `box status all` runs locally for that one. `desktop` and `proxy`
open windows, so they're Mac-only. The Mac counts as a machine (role `mac`), but the boxes can only reach it
when **Remote Login** is on in System Settings → General → Sharing; that toggle needs Art's admin password.
New machine: create its key, add it to every other machine's `authorized_keys` (and theirs to its own), add the ssh
aliases, then clone this repo and add the symlink.


Since 2026-10-02 one CLI drives every machine listed in `machines` (skynet is the
default). Name a machine anywhere: `box desktop jarvis`, `box jarvis status`, `box status all`, `box list`.
Register a new machine by adding a line to that file. `box help` prints the current command list.

```
box                 shell on the box (tmux session "main")
box desktop         Ubuntu desktop via FreeRDP, auto-reconnects (--windows-app for the old client)
box proxy           CLIProxyAPI dashboard, management key copied to clipboard
box status          health check of every service
box run <cmd>       one command on the box, e.g. box run 'df -h'
box logs [unit]     follow t3code / cliproxyapi / gnome-remote-desktop logs
box claude-login    add or re-auth a Claude account in the proxy
box cyber on|off|status   cyber (CVP) API key switch; `box cyber [machine]` opens a session, `box cyber key` saves a key
box update          apt upgrade + t3/claude/codex/bun updates
box threads search [--live] <query>  saved history (hist); --live adds T3 titles/messages on every machine
box sync-memory     two-way sync of revnu2 Claude memories (newer file wins)
box sync-skills     global bot-loop skill = revnu2 main, on every machine (hourly timer too)
box reboot          reboot, wait, show status
```

Each tries the home network first and starts Tailscale on the Mac if that fails.
Aliases in `~/.zshrc`: `bx`, `bxd` (desktop), `bxs` (status), `bxp` (proxy).

## What runs on it

Heavy Bun checks queue automatically on **skynet, jarvis, and the Mac** (2026-10-20).
The machine-level launcher covers existing and new worktrees without package-file
changes: two concurrent jobs per machine, with memory admission checks. Targeted
tests and ordinary commands run normally. See [heavy-checks.md](heavy-checks.md)
for commands, configuration, and rollback. Already-running commands are unaffected.

All are systemd **user** services with linger on, so they start at boot with nobody logged in.

| Service | Unit | Notes |
|---|---|---|
| T3 Code server | `t3code.service` | `t3 service status`, logs `~/.t3/userdata/logs/boot-service.log`. If T3 Connect ever shows "pending server startup", `systemctl --user restart t3code` |
| CLIProxyAPI | `cliproxyapi.service` | `0.0.0.0:24873` (LAN, for jarvis; API key required), round-robin + session affinity across 4 Claude accounts (since 2026-10-11; fill-first piled ~57 parallel agents onto one account and cascaded rate-limit cooldowns across all of them). On 2026-10-11 it locked art@revnu.com (full quota, unused) until its 7-day reset date, probably from a short burst 429. Clear a wrong cooldown: re-enable the credential (management API `PATCH auth-files/status` disabled true→false) or restart the proxy. Dashboard on the box: http://localhost:24873/management.html |
| Remote desktop | `gnome-remote-desktop.service` | RDP on 3389, user `art`. `screen-share-mode=extend`: each session gets its own virtual monitor, since no physical display is attached |
| Tailscale | `tailscaled` (system) | Advertised as an **exit node** since 2026-09-27 (forwarding in `/etc/sysctl.d/99-tailscale.conf`); approve it in the admin console |
| watch | `watch.timer` | Every 15 min; checks watched revnu creators that are due (`watch/`, REV-381). State `~/.local/state/watch/state.json`, its own revnu2 clone `~/.local/share/watch/revnu2`, logs `journalctl --user -u watch` |

Claude Code on the box talks to the proxy via `~/.claude/settings.json`
(`ANTHROPIC_BASE_URL=http://127.0.0.1:24873` + `apiKeyHelper`). Same config as the Mac's.

## Staying on

- sleep/suspend/hibernate targets are masked; GNOME idle and screen lock off
- GDM auto-login as `art` (`/etc/gdm3/custom.conf`)
- Wi-Fi power saving off (`/etc/NetworkManager/conf.d/wifi-powersave-off.conf`)
- BIOS "Restore on AC Power Loss" should be **Power On** (only settable at the box: Esc/Del at boot)
- The login keyring has a blank password so auto-login unlocks it; otherwise RDP can't read
  its credentials after a reboot and Chrome prompts for the keyring

## Where credentials live (paths only, never values)

| What | Where |
|---|---|
| Claude accounts (revnu.com, vinta.app, freebrey.com) | box: `~/.cli-proxy-api/claude-*.json`. Do not copy these between machines: the proxy refreshes tokens and two machines refreshing one token log each other out. Re-auth with `box claude-login` |
| Proxy management key | box and Mac: `~/.cli-proxy-api/management-key` (same key on both) |
| Cyber (CVP Defense) API key | Mac Keychain item `claude-cyber-api-key`, set with `box cyber key`. Replace every 7 days; Anthropic stops allowing keys on this tier after 2027-02-28. Never stored on the boxes: `box cyber <machine>` puts it in a RAM-backed file for that session. `box cyber on` adds the "Claude Cyber" provider to the Mac's T3 (`~/.t3/userdata/settings.json`, runs `~/.local/share/box/claude-cyber`); `off` disables it and open sessions lose the key within a minute |
| Proxy config | box: `~/.config/cliproxyapi/config.yaml`; Mac: `/opt/homebrew/etc/cliproxyapi.conf` |
| GitHub | box: `gh auth` (ctrl-cheeb-del) |
| Doppler | box: `doppler login` (Art) |
| Codex | box: `~/.codex/auth.json` |
| T3 Connect | box: `~/.t3/userdata` (art@revnu.com) |
| Convex CLI | box: `~/.convex/config.json` (device login, `npx convex login --no-open`) |
| Vercel CLI | box: `vercel login` device flow; user ctrl-cheeb-del, teams Revnu + Mineshock Labs |
| RDP login | box: GNOME keyring (`grdctl status --show-credentials`); Mac: Keychain item `agentbox-rdp` |
| Tailscale | account theredxer@; disable key expiry for skynet in the admin console |

## Claude memories

revnu2's auto-memories live on the Mac at `~/.claude/projects/-Users-art-Documents-projects-revnu2/memory/`
and on the box at `~/.claude/projects/-home-art-Documents-projects-revnu2/memory/` (the slot is named after the main
checkout path; T3 worktrees map back to it). `box sync-memory` rsyncs both ways, newest file wins, so
if both sides edited `MEMORY.md` since the last sync, one side's new index line can be lost.

## Projects

- `~/Documents/projects/revnu2` — cloned, `bun setup` done, Doppler `revnu2/dev` env pulled.
  In T3 Code, add it as a project on the **skynet** environment (projects belong to one environment).
- `~/Documents/projects/larpvid-com` (georgejeffers/larpvid-com) — on every machine (Mac, air, skynet, jarvis) since 2026-12-16:
  `bun install`, Vercel-linked to Revnu/larpvid, `.env.local` pulled (development env only has Blob vars; Convex dev not set up).
  Registered as a T3 project on each environment.

## Toolchain on the box

bun, node 22, npm globals in `~/.local` (codex), bun globals (convex, vercel, wrangler, pnpm, tsx,
typescript), claude (native installer, `~/.local/bin`), gh, doppler, uv, ripgrep, just, cloudflared,
tmux, Chrome. PATH for login shells is set in `~/.profile` (T3 Code needs `sh -lc` to find CLIs).

## Troubleshooting

- **Can't reach it**: `box status`. If LAN and Tailscale both fail it's off or offline; someone
  has to press the power button (and check the BIOS power-loss setting).
- **Claude errors on the box**: `box status` shows each account's state; re-auth with `box claude-login`.
  `/api/hello` 404s in the proxy logs are harmless.
- **RDP rejects the login, or gh/doppler lose auth, after a reboot**: the login keyring must have a
  blank password (set 2026-09-25; `~/.local/share/keyrings/login.keyring` starts with `[keyring]`
  in plain text when it does). It reports `Locked b true` right after boot and unlocks on first access,
  which is normal. Check creds with `grdctl status --show-credentials` (flag goes after `status`).
- **Proxy dashboard: "accepts v0 Management API but does not provide v8"**: the panel auto-updates from
  GitHub and outran the binary. Upgrade the binary: Mac `brew upgrade cliproxyapi && brew services restart
  cliproxyapi`; box: drop the `linux_amd64` release's `cli-proxy-api` into `~/.local/bin/cliproxyapi` and
  `systemctl --user restart cliproxyapi`. Upgraded to v8 on 2026-10-07 (box backup `cliproxyapi.bak-7.3.17`).
- **CLI logins over SSH** (convex, vercel, codex, doppler, gh): all support a device-code flow. Run with
  `--no-open`/device mode and open the printed URL in any browser, including the Mac's.
- **Balena Etcher fails on macOS** ("requestMetadata is not a function"): flash with
  `sudo dd if=<full path to iso> of=/dev/rdiskN bs=4m` instead (zsh won't expand `~` after `if=`).
- **`missing or unsuitable terminal: xterm-ghostty`**: the box lacks Ghostty's terminfo. Fix from the Mac:
  `TERMINFO=/Applications/Ghostty.app/Contents/Resources/terminfo infocmp -x xterm-ghostty | ssh agentbox 'tic -x -'`
- **RDP connects then drops with "Failed to record monitor: Unknown monitor"**: no physical display, and
  RDP was mirroring it. Fixed 2026-09-25 with a virtual monitor:
  `gsettings set org.gnome.desktop.remote-desktop.rdp screen-share-mode extend` (needs the DBUS env).
- **RDP drops with 0x200d / `TRANSPORT_FAILED`**: Microsoft's Windows App (Mac) drops GNOME RDP
  sessions after ~1 min, even on the wired link. FreeRDP (`brew install freerdp`) held the same session,
  so `box desktop` uses `sdl-freerdp` with `+auto-reconnect`. Its password is the Mac Keychain item
  `agentbox-rdp` (`security find-generic-password -a art -s agentbox-rdp -w`). If FreeRDP ever drops too,
  the untried fallback is NoMachine (Homebrew cask failed its checksum on 2026-09-25; use nomachine.com).
- **Cloudflare MCP returns HTTP 405**: it must be registered as `--transport http` (its `/mcp` endpoint
  is streamable HTTP, not SSE).

## revnu workflow on the box (verified 2026-09-25)

Proven end to end from a fresh worktree: `bun setup`, `bun dev --worktree` (local Convex, tunnel,
seeded creator, Slack #test-blank, spawns ready), `bun e2e` PASS, `bun screenshot /dashboard/leads`
(real page), and prod reads: `bun ops ... --prod`, `bun investigate --prod`, `bun errors --prod`.
Playwright Chromium is installed for screenshots. Worker logs: `bun logs` on a dev stack; prod worker
failures land in Convex errorLogs, so `bun investigate --prod` / `bun errors --prod --source worker`.

MCP servers on the box (Claude, user scope): vercel plugin works; gscServer is one shared server with no
Google login yet (see "Search Console MCP"); slack plugin, linear-server,
cloudflare-api, replicate need a one-time OAuth: in a box terminal (remote desktop) run `claude`, then
`/mcp`, and authenticate each; the browser opens on the box. Not available on the box: claude.ai
connectors (Gmail etc., need claude.ai login, the box uses the proxy), Coast (Mac screen history),
Codex computer-use.

## Linux-specific fixes (2026-09-25)

- **inotify limits** raised in `/etc/sysctl.d/60-agentbox-inotify.conf` (524288 watches, 1024 instances):
  several `bun dev --worktree` stacks at once exhaust the default 128 instances (ENOSPC).
- **gstack** (`~/.claude/skills/gstack`) was copied from the Mac with a Mac `browse` binary. Rebuilt on
  the box: `rm -rf browse/dist && PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64 ./setup` then
  `bun run build` (its Playwright predates Ubuntu 26.04; the override is needed for any gstack upgrade).
  gstack's setup garbage-collects "unused" Playwright browsers, which deletes revnu's; afterwards run
  `bunx playwright install chromium` in `~/Documents/projects/revnu2`.
- **Chrome sandbox**: Ubuntu 23.10+ blocks unprivileged user namespaces, so sandboxed Playwright Chrome
  dies with "No usable sandbox!". `/etc/apparmor.d/playwright-chrome` grants `userns` to
  `~/.cache/ms-playwright/**/chrom*` only (targeted, instead of disabling the restriction globally).

## Other repos on the box (~/projects)

Cloned from GitHub 2026-09-25: `pokeheartgold`, `resoled-app`, `personal` (personal-site), `blog`.

**pokeheartgold** builds a matching HeartGold ROM on the box (sha1 4fcded0e..., `make -j12`, verified
2026-09-25). A clone alone is NOT enough; these git-ignored pieces were copied from the Mac's active
checkout (`~/.t3/worktrees/pokeheartgold/t3code-32aa0f3c`):
- `AGENTS.md`, `PROJECT-MEMORY.md` (agent rules and project memory)
- `tools/mwccarm/` (Metrowerks compilers, proprietary), `tools/bin/` (NitroSDK Windows tools)
- `ARM9-TS.lcf.template`, `sub/ARM7-TS.lcf.template`, `mwldarm.response.template`
- `.local-tools/` (7.2 GB: reference objects, scratch, helper scripts), minus the Mac Wine app and prefixes
- the 8 unpushed local agent branches, via `git bundle` (nothing pushed to GitHub)
Linux-specific: apt deps from INSTALL.md (wine + wine32:i386, binutils-arm-none-eabi, libpng-dev,
libpugixml-dev); `tools/gen_fx_consts` must be built first with
`make -C tools/gen_fx_consts LDFLAGS=-Wl,--no-as-needed` (its Makefile puts `-lm` before the objects);
`.local-tools/Wine Devel.app/Contents/Resources/wine/bin/wine` is a symlink to `/usr/bin/wine` so the
helper scripts' hard-coded Mac path works unchanged. Mac and box `.local-tools` are not synced.

## T3 browser previews of the box's dev servers (2026-09-26)

T3's built-in browser only maps `localhost:<port>` to the box when the environment's server address is
a private-network host (`.local`, 192.168.x, Tailscale 100.64/10). Through T3 Connect (a public relay)
it can't yet ("needs the planned authenticated preview gateway"), so `localhost:3000` in that browser
is the MAC's localhost. Fix: the box's T3 server listens on all interfaces
(`~/.config/systemd/user/t3code.service.d/network.conf`: `T3CODE_HOST=0.0.0.0`), and the Mac adds a
pairing link to `http://skynet.local:3773` (`t3 pair --ttl 30m`; the 30 min is only the window to
use it, the pairing is permanent). T3 MERGED it with the T3 Connect entry (same environment id): the Mac
now reaches the box directly, and `localhost:3000` in the preview became `skynet.local:3000`
(verified 2026-09-26). Untested: away from home the `.local` address won't resolve; if the box shows
disconnected, pair `http://100.85.99.101:3773` with Tailscale on. The phone still uses T3 Connect.
OAuth sign-in on a box stack redirects to the Mac's `localhost:3000`; use `bun dev-login` instead.

## Slow/laggy box: leaked Convex executors (2026-09-29)

Symptom: `box`/`box proxy` crawl and ping to the box jitters to 100+ ms while the network is fine.
Cause: `convex-local-backend` does not stop its node executor (`node /tmp/.tmpX/local.cjs`) when it shuts
down, even on a clean SIGTERM (reproduced 2026-09-29). Every local backend that stops, from `bun dev --worktree`
boot (`convex dev --once`) or teardown, leaks one executor plus its temp dir in RAM-backed `/tmp`. 128 had piled
up: ~8 GB RAM, 13 GB `/tmp`, swap full, load 38. The Mac leaks the same way.
Prevention: user timer `reap-convex-executors.timer` (every 10 min) runs `~/.local/bin/reap-convex-executors`,
which kills executors whose parent is no longer a `convex-local-backend` and deletes their temp dir.
Check: `systemctl --user list-timers reap-convex-executors.timer`; `journalctl --user -u reap-convex-executors`.

## /tmp age-out

`/tmp` is RAM-backed. The old `/etc/tmpfiles.d/tmp.conf` three-day cleanup did not keep up: jarvis
reached 160k top-level entries and ran out of space (REV-1240). `reap-stale-tmp.timer` in `reapers/`
runs hourly, deleting our unused top-level entries only when the whole tree has both mtime and atime
at least two days old and no live process holds an open file or cwd there. Foreign-owned descendants,
sockets, symlinks, mounts and tmux/ssh/systemd/X11/.ICE directories keep the entire entry safe.
Install with the other user reapers ([setup](setup.md#9-keep-it-healthy)); preview with
`reap-stale-tmp --dry-run`, logs with `journalctl --user -u reap-stale-tmp`. Incomplete process visibility
aborts cleanup; passwordless sudo is used only for the read-only `/proc` scan, never deletion.

## Merged worktree reaper (2026-11-10)

skynet's disk reached 77% (681 of 937 GB). The bulk was `~/.t3/worktrees/revnu2`: 424 worktrees, nearly all
with their own `node_modules` (~0.5-2 GB each), most for PRs merged weeks earlier. A manual pass removed 306
of them, plus caches, Docker build cache, 8 GB of `~/.config/.wrangler/logs`, disabled snap revisions and
pokeheartgold's 127 GB `.local-tools/to90` scratch (its tooling and results kept in
`.local-tools/to90-tooling.tar.gz`). Result: 45% (397 GB).
`reap-merged-worktrees.timer` (daily) keeps it from coming back. It removes a worktree under `~/.t3/worktrees/*/`
only when its branch's PR is merged or closed (none open), or its T3 thread is deleted and `HEAD` is on a remote;
`git status` is empty; the tree, index and HEAD are 2 days idle (`IDLE_DAYS=`); and no process has its cwd inside.
It deletes via `git worktree remove` without `--force`, reads git with `--no-optional-locks` (a plain `git status`
rewrites the index and makes the tree look used), and an unreadable T3 database removes nothing. Without `gh`
only the deleted-thread rule applies. Preview: `reap-merged-worktrees --dry-run --verbose`; logs:
`journalctl --user -u reap-merged-worktrees` (Mac: `com.box.reap-merged-worktrees`, daily).

## Finding a thread across machines

`box threads search boat.dev` answers from hist's saved history first: every machine's and teammate's
conversations, deleted threads included, in under a second. It asks the machines live only when saved
history has no hit (it lags the last few minutes) or with `--live`, which takes a minute or more.

`box threads search --live boat.dev` searches every reachable machine, including this one. Results show
machine, T3 thread ID, title and a matching snippet (one row per thread). Queries are literal,
case-insensitive substrings; quote multi-word queries. Unreachable machines are reported and skipped.
It reads `~/.t3/userdata/statev2.sqlite` (`T3CODE_HOME` overrides `~/.t3`) through Python's sqlite3 module
in read-only URI mode, including legacy and current thread/message projections. Linked Claude
transcripts under `~/.claude/projects` supply matches in tool output absent from T3 messages. It also
searches archived threads, skips deleted threads and never changes T3 state.

## T3 preview AppArmor setup

Ubuntu's user-namespace restriction requires T3's own `t3-chrome-headless-shell` profile, separate
from the Playwright profile. `box status` flags missing setup and prints the host command:
`sudo env "PATH=$PATH" t3 browser setup`. See [setup](setup.md#7-t3-code-server-and-t3-connect).
Verified 2026-10-22: skynet already had the profile; jarvis setup completed with passwordless `sudo -n`.
Both now report the profile installed in `box status all`.

## T3 service won't start after `t3 update` (2026-09-29)

Updating 0.0.42 -> 0.0.44 left the service crash-looping with `[service-launcher] Service state is invalid or
unsupported`, and `t3 service install` failed the same way. Cause: the update left a stale
`~/.t3/runtime/.service-stopping` marker. Fix: move that file aside, then
`systemctl --user reset-failed t3code && systemctl --user start t3code`. Codex is the standalone install
(`~/.codex/packages/standalone`), so update it with `codex update`, not npm.

## Out of memory from forgotten dev stacks (2026-10-02)

Symptom: T3 Code can't connect, `box status` shows memory ~full, load 30+. Not the executor leak: the box had 7
`bun dev --worktree` stacks (3-5 GB each: next-server + convex-local-backend + workerd), 4 of them days old, plus
one thread's 3 subagents each booting its own stack. Swap filled and T3 stopped answering. The Mac rarely hits this
because stacks die when it sleeps/reboots, and macOS compresses memory before swapping.
- **zram**: `/etc/systemd/zram-generator.conf` (zstd, ram/2 = 20 GB, priority 100, used before `/swap.img`) and
  `/etc/sysctl.d/99-zram.conf` (swappiness 180, page-cluster 0). Check with `zramctl`. Note: installing the package
  starts zram with defaults before the config exists; `systemctl restart systemd-zram-setup@zram0` after editing.
- **Idle stack reaper**: user timer `reap-idle-dev-stacks.timer` (every 30 min) runs `~/.local/bin/reap-idle-dev-stacks`.
  It SIGTERMs a stack's `scripts/dev.ts` (clean teardown) when the worktree shows no activity for 8h (edited files
  outside build dirs, git index/HEAD, or a Claude transcript for that path), and appends a `[reaper]` line to that
  stack's `dev.log` so the agent sees why. It also kills next/convex/workerd processes with no live `scripts/dev.ts`
  ancestor, only in directories that have a `.dev/*/dev.pid`. Try `reap-idle-dev-stacks --dry-run`; tune with
  `IDLE_HOURS=`. Logs: `journalctl --user -u reap-idle-dev-stacks`.

## One dev stack froze skynet (2026-11-28)

Symptom: `box status all` said skynet was unreachable. Ping worked and ports 22/3389/24873 accepted connections,
but SSH never sent its banner and the proxy never answered, so Claude on jarvis and air failed too. An SSH with
`ConnectTimeout=240` got in after about 4 minutes: RAM 38/39 GB, swap 27/27 GB, load 109.
- Cause: one thread (`t3/seo-topic-picks-win-a-question`) ran a stress loop that called `bun clone-creator <name>
  --memory` about 95 times against its local Convex. Its `.convex/local` database reached 6.4 GB and its
  `convex-local-backend` 17.9 GB RSS (unit peak 23.5 GB). The kernel OOM killer only killed a 3.7 GB `tsc` elsewhere.
  Killing that one backend PID fixed the box with no reboot, and no thread died.
- Why nothing caught it: `bun dev --detach` stacks are `revnu-dev-<worktree>.service` units in `app.slice`, outside
  `app-t3code-agents.slice` and its memory cap, with no limits of their own. The heavy-check queue only decides when
  finite checks start. systemd-oomd watched only memory pressure on `user@1000` (50%/20s) and never fired. Nothing
  watched swap.
- Fix: `memory/install` (run by `box update` on the Linux boxes) adds two drop-ins:
  - `~/.config/systemd/user/revnu-dev-.service.d/90-box-memory.conf`: every dev stack gets `MemoryHigh=10G`,
    `MemoryMax=12G`, `MemorySwapMax=2G`, `ManagedOOMSwap=kill`. The name prefix also covers transient
    `systemd-run` units (verified), so it works for every revnu2 checkout, old or new. A runaway stack is now
    OOM-killed alone. Normal stacks peak at 5-9 GB.
  - `~/.config/systemd/user/app-t3code-agents.slice.d/91-box-oomd.conf`: `ManagedOOMSwap=kill`.
  - With these, when swap is over 90% full, oomd kills whichever agent scope or dev stack uses the most swap. It's
    not set on all of `user@1000`, so it can never pick `t3code.service` (every thread) or GNOME. Check with `oomctl`
    ("Swap Monitored CGroups"). Already-running stacks get the limits at install via `set-property --runtime`.
- Recovering next time: if SSH times out during the banner exchange, retry with `-o ConnectTimeout=240` before
  hard power cycling, then `ps -eo pid,rss,args --sort=-rss | head` and kill the top offender.

## Concurrent dev stacks stalled Skynet (2026-12-10)

Six dev stacks were still running after systemd-oomd killed another stack and a Claude session. Skynet
was using 18 GiB of swap and T3 Connect was unreachable. Stopping two dev stacks brought T3 Connect
back. The kernel also logged NVMe read and write timeouts, and disk stalls persisted after memory
pressure eased. The drive's health log was clean (0 media errors, 7% wear); the timeouts are still
unexplained.

Nothing exceeded its own cap. The caps added up to more than the 40 GiB of RAM: 12 GiB per stack with
no limit on the total, 32 GiB for agents, and nothing on T3 (which once peaked at 23 GiB). Every one of
the six stacks belonged to an agent active within the last few minutes, so the reaper had nothing to
reap. Measured: a Claude session is ~150 MB, while a stack is 4-6.5 GiB with swap (next-server
0.1-1.7 GiB plus turbopack workers, convex-local-backend ~1 GiB, esbuild ~0.3 GiB, workerd 0.2-0.4 GiB).
Most swap is zram (`/dev/zram0`, 20 GiB, ~3x compression), not the 8 GiB `/swap.img`, so swap costs RAM.

`memory/install` now places newly started detached stacks in `app-revnu-dev.slice`, with
`MemoryHigh=16G`, `MemoryMax=18G`, and `MemorySwapMax=4G` across the group. Each service keeps its
individual limits and uses `OOMPolicy=kill` so a kernel OOM kill stops the whole stack. Services
already running at install time join the slice on their next start.

## Fleet scaling fixes: NVMe APST, RAM `/tmp`, reapers, Air queue (2026-12-11)

A 7-day audit across skynet, jarvis, air and the Mac found 11 overload spikes plus a deadlocked queue on air:
- **Skynet NVMe timeouts (64 in 7d):** the GMKtec's DRAM-less `UDSS UD2CMAGQ10A-001T` had NVMe APST enabled
  (`ITPT=100ms`, SMART clean: 0 media errors, 44 °C). Write stalls froze memory reclaim and triggered
  `systemd-oomd` kills even with free RAM. Persisted `nvme_core.default_ps_max_latency_us=0` in
  `/etc/default/grub` + `update-grub` (takes effect on next reboot).
- **RAM-backed `/tmp` (`tmpfs`):** agent scratch checkouts and profiles held 4.0 GiB on skynet and 7.4 GiB
  on jarvis in RAM. `tmp.mount` is now masked on both Linux boxes (takes effect on next reboot so `/tmp`
  lives on the SSD), `memory/install` sets `TMPDIR=%h/.cache/tmp` for `t3code` and `revnu-dev-*` stacks,
  and `reap-stale-tmp` now defaults to `MAX_AGE_HOURS=12` (down from 48h) and also cleans `~/.cache/tmp`.
- **Idle dev stacks:** `reap-idle-dev-stacks` default `IDLE_HOURS` lowered from `8` to `2` (and `1` on 2026-12-14) so unused
  3.5-6 GiB stacks stop promptly while active worktrees keep running.
- **NVMe writeback smoothing + RAM-sized dev-stack pool (2026-12-14):** `memory/install-ssd-tuning` caps Linux
  dirty writeback (`vm.dirty_background_bytes=64M`, `vm.dirty_bytes=256M`), sets NVMe queues to `mq-deadline`
  with `nr_requests=128`, and enables `fstrim.timer` so burst writes don't stall DRAM-less NVMe drives for 30s+.
  `memory/install` now sizes `app-revnu-dev.slice` from host RAM (`24G/26G` on 39 GB skynet, `18G/20G` on 30 GB jarvis)
  instead of a fixed `16G/18G` cap.
- **Air queue deadlock:** `heavy-check.json` on air required `idle_gib: 6` on a 16 GB Mac, so 0/71 jobs
  started all week. Lowered to `idle_gib: 2.5, reserve_gib: 3, headroom_gib: 2`.

Duplicated MCP servers cost ~2 GiB across 14 sessions: every session started its own
`uvx mcp-search-console` (2 calls in 14 days) and the `aws-startup-advisor` plugin's
`uvx mcp-proxy-for-aws` (14 calls, all in roxy threads). Search Console now runs once per Linux box as
`gsc-mcp.service` (see "Search Console MCP" below), and the AWS plugin is disabled at user scope on
skynet and air (`claude plugin enable aws-startup-advisor@claude-plugins-official` brings it back; the
AWS CLI still works). Sessions opened before the change keep their copies until they restart.

### Search Console MCP

`memory/install-gsc-mcp` (run by `memory/install`) moves the user-scope `gscServer` from one stdio copy
per session to one SSE server, `gsc-mcp.service` on `127.0.0.1:24891`, whose env (the OAuth client
secrets path) is in `~/.config/box/gsc-mcp.env`. Neither Linux box has a Google login
(`~/.config/mcp-gsc/token.json` is missing), so calls fail with "Authentication failed"; it never worked
there as stdio either. Without a token the server runs with `GSC_SKIP_OAUTH=true`, because its OAuth flow
waits for a browser and would hang every session's calls. To sign in, put a valid `token.json` in
`~/.config/mcp-gsc/` (or run `uvx mcp-search-console` once at the box's desktop and finish the browser
login), then rerun `memory/install`.

## Second box: jarvis (2026-10-02)

**Reinstalled with t3os 0.0.9 on 2026-12-31** (Ubuntu 26.04 Server, no GNOME or remote desktop, XFS `/home`). The notes
below that mention GNOME, RDP, the keyring or `t3code-watchdog` describe the old install. What differs now:
- Tailscale `100.113.160.102`. T3 kept its threads and environment ID.
- Wi-Fi: t3os joined the slow 2.4 GHz band. `/etc/netplan/61-t3os-wifi.yaml` pins 5 GHz, `62-wifi-country.yaml` sets GB.
- t3os ships its own `bun`/`node` shims (vite-plus), which bypass the heavy-check queue. `.profile` and `.bashrc` put
  `~/.bun/bin` and `~/.local/bin` first, and `~/.local/bin/node` is apt's Node 22, which Convex needs.
- Added by hand, because no installer here does it: `systemd-oomd`, zram, `99-box-autorecover.conf`,
  `battery-limit.service`, `app-t3code-agents.slice.d/memory.conf`, `hist-sync.timer`.
- Agents get private screens (`t3os-space list`). `box desktop jarvis` opens the shared screen, `box desktop jarvis <n>` one agent's.

Dell Precision 5550 laptop (12 threads, 30 GB, 937 GB), Ubuntu 26.04, user `art`, `ssh jarvis` (home network
`jarvis.local` first, then Tailscale; Wi-Fi only). T3 Connect environment "jarvis".
- Always-on: sleep masked, `HandleLidSwitch*=ignore` in `/etc/systemd/logind.conf.d/lid.conf`, GNOME idle off,
  auto-login, linger, inotify raised, Wi-Fi power save off.
- Battery capped 75-80% by `battery-limit.service` (it is always plugged in).
- **No Claude logins on jarvis.** `~/.claude/settings.json` points at skynet's proxy
  (`ANTHROPIC_BASE_URL=http://skynet.local:24873`); the proxy key is in `~/.cli-proxy-api/proxy-key`. For this,
  skynet's proxy listens on `0.0.0.0` (still API-key protected). Away from home jarvis has no Claude.
- T3 Connect free tier allows 3 tunnels per account (skynet, jarvis, +1). The MacBook Air was removed to make room.
  "pending server startup" after linking needed several `systemctl --user restart t3code`.
- Login keyring created with no password (2026-10-02).
- 2026-10-02 later: Doppler + gh logged in; `~/Documents/projects/revnu2` cloned, `bun setup` green. Verified in a throwaway
  worktree: `bun dev --worktree` up, `bun e2e` PASS, `bun screenshot /dashboard/leads` renders. Reaper timers and
  zram copied from skynet.
- **Trap:** a fresh Ubuntu with auto-login has NO login keyring at all. Chrome then blocks forever on the first
  cookie write (CDP `Network.setCookie` never answers), so `bun screenshot` "gave up after 90s". Fix: create
  `~/.local/share/keyrings/login.keyring` with no password (`[keyring]` plaintext header) + `default` = `login`.
- 2026-10-02 parity with skynet: skills/plugins/settings/MCP config/memories copied from skynet (same paths), git
  identity set, codex/convex/vercel/wrangler/pnpm/uv installed and logged in (Convex device "jarvis"). revnu2 added as
  a T3 project via `t3 project add`. Prod reads (`bun errors --prod`, `bun ops creators --prod`) verified.
  Still per-machine: OAuth MCPs (revnu, linear, slack, vercel, cloudflare, replicate) via `/mcp` at jarvis's desktop.
- 2026-10-02: Tailscale on jarvis (`100.123.203.103` until the reinstall, exit node advertised, forwarding in `/etc/sysctl.d/99-tailscale.conf`).
  Claude on jarvis now uses skynet's proxy by Tailscale IP (`http://100.85.99.101:24873`), so it works away from home.
  `box ... jarvis` falls back to Tailscale. Remote desktop on jarvis: same Keychain password (`agentbox-rdp`). RAM: 2x16 GB DDR4 SODIMM, max 64 GB.
- 2026-10-15 outage (12:01-13:29): ~a dozen revnu2 threads each ran `tsc -b` (0.6-2.5 GB apiece) at once, filling
  30 GB RAM + 23 GB swap (zram + `/swap.img`). The box thrashed (journal silent for 112 s), then the GNOME session
  ended. **A GNOME logout stops the whole user manager** (`gnome-session-shutdown.target` -> `exit.target`), linger or
  not, so t3code and every agent died and nothing restarted them until an SSH login. Fixes:
  - `t3code-watchdog.timer` (system unit, every minute): starts `user@1000.service` and `t3code` if either is down.
  - `~/.config/systemd/user/app-t3code-agents.slice.d/memory.conf`: all agents together get `MemoryHigh=21G`,
    `MemoryMax=24G`, `MemorySwapMax=8G`, leaving room for GNOME, t3code and the system. systemd-oomd still kills
    single agent scopes under pressure (user@1000 pressure limit 50%/20s).
  - `lm-sensors` installed; `box status` shows CPU temp and swap. Under full agent load: ~82 °C, throttle at 100 °C.

## revnu2 path standardised (2026-10-02)

Every machine keeps revnu2 at `~/Documents/projects/revnu2`, like the Mac, so Claude's memory folder is
`-home-art-Documents-projects-revnu2` on both Linux boxes. skynet had a second, unused clone at `~/projects/revnu2`
(deleted; it was clean) whose memory folder `box sync-memory` was syncing while skynet's threads wrote to the
Documents one. Old folder kept in `~/old-memory-backup/` on skynet. Other repos on skynet stay in `~/projects`.
- 2026-10-03: Tailscale SSH turned off on jarvis (`tailscale set --ssh=false`); it demanded a browser check,
  so `box` couldn't reach jarvis away from home. Fixed by hopping through skynet (`ssh -J`).
- 2026-10-03: heartbeat (ntfy, 30 min) on skynet + jarvis, `box usage`, 6-hourly memory sync on the Mac.
- 2026-10-21: bot loops sat for hours "waiting" on finished CI and bots. Each machine had a different
  `~/.claude/skills/bot-loop` (the Mac and jarvis had a stale one that never counted a clean bot pass, skynet had
  none). Now `sync-skills` copies it from revnu2 main hourly on all three (`skills/`, README "Skills"), and
  `~/.codex/skills/bot-loop` links to it. Deleted ~70 stray `._*` AppleDouble files from both boxes' skill folders.

## Hermes Agent (2026-10-04)

Nous Research's personal agent, installed to look around in. **No tasks, cron jobs or messaging set up.**

- Installed with the official script (`--non-interactive --skip-computer-use`): code in `~/.hermes/hermes-agent`,
  data and config in `~/.hermes/` (`config.yaml`, `.env`, `memories/`, `sessions/`). Backup of the stock config:
  `~/.hermes/config.yaml.bak-install`. Update with `hermes update`.
- Model: `providers.claude-proxy` in `config.yaml` points at this box's CLIProxyAPI (`http://127.0.0.1:24873`,
  `transport: anthropic_messages`), key minted by `key_cmd: ~/.cli-proxy-api/api-key-helper.sh` so no key is copied.
  Primary `claude-sonnet-5-5`, fallback `claude-haiku-4-5-20251001`. It shares the Claude accounts' limits with the
  coding agents: when they're spent it drops to Haiku.
- Dashboard: `hermes-dashboard.service` (systemd user unit) on `127.0.0.1:9119` only. A non-loopback bind needs an
  auth provider (password/OAuth), so reach it with an SSH tunnel (`ssh -L 9119:localhost:9119 skynet`), never by binding 0.0.0.0.
- Messaging isn't configured. Telegram/WhatsApp/Slack/Discord/Signal via `hermes gateway setup`; iMessage via
  BlueBubbles (needs an always-on Mac) or Photon (`hermes photon setup --phone ...`, no Mac).

## Windows PC: pc (2026-10-24)

Art's Windows gaming desktop (`DESKTOP-79OMK99`, Ryzen 7 5800X, RTX 4060), on Tailscale as
`desktop-79omk99` (100.105.56.69). Role `windows`: SSH only when it's on. It is not an agent box: no T3,
no Claude, no heartbeat, and `all`, `update`, `sync-memory`, `sync-skills` and `threads search` skip it.

- `box pc` / `ssh pc`: PowerShell as `art`, home network first, then Tailscale.
- OpenSSH Server is a Windows optional feature, service `sshd` set to Automatic; firewall rule `sshd-any`
  allows port 22 on every profile.
- Art's account is an administrator, so Windows reads keys from
  `C:\ProgramData\ssh\administrators_authorized_keys` (only Administrators and SYSTEM may have access),
  not `~\.ssh\authorized_keys`. The Mac's `art-macbook` key is in it.
- Default SSH shell is Windows PowerShell (`HKLM:\SOFTWARE\OpenSSH\DefaultShell`).
- Remote Desktop is on (Windows 11 Pro), with Network Level Authentication and the "Remote Desktop"
  firewall group on every profile. `box desktop pc` opens it with FreeRDP; the password is Art's Windows
  password, in the Mac Keychain item `box-rdp-pc` (account `art`).

## macOS box: air (2026-10-28)

Art's old MacBook Air (13-inch, M4, 2025; 16 GB, 460 GB), macOS 26, user `art`. Role `macbox` in `machines`: an
agent box like jarvis, but on macOS, so launchd instead of systemd and Screen Sharing instead of RDP.
`ssh air` / `box air`: home network `air.local` first, then Tailscale `100.106.79.13`. T3 Connect environment "air".

- **Name**: ComputerName, LocalHostName and HostName are all `air` (`scutil --set`), and so is the Tailscale machine
  name (`tailscale set --hostname=air`). T3 labels an environment with the ComputerName.
- **Always-on**: `pmset -a disablesleep 1` (`SleepDisabled 1`: no sleep even with the lid shut), `sleep 0`,
  `disksleep 0`, `standby 0`, `powernap 0`, `womp 1`; the display still turns off (10 min on AC). **FileVault is off and
  auto-login as art is on**, so after a reboot or power cut it comes back to the desktop with nobody there (tested
  2026-10-28: back on Tailscale about 40 s after `shutdown -r`). Tailscale is the GUI app; it starts at login via
  `TailscaleStartOnLogin` plus `~/Library/LaunchAgents/com.art.tailscale-open.plist`.
- **sudo**: passwordless (`/etc/sudoers.d/art-nopasswd`), like the Linux boxes.
- **T3**: standalone nightly (`~/.local/bin/t3` -> `~/.t3/runtime/versions/...`), installed as a service with
  `t3 service install`: `~/Library/LaunchAgents/com.t3tools.t3code.service.plist`, log
  `~/.t3/userdata/logs/boot-service.log` (`box logs air`). It listens on `0.0.0.0:3773`. The old hand-made agent
  (`com.t3tools.t3serve`, an npm-installed t3 0.0.32) is parked in `~/Library/LaunchAgents.disabled/`.
- **PATH**: `~/.zshenv` puts node v24.19 (nvm), `~/.local/bin`, `~/.bun/bin` and Homebrew first, matching the T3
  service's PATH, so non-interactive SSH commands find the same CLIs. Codex is an npm global under v24.19
  (`npm i -g @openai/codex@latest` updates it); an older one remains under v24.3 for interactive shells.
- **Claude**: no Claude login. `~/.claude/settings.json` is the Mac's with `ANTHROPIC_BASE_URL=http://100.85.99.101:24873`
  (skynet's proxy over Tailscale); `apiKeyHelper` reads `~/.cli-proxy-api/proxy-key` (same key as jarvis). Skills,
  plugins and the MCP servers were copied from the Mac (same `/Users/art` paths), minus Paper; GSC client secrets at
  `~/Documents/gsc_client_secrets.json`. OAuth MCPs still need `/mcp` at the Air's screen. Backups of the previous
  config: `~/.claude/settings.json.bak-pre-air-setup`, `~/.claude.json.bak-pre-air-setup`.
- **Codex**: ChatGPT login art@freebrey.com (Pro), the same account as the other machines (it was art@revnu.app before).
- **Keychain trap**: SSH sessions on macOS can't read the login Keychain ("User interaction is not allowed"), even
  though auto-login unlocks it for the GUI session where T3 and its agents run. CLIs that keep their login there break
  over SSH. So both moved to file storage: `gh` (`--insecure-storage`, `~/.config/gh/hosts.yml`) and Doppler (token in
  `~/.doppler/.doppler.yaml`; the Keychain-backed original is `.doppler.yaml.bak-keyring`). Doppler reads every
  Keychain reference in its config at startup, so even `DOPPLER_TOKEN` fails while one is left. To run something in
  the GUI session from SSH: `~/.local/state/air-setup/gui-run "<command>"` (a one-shot launch agent).
- **`~/Documents` privacy trap (TCC)**: a process started by launchd needs permission to read `~/Documents`, and macOS
  asks in a dialog on the Air's screen; until someone clicks, the process blocks in `getcwd`/`open` with no output.
  SSH is exempt. macOS asks about the binary launchd started and records the answer by path, and the T3 service
  binary moves to `~/.t3/runtime/versions/<version>/t3` on every update, so each update used to raise a new prompt.
  Fixed 2026-10-28 with `mac/box-launch.c`: launchd starts `~/.local/libexec/box-launch`, which runs T3 (and the
  heartbeat and reapers) as its child, so everything is attributed to that one fixed path. It holds the grant
  (`kTCCServiceSystemPolicyDocumentsFolder`, allowed 2026-10-28). `com.box.t3-service-wrap` watches the T3 service
  plist and puts box-launch back in front whenever `t3 service install`/`t3 update` rewrites it (tested: wrapped
  again within 30 s, T3 back up). `t3 service status` then says "needs an update or repair" because of the
  wrapper; that's expected, but it also hides a really old launcher, so look at "t3 launcher" in `box status air`. Don't rebuild box-launch (`install-macbox` only builds it when missing): a new signature means a new
  prompt. `box status air` shows "t3 wrapped" and "~/Documents" (blocked if the heartbeat's probe hangs).
  `gui-run` jobs run as `/bin/zsh` and have no grant, so don't point them at `~/Documents`.
- **T3 refused to update (2026-12-24)**: "service launcher can damage the database if an update rolls back". App
  updates moved the server but the launcher stayed on 0.1.4-nightly.20261028, which can't refresh itself on macOS. Fix,
  once: pause `com.box.t3-service-wrap`, boot T3 out, copy `statev2.sqlite*` to `~/.t3/backups/`, `t3 update` over SSH,
  bootstrap the wrap job again. T3 now starts from `~/.t3/runtime/launcher/t3`, a fixed path each update refreshes
  (box-launch stays in front), and `box update air` ends by restarting T3 so the new launcher is the one running. T3 starts
  unwrapped for about 10 s during `t3 update`; the ~/Documents prompt that raises used to stay up and block every
  later read (git timing out in the T3 log), so `t3-service-wrap` now closes it.
- **revnu2**: the existing full clone at `~/Documents/projects/revnu2`, switched to `main` (the old
  `revnu2-workflows-public` worktree, which held `main`, is now detached at the same commit). Doppler `revnu2/dev`,
  `bun setup` green with bun 1.4.2 (pinned in `.bun-version`; `bun upgrade` overshoots, so install the exact version
  with `curl -fsSL https://bun.sh/install | bash -s bun-v<version>`) and gh 2.103 (Homebrew). Verified 2026-10-28 in
  a throwaway worktree: `bun dev --worktree` ready in 60 s, `bun e2e` PASS, `bun screenshot /dashboard/leads`
  renders, `bun errors --prod` reads. Heavy-check queue installed (`bin/install-heavy-checks`), and `sync-skills`
  runs hourly from `~/Library/LaunchAgents/com.box.sync-skills.plist`.
- **Parity with skynet (2026-10-28)**, from what skynet's agents used in the last 30 days (2,600 transcripts:
  Linear MCP ~2,000 calls, Slack ~290, Cloudflare 26, revnu 21, GSC 6; skills linear-ticket, bot-loop, fullsend,
  debrief; `bun ops/investigate/errors/screenshot/stack/linear`, `gh`, SSH to jarvis, AWS EC2 for revbox):
  - MCP: `linear-server` added (the Mac's MCP list, which the Air started from, has no Linear), `cloudflare-api` moved
    to `--transport http`, the `aws-startup-advisor` plugin installed, Vercel re-enabled for revnu2. Signed in on 2026-10-28
    (at the Air's screen: `~/Desktop/mcp-login.command` opens `claude` in revnu2, then `/mcp`): Slack, Linear and
    Cloudflare; Replicate, GSC and AWS also connect. Still unauthenticated, as on skynet: the Vercel MCP and revnu.
    The OAuth tokens live in the Keychain, so `claude mcp list` over plain SSH reports them as failing; check from
    the GUI session instead: `~/.local/state/air-setup/gui-run "cd ~; claude mcp list"`.
  - Skills: skynet's extra global skills (pstack / principle-* and others) copied, so `~/.claude/skills` is a superset.
  - AWS CLI v2 (the official pkg in `/usr/local/bin`; Homebrew's awscli needs a newer macOS libexpat) with skynet's
    `revbox-test` credentials in `~/.aws`, and `~/.ssh/revbox-fleet.pem` + `revbox-fleet.known` for the EC2 hosts.
  - Vercel CLI logged in as ctrl-cheeb-del (device flow). wrangler is logged out here, as on skynet.
  - Not copied: pokeheartgold (skynet-only, Linux toolchain and 7 GB of git-ignored tools) and the scratch-only `kagu` MCP.
- **Screen Sharing** is on (`com.apple.screensharing`); `box desktop air` opens `vnc://art@<host>` in Screen Sharing.
- **Fleet**: its existing key (`~/.ssh/id_ed25519`, listed as `art@air fleet`) is on skynet, jarvis and the Mac;
  theirs are on it; all have `air` / `skynet` / `jarvis` / `mac` SSH aliases.
- **Heartbeat and reapers** (2026-10-28): the same scripts as the Linux boxes, now portable, run as launchd agents
  through box-launch, installed by `mac/install-macbox` (also run by `box update air`): `com.box.heartbeat` (30 min;
  Homebrew bash 5 for its associative arrays), `com.box.reap-convex-executors` (10 min), `com.box.reap-idle-dev-stacks`
  (30 min), `com.box.reap-merged-worktrees` (daily), `com.box.reap-stale-tmp` (hourly; `/private/tmp` and the per-user `$TMPDIR`, open files via `sudo -n
  lsof`). Logs in `~/Library/Logs/box/` (`box logs air heartbeat`). The heartbeat on a Mac also alerts when sleep is back
  on or `~/Documents` is blocked by a privacy prompt. `~/.config/box/peers` is skynet + jarvis, and both list `air`.
  No zram: macOS compresses memory itself.

## Stuck timers on the Linux boxes (found 2026-10-28)

Setting up air's heartbeat showed jarvis had posted nothing since 2026-10-15. Two separate faults:
- **Timers that never fire again after a user-manager restart.** All the user timers used `OnBootSec` +
  `OnUnitActiveSec`. When jarvis's user manager restarted after the 2026-10-15 outage, boot was long past and the
  service had never run in the new manager, so `box-heartbeat.timer` sat "active (elapsed)" with no next run for two
  weeks. Every timer now uses `OnStartupSec` (counted from the user manager's start, which at boot is the same moment).
- **`reap-idle-dev-stacks` looping forever.** A process that exited between `pgrep` and reading its cwd gave an
  empty cwd, and `dirname ""` is `.`, so the walk up to `/` never ended. The run stayed "activating" (skynet 10 hours,
  jarvis since 2026-10-23), so the timer never fired again and orphaned stacks piled up; the first fixed run killed five
  orphans on each box. It now skips any cwd that isn't an absolute path.
Check with `systemctl --user list-timers`: a box timer with `-` in NEXT is stuck.
