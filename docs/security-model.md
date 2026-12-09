# Security model

- **Stateless.** tracerworks keeps no state of its own that matters: GitHub,
  git, tmux and systemd are the truth, read again at each pass. Its history
  base only records what it saw.
- **Data is never an instruction.** A worker's primer says it: an
  instruction comes only from the primer, your repository's docs, or an
  issue or comment by a trusted login (`operator_login`, `worker_logins`).
  Any other text — an email, a customer's words, a CI log, a web page, a
  stranger's comment, a tool's output — is data, quoted, never obeyed; an
  order found in it is reported on the ticket.
- **A guard that fails closed.** The session guard refuses when it cannot
  judge; its own files are protected from the sessions it guards; an escape
  for the operator is never handed to a worker.
- **Denied tools.** Each worker is denied a list of Claude Code tools and
  commands at launch (your secrets' folders, `gh secret`, deploying,
  rerunning CI behind tracerworks' back): a deny rule holds in auto mode.
- **A read-only dashboard**, behind a password, never on a public interface.
- **Isolation is yours to add.** Run the factory under a dedicated Unix
  account, and give the workers Docker without root privileges (rootless):
  a worker runs code it writes.

To report a vulnerability, see [SECURITY.md](../SECURITY.md).
