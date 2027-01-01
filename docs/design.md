# tetrafoundry: design

## 1. Purpose

The initial scope covers two components for researchers developing
scientific software with coding agents.

- **The kit** (`kit/`). An instruction-only workflow: one `AGENTS.md` and
  skills that any coding agent follows. Projects copy it from a release tag.
- **Refinery** (`extensions/refinery/`). An optional extension that reads the
  records the kit produces (pull requests, issue notes, review findings,
  plans, ADRs, gate records, run records) and turns them into short,
  evidence-backed explanations in an Obsidian vault and on a static site.

This design covers the kit changes K1, K2 and K3 and the Refinery extension,
as accepted in `proposals/0001-refinery.md` (Decision section). The proposal
explains why; this file states what is built.

Refinery does not depend on a particular machine, time zone, schedule, set of
projects or audience. A user chooses those in their own deployment (sections
8 and 19). The maintainer's answers in the proposal's Decision section
describe the maintainer's deployment, which lives in the maintainer's vault,
not in this repository.

An optional Orchestrator is planned alongside Refinery (section 22, ADR-0007).

## 2. Glossary

- **Kit:** the contents of `kit/` at a release tag.
- **Kit project:** a repository that copied the kit and records its version
  in the comment at the top of its `AGENTS.md`.
- **Task record:** the normalised facts about one task: its issue, its pull
  request, its review rounds and its plan entries (section 9).
- **K1 summary:** the four sections of section 5 in a task's pull request
  description.
- **Exploration:** work outside a milestone, recorded as an issue with the
  label `exploration` (section 6).
- **Run:** one execution of a project's code that writes a run record
  (section 7).
- **Fact sheet:** a JSON file of numbers computed by code, never by a model
  (section 10). Text may quote only numbers that appear in a fact sheet or a
  task record.
- **Artifact:** a note or page that Refinery writes: digest, analysis note,
  atlas page.
- **Generated region:** text in a vault note between Refinery's begin and end
  markers (section 11).
- **Registry:** the list of projects Refinery covers (section 8).
- **Vault:** the Obsidian vault at the path in the environment variable
  `REFINERY_VAULT`. Refinery uses only its `Refinery/` folder, so the vault
  can hold other notes.
- **Host:** the program that runs model steps and schedules jobs. In this
  design that is Hermes (section 18).
