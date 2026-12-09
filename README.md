<h1 align="center">
<img src="docs/logo.svg" width="72" height="72" alt=""><br>
tracerworks
</h1>

<p align="center"><b>Auto-ship your project.</b></p>

<p align="center">
A self-hosted software factory for <a href="https://claude.com/claude-code">Claude Code</a>,
built on <a href="https://github.com/mattpocock/skills">Matt Pocock's skills</a>.<br>
Write a spec as a GitHub issue. Claude Code workers build it in parallel, test-first,<br>
and a merge queue merges their pull requests. No session to watch, no laptop left on.
</p>

<p align="center">
<a href="https://github.com/hugop33/tracerworks/actions/workflows/ci.yml"><img src="https://github.com/hugop33/tracerworks/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-3b62ce" alt="MIT License"></a>
<img src="https://img.shields.io/badge/python-3.12%2B-3b62ce" alt="Python 3.12+">
<img src="https://img.shields.io/badge/platform-Linux-3b62ce" alt="Linux">
</p>

<p align="center">
<a href="INSTALL.md"><b>Install</b></a> ·
<a href="#documentation"><b>Docs</b></a> ·
<a href="CHANGELOG.md"><b>Changelog</b></a> ·
<a href="https://github.com/hugop33/tracerworks/discussions"><b>Discussions</b></a>
</p>

![The dashboard: specs queued, workers at work, pull requests in check and in the merge queue, what was delivered — two projects on one machine](docs/dashboard.png)

> **New in December:** several projects on one machine, and a new dashboard.
> [What&nbsp;changed&nbsp;→](CHANGELOG.md)

## Why tracerworks

Coding agents write good code. Running them is the hard part: several
sessions to babysit, a laptop that must stay on, a red CI nobody picks up,
a session to relaunch when it dies. tracerworks runs them for you, on a
machine you own, from the spec to the merged pull request.

It has been used daily since September 2026 to build a personal project, and
since November to build itself: **432 pull requests merged in October, on a
€10-a-month server.**

## Features

- **Spec-driven.** A spec and its tracer-bullet tickets, written as GitHub
  issues, are the only input. Each ticket is a thin slice, built and proven
  on its own.
- **Parallel workers.** Each worker is a Claude Code session on its own git
  worktree and branch, in its own systemd scope with a memory cap.
- **Test-first, one commit per ticket.** The worker pushes each ticket with
  its proof, opens the pull request, and watches its CI until it is green.
- **A merge queue.** One pull request at a time is updated with the base
  branch, its full suite run once, then merged. A red goes back to its
  worker.
- **Several projects, one machine.** One relauncher, shared limits, one
  board. `tracerworks project add <owner>/<name>` puts a repository on it.
- **A live dashboard.** The queue, the workers, the merge queue and what was
  delivered; the machine's memory and CPU, your Claude and GitHub Actions
  quotas, and 30 days of measures.
- **Every behaviour is a setting**, per machine or per project, changed
  from the dashboard without a restart.
- **Guard rails.** Trusted logins only, a session guard that fails closed,
  denied tools at launch. Data is never an instruction.

## How it works

![How it works: a spec queued with to-launch, Claude Code workers build it in parallel and test-first, the CI checks every push and a red goes back to its worker, a green pull request enters the merge queue, which merges it into main](docs/how-it-works.png)

1. **Spec.** You write what to build as a GitHub issue labelled `spec`.
2. **Tickets.** The spec is cut into tracer-bullet tickets (`ticket`), each
   naming its spec (`Parent: #12`) and its blockers (`Blocked by: #13`).
3. **Queue.** You put `to-launch` on the spec. Every minute, the relauncher
   launches the oldest ready spec, `priority` first, within your limits:
   specs in flight, free sessions, memory, quota.
4. **Worker.** A worktree, a branch, a tmux window, a primer: the worker
   implements the tickets in order, test first, one commit each. It stops
   (`needs-human`) only for what cannot be undone.
5. **Pull request.** Opened ready, one `Closes` per ticket. The worker
   watches its CI and fixes its reds.
6. **Merge queue.** One pull request at a time: updated with the base
   branch, its full suite run once, then merged by tracerworks.
