# Run it

## The relauncher

A user timer runs `tracerworks clean` then
`tracerworks start-next` every minute: copy
[`examples/systemd/`](../examples/systemd) into `~/.config/systemd/user/`, then
`systemctl --user enable --now tracerworks-next.timer`. Its journal is the
project file's `relauncher_log`; a refusal there ("no free session", "queue
empty") is normal.

## The dashboard

`tracerworks serve` serves it, read only but for the
star and the settings, behind HTTP Basic (the password in the project
file's `secret_file`), on the host and port you set — localhost, with your
own HTTPS proxy in front. It is a web app — Factory, Measures, Waiting on
GitHub, Settings — that `self-update` builds from the tool's `web/` folder
with the machine's Node and `serve` serves under `/app/`; `/` leads there,
and an address of the single page it replaced (`/#measures`) opens its
screen. The app opens `GET /events` (Server-Sent Events: `snapshot`,
`local`, `gauges`) and keeps the last state of each, with `snapshot.json`
at opening and as its fallback: a worker changing state shows within two
seconds. The server answers gzipped to a browser that takes it, with a 304
for a snapshot the client holds already (`If-None-Match`).

## By hand

`tracerworks status` (workers, runners, memory, quota),
`start <spec>`, `message <spec>`, `pause`, `resume`, `stop`, `set-aside`,
`history <spec>`, `usage <spec>`, `db` (the history base, read only).

## On a machine of several projects

A spec is `<slug>#<n>`
(`tracerworks stop shop#12`; `12` alone holds on one project only);
`status`, `start-next`, `clean` and the dashboard serve every project —
`--project <slug>` keeps one. The relauncher makes one pass for the machine:
its `max_workers` and `in_flight` count every project's workers, a project's
own `in_flight` bounds it alone, and between projects `priority` goes first,
then the project with the fewest specs in flight, then the one that
launched the least recently. Each line of its journal names its project, or
the machine. The dashboard shows the machine once, then each project under
its pill, with a filter; `self-update` installs the tool once and each
project's file from its own repository. `tracerworks db-merge <base>` merges
a second history base into the machine's, each row once.
