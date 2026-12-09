# Installing tracerworks

This guide takes you from nothing to a first spec built by a worker: a Claude
Code session in its own git worktree, which opens a pull request that the
merge queue tests and tracerworks merges. Count about an hour: most of it is
creating labels, a GitHub token and a session guard in your repository.

You need a Linux machine you control (a small VPS is enough), and a
repository on GitHub with a CI.

## Contents

1. [Requirements](#1-requirements)
2. [Install the command](#2-install-the-command)
3. [Write the project file](#3-write-the-project-file)
4. [Create the labels](#4-create-the-labels)
5. [Give the workers their GitHub token](#5-give-the-workers-their-github-token)
6. [Put the session guard in your repository](#6-put-the-session-guard-in-your-repository)
7. [Add the skills](#7-add-the-skills)
8. [Check the setup](#8-check-the-setup)
9. [Start the relauncher](#9-start-the-relauncher)
10. [Serve the dashboard](#10-serve-the-dashboard)
11. [Launch your first spec](#11-launch-your-first-spec)
12. [Optional: alerts and quotas](#12-optional-alerts-and-quotas)
13. [Troubleshooting](#13-troubleshooting)
14. [Update and uninstall](#14-update-and-uninstall)
15. [Several projects on one machine](#15-several-projects-on-one-machine)

## 1. Requirements

| What | Why |
|---|---|
| Linux with `systemd --user` | each worker runs in its own scope, capped in memory; the relauncher is a user timer |
| `tmux` | each worker is a tmux window you can attach to |
| `git` and the GitHub CLI `gh`, authenticated | worktrees, branches, issues, pull requests, CI |
| Python 3.12 or later, and `uv` or `pipx` | tracerworks is a Python command, standard library only |
| [Claude Code](https://claude.com/claude-code), logged in | each worker is `claude --permission-mode auto` |
| A GitHub repository with a CI workflow | the workers push to it; the merge queue runs its CI |

Run the factory under a **dedicated Unix account** with no access to your
production secrets: a worker runs the code it writes. If your tests need
Docker, give that account Docker without root privileges (rootless).

Let the account's user services run while nobody is logged in:

```sh
loginctl enable-linger "$USER"
```

## 2. Install the command

```sh
uv tool install git+https://github.com/hugop33/tracerworks
# or
pipx install git+https://github.com/hugop33/tracerworks

tracerworks --help
```

Both install the `tracerworks` command in `~/.local/bin`; the systemd units
of step 9 expect it there.

Keep a clone of this repository too: you will copy the session guard and the
examples from it.

```sh
git clone https://github.com/hugop33/tracerworks ~/tracerworks-src
```

## 3. Write the project file

Every value specific to your project lives in one TOML file, none in the
tool. Start from the commented example:

```sh
mkdir -p ~/.config/tracerworks
cp ~/tracerworks-src/examples/tracerworks.toml ~/.config/tracerworks/project.toml
```

tracerworks reads `--config`, else `$TRACERWORKS_CONFIG`, else
`~/.config/tracerworks/project.toml`. Change at least:

- `[github] repo`: your repository, `owner/name`.
- `[github] operator_login`: your GitHub login. Issues and comments by this
  login (and `worker_logins`) are instructions to a worker; anyone else's are
  data, quoted and never obeyed.
- `[github] runner`: your self-hosted CI runners, if any.
- `[git] repo_dir`: your main clone of the repository, on this machine. Each
  worker gets a worktree of it.
- `[workers] tmux_session`: the tmux session the workers' windows open in.
- `[workers] in_flight`, `memory_max`: how many specs at once, and each
  worker's memory cap.
- `[workers] disallowed_tools`: what no worker may run or read. Name your
  production and your secrets' folders.
- `[workers] primer_rules`: your rules, added to every worker's first
  instruction.

The tmux session must exist before the first launch:

```sh
tmux new-session -d -s your-app
```

## 4. Create the labels

tracerworks reads the queue from GitHub labels. Create them once (the names
are the project file's; change them there and here together):

```sh
for label in spec ticket bug task idea ready-for-agent to-launch priority \
             starred in-progress needs-human merge-queue-testing skip-queue; do
  gh label create "$label" --repo your-name/your-app --force
done
```

| Label | Put by | What it does |
|---|---|---|
| `spec`, `ticket`, `bug`, `task`, `idea` | you, your skills, the workers | the nature of an issue |
| `ready-for-agent` | you | the spec is ready to be built |
| `to-launch` | you | the spec enters the queue |
| `priority` | you | first in the queue |
| `starred` | you | first on the dashboard |
| `in-progress` | the worker | the ticket it is on |
| `needs-human` | the worker, tracerworks | a question waits for you |
| `merge-queue-testing` | tracerworks only | the pull request the queue is testing |
| `skip-queue` | you | a production emergency: merges alone when green |

Optional: one label per model or effort a spec may ask for, such as
`model-sonnet` or `effort-xhigh` (`model_label_prefix`, `effort_label_prefix`).

## 5. Give the workers their GitHub token

The workers push, comment and open pull requests with a token of their own,
never yours. Create a
[fine-grained personal access token](https://github.com/settings/personal-access-tokens/new)
for **this repository only**:

- read and write: Contents, Pull requests, Issues, Workflows;
- read: Actions, Commit statuses, Checks.

Store it in the file `github_token_file` names, readable by you only:

```sh
install -m 600 /dev/null ~/.config/tracerworks/worker-github.token
"${EDITOR:-nano}" ~/.config/tracerworks/worker-github.token   # paste the token
```

## 6. Put the session guard in your repository

**This step is required.** Before every launch and every resume, tracerworks
tries the worktree's guard: a harmless call must pass, and a call to
`guard_probe_tool` must be refused. A worktree with no guard, or a guard
that answers wrong, is not launched, and the refusal says what to repair.

The guard is a Claude Code `PreToolUse` hook. It refuses what no session may
do on your systems: write to a read-only repository, write to your production
shop's API, call a list of forbidden tools. It fails closed: a guard that
cannot judge refuses.

From your repository's root:

```sh
mkdir -p tools .claude
cp -r ~/tracerworks-src/src/session_guard tools/session_guard
cp ~/tracerworks-src/examples/session_guard.json .claude/session_guard.json
```

Then add the hook of
[`examples/claude-settings.json`](examples/claude-settings.json) to your
`.claude/settings.json` (create it with that content if you have none).

Edit `.claude/session_guard.json`, the guard's rulebook:

- `read_only_dirs`: folders no session may write to (another repository
  beside this one, for example).
- `read_only_shops`: hosts no session may write to through the shell.
- `forbidden_tool_prefixes`: tools no session may call. Keep one prefix that
  covers `guard_probe_tool` (the example's `mcp__claude_ai_` covers
  `mcp__claude_ai_tracerworks_probe`).
- `protected_paths`: files the sessions may not change, the guard's own
  among them.

**Commit and push these files on your base branch**: each worker's worktree
starts from it, and the guard tracerworks tries is the worktree's.

## 7. Add the skills

The workers follow skills: the **spec, tickets, implement, TDD and code
review** skills of [mattpocock/skills](https://github.com/mattpocock/skills).
Install them in your repository's `.claude/skills/`, with tracerworks' own
`to-launch` skill:

```sh
cp -r ~/tracerworks-src/.claude/skills/to-launch .claude/skills/to-launch
```

Three changes to `to-tickets` make its tickets readable by tracerworks:

1. **Invocable by the model**: remove `disable-model-invocation: true`.
2. **Blockers on one line**: `Blocked by: #13, #14`.
3. **The parent on one line**: `Parent: #12` (or a `## Parent` section whose
   first reference is the spec).

Commit them on your base branch too.

## 8. Check the setup

```sh
tracerworks status
```

It reads the project file and says what it sees: workers, runners, memory,
provider, quota. A setting missing or of the wrong kind is named.

## 9. Start the relauncher

A user timer runs `tracerworks clean` (it frees the places of finished
workers), then `tracerworks start-next` (it launches the oldest ready spec
whose head ticket is free), every minute:

```sh
mkdir -p ~/.config/systemd/user
cp ~/tracerworks-src/examples/systemd/tracerworks-next.* ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now tracerworks-next.timer
```

Its journal is `relauncher_log` (`~/tracerworks-next.log` in the example). A
refusal there, such as "no free session" or "queue empty", is a normal
answer.

## 10. Serve the dashboard

The dashboard is a web app, the `web/` folder of this repository, built with
Node 24. A tool installed by `uv tool install` or `pipx` holds no build of
it: the dashboard would answer « the web app is not built » (503). Either
install the tool with `self-update` from your clone ([§14](#14-update-and-uninstall)),
which builds the app beside the copy it installs, or build it once in your
clone and run the dashboard from there:

```sh
cd ~/tracerworks-src/web && npm ci && npm run build
```

and, in the unit below, `ExecStart=/usr/bin/env PYTHONPATH=%h/tracerworks-src/src python3 -m tracerworks serve`.
Build it again after each `git pull` of the clone.

The dashboard is read only, behind HTTP Basic. Its password lives in
`secret_file`, readable by you only:

```sh
install -m 600 /dev/null ~/.config/tracerworks/dashboard.secret
openssl rand -base64 24 > ~/.config/tracerworks/dashboard.secret
```

Run it as a user service, `~/.config/systemd/user/tracerworks-serve.service`
(the name is `[serve] service`):

```ini
[Unit]
Description=tracerworks: the dashboard

[Service]
Environment=TRACERWORKS_CONFIG=%h/.config/tracerworks/project.toml
ExecStart=%h/.local/bin/tracerworks serve
Restart=on-failure

[Install]
WantedBy=default.target
```

```sh
systemctl --user daemon-reload
systemctl --user enable --now tracerworks-serve
```

It listens on `[serve] host` and `port` (`127.0.0.1:8787` in the example).
Keep it on localhost and put your own HTTPS proxy in front, or reach it
through an SSH tunnel: never on a public interface. Any user name works; the
password is the file's.

## 11. Launch your first spec

1. Write a GitHub issue labelled `spec` and `ready-for-agent`: what to build
   and why. The `to-spec` skill writes one with you.
2. Cut it into tickets, each a GitHub issue labelled `ticket` and
   `ready-for-agent`, whose body names the spec (`Parent: #12`) and its
   blockers (`Blocked by: #13`). The `to-tickets` skill does it.
3. Put `to-launch` on the **spec** (the `to-launch` skill checks it first).

Within a minute, the relauncher starts a worker. Follow it:

```sh
tracerworks status              # its phase, its ticket, its branch
tmux attach -t your-app         # its window, live
tracerworks history 12          # each change of its state, and why
```

The worker implements the tickets one commit each, test first, opens the
pull request ready, and rests once its CI is green. The merge queue then
tests the pull request once more on the base branch of the moment, and
tracerworks merges it.

## 12. Optional: alerts and quotas

- **Alerts on Telegram**: a bot's token in `[alerts] telegram_token_file`
  (mode 600) and your chat's id in `telegram_chat_id`; then
  `tracerworks alert-test`.
- **Claude usage on the dashboard**: set `[quotas] claude_statusline = true`;
  the workers then hand their usage to `tracerworks statusline`.
- **GitHub Actions minutes**: a read-only token ("Plan: read") in
  `[quotas] billing_token_file`.
- **The machine's health**: a journal of memory, load and disk at
  `[history] health_log`, one line every few minutes; the dashboard reads it
  if it exists.

## 13. Troubleshooting

| You see | It means |
|---|---|
| "no free session", "queue empty" in the relauncher's journal | a normal refusal: nothing to launch now |
| "tickets not created yet" on a spec | no open ticket names it as its parent: check `Parent: #n` |
| a launch refused by the guard | step 6: the guard is absent from the base branch, or answers wrong; the refusal says which |
| "no new worker: 3/3" | every session is busy; the spec starts when one is free |
| a worker's question, `needs-human` on its spec | it waits for you: answer on the issue, or `tracerworks message <spec>` |

`tracerworks <command> --help` documents each command.

## 14. Update and uninstall

```sh
uv tool upgrade tracerworks           # or: pipx upgrade tracerworks
```

**Or install from your clone, reviewed commits only.** `tracerworks
self-update` installs a copy of the tool taken from a base branch, never from
a working tree, with your project file beside it, and writes the launcher
`<bin_dir>/tracerworks` that runs it. To take the tool from your clone of
this repository and the project file from your own repository, say so in
`[install]`:

```toml
[install]
tool_repo_dir = "~/tracerworks-src"   # tool_remote, tool_branch: those of [git] unless said
source_dir = "src/tracerworks"        # in the tool's repository
config_in_repo = "tracerworks.toml"   # in your repository, reviewed like code
```

Then, the first time, from the clone checked out on its base branch, and
`tracerworks self-update` after each update of either repository:

```sh
PYTHONPATH=~/tracerworks-src/src python3 -m tracerworks \
    --config ~/your-project/tracerworks.toml self-update
```

Each install is a folder of `[paths] install_dir` named after both commits
(`<tool>-<project file>`); a `current` link points at the one that runs, and
the report says both commits, before and after. A missing clone or branch
stops it before `current` moves. To go back, point `current` at the previous
folder (`ln -sfn <folder> current.new && mv -T current.new current`, in
`install_dir`) and restart the dashboard's unit.

When the tool's commit holds a web app (`web/package.json`), `self-update`
builds it in the copy with the machine's Node (`npm ci`, `npm run build`).
It looks for `npm` on its own PATH, then in `[install] node_bin`, then in
fnm's stable folder (`~/.local/share/fnm/aliases/default/bin`): a plain
`ssh host tracerworks self-update` is no login shell, and a Node that
`.bashrc` puts on the PATH is not on it. Name the folder once if your Node
lives elsewhere:

```toml
[install]
node_bin = "~/.nvm/versions/node/v24.11.0/bin"   # holds npm and node
```

With no `npm` found and an app to build, nothing is archived: the refusal
says the three places looked and this key. An app whose tree did not change
since the installed copy is not built again, and needs no Node.

To remove it:

```sh
systemctl --user disable --now tracerworks-next.timer tracerworks-serve
uv tool uninstall tracerworks         # or: pipx uninstall tracerworks
```

Your worktrees, project file and history base stay where the project file
put them.

## 15. Several projects on one machine

One tracerworks serves every project of a machine. A **machine file** says
once what they share, and lists the projects; each project keeps its own
file, in its own repository, without the machine's sections and keys. Start
from the commented [`examples/machine.toml`](examples/machine.toml).

- **What is the machine's**: `[paths]` but `cache_dir`, `[serve]`, `[alerts]`;
  in `[quotas]` the Claude file and status line, the billing token, the
  included minutes; in `[history]` the base, the journals, the copies and
  slopes; in `[workers]` the slice and its caps, the operator, the workers'
  one token, the environment taken out, and `in_flight`; in `[install]` the
  tool; in `[mcp]` the units. A project file listed by a machine that says
  one of them is refused, with the file where it belongs.
- **What stays each project's**: its repository, labels, logins, clone, CI,
  merge queue, primer, waits, and its names — `tmux_session`,
  `window_prefix`, `scope_prefix`, `worktree_root`, `cache_dir`, distinct
  from every other project's. Its own `[workers] in_flight` bounds it alone.

Point `--config` (or `$TRACERWORKS_CONFIG`) at the machine file. The first
time, its projects' `file` name your clones' project files; run
`tracerworks self-update` — it installs the tool once and each project's
file from its own repository, at its base commit, under
`<install_dir>/current/projects/<slug>/` —, point `file` there, and run it
again. The launcher then points at the machine file.

On the machine, a spec is `<slug>#<n>`; `status`, `start-next`, `clean` and
`serve` serve every project, `--project <slug>` keeps one. One relauncher,
one dashboard: the machine's limits count every project's workers, and each
line of the relauncher's journal names its project or the machine.

**Adding a project: `tracerworks project add <owner>/<name> [--slug <slug>]`**,
on the machine. Each step looks at what is there first, and the report says
each one:

1. the names drawn from the slug (the repository's name, or `--slug`) — tmux
   session `<slug>`, scope prefix `<slug>-`, worktrees
   `~/.agent-worktrees-<slug>`, cache `~/.cache/tracerworks/<slug>` — tried
   against the machine as its load would: a slug taken or a name shared is
   refused before anything is made, with the remedy;
2. the workers' token must read the repository (refused otherwise, with the
   remedy); without a token, the workers use the machine's `gh` login;
3. the clone, beside the machine's first project's;
4. its CI: the workflow that runs on `pull_request` (the first by name);
5. its project file, written beside the machine file
   (`projects/<slug>/tracerworks.toml`): the example's defaults,
   `in_flight = 1`, the machine's trusted logins, and every rule the
   machine's projects deny;
6. the factory's labels, created where missing;
7. its `[[project]]` entry in the machine file, which must still load;
8. Claude Code's trust of its clone (`hasTrustDialogAccepted` in
   `~/.claude.json`): no first worker stops on "Do you trust this folder?";
9. a **welcome pull request**, ready, from `tracerworks/welcome`: the
   session guard (`tools/session_guard/`, from the tool's repository), its
   rulebook (the first found in the tool's repository or a project's), its
   hook **added** to an existing `.claude/settings.json`, the skills the
   repository lacks, the project file, a block **appended** to `CLAUDE.md`,
   and, without CI, a template `.github/workflows/ci.yml` to complete. What
   the repository has is never replaced. The merge queue merges it once its
   CI is green. A **public** repository gets none — it would publish your
   rulebook, skills and deny rules: that is said, and left to you.

It ends with `Left to do:` — ideally nothing. Run again, it doubles nothing
and says what is still missing. Until the repository holds its project file,
`self-update` installs the one the machine lists; once it does, it installs
the repository's and points the project's entry at that installed copy.
Then choose the model, the effort and the project's own primer rules, in a
pull request on that file.

**From your own computer**, the `factory-add` skill
([`.claude/skills/factory-add`](.claude/skills/factory-add)) runs it over
ssh in any Claude Code session — "put `<repo>` on the factory" — and hands
back its report as it is. Copy that folder to `~/.claude/skills/`, and write
the machine's ssh host in `~/.config/factory-add/host`.

**Removing one: `tracerworks project remove <slug>`** takes its entry out of
the machine file and forgets what the Settings tab set for it in the state
file, refused while one of its workers runs and for the last project; its
repository, clone, file and history stay. A slug the machine no longer
serves, still in the state file, is ignored by every reader and said once;
`project remove <slug>` forgets its lines. `project add` refuses a slug
whose settings there were set for another repository. **Two
installs of before** become one machine with their names kept — running
workers need not stop; `tracerworks db-merge <base>` merges the second
history base into the machine's, each row once.
