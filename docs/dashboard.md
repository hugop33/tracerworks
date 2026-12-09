# The dashboard

Every screen of the dashboard, on a fictitious machine of two projects. It is read only and
behind a password, with nothing to click to refresh it: the workers and the
machine's gauges every 5 seconds; the pull requests and their CI every half
minute while you watch, the rest of what GitHub says every five.

## Factory: the queue, the workers, the merge queue

Specs waiting in the queue, workers in development with their tickets, pull
requests in light check and in the merge queue, and what was delivered over
the last 48 hours — each pull request in prod or not yet, by whether a
deployment of its project carries its merge commit. Above them: the machine's memory, CPU and disk, the Claude
and GitHub Actions quotas, and the CI runners.

The board shows every project of the machine, or one at a time: each card
carries its project's tag and colour.

![The Factory tab: five columns, from the queue to the deliveries](dashboard.png)

## A spec's panel: its work, its tickets, its story

A click on a card opens its spec: the ticket its worker is on, its tokens, its
model and effort, its branch, each ticket, its pull request and CI, its place
in the merge queue, and each change of its state.

![A spec's panel beside the Factory tab](panel.png)

## Measures: 30 days of CI, deliveries, quotas and the machine

Pull requests merged per day, CI duration and reds by cause, the merge
queue's time, tokens and cost per pull request, the Claude week and the
Actions month with their projections, the machine hour by hour, the flaky
tests and the alerts.

![The Measures tab: tiles, quotas and charts over 30 days](measures.png)

## Waiting on GitHub: what is not launched yet

The specs ready to launch on your word, and the open bugs, tasks and ideas,
grouped by nature.

![The Waiting on GitHub tab: specs ready, bugs, tasks, ideas](waiting.png)

## Settings: every behaviour, in force at once

Everything the factory does is a setting. For the machine: the sessions at
once, the specs in flight, the provider, the memory a launch needs, the Claude
quota above which nothing starts, its alerts and its gauges' trends. For each
project it serves: its launches (the early start of chained specs, its own
limit, the model and the effort), its workers (memory cap, test and background
limits, primer rules, test commands), every wait, its merge queue and its
specs' alerts. Lists are edited in a side panel, patterns checked before they
are saved. A change is written to the operator's state file and holds at the
next pass, without a restart nor a pull request; the project file's value
stays the default, and « Use the project file » takes it back. Lower the
sessions below the workers running and the machine comes down to it by
itself: each pass sets the most recent spec aside at a safe point (its
worker at rest, or after ten minutes), said in its history; it keeps its
rank and its session, and resumes as soon as one frees. A setting
changed says when (« Changed here 3 h ago »), each change is a line of the
history base — who, when, before, after —, and a search finds any setting of
the machine and its projects. What says who the project is, and what a worker
may never do, stays in the project file, shown locked.

![The Settings tab: launches, quotas and alerts](settings.png)

How to serve it: [Run it](running.md#the-dashboard) and [INSTALL.md](../INSTALL.md), « Serve the dashboard ».
