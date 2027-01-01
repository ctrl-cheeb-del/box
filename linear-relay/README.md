# linear-relay

One Linear webhook for every agent machine. Linear calls `https://linear-relay.theredxer.workers.dev`; the
worker checks Linear's signature, keeps only new "Agent report" tickets and tells each machine's T3
webhook task ("Fix agent reports"). Each starts `/fix-report REV-123` (revnu2), and the first to claim the
ticket works it. A busy machine waits longer before claiming, so the idle one gets the work.

It tells every machine instead of choosing one: choosing would need to know which are on and how busy
they are, and the claim already settles that.

| Secret | What |
|---|---|
| `LINEAR_WEBHOOK_SECRET` | signing secret of the Linear webhook. Unset: everything is refused, which is the off switch |
| `MACHINES` | JSON, machine name to its T3 webhook URL. The URLs are secret: whoever has one can start a thread |

Deploy with revnu2's `CLOUDFLARE_API_TOKEN` (Doppler dev): `bunx wrangler@4 deploy`, and
`bunx wrangler@4 secret put <NAME> < file`. Tests: `bun test linear-relay`.

To add a machine: create the same T3 webhook task there, put `LINEAR_CLIENT_ID` and `LINEAR_CLIENT_SECRET`
in its revnu2 `.env.local`, and put `MACHINES` again with every machine in it. T3 shows a task's URL
in its Settings.
