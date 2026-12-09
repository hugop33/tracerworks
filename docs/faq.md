# FAQ

**What is tracerworks?**
An open-source, self-hosted orchestrator of AI coding agents. It turns
GitHub issues (a spec and its tickets) into tested, merged pull requests,
with Claude Code workers running in parallel on one Linux machine, a merge
queue and a dashboard.

**Why "tracer"?**
The tickets are tracer bullets: thin end-to-end slices, each built, tested
and committed on its own, so a spec advances in small proven steps. The idea
comes from *The Pragmatic Programmer*; the skills that write such tickets
come from [mattpocock/skills](https://github.com/mattpocock/skills).

**Which coding agents does it run?**
Claude Code today, in auto mode, with the model and effort you choose per
spec. The code has a place for a second provider, Codex, but launching Codex
workers is not wired yet.

**Does it need a server?**
A Linux machine with `systemd --user` that stays on: a small VPS is enough.
The workers, the relauncher and the dashboard all run there; you steer from
GitHub and the dashboard.

**Is it safe to let agents merge their own work?**
They don't merge it: tracerworks does, through the merge queue, only for a
ready pull request by a trusted author whose CI is green on the base branch
of the moment. Workers obey trusted logins only, run under a session guard
that fails closed, and are denied the tools you name. What they may decide
alone, and what they must ask you, is written in their primer.

**How much does it cost?**
tracerworks is free (MIT). You pay for your Claude Code plan or API usage,
your CI minutes and the machine. The dashboard shows the Claude and GitHub
Actions quotas, and `tracerworks usage <spec>` the tokens a spec cost.

**How is it different from a hosted coding agent?**
A hosted agent runs a task in its vendor's cloud. tracerworks runs on your
own machine, with your CI and your rules, drives several workers through one
queue, and owns the whole path from spec to merge: launch, resume after a
pause or a session that died, CI reruns, merge queue, cleanup.

**Is it ready for production use?**
It is alpha software for one operator. It has been used daily since
September 2026 on two projects, a personal project and tracerworks itself;
expect rough edges anywhere else.
