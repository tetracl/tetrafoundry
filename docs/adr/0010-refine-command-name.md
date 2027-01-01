# ADR-0010: Rename the command that rewords a digest note

Status: Accepted
Date: 2027-01-01
Decision issue: #79
Raised by: M3.T2

## Context

The plugin cannot register the slash command `/refine`.

- Section 18 ("Interface") lists the slash commands `/explain`, `/feedback`, `/refine <note>` and `/apply-proposals`. The roadmap's acceptance criterion for M3 names the same four.
- Hermes 1.0.2 has a built-in command `/refine`: "Review this conversation now and save lessons to memory/skills". When a plugin registers the name of a built-in command, Hermes skips it and logs a warning. Built-in commands always win.
- Section 18 ("Behaviour and invariants") also says that the plugin "needs no change to Hermes".
- With the plugin of M3.T2, Hermes registers every command except `/refine`, and the acceptance test A11 fails for this reason only. The other three names and `/refinery-schedule` are free.

## Options

1. **Keep the design as written.**
   - *Cost and consequences:* The command does not exist for the user, and A11 cannot pass, unless Hermes renames its own command. A user who types `/refine` gets the built-in one, which reviews the conversation.

2. **Rename the command to `/refine-note` (recommended).**
   - *Cost and consequences:* One name changes in the code, its texts, the README and the test. The name says what is reworded, and a user who knows Hermes's `/refine` is not misled.

3. **Drop the slash command; the user asks for it in the chat.**
   - The plugin offers the same function as a tool for the agent.
   - *Cost and consequences:* No name to collide. The agent decides when to call it, so a rewrite of a note no longer needs an explicit command.

## Recommendation

Accept **Option 2**. It keeps the function and the explicit command, and needs no change to Hermes.

## Changes if accepted

- Design sections:
  - Section 18, "Interface": `/refine <note>` becomes `/refine-note <note>`.
- Interfaces and tests:
  - The command name in `extensions/refinery/hermes/`, `extensions/refinery/skills/refinery/SKILL.md` and `extensions/refinery/README.md`.
  - The expected names in `extensions/refinery/tests/test_hermes_plugin.py` (A11) and the texts in `test_hermes_texts.py`.
  - A row for ADR-0010 in `docs/adr/README.md`.
- Plans and tasks affected:
  - `docs/roadmap.md`, M3: the acceptance criterion names `/refine-note`.
  - `docs/plans/M3.md`: acceptance row A11, and the text and needs of M3.T2.
- New tasks: none. M3.T2 includes the work.

## Decision

Accepted (Option 2), 2027-01-01, said to the agent in a session, in answer to the question whether ADR-0010 is accepted with Option 2, among others:

> "yes to all, merge PR #80 and run the extra round"
