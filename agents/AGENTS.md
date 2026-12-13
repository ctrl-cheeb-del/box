# Working with Art

- "Stress test" means try to break it on purpose, because the build is usually fine and the edge cases are what get missed. UI: feed it worst-case data (very long or very short text, empty states, huge counts, odd characters, phone width). Code: hunt edge cases, security holes, and what happens at 10x or 100x the load. Fix what breaks in the change at hand and report what you tried and what broke. No new features or PRs unless he asks.
