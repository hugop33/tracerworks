# Skills

The workers and you use skills: the **spec, tickets, implement, TDD and code
review** skills of [mattpocock/skills](https://github.com/mattpocock/skills),
installed in your repository's `.claude/skills/`. tracerworks ships one of
its own, [`to-launch`](../.claude/skills/to-launch/SKILL.md): hand specs to the
queue. Three changes to `to-tickets` make its tickets readable by
tracerworks:

1. **Invocable by the model**: remove `disable-model-invocation: true`, so
   that an agent cuts the tickets right after writing the spec.
2. **Blockers on one line**: `Blocked by: #13, #14`, the form tracerworks
   reads.
3. **The parent on one line**: `Parent: #12` (or a `## Parent` section whose
   first reference is the spec).
