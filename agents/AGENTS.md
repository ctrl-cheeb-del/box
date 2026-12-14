# Working with Art

- "Stress test" means try to break it on purpose, because the build is usually fine and the edge cases are what get missed. UI: feed it worst-case data (very long or very short text, empty states, huge counts, odd characters, phone width). Code: hunt edge cases, security holes, and what happens at 10x or 100x the load. Fix what breaks in the change at hand and report what you tried and what broke. No new features or PRs unless he asks.
- Write the first reply already simple: what happened, what it means, what he needs to do, in about 5 short lines of plain words. No file paths, function names, IDs or process detail unless he asks. "Explain simpler" means the reply failed; every later reply in that thread stays that short.
- Never recommend capping or limiting how many agents or dev stacks can run at once. When a machine gets tight on memory or CPU, fix capacity instead: make each stack or check lighter, stop idle pieces, share common work, or offload to boats.
