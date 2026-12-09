---
name: factory-add
description: Put a GitHub repository on the factory — "put <repo> on the factory", "mets <repo> sur la factory", "add this project to the factory". Runs `tracerworks project add` on the factory's machine over ssh and hands its report back as it is, with the welcome pull request's link.
---

This skill does one thing: it runs `tracerworks project add <repo>` on the
factory's machine and reports what it said. It writes nothing here, opens
nothing on GitHub itself, and decides nothing: the machine's command does
every step (token, clone, project file, labels, listing, Claude Code's trust,
the welcome pull request) and says each one.

## 1. The repository

Take the one the person named: `<owner>/<name>`, a GitHub URL, or a bare name
(their own account's). "This project", or none named: the repository of the
current folder — pass no argument.

## 2. Run it

```sh
sh <this skill's folder>/factory-add.sh [<repository>]
```

The script finds the machine in `$FACTORY_HOST`, else in the first line of
`~/.config/factory-add/host` (an ssh host), and its launcher in
`$FACTORY_TRACERWORKS`, else `~/.local/bin/tracerworks`. It resolves the name with
`gh`, refuses whatever is not `<owner>/<name>` before anything reaches the
remote shell, then runs the command over ssh. Give it a few minutes: it
clones the repository and opens a pull request.

## 3. Report

Hand back the command's output **as it is**, in a code block: every step's
line, then `Left to do`. Do not summarize it, reorder it, or soften a
refusal. Then, in one or two sentences:

- the welcome pull request's link (the `welcome:` line), and that the merge
  queue merges it once its CI is green;
- what is left to the person — the `Left to do` items, or "nothing".

When it fails, say which failure it is, plainly:

- **exit 1 with `tracerworks: refused`**: the machine refused (a slug taken, a
  token that does not reach the repository, a folder in the way): quote the
  refusal and its remedy;
- **`repository not found`**: GitHub does not know that name — ask for the
  right one;
- **`cannot be reached by ssh`** (exit 255): the machine is down or the ssh
  key not loaded — nothing was done;
- **`which machine?`**: no machine is named — say where to write it
  (`~/.config/factory-add/host`).

Never retry with other options (`--slug`, another name) on your own: say the
remedy, and let the person choose.

## Installing it

Copy this folder to `~/.claude/skills/factory-add/` on the computer you work
from, and write the machine's ssh host in `~/.config/factory-add/host`.
