# Changelog

What changed in tracerworks, newest first. Each entry is one publish of
this repository.

## 2026-12-08 — One machine, several projects, and a new dashboard

45 pull requests merged since the last publish, 32 of them built by
tracerworks' own workers: since November, the factory builds its own code.

### One machine, several projects

- **One tracerworks serves every repository of a machine.** A machine file
  says once what they share (paths, dashboard, alerts, the Claude quota, the
  workers' token, the limit on specs in flight); each repository keeps its
  own project file. One relauncher picks the next spec across all of them.
- **`tracerworks project add <owner>/<name>`** puts a repository on the
  factory: it checks the workers' token, clones it, writes its project file
  and opens a welcome pull request. From your own computer, the
  `factory-add` skill runs it over ssh.
- **One board for all projects**, or one project at a time. Each project has
  a colour and a three-letter tag, chosen in its settings.

### A new dashboard

- **A web app**: Factory, Measures, GitHub and Settings. It needs Node 24:
  `self-update` builds it, or `npm run build` in your clone (see
  [INSTALL.md](INSTALL.md), « Serve the dashboard »). Its
  design system is an open-source UI kit, copied whole under its own
  licences in `web/vendor/`.
- **It follows the factory by itself.** No Refresh button: the workers every
  5 seconds, pull requests and CI every half minute while you watch. A spec
  labelled `to-launch` shows in the queue within 10 seconds. A lost request
  never freezes the page.
- **Every behaviour is a setting**, for the machine or for one project:
  launches, model and effort, worker limits, waits, the merge queue, alerts.
  A change holds at the next pass, without a restart; each one is kept in
  the history, and a search finds any setting.
- **Measures in nine charts**: CI runs and duration, the merge queue, merges
  and deployments per day, merges across all projects, waits by cause, cost
  per pull request, the machine's free memory.

### Chained specs

- A spec that builds on another starts on its branch as soon as that one's
  pull request is ready. Its own pull request waits, locked, until the first
  one merges, then enters the merge queue.
- A spec whose ticket waits for another spec does not start; a worker that
  reaches such a ticket gives its session back.

### Fewer stuck workers

- A worker session that dies during development keeps its place and restarts
  once; if it dies twice, an alert says so.
- A conflict GitHub reports but git merges cleanly is merged by tracerworks
  itself, without waking the worker.
- A worker waiting for a background job keeps its session when a red arrives.
- One issue per flaky test: duplicates are closed on the oldest.
- A merged spec leaves the board at once, even without a worker.
- Lowering the sessions limit applies by itself: the most recent spec is set
  aside at a safe point, keeps its rank, and resumes when a session frees.
- A base moved by light pull requests is rechecked by the light lane, not by
  a second full suite.
