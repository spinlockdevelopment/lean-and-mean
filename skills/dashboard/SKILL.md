---
name: dashboard
description: Index every project's AGENTS.md into a local HTML dashboard of work, checks, backlogs and upgrades. User-invoked only.
disable-model-invocation: true
license: MIT
---

# Dashboard — index the projects

Codex invokes it as `$dashboard`. The arguments are the folders that hold the
projects; with none, use the parent of the current project.

1. Run `python3 <this skill's folder>/dashboard.py --open <folders>`. It needs
   only Python 3.9 and git. It writes
   `${XDG_CACHE_HOME:-~/.cache}/lean-and-mean/dashboard.html` and prints the
   path and the count per layout. `-o <file>` picks another path.
2. Report in two or three lines from the printed counts: how many projects
   need the upgrade, how many have checks to verify, and how many are ready
   to ship. Give the file path. Do not paste the page or the project
   contents.

The page holds text from every project's AGENTS.md, so keep it local: never
publish it or commit it. It is a snapshot; run the skill again to refresh.