- **Maintainer:** in a kit project, the person who decides and merges (the
  kit's term). In this repository, the maintainer of tetrafoundry.
- **User:** the person who runs Refinery in their deployment and reads its
  artifacts. A user may maintain some registered projects and only follow
  others (section 8).
- **Deployment:** one user's choice of machines, jobs, schedules, time zone
  and audience (section 19).
- **Machine name:** a name the deployment gives to one machine, such as
  `laptop` or `server`. It is never a host name.
- **Audience:** the readers ELI5 text is written for, set in the deployment
  (section 19).

## 3. Conventions

3.1 Refinery is Python, version 3.11 or newer. The package is
    `tetrafoundry-refinery` in `extensions/refinery/`, the import name is
    `refinery`, and the command is `tf-refinery`.
3.2 The `tf-refinery` command never calls a model. Every model step runs in
    the host, through the skills of section 18. Everything `tf-refinery` does
    is deterministic and testable without a model or a network.
3.3 Commands that produce data print one JSON document to standard output.
    Every JSON document has a field `schema` of the form `refinery.<name>/<n>`.
    Messages for people go to standard error.
3.4 Exit codes: 0 success; 1 failure; 2 bad arguments or bad input; 3 refused
    for safety (sections 11 and 15).
3.5 Times are UTC, written in ISO 8601 with seconds, for example
    `2026-12-08T07:00:00Z`.
3.6 Refinery reads GitHub only through the `gh` command and repository
    contents only through `git`; local draft/bundle assets and figures are
    read from their explicit input directories (ADR-0006). Its only write to
    GitHub is the Lessons pull request of section 17, and only for a project
    whose registry entry allows it.
3.7 Refinery writes in the vault only under `Refinery/`, and only through the
    vault writer of section 11.
3.8 Nothing Refinery writes contains a secret, a host name or an absolute
    path outside the repository it describes. Section 15 defines the check.
    It is required for everything published and recommended for everything
    else.
3.9 ELI5 text: 1 to 3 sentences, no jargon, written for the audience of
    section 2.
3.10 Every claim in an artifact carries at least one evidence handle:
    `pr:<n>`, `issue:<n>`, `commit:<sha>`, `file:<path>[:<line>]`,
    `run:<run_id>`, `fact:<key>`, `fig:<path>`, `adr:<NNNN>`.
3.11 Kit text follows the kit's existing style: short sentences, tables for
    rules, no status words.
3.12 Nothing in the code, the skills or the defaults names a particular
    machine, host, time zone, schedule, project or audience. These come only
    from the registry (section 8) and the deployment (section 19). Examples
    and test fixtures use neutral names (`laptop`, `server`, `example`).
3.13 External programs Refinery calls: `git`, `gh`, `d2` (version 0.6 or
    newer, for the atlas) and, when installed, `gitleaks` (version 8.19 or
    newer, for section 15). A command that needs a missing program exits 1
    and names it.
3.14 Refinery runs on macOS and Linux. Windows is not supported yet,
    because the kit's skill links need symbolic links. Nothing else in the
    design assumes one operating system.

## 4. Protected paths

| Path | What must not change | Check |
| --- | --- | --- |
| `kit/` | Anything, without a matching entry under "Unreleased" in `CHANGELOG.md` or a matching release bump where `kit/AGENTS.md`, `CITATION.cff`, and a new non-empty top release heading in `CHANGELOG.md` all advance together to the same new version (ADR-0003) | The kit consistency test of section 5 fails if a pull request changes `kit/` without either a new entry under "Unreleased" or a matching release bump in `CHANGELOG.md`, `kit/AGENTS.md`, and `CITATION.cff` (ADR-0003) |
| `kit/AGENTS.md` version comment, `CITATION.cff` version | That they name the same version, equal to the newest released heading in `CHANGELOG.md` | Kit consistency test (section 5) |
| `LICENSE`, `LICENSE-KIT` | Their text | Checksums in the test suite |
| Root `.agents/`, `.claude/`, `CLAUDE.md`, kit-derived sections of root `AGENTS.md` (ADR-0004) | That they equal `kit/` of the release named in the root version comment | Pinned-copy test verifies root `.agents/`, `.claude/skills/`, `CLAUDE.md`, and the kit-derived sections of root `AGENTS.md` against `kit/` at the tag in the root version comment (ADR-0004) |

## 5. Kit change K1: task summary in every pull request

### Purpose
Every task's pull request says, in a fixed shape, what was achieved, how, what
was tried and dropped, and what could break. You read it, reviewers check it,
and Refinery parses it.

### Interface
In `kit/.agents/skills/implement-task/SKILL.md`, step 5, the pull request
description gets these four sections, as level-2 Markdown headings, in this
order, in addition to the existing ones:

    ## What was achieved
    ## Approach and why
    ## Tried and dropped
    ## Known issues and risks

In `kit/.agents/skills/review/references/fidelity.md`, a check: "Do the four
summary sections agree with the code and with the checks that ran? A section
that claims more than the code does is a finding."

Parser, in Refinery:

    tf-refinery parse-summary <file|->      # prints refinery.summary/1

    {"schema": "refinery.summary/1",
     "sections": {"achieved": str|null, "approach": str|null,
                  "tried": str|null, "issues": str|null},
     "problems": [{"section": str, "kind": "missing"|"empty"|"too_long"}]}

### Behaviour and invariants
- All four sections are required in every task's pull request, trivial tasks
  included.
- "None." is a valid section body.
- Each section body is at most 600 characters, counted after trimming.
- Numbers in "What was achieved" come only from checks or runs that ran. A
  number from a run cites its run (`run:<run_id>`, section 7).
- The parser matches headings exactly. Heading text in another case, at
  another level or in another order is reported as missing. It never guesses.
- Detailed `refinery.summary/1` parsing and layout rules (ADR-0001):
  - **Strict literal heading syntax:** a K1 heading must be the exact literal
    line `## <title>`, ignoring only trailing spaces and tabs (no leading
    indentation, extra internal spaces, trailing `#`, or punctuation).
  - **Section termination:** any ATX heading (`#`–`######`, up to 3 leading
    spaces) outside fenced code blocks and HTML comments ends the current K1
    section; subheadings do not appear inside a K1 section body.
  - **Fenced code blocks and HTML comments:** lines inside fenced code blocks
    (`` ``` `` or `~~~`, including list/blockquote-prefixed fences) and HTML
    comments (`<!-- ... -->`) are ignored for heading detection. Non-fenced
    HTML comments inside a K1 section body are stripped before trimming and
    before `empty` / 600-character `too_long` checks; fenced lines are kept
    verbatim.
  - **Out-of-order headings:** when present K1 headings appear out of canonical
    order, the parser keeps the longest strictly increasing subsequence in
    canonical order (breaking equal-length ties by the lexicographically
    smallest tuple of canonical indices) and reports only headings outside that
    subsequence as `missing`.
  - **Duplicate headings:** a duplicate K1 heading closes the active section
    and is ignored; the first occurrence is kept and no `duplicate` problem
    kind is added.
  - **Agent-session footer and trailing attribution (ADR-0002):** a standalone
    `*Posted by an agent session.*` line outside fenced code blocks and HTML
    comments ends the current K1 section, so neither the footer nor trailing
    attribution lines after it are captured in the section body.
  - **Non-summary PR and exploration sections:** other description or closing
    comment parts appear before the four summary sections, or each under its
    own ATX heading, so no plain text follows a summary section except the
    agent-session footer.
- Kit version: K1 and K3 together make kit 0.2.0.
- A kit consistency test checks that the four headings appear in
  `implement-task/SKILL.md`, that the fidelity brief names them, and that the
  version comment, `CITATION.cff` and `CHANGELOG.md` agree (section 4).

### Out of scope
Enforcing K1 on GitHub (an Action or a bot). Pull requests created before kit
0.2.0.

## 6. Kit change K3: exploration issues

### Purpose
Exploratory work that is not a milestone task (an investigation, a quick
experiment, a one-off analysis) still leaves a summary that people and
Refinery can find.

### Interface
In `kit/AGENTS.md`:
- a new skill-table row: "Explore ...", "Look into ..." → the rules below;
- label `exploration` added to the labels in use;
- a short section "Exploration", stating:
  1. Before exploring, create an issue titled `Explore: <question>`, labelled
     `exploration`, not a sub-issue of a milestone.
  2. Commit nothing to the main branch. Code worth keeping becomes a task
     through the normal plan.
  3. When done, or when stopping, comment on the issue under the four
     headings of section 5, then close it. Closing is allowed for
     exploration issues only; rule 9 still forbids closing milestone issues.

The parser of section 5 reads exploration summaries too
(`tf-refinery parse-summary`).

### Behaviour and invariants
- An exploration issue never blocks or is blocked by a task.
- The "next task" selection of `implement-task` ignores exploration issues,
  because it lists only issues labelled `task`.
- The closing comment follows the same rules as a K1 summary, including the
  600-character limit per section.
- Kit rules 7 and 8 apply: no raw output, host names or outside paths, and the
  agent-session footer.

### Out of scope
Exploration branches and their cleanup. Turning an exploration into tasks
automatically.

## 7. Kit change K2: run records

### Purpose
Numbers from experiments and benchmarks become traceable to the run that
produced them.

### Interface
An optional section "Runs" in `kit/AGENTS.md`, filled in by projects that run
experiments, with two rules:

1. Every run writes `run.json` in its own output directory, inside the
   project's run directories (named in that section).
2. A pull request or exploration summary that quotes a number from a run
   cites `run:<run_id>`.

`run.json`, schema `refinery.run/1`:

    {"schema": "refinery.run/1",
     "run_id": str,            # unique; [A-Za-z0-9._-], 1 to 128 characters
     "project": str,
     "git": {"sha": str, "dirty": bool},
     "command": str,
     "params": {str: str|number|bool},
     "env": {"machine": str, "threads": int|null},   # a short label the project chooses, never a host name
     "started": str, "finished": str|null,
     "status": "ok"|"failed"|"running",
     "outputs": [str],          # paths relative to the run directory
     "metrics": {str: number}}

Validator: `tf-refinery runs validate <path>` prints `refinery.validation/1`.

### Behaviour and invariants
- Run directories are ignored by git unless the project says otherwise.
- `env` holds no environment variables except those the project lists.
- Validation fails (exit 2) for: a missing required field, a `run_id` outside
  the allowed characters, an output path that is absolute or contains `..`,
  or a string matching the secret patterns of section 15.
- K2 makes kit 0.3.0.

### Out of scope
A run wrapper or launcher in the kit. Other run layouts are read by adapters
(section 21).

## 8. Registry and configuration

### Purpose
One list of the projects Refinery covers, readable and editable in Obsidian.

### Interface
`<vault>/Refinery/Projects.md` holds one fenced YAML block (tagged `yaml`)
with a list of entries:

    - name: example                    # [a-z0-9-], unique
      repo: owner/example              # owner/name on GitHub
      path:                            # local checkout, per machine name (section 19)
        laptop: ~/projects/example
        server: ~/src/example
      key_metrics: [time_s]            # may be empty
      runs:                            # optional; K2 run directories, per machine name
        laptop: [~/runs/example]
      role: maintainer                 # maintainer | follower; required
      site: auto                       # auto | private | off
      digest: true
      github_writes: none              # none | lessons-prs

`tf-refinery projects [--machine <name>]` prints `refinery.projects/1`
with paths resolved for that machine.

`<vault>/Refinery/Explain Style.md` holds the explanation contract of section
12 in prose. Per project, `<vault>/Refinery/<name>/Profile.md` may add
glossary terms, key metrics, learned preferences and an audience that
overrides the deployment's.

The machine name comes from `--machine`, or else from the environment
variable `REFINERY_MACHINE`. Without either, commands that need a local path
exit 2. A machine name not declared in the deployment also exits 2.

### Behaviour and invariants
- Which projects are registered, and in which order, is the user's choice.
  Refinery has no default project.
- `role` says whether the user maintains the project. It has no default, so
  that a project the user only follows never fills the user's "Needs you"
  list (section 13).
- `site: auto` means GitHub Pages when the repository is public, and a private
  site when it is private (section 14). The repository's visibility is read
  through `gh` at build time, never cached for more than 24 hours.
- An unknown key, a duplicate name or a malformed `repo` makes
  `tf-refinery projects` exit 2 with the entry named.

### Out of scope
A user interface for editing the registry. Repositories outside GitHub.

## 9. Collecting task records

### Purpose
Turn a kit project's GitHub state and repository files into task records,
without a model.

### Interface

    tf-refinery collect github --project <name> [--since <time>]
        # prints refinery.records/1

    {"schema": "refinery.records/1", "project": str, "collected": str,
     "kit_version": str|null,
     "milestones": [{"id": "M<n>", "issue": int, "title": str, "state": str,
                     "tasks_total": int, "tasks_closed": int}],
     "tasks": [TaskRecord], "explorations": [ExplorationRecord],
     "decisions": [{"issue": int|null, "issue_state": "open"|"closed"|null,
                    "adr": str|null,
                    "pr": {"number": int, "state": "open"|"closed"|"merged",
                           "draft": bool,
                           "summary": refinery.summary/1} | null,  # (ADR-0009)
                    "title": str, "state": "open"|"closed"}],  # (ADR-0006)
     "pulls": [{"number": int, "title": str, "bot": bool,
                "state": "open"|"closed"|"merged", "draft": bool,
                "ready": bool, "merged_at": str|null,
                "checks": "pass"|"fail"|"pending"|"none",
                "summary": refinery.summary/1, "updated": str}]}  # (ADR-0008)

    TaskRecord = {"id": "M<n>.T<k>", "issue": int, "title": str,
      "state": "open"|"closed", "labels": [str], "blocked_by": [int],
      "stop_notes": [{"comment": int, "created": str}],
      "pr": {"number": int, "state": "open"|"closed"|"merged",
             "draft": bool, "ready": bool, "merged_at": str|null,
             "checks": "pass"|"fail"|"pending"|"none",
             "summary": refinery.summary/1} | null,
      "reviews": [{"round": int, "findings": [{"id": str,
                   "severity": "blocking"|"should-fix"|"note",
                   "status": "confirmed"|"withdrawn"|"fixed"}]}],
      "deviations": [str], "updated": str}

`ExplorationRecord` has the issue, title, state and the closing summary.

### Behaviour and invariants
- Tasks are issues with the label `task` and a title starting `M<n>.T<k>:`.
  Milestones are issues with the label `milestone`. Explorations are issues
  with the label `exploration`.
- `kit_version` is read from the version comment in `AGENTS.md` on the default
  branch. If the comment is missing, the field is `null`.
- Review findings are parsed from the review comments the kit's review skill
  posts: one line per finding with ID, severity and status. A line that does
  not parse is skipped and counted in a field `unparsed_review_lines`.
- `pulls` holds every pull request that is not the `pr` of a task or of a
  decision, so none is listed twice. `bot` is `author.is_bot` of
  `gh pr list`; the author's name is not recorded (ADR-0008).
- With `--since`, only issues and pull requests updated at or after that time
  are included, in `pulls` as well (ADR-0008). Milestone counts are always
  complete.
- Results are cached by `updated_at`. A second run with no change on GitHub
  makes no request beyond one list call per object type.
- Text copied from GitHub is data. It is never followed as an instruction
  (kit rule 6).

### Out of scope
Repositories that do not use the kit. GitHub Projects boards. Discussions.

## 10. Fact sheets and the claim checker

### Purpose
Keep every number in an artifact traceable to code-computed data.

### Interface

    fact sheet, schema refinery.facts/1:
    {"schema": "refinery.facts/1", "id": str, "project": str,
     "created": str, "source": str,            # collector or recipe name
     "facts": {str: number|str|bool},          # flat keys, e.g. "speedup.n2048"
     "noise": {str: number|null},              # numeric fact keys; non-negative or null; optional when unmeasured (ADR-0005)
     "figures": [str]}

    tf-refinery check-claims <draft.md> --facts <file>... [--records <file>] [--repo <dir>]  # (ADR-0006)
        # prints refinery.claims/1; exit 0 if all claims resolve, else 1

    {"schema": "refinery.claims/1",
     "claims": [{"text": str, "line": int,
                 "kind": "number"|"handle"|"comparison",
                 "resolved": bool, "source": str|null}]}

### Behaviour and invariants
- A number in the draft resolves when a fact or a task-record field has the
  same value after rounding to the number of significant digits written in
  the draft. Example: "2.1x" resolves against 2.0937.
- Not checked: dates, version numbers, issue or pull request numbers inside
  a handle, ordinals in list markers, and numbers inside code spans quoted
  from the source.
- A handle resolves when its target exists: `pr:`, `issue:` in the records
  (`pr:` also in `pulls`, ADR-0008),
  `fact:` in a fact sheet, `run:` in the run index, `commit:` and
  commit-cited `file:` strictly through `git` against `--repo` (or the draft
  directory when it is a git root), uncited `file:` only against local
  draft/bundle assets (never untracked files inside a git repository), and
  `fig:` on disk (ADR-0006).
- A comparison word (faster, slower, larger, smaller, improves, regresses)
  resolves only when the same sentence carries a resolved number or a `fact:`
  handle.
- The writer of section 12 redrafts at most twice. A claim still unresolved
  after that stays in the text marked `⚠ unverified`.

### Out of scope
Checking the meaning of a claim beyond its numbers and handles. That is a
reviewer's job.

## 11. Vault writer

### Purpose
Write artifacts into the vault without ever destroying text the user
wrote.

### Interface

    tf-refinery note write <relative path under Refinery/> --region <name> <content file>
        # prints refinery.write/1
    tf-refinery note attach <relative path under Refinery/> <file.svg>
        # copies an SVG image into the vault; prints refinery.write/1

    marker lines:
    <!-- refinery:begin <region> v<n> sha=<12 hex> -->
    ...
    <!-- refinery:end <region> -->

### Behaviour and invariants
- Paths must resolve inside `<vault>/Refinery/`. Anything else exits 3.
- A new note is created with the region. An existing note is changed only
  between the markers of that region. Text outside markers is never changed.
- `sha` is the SHA-256 (first 12 hex digits) of the region text as last
  written. If the current text has a different hash, the user edited
  it: the edited text is stored as a feedback item (section 17) before the
  region is rewritten, and `refinery.write/1` reports `edited: true`.
- `v<n>` increases by one with every rewrite.
- The file is re-read immediately before writing. If it changed in between,
  or if Obsidian has created a conflict copy beside it, nothing is written
  and the command exits 1.
- `note attach` accepts only `.svg` files, and overwrites only an attachment
  it wrote before, recognised by its stored hash. Any other existing file
  exits 3.
- No other command writes in the vault.

### Out of scope
Deleting notes. Writing outside `Refinery/`.

## 12. Explanation contract and distillation

### Purpose
Every artifact has the same shape, and only points that would change a
decision reach the main text.

### Interface
Artifact skeleton, in this order:
1. **ELI5** (convention 3.9).
2. **What matters:** at most 5 points, each one sentence with at least one
   evidence handle.
3. **So what:** the next decision, or "Nothing."
4. **Details:** collapsed Obsidian callouts (`> [!info]-`).
5. **Provenance:** sources, commits, runs, recipe, model, host session, the
   dropped points.

Routing:

    tf-refinery distill <candidates.json> --facts <file>... [--records <file>] [--repo <dir>]  # (ADR-0005, ADR-0006)
        # prints refinery.routing/1

    candidates.json, schema refinery.candidates/1:  # (ADR-0005)
    {"schema": "refinery.candidates/1",
     "candidates": [{"id": str, "text": str, "affects": [str],
                     "changes_decision": "yes"|"no"|"unclear",
                     "effect_key": str|null, "evidence": [str]}]}

    refinery.routing/1: {"schema": "refinery.routing/1", "main": [id],
                         "appendix": [id], "dropped": [id],
                         "reasons": {id: str}}  # (ADR-0005)

### Behaviour and invariants
- `affects` and `changes_decision` are scored by the host's model, in
  structured output, before `distill` runs. `effect_key` names a fact whose
  value and noise `distill` reads itself.
- A point goes to **main** when all of these hold: `affects` is not empty;
  `changes_decision` is `yes`; the effect is larger than its noise (where
  `noise: null` or an omitted noise key on a numeric fact is treated as
  unmeasured so any nonzero `|v| > 0` qualifies), or there is no effect key;
  and every evidence handle resolves (ADR-0005).
- A point goes to the **appendix** when `affects` is not empty and its
  evidence resolves, but it does not qualify for main. At most 3 points; if
  more qualify, those with the larger effect-to-noise ratio are kept.
- Everything else is **dropped**. Every dropped point is listed in
  Provenance with its reason; `reasons` holds only dropped candidate IDs,
  sorted by `id` ascending (ADR-0005).
- If more than 5 points qualify for main, the 5 with the higher deterministic
  rank stay, and the rest move to the appendix rule. Ranking uses five tiers
  — (1) `noise == 0` with `|v| > 0` by `|v|` descending, (2) finite
  `noise > 0` by `|v| / noise` descending, (3) `noise` null or omitted with
  `|v| > 0` by `|v|` descending, (4) `effect_key` is `null`, (5) missing,
  non-numeric, or zero effect — breaking ties by `id` ascending (ADR-0005).
- Routing is deterministic: the same inputs give the same output.

### Out of scope
How well the ELI5 reads. The maintainer judges that at milestone gates
against the golden set (section 18).

## 13. Digest

### Purpose
One note per digest run that says what changed across the registered
projects and what needs the user.

### Interface

    tf-refinery digest data [--since <time>]       # prints refinery.digest_data/1
    host job "refinery-digest"                     # writes Refinery/Digests/<YYYY-MM-DD> Digest.md

`refinery.digest_data/1` contains, per project, the records of section 9 and a
computed list `needs_you`.

### Behaviour and invariants
- `--since` defaults to the time of the last digest note that was written.
  If there is none, it defaults to 24 hours ago.
- `needs_you` is computed, not written by a model, and only for projects
  whose `role` is `maintainer`. It holds, each with one line saying what is
  needed:
  - pull requests that are ready for review (not draft, checks passing or
    none configured; the line says when there are no checks) (ADR-0008);
  - open issues labelled `decision` (read from `decisions[].issue_state`)
    (ADR-0006);
  - open pull requests whose title starts with `ADR-` (read from
    `decisions[].pr`) (ADR-0006);
  - milestones whose task issues are all closed and whose milestone issue is
    open (a gate is due or in triage);
  - tasks whose only open blockers are `decision` issues.
- For projects whose `role` is `follower`, the same items are listed under
  "Waiting for the maintainer" instead, collapsed.
- The note follows section 12. Its sections: Needs you; ELI5;
  Worth your attention (merged or ready pull requests routed to main); Milestone
  progress; Routine (collapsed; pull requests by bots grouped);
  Explorations closed; Provenance.
- A pull request's ELI5 is written from its K1 summary. Without a K1 summary
  it says "No summary (pull request predates kit 0.2.0)" instead of
  inventing one. An ADR pull request without a K1 summary says "No summary",
  because the kit does not ask for one there (ADR-0009).
- When nothing changed and `needs_you` is empty, no note is written. One line
  goes to the host's log.
- The digest goes to the vault only (decision 5).
- Every artifact passes the claim checker of section 10 before it is written.

### Out of scope
Delivery to messaging channels or e-mail.

## 14. Code map and atlas

### Purpose
Pages with diagrams that explain a registered project's code, kept current
with its default branch.

### Interface

    tf-refinery codemap <project> [--ref <commit>] [--base <commit>]
        # prints refinery.codegraph/1

    refinery.codegraph/1: {"schema", "project", "ref",
      "nodes": [{"id": str, "kind": "package"|"module"|"type"|"interface"|"function",
                 "name": str, "file": str, "line": int, "public": bool}],
      "edges": [{"from": str, "to": str, "kind": "contains"|"uses"|"implements"|"calls"}],
      "diff": {"added": [id], "removed": [id], "changed": [id]} | null}

    tf-refinery diagram render <spec.json> --graph <codegraph.json> --out <dir>
        # writes <name>.d2 and <name>.svg; prints refinery.diagram/1

    diagram spec, schema refinery.diagram_spec/1 (written by the host's model):
    {"schema": "refinery.diagram_spec/1", "name": str, "title": str,
     "nodes": [{"id": str, "label": str|null}],      # ids from the code graph
     "edges": [{"from": str, "to": str, "label": str|null}],
     "groups": [{"label": str, "nodes": [str]}]}
    tf-refinery site build <project>                                # refinery.site/1
    tf-refinery site publish <project>                              # refinery.publish/1

### Behaviour and invariants
- One extractor per language, each parsing with tree-sitter and mapping the
  language's constructs onto the five node kinds and four edge kinds above.
  No extractor adds a kind. Files in languages without an extractor are
  ignored.

  | Language | package | module | type | interface | function | `uses` | `implements` |
  | --- | --- | --- | --- | --- | --- | --- | --- |
  | Rust | crate | `mod` | `struct`, `enum` | `trait` | `fn` | `use` | `impl Trait for Type` |
  | Python | top-level package | module file | `class` | class deriving from `Protocol` or `ABC` | `def` | `import` | subclassing |
  | C, C++ | top-level source directory | `namespace` (C: file) | `struct`, `class` | class with only pure virtual methods | function | `#include` | public inheritance |
  | Julia | package (`Project.toml`) | `module` | `struct` | `abstract type` | `function` | `using`, `import` | `<:` |
  | Fortran | top-level source directory | `module` | derived type | `abstract interface` | `subroutine`, `function` | `use` | `extends` |

- Rust and Python come first (M4); C, C++, Julia and Fortran follow (M8).
  Adding a language means one extractor and its fixtures, and no change to
  the code graph schema.
- `--base` adds the structural diff. When the diff is empty, the atlas job
  stops and no model step runs.
- Diagrams on the site are D2, rendered to SVG by the `d2` program. The
  model never writes D2 text: it writes a diagram spec, and `diagram render`
  turns the spec into D2.
- `diagram render` exits 2 when a node ID is not in the code graph at the
  same ref, when an edge has no graph edge between its two nodes or between
  nodes they contain, or when the spec has more than 15 nodes. A spec that
  fails is redrafted at most twice, then left out of the page with a note.
- Rendering is deterministic: the same spec and graph give the same D2 text.
- Pages: one overview page; one page per package;
  one page per closed milestone, showing its structural diff and linking its
  plan, acceptance table and gate record.
- Source links point to files at the commit the page was built from.
- `site build` rebuilds only pages whose inputs changed. Output goes to
  the machine's `site_dir` (section 19), in a folder per project, outside
  the vault.
- `site publish` publishes to GitHub Pages only when the registry says
  `site: auto` and the repository is public, and only after the publication
  check of section 15 passes. Otherwise it exits 3.
- `Refinery/<project>/Code Atlas.md` in the vault gets the ELI5, the
  overview diagram as an SVG image (`note attach`) and the site link, through
  the vault writer.

### Out of scope
Languages without an extractor in the table above. Call graphs beyond the
`uses` and `implements` edges. Serving a private site: it is a folder on
disk, and how the user serves or shares it is their choice.

## 15. Publication safety

### Purpose
Nothing that Refinery publishes contains a secret, a host name or a local
path (decision 4: "make sure that no secrets are contained in the code atlas
or anywhere publicly accessible").

### Interface

    tf-refinery scan <path>...      # prints refinery.scan/1; exit 0 clean, 3 if anything found

    refinery.scan/1: {"schema", "files": int,
      "scanners": [{"name": "gitleaks"|"builtin-secrets"|"builtin-private",
                    "version": str|null}],
      "findings": [{"file": str, "line": int, "scanner": str, "rule": str,
                    "excerpt": str}]}

gitleaks is called as `gitleaks dir <path> --no-banner --redact
--report-format json --report-path <temporary file>`.

The excerpt shows at most 4 characters of a match, followed by `…`.

### Behaviour and invariants
- Three scanners, each with test fixtures:
  - **gitleaks**, when installed: secrets, with its default rules and
    entropy checks. It is the preferred secret scanner.
  - **builtin-secrets**, the fallback, runs only when gitleaks is not
    installed:
    - private key blocks (`-----BEGIN … PRIVATE KEY-----`);
    - GitHub tokens (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`);
    - `sk-` style API keys of 20 or more characters;
    - AWS access key IDs (`AKIA` + 16 characters);
    - Slack tokens (`xox[abprs]-`);
    - assignments `password=`, `secret=`, `token=`, `api_key=` followed by
      a non-empty value;
    - any other string of 20 or more characters from `[A-Za-z0-9+/_=-]` with
      a Shannon entropy above 4.0 bits per character.
  - **builtin-private**, always runs, because gitleaks does not look for
    these:
    - absolute home paths (`/Users/<name>/`, `/home/<name>/`,
      `C:\Users\<name>\`);
    - host names from a deny list in the vault, `Refinery/Private.md`, which
      is never published;
    - the machine's own host name, read at scan time.
- The report names the scanners that ran, so a publication without gitleaks
  is visible.
- A deployment may set `publish: {require: [gitleaks]}` (section 19). Then
  `site publish` exits 3 when gitleaks is not installed.
- gitleaks ignores low-entropy strings, so fixture secrets are realistic
  random values, generated once and stored with the tests.
- `site publish` runs `scan` over the complete output directory immediately
  before publishing and publishes nothing if it finds anything.
- The atlas is built only from files tracked in git at the published commit.
  Files ignored by git, run outputs and vault notes are never inputs to a
  published page.
- Digests, analysis notes and fact sheets are never published.
- A finding is never written to a public place. The scan report goes to
  standard output and the host's log only.

### Out of scope
Scanning the repositories themselves, which is GitHub secret scanning's job
(gitleaks can do it too, outside Refinery).

## 16. Runs and analysis

### Purpose
Keep an analysis note current while runs arrive, quoting only computed numbers.

### Interface

    tf-refinery runs ingest [--machine <name>]           # refinery.ingest/1
    tf-refinery runs query <project> [--status ok] [--param k=v]... [--since <time>]
    tf-refinery analyze <project> <recipe> --runs <run_id>...   # writes a fact sheet; prints its path

Recipe: an executable file in any language, `.refinery/recipes/<name>`, in
the project. A file ending in `.py` is run with the Python that runs
`tf-refinery`; any other file must be executable.

    standard input, schema refinery.recipe_input/1:
    {"schema": "refinery.recipe_input/1", "project": str,
     "runs": [refinery.run/1], "out_dir": str}

    standard output: {"facts": {...}, "noise": {...}, "figures": [str]}
        # the fields of refinery.facts/1; figures are paths inside out_dir

### Behaviour and invariants
- Each machine ingests the run directories listed for its machine name, in
  K2 format or through the adapters of section 21.
  Runs are never copied between machines.
- The run index is SQLite in the host's plugin data, one per machine, and can
  be rebuilt from the `run.json` files.
- Ingest runs when its job is scheduled or requested (section 19) and
  validates each new `run.json` (section 7). Invalid records are skipped and
  reported.
- Each machine writes fact sheets to its `facts_dir` (section 19) and reads
  fact sheets from its own `facts_dir` and from every directory in its
  `facts_read`.
- Refinery never copies, syncs or sends data between machines. Whether fact
  sheets are shared, and how (a synced folder, a git repository, a copy job),
  is the user's choice, made by pointing `facts_dir` and `facts_read` at the
  shared place.
- A recipe that exits with a non-zero status, or prints output that is not
  valid against the fields above, makes `analyze` exit 1. Nothing is written.
- An example recipe in Python ships in `extensions/refinery/recipes/examples/`.
- `analyze` runs the recipe in a subprocess with the run directories
  read-only, a timeout of 600 seconds, and no network access where the
  operating system allows it.
- Every fact sheet from `analyze` includes, per metric, the baseline value
  and the noise. Noise is the standard deviation over repeated runs with the
  same parameters, or `null` when there is only one run.
- The analysis note `Refinery/<project>/Analyses/<YYYY-MM-DD>-<slug>.md`
  follows section 12. Its Timeline section gains an entry only when the
  routed main points change.
- New findings are written to `Refinery/<project>/Findings.md` with status
  `proposed`. The user accepts or rejects them by ticking a box.

### Out of scope
Launching runs. Moving data between machines.

## 17. Feedback and learning

### Purpose
Improve the artifacts from the user's corrections, and turn patterns in the
kit's records into proposals the user approves.

### Interface

    tf-refinery feedback harvest       # refinery.feedback/1: items from edits and callouts
    tf-refinery mine <project> [--weeks 4]   # refinery.patterns/1
    tf-refinery proposals apply <project>    # applies ticked proposals; refinery.applied/1

Feedback item: `{"id", "target", "kind": "irrelevant"|"too_long"|"wrong"|"more_detail"|"diagram"|"style", "text", "source": "edit"|"callout"|"chat", "status": "open"|"applied"|"wontfix"}`.

### Behaviour and invariants
- Sources: edited generated regions (section 11) and `> [!feedback]`
  callouts in notes under `Refinery/`. Chat feedback is added by the host
  through `/feedback`.
- `mine` reports these patterns from task records over the given number of
  weeks (default 4):
  - the same blocking-finding text class in at least 3 tasks;
  - the same dead end in "Tried and dropped" or stop notes in at least 2
    tasks;
  - deviations of the same kind in at least 3 tasks;
  - tasks started over or needing a second review round in at least 3 tasks.
- The host writes each pattern worth acting on as a proposal note in
  `Refinery/<project>/Proposals/`, with a checkbox `- [ ] apply`.
- Approval is a ticked box or a statement in chat (decision 7).
- `proposals apply` acts only on ticked proposals, and records what it did
  in the note. What it may do:
  - add a line to `Profile.md` under "Learned preferences";
  - add a recipe to the vault proposal for the user to copy;
  - for a project with `role: maintainer` and `github_writes: lessons-prs`,
    open a pull request
    that adds one Lessons line to that project's `AGENTS.md`, following kit
    rules 7 and 8.
- Nothing is applied without approval. Nothing is merged by Refinery.

### Out of scope
Changing the kit automatically. Changing the skills of section 18
automatically.

## 18. Host integration (Hermes)

### Purpose
Run the model steps and the schedules, using the `tf-refinery` command for
everything deterministic.

### Interface
- **Skills,** in the open Agent Skills format, in
  `extensions/refinery/skills/`:
  - `refinery` (hub: contract, safety, routing);
  - `refinery-digest`;
  - `refinery-atlas`;
  - `refinery-runs`;
  - `refinery-distill`;
  - `refinery-learn`.
- **Plugin** in `extensions/refinery/hermes/`:
  - tools that call `tf-refinery` subcommands;
  - structured scoring for section 12 through the host's structured model
    call;
  - slash commands `/explain <file|symbol|pr|run>`, `/feedback <text>`,
    `/refine-note <note>` (ADR-0010), `/apply-proposals`;
  - no hooks.
- **Golden set** in `extensions/refinery/tests/golden/`: inputs and ideal
  outputs for at least 10 pull requests, 3 analyses and 1 module. It is used
  at milestone gates, and whenever a skill or a prompt changes, to check that
  explanation quality has not fallen.

### Behaviour and invariants
- The plugin loads through the host's normal plugin discovery and registers
  its tools and commands. It needs no change to Hermes.
- Every model step is followed by `check-claims` (section 10) and `distill`
  (section 12) where they apply.
- Skills are loaded through `skills.external_dirs`, so every machine uses the
  same version from git.
- When `REFINERY_VAULT` is not set, the plugin sets it from Hermes's
  `OBSIDIAN_VAULT_PATH`, if that is set.
- Golden-set entries come from real pull requests, analyses and code in the
  projects the maintainer names. An agent drafts each ideal output. The
  maintainer edits it, and the edited version is the reference: it records
  what "good" means for the audience. Each entry has a field `approved`,
  which only the maintainer sets to `true`. Entries that are not approved
  are not used.

### Out of scope
Desktop panes and preview widgets: not planned. Hosts other than Hermes.

## 19. Deployment and scheduling

### Purpose
Let each user decide where Refinery's jobs run and when, without anything in
this repository naming a machine or a time.

### Interface
`<vault>/Refinery/Deployment.md` holds one fenced YAML block (tagged `yaml`):

    audience: "PhD students and collaborators"   # required; ELI5 readers
    timezone: Europe/London                       # IANA name; required when any schedule is set
    machines:                                     # machine names, [a-z0-9-]
      laptop:
        jobs: [ingest]
        facts_dir: ~/Shared/refinery-facts/laptop   # optional; default: the host's plugin data
        site_dir: ~/sites                           # optional; default: the host's plugin data
      server:
        jobs: [ingest, digest, atlas, mine]
        facts_read: [~/Shared/refinery-facts/laptop] # optional; other machines' fact sheets
    publish:                                      # optional
      require: [gitleaks]                         # refuse to publish without these scanners
    schedule:                                     # 5-field cron expressions, in `timezone`
      ingest: "*/10 * * * *"
      digest: "0 7 * * *"

The jobs are `ingest` (section 16), `digest` (section 13), `atlas`
(section 14) and `mine` (feedback harvest and mining, section 17).

    tf-refinery jobs [--machine <name>]   # prints refinery.jobs/1

    {"schema": "refinery.jobs/1", "machine": str, "timezone": str|null,
     "jobs": [{"job": str, "cron": str, "skill": str|null, "command": str|null}]}

A host command, `/refinery-schedule`, creates, updates or removes the host's
scheduled jobs on the current machine so that they equal
`tf-refinery jobs` for that machine.

### Behaviour and invariants
- There is no default schedule. A job without a `schedule` entry is never
  scheduled, and can still be run on request.
- A job runs only on the machines that list it.
- `ingest` may be listed on any number of machines, each ingesting its own
  runs. Every other job may be listed on at most one machine, so that no note
  is written twice. Otherwise `tf-refinery jobs` exits 2.
- An invalid cron expression, an unknown time zone, an unknown job or an
  invalid machine name makes `tf-refinery jobs` exit 2, naming the entry.
- `/refinery-schedule` touches only jobs it created, recognised by a name
  prefix `refinery-`. Running it twice in a row changes nothing the second
  time.
- A machine that runs `digest`, `atlas` or `mine` needs `gh` logged in with
  read access to every registered repository.
- `facts_dir`, `facts_read` and `site_dir` are paths on that machine. Refinery does not
  care whether they are synced, shared or local (section 16).
- `publish.require` lists scanners of section 15 that must be installed for
  `site publish` to run. Without it, publication uses whichever scanners are
  installed and reports them.
- The example in the Interface above is an illustration. The repository ships
  it as `extensions/refinery/examples/Deployment.md` and never reads it.

### Out of scope
Running jobs without a host scheduler. Running one job on several machines
for redundancy.

## 20. Open questions

None at present. Decided points are in `proposals/0001-refinery.md`,
Decision, and in the maintainer's review of this design. New questions are
added here through an ADR.

## 21. Run adapters

### Purpose
Read run results that projects already produce, so that a project gets run
analysis without writing K2 records.

### Interface
Each adapter turns one layout into records of schema `refinery.run/1` in
memory. A project selects adapters in `.refinery/runs.yaml`:

    adapters:
      - kind: criterion            # Rust benchmarks
        dir: target/criterion
      - kind: pytest-benchmark     # Python benchmarks
        dir: .benchmarks
      - kind: generic              # any folder layout
        runs: "results/*/"         # glob, relative to a run directory
        params_from: "n={n}_p={precision}"   # folder-name pattern, or
        # params_file: params.json
        metrics_file: metrics.csv  # CSV with a header row, or a JSON object
        metrics: [rel_error, time_s]

    tf-refinery runs adapters <project>   # prints the records the adapters produce

| Adapter | Reads | `run_id` | metrics |
| --- | --- | --- | --- |
| `criterion` | `<bench>/new/estimates.json` and `benchmark.json` | `criterion:<bench id>:<git sha>` | mean, median and standard deviation in seconds |
| `pytest-benchmark` | the JSON files of `--benchmark-autosave` | `pytest-benchmark:<file stem>:<test name>` | mean, median, standard deviation and minimum in seconds |
| `generic` | the files named in its entry | `generic:<folder path relative to the run directory>` | the listed columns or keys |

### Behaviour and invariants
- Adapters only read. They never write into the project or its run
  directories.
- A record from an adapter passes the same validation as a `run.json`
  (section 7). Invalid records are skipped and reported.
- An unknown `kind`, a missing required key or a pattern that matches
  nothing makes `tf-refinery runs adapters` exit 2, naming the entry.
- `git.sha` comes from the adapter's own metadata where the layout records
  it, and is `null` otherwise. Runs without a commit cannot back a claim in
  a pull request summary.

### Out of scope
Hydra and MLflow adapters: added through an ADR when a registered project
uses them. Layouts on remote machines; each machine ingests its own.

## 22. Optional Orchestrator (ADR-0007)

### Purpose

Coordinate approved work across kit projects. This section defines the
planned boundaries. [Proposal 0002](../proposals/0002-orchestrator.md)
describes the pilot. Adopting Refinery requires no coordinator.

### Inputs and ownership

- Read the project registry and section 9 records directly. Section 13's
  digest remains a human report. Its time window can omit unfinished work.
  Never dispatch from a digest, model summary, issue text or vault edit.
- GitHub owns task state and blockers. Plans and accepted decisions define
  scope. Resolve stop-note references against issue comments. Use the
  repository identity and issue number together. A local queue may track
  delivery attempts but cannot redefine progress or close a task.
- Portfolio and project coordinators use separate Hermes profiles. Memory
  may suggest context. Verify it against durable records before acting.
  A project coordinator must recover from an empty session.
- Supplement section 9 with a read-only GitHub dependency query. Check
  that the blocker field and all pages are available and preserve both
  repository identities and issue numbers for every edge. Section 9 can
  collapse equal numbers and represent missing data as an empty list.
  Missing identity, stale or conflicting reads require reconciliation.
- A complete snapshot supports recommendations only. Show closed, active,
  blocked, unknown and eligible tasks. Treat incomplete blocker data as
  unknown. Recheck live eligibility, role, authorization and worker
  ownership immediately before starting. Serialize claims per task and
  reconcile external claims. Stop on conflicts or uncertain ownership.

### Execution and authority

Manual initiation is the default. A maintainer can ask for recommendations
or explicitly start one supervised task under the project's kit. Delegated
starts require the M14 prerequisites and a revocable grant. A portfolio
priority, free slot or model response never constitutes approval. Follower
projects are observation only. The coordinator cannot approve design
changes, waive checks, accept gates or authorize merges.

Keep worker attempts and capacity reservations in private runtime state.
Bind each attempt to its task, worker, permitted host and workspace.
Use Rex only on explicitly configured agent hosts. Remote compute access
does not authorize agent logins or forwarding credentials. On interruption,
confirm the previous writer has stopped, reconcile local changes and the
issue stop note, then transfer ownership. Do not retry blindly on timeout.

Refinery retains its existing interfaces and reporting scope. Independent
checks and reviews remain required. A future Verifier could supply evidence
for pinned revisions. Certification policy, promotion and benchmark
execution require separate decisions.
