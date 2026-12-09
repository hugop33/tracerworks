# Configure

**The project file.** Every value specific to your project lives in one TOML
file, none in the tool: start from
[`examples/tracerworks.toml`](../examples/tracerworks.toml), commented, and put
it at `~/.config/tracerworks/project.toml` (or pass `--config`, or set
`$TRACERWORKS_CONFIG`).

**Several projects on one machine.** One tracerworks serves every project
of a machine: a **machine file** says once what they share — its paths, the
dashboard, the alerts, the Claude quota and billing, the history base, the
workers' slice, the operator, the workers' one token, the limit on specs
in flight — and lists the projects, each by a slug and its own project file
(start from [`examples/machine.toml`](../examples/machine.toml)). A file is a
machine's when it lists `[[project]]`; `--config` names either. The load
refuses two projects sharing a tmux session, a worktree root, a cache or
a scope prefix: a collision is impossible, not rare. Without a machine file,
a project file alone works as it always did.

**Putting a repository on the machine** is one command:
`tracerworks project add <owner>/<name>` checks the workers' token, clones
it, writes its project file (names drawn from its slug, its CI found),
creates the labels, lists it in the machine file, gives Claude Code's trust
to its clone, and opens a welcome pull request — the session guard, its
rulebook and hook, the skills, the project file, a `CLAUDE.md` block, a CI
template when there is none — that completes what the repository has, never
replaces it. Each step is said; run again, nothing is doubled. From your own
computer, the `factory-add` skill runs it over ssh: "put `<repo>` on the
factory". `tracerworks project remove <slug>` takes a project off.

**The labels** on your repository (names are the project file's):

| Label | Put by | What it does |
|---|---|---|
| `spec`, `ticket`, `bug`, `task`, `idea` | you, your skills, the workers | the nature of an issue; the dashboard groups by it |
| `ready-for-agent` | you | the spec is ready to be built |
| `to-launch` | you (the `to-launch` skill) | the spec enters the queue |
| `priority` | you | first in the queue |
| `starred` | you | first on the dashboard; never an order of the queue |
| `in-progress` | the worker | the ticket it is on |
| `needs-human` | the worker, tracerworks | a question waits for you |
| `merge-queue-testing` | tracerworks only | the pull request the queue is testing |
| `skip-queue` | you | a production emergency: merges alone when green |
| `model-*`, `effort-*` | you | the model and effort of a spec's worker |

**The workers' token.** A fine-grained GitHub token for this repository only
(write on Contents, Pull requests, Issues and Workflows; read on Actions,
Commit statuses and Checks), in a file of mode 600 the project file names.

**The session guard** (required). A Claude Code `PreToolUse` hook that
refuses what no session may do on your systems: write to a read-only
repository, write to your production API, call a list of forbidden
tools. Copy `src/session_guard` into your project as `tools/session_guard`,
its rulebook [`examples/session_guard.json`](../examples/session_guard.json) as
`.claude/session_guard.json`, and wire it with
[`examples/claude-settings.json`](../examples/claude-settings.json), on your base
branch. It fails closed: a guard that cannot judge refuses, and says what to
repair. tracerworks tries every worktree's guard before a launch or a resume,
and refuses one whose guard is absent or answers wrong.