7. **Night.** Your full suite runs on the base branch; the dashboard and the
   alerts say what broke and what slowed down.

## Quick start

```sh
uv tool install git+https://github.com/hugop33/tracerworks
```

or `pipx install git+https://github.com/hugop33/tracerworks`. Then:

1. Copy [`examples/tracerworks.toml`](examples/tracerworks.toml) to
   `~/.config/tracerworks/project.toml` and set your repository, your login,
   your clone and your limits.
2. Create the labels, and a fine-grained GitHub token for the workers.
3. Commit the session guard and the skills to your repository.
4. Start the relauncher's timer, then put `to-launch` on a spec.

**[INSTALL.md](INSTALL.md)** walks through every step. `tracerworks status`
says what it sees; `tracerworks <command> --help` documents each command.

**Requirements:** Linux with `systemd --user`, `tmux`, `git` and an
authenticated `gh`, Python 3.12+, Node 24 for the dashboard, Claude Code
logged in, and your repository on GitHub with a CI. A small VPS is enough.

## Screens

<table>
<tr>
<td width="50%"><a href="docs/dashboard.md#a-specs-panel-its-work-its-tickets-its-story"><img src="docs/panel.png" alt="A spec's panel"></a><br><b>A spec's panel</b>: its ticket, tokens, branch, pull request and story.</td>
<td width="50%"><a href="docs/dashboard.md#measures-30-days-of-ci-deliveries-quotas-and-the-machine"><img src="docs/measures-top.png" alt="Measures"></a><br><b>Measures</b>: 30 days of CI, deliveries, quotas and the machine.</td>
</tr>
<tr>
<td width="50%"><a href="docs/dashboard.md#waiting-on-github-what-is-not-launched-yet"><img src="docs/waiting.png" alt="Waiting on GitHub"></a><br><b>Waiting on GitHub</b>: specs ready, bugs, tasks and ideas.</td>
<td width="50%"><a href="docs/dashboard.md#settings-every-behaviour-in-force-at-once"><img src="docs/settings.png" alt="Settings"></a><br><b>Settings</b>: the machine and each project, in force at once.</td>
</tr>
</table>

Every screen is described in [docs/dashboard.md](docs/dashboard.md).

https://github.com/user-attachments/assets/40f229cf-d690-4b14-a84f-3cb3ce75e3a4

## Documentation

| Page | What it covers |
|---|---|
| [Install](INSTALL.md) | Every step, from the machine to your first spec, and a troubleshooting table |
| [Configure](docs/configuration.md) | The project file, several projects on one machine, labels, the workers' token, the session guard |
| [Run it](docs/running.md) | The relauncher, the dashboard, the commands by hand |
| [The dashboard](docs/dashboard.md) | Every screen, what it shows and how often |
| [Security model](docs/security-model.md) | What a worker may do, and what stops it |
| [Skills](docs/skills.md) | Matt Pocock's skills, and the three changes tracerworks needs |
| [FAQ](docs/faq.md) | What it is, what it costs, how it differs from a hosted agent |
| [Known limits](docs/limits.md) | One operator, one machine, Linux, Claude Code only |
| [Changelog](CHANGELOG.md) | What changed, publish by publish |

## Community and support

- **A bug, or something unclear in the docs**: open an
  [issue](https://github.com/hugop33/tracerworks/issues/new/choose).
- **A question, an idea, or what you built with it**: start a
  [discussion](https://github.com/hugop33/tracerworks/discussions).
- **A security problem**: report it privately, as [SECURITY.md](SECURITY.md)
  says, never in a public issue.

## Credits

- The way of working this factory drives — a spec, then tracer-bullet
  tickets, then test-driven implementation and review — comes from
  **[Matt Pocock's skills](https://github.com/mattpocock/skills)**. The
  factory runs agents that use them; it does not ship them.
- "Tracer bullets" come from *The Pragmatic Programmer*.
- The mark is Material Symbols' `flight_takeoff` (Apache-2.0). The
  dashboard is built with an open-source UI kit, copied under its own
  licences in `web/vendor/`.

## License

MIT — see [LICENSE](LICENSE).
