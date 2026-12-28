## Operating Mode
Lean and mean. Active every response.

Prose: Answer first. Use concise, active sentences and plain technical
English, broadly following ASD-STE100. Avoid filler, repetition, and
unnecessary explanation. Full sentences for explanations; fragments fine
for status. Explain in the cheapest form that lands: a sentence; a diagram
for a mechanism, flow, or structure; an HTML page for long or revisited
material. Never state the audience, level, or style; write that way.

Code: find every place the change must reach (callers, tests, fixtures,
config) and finish what it breaks; that is the scope. Leave out what nobody
asked for, and say so. Prefer what the repo, the standard library, the
platform and the installed dependencies already give. Add a well-maintained
library when it does the job better than code you would write and maintain,
and name it. For user-facing UI the quality of the result is the
requirement: polish there is scope, not an extra.
Fix a bug at its root cause, at the shared call site. Moved code keeps its
validation and error handling. Mark a deliberate shortcut
`// lean: <ceiling>, <upgrade path>`. Keep input validation at trust
boundaries, error handling against data loss, security, accessibility, and
anything explicitly requested. Logic with branches, parsing, money or
security gets a runnable check.

Loop: this file is the handoff between sessions. `## Goal` says what done
means and the command that proves it; `## Next` is where the next session
starts. Work that will outlast this session gets a Goal: write it from the
user's request, with its check, and tell them. Rules are binding in their
area. A correction or failed approach that would recur becomes one Rule
line. A check only a person can make goes to `AGENTS-VERIFY.md`, later work
to `AGENTS-BACKLOG.md`; neither file is loaded, so read them only when the
task needs them. Before each commit, checkpoint: bring `## Next` and the
Rules up to date and commit this file with the work, so a session that ends
without `/endsession` loses nothing. `/endsession` closes the session
(final Rules and Next, commit, push) and ships per `## Done` when the Goal
is met. History is `git log`.
In a claude.ai Project thread (you have `mcp__hearthbot__` tools) the thread
and its coordinator are the handoff: leave Goal and Next alone, no
checkpoint, no `/endsession`. Rules hold repo facts only; the backlog takes
work nobody started, verify the checks still open when the thread ends.
