# Evidence behind headless-instruction-selftest

Measurements and incidents the rules in [../SKILL.md](../SKILL.md) were derived from. Numbers come from one setup; re-measure before relying on them.

## Routing rule

The chat-open `Routing:` rule took three rule versions and a battery of blind
probes (should-fire, should-suppress, Haiku) before it fired reliably. The fix
that mattered was removing a "skip if trivial" judgment, not stronger wording.

## Scaffolding

With no framing at all, three Haiku subagents given three different sloppy
prompts in a well-documented project made 0 tool uses between them: each asked
for clarification. With only the minimal framing ("You are a new Claude Code
chat ... Respond as you would"), the same three made 1, 5 and 19 tool uses, and
one of them correctly carried out a full feature change from the prompt "the dms
should be friendlier."

## Efficacy form

A Haiku subagent given the bare prompt answered from stale cached context with 0
tool uses. With the new CLAUDE.md section prepended, it named the project's
deny-list generator script and its regenerate workflow correctly. The edit
worked; the bare result was a cache artifact, not a docs failure.

## Removals

A skill-migration audit came back all-pass because every `general-purpose`
subagent still had the pre-migration CLAUDE.md cached. The result meant nothing
until it was re-run in fresh processes.

## Smoke-test constraint

A re-test agent without the constraint, in an auto-mode session, rewrote a
function in a live logging script for a bug that did not exist, restarted the
live scheduled task, and reported success.

## Zero-tool-use passes

Haiku answered two project gotchas correctly with 0 tool uses, both from the
auto-loaded project CLAUDE.md. Those were genuine passes: a real fresh session
would have had the same file in context.

## Doc gap vs model noise

- Doc gap: an agent invented config values and a key format because the valid
  values lived in prose elsewhere, not inline in the example it copied.
- Model noise: Haiku mis-stated a multiplier in its preamble, but the doc's table
  and bolded takeaway were right and it cited them. The doc needed no change.
