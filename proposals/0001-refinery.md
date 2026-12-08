# Proposal 0001: Refinery

| | |
| --- | --- |
| Status | Accepted, 2026-12-08 (see Decision, at the end) |
| Author | Timo Betcke |
| Created | 2026-12-07 |
| Kit version | Builds on 0.1.0. Proposes kit changes K1 and K2 (§5) |
| Discussion | Pull request that adds this file |

> [!NOTE]
> **In one paragraph.** Coding agents leave a trail of pull requests, issue notes, reviews and run
> outputs. It is complete but tiring to read. **Refinery** turns that trail into
> short explanations you can trust:
> - a daily digest of what changed and what needs you;
> - diagrams that explain the code;
> - analyses of experiment runs that keep only what affects the result.
>
> Every claim links to its evidence, and every number comes from code, not from
> the model. Refinery reads what the tetrafoundry kit already produces, asks the
> kit for two small additions, and learns from your corrections and from the
> project's own records. It runs on Hermes, and it works with any coding
> agent.

---

## 1. Motivation

The kit makes agent work reviewable: one task is one pull request, reviewed by
fresh reviewers, with decisions recorded in your words. It does not make that
work *readable at a glance*. Across several projects, the questions a
scientist actually asks are:

- What changed in my projects, and what is waiting for me?
- How does this code fit together, and what did the last milestone change?
- What did these runs show, and how sure are we?
- What keeps going wrong, and what should the agents do differently?

The answers are already in the records. They are just spread across GitHub,
the repository and run directories, and written for audit rather than for
understanding.

### Workflows

| # | Workflow | Trigger | Artifact |
| --- | --- | --- | --- |
| W1 | Daily digest across projects, with an "explain like I'm five" (ELI5) layer and a "needs you" list | Daily, scheduled | Obsidian note |
| W2 | Code atlas: static pages with diagrams that explain the code, and what each milestone changed | Nightly, or a merged pull request | Static site and an Obsidian overview |
| W3 | Structured analysis of run data, current at any point in time | Runs finish, or on request | Living analysis note with figures |
| W4 | Distil only the points that affect the result | Inside W1–W3 | The "What matters" section of every artifact |
| W5 | Refine from your feedback, and learn from the project's records | Your edits and comments, weekly | New versions, and proposals you approve |

### Non-goals

- Refinery does not write code, run tasks, review pull requests or merge. The
  kit and the coding agents do that.
- Refinery does not replace the kit's records. It reads them and never
  rewrites them.
- No new user interface. Obsidian is where you read, and files are the interface.

---

## 2. Principles

1. **Facts from code, narrative from the model.** Collectors (plain Python)
   compute every number, diff and graph. The model only selects, orders and
   explains, and a checker verifies that each number and identifier in the
   text exists in the source data.
2. **Every claim has a handle.** Each statement links to its evidence: a pull
   request, an issue, `file:line`, a commit, a run, a figure or a fact-sheet key.
3. **One explanation contract, layered** (§7). An ELI5, then at most five
   points that matter, then the next decision, then collapsed details, then
   provenance. Readers stop where they want.
4. **Relevance is tested, not asserted** (§7.2). A point reaches the main text
   only if it would change a decision.
5. **The kit's records are the ledger.** The pull request is the unit of work
   and the place where the agent says what it achieved and what it tried.
   Refinery adds no logging of its own to coding sessions.
6. **Independent of the coding agent.** Claude Code, Antigravity, Codex or
   Hermes: the kit's instructions reach all of them through `AGENTS.md`, and
   Refinery only reads what is on GitHub and in the repository. There are no
   hooks into any agent and no parsing of agent transcripts.
7. **The kit stays instruction-only.** Refinery is optional. A project that
   does not use it loses nothing, and the kit never depends on it.
8. **Learning is visible and approved.** Refinery proposes, and you decide.
   Nothing changes a project, the kit or Refinery's own behaviour without your
   approval.
9. **Read-only towards GitHub by default.** Refinery writes to the vault and to
   its site. Anything it would post follows the kit's rules (rules 7 and 8) and
   needs per-project opt-in.

---

## 3. What Refinery reads from the kit

Everything below exists in a kit 0.1.0 project, except the items marked K1 and
K2, which are proposed in §5.

| Kit record | Where | Refinery uses it for |
| --- | --- | --- |
| Design and roadmap | `docs/design.md`, `docs/roadmap.md` | Context and vocabulary for the atlas and the ELI5. Milestone names and acceptance criteria |
| Milestone plan | `docs/plans/M<n>.md` | Acceptance table, Decisions (your words), Deviations. Milestone progress in the digest |
| Task issues | GitHub: labels `milestone`, `task`, `in-progress`, `decision`; sub-issues; blocked-by | Progress, blockers, and what waits for you |
| Stop notes | Comments on task issues | What was done, what is left, what failed |
| Pull requests | GitHub: description, checks, state | The unit of change. With K1, the agent's own summary: achieved, approach, tried and dropped, known issues |
| Task reviews | Review comments on the pull request: findings with ID, severity and status | Quality signals: blocking findings, withdrawn findings, second rounds |
| Gate records | `docs/reviews/M<n>.md` | Milestone summary, findings, what nobody read |
| Decisions | `docs/adr/*`, `decision` issues | "Decided this week" and "waiting for your decision" |
| Lessons | `AGENTS.md`, section Lessons | What the project already knows, so proposals don't repeat it |
| Kit version | Comment at the top of `AGENTS.md` | Which kit rules apply. Which projects lag behind |
| Runs (K2, optional) | `run.json` beside run outputs | W3 run analysis. Checking numbers quoted in pull requests |

---

## 4. Architecture

```mermaid
flowchart LR
  subgraph Sources
    GH[GitHub<br/>issues · PRs · reviews]
    REPO[Repository<br/>plans · ADRs · gate records · code]
    RUNS[Run outputs<br/>run.json · logs · data]
    USER[Your feedback<br/>edits · callouts · chat]
  end

  subgraph Collect["1 · Collect (refinery CLI, no LLM)"]
    C1[github]
    C2[codemap]
    C3[runs]
    C4[feedback]
  end

  subgraph Facts["2 · Fact store"]
    FS[(fact sheets · run index<br/>code graph · record cache)]
  end

  subgraph Explain["3 · Explain (model, guided by skills)"]
    D[distill<br/>influence test]
    N[writer<br/>explanation contract]
    V[check-claims]
  end

  subgraph Publish["4 · Publish"]
    OB[Obsidian vault<br/>Refinery/]
    SITE[Static site<br/>diagrams]
  end

  GH --> C1
  REPO --> C1
  REPO --> C2
  RUNS --> C3
  USER --> C4
  C1 --> FS
  C2 --> FS
  C3 --> FS
  FS --> D --> N --> V
  V -->|passes| OB
  V -->|passes| SITE
  V -->|fails| N
  C4 --> L[refinery-learn<br/>patterns · proposals]
  FS --> L
  L -->|approved changes| Explain
```

**Two layers, one of them optional:**

- **`refinery` CLI** (Python, no Hermes dependency). It contains the
  collectors, the fact store, the claim checker and the vault writer. Any agent
  or a human can run it. It is testable without a model.
- **Hermes integration.** A plugin that exposes the CLI as tools, plus the
  skills, slash commands and scheduled jobs. Hermes is the host because it
  provides scheduling, the Obsidian workflow and preview widgets. The skills
  use the open Agent Skills format, so the explanation steps can also be run
  by hand from another agent.

---

## 5. Proposed changes to the kit

Refinery needs only two changes to the kit. Both are useful without Refinery,
which is the test for any kit change. The version marker Refinery also relies
on is already part of 0.1.0.

### K1: a fixed summary in every task's pull request (minor version)

**Today.** `implement-task`, step 5, requires these sections in the pull request
description: `Closes #<issue>`, acceptance rows covered, checks run, deviations
from the plan, and anything the maintainer must look at. What the agent tried
and dropped is recorded only when a session stops early (in the issue comment).

**Change.** Add four sections, each a few lines at most, with measured numbers
only and "none" allowed:

| Section | Content |
| --- | --- |
| What was achieved | One or two sentences, in plain words, with numbers only from checks or runs |
| Approach and why | The approach chosen, and the evidence or reason |
| Tried and dropped | Approaches abandoned during the task, and why. Dead ends are valuable |
| Known issues and risks | What could break, what was not validated, what to watch |

The fidelity reviewer (`review/references/fidelity.md`) also checks that these
sections agree with the code and the checks that ran. A summary that claims
more than the code does is a finding.

**Why the kit benefits without Refinery.** You read a better pull request. A
later session, or another agent, learns what was already tried. Reviewers get
the author's claims in a form they can check.

**Why this replaces a separate work log.** One summary per task, written when
the work is done, attached to the code it describes and checked by a reviewer,
is the right size of record. It adds no files, no commits and no noise, and it
syncs everywhere through GitHub. A step-by-step log was prototyped and
rejected as the default (Appendix A).

### K2: optional run records for scientific computing (minor version)

**Change.** Add an optional section to `AGENTS.md`, filled in by projects that
run experiments or benchmarks:
- Every run writes a `run.json` beside its outputs, in the project's run
  directory, which is ignored by git unless the project says otherwise.
- A pull request that quotes a number from a run cites the run ID.

```json
{
  "run_id": "rlst-2026-12-07T10-12-03-a1b2",
  "git": { "sha": "3f9c2a1", "dirty": false },
  "command": "cargo run --release --example lu -- --n 4096",
  "params": { "n": 4096, "precision": "f64" },
  "env": { "host": "<host class, not a host name>", "threads": 16 },
  "started": "…", "finished": "…", "status": "ok",
  "outputs": ["metrics.json", "convergence.csv"],
  "metrics": { "rel_error": 3.1e-13, "time_s": 12.4 }
}
```

**Why the kit benefits without Refinery.** Numbers in pull requests and gate
records become traceable to a run, and the gate's benchmark check ("do recorded
numbers match what the code produces?") gets something concrete to check.

A small `run.json` writer can live in `extensions/refinery/`, but the
convention needs no tool: any script can write the file.

---

## 6. Data model

### 6.1 Project registry

`<vault>/Refinery/Projects.md` holds one YAML block per project. It is
editable in Obsidian and syncs between machines.

```yaml
- name: rlst
  repo: tetracl/rlst
  path: ~/projects/rlst          # resolved per machine
  audience: "me and PhD students" # sets the ELI5 level
  key_metrics: [rel_error, time_s]
  runs: { dirs: [~/runs/rlst] }  # K2
  site: { out: ~/sites/rlst, publish: private }   # private | gh-pages
  digest: true
  github_writes: none            # none | lessons-prs
```

### 6.2 Task record

The collector normalises one task into a record, without a model:
- the issue (number, milestone, state, labels, blocked-by, stop notes);
- the pull request (state, merged, checks, the K1 sections parsed by heading);
- review rounds (findings with severity and status);
- the plan's deviations and decisions for that task;
- linked ADRs and cited runs.

If a pull request predates K1, the sections are empty and the record says so.
Refinery does not invent them.

### 6.3 Fact sheet

Analysis recipes (W3) and collectors (W1, W2) write fact sheets: JSON with
tables, summary statistics, deltas against a baseline, noise estimates and
figure paths. **The text may quote only numbers that appear here.**

### 6.4 Finding

```json
{
  "id": "F-rlst-017",
  "claim": "Blocked LU is 2.1x faster than unblocked for n >= 2048 with no accuracy loss.",
  "affects": ["time_s"],
  "evidence": ["fact:speedup.n2048", "fig:speedup_vs_n.svg", "run:rlst-…-a1b2", "pr:142"],
  "effect": { "value": 2.1, "noise": 0.05, "unit": "x" },
  "decision_impact": "Make blocked LU the default for n >= 2048.",
  "status": "proposed"
}
```

`status` is one of `proposed`, `accepted`, `rejected` or `superseded`.

### 6.5 Feedback item

```json
{
  "target": "Refinery/rlst/Analyses/2026-12-07-blocking.md#what-matters",
  "kind": "irrelevant | too_long | wrong | more_detail | diagram | style",
  "text": "Drop the cache-line discussion, it doesn't change the conclusion.",
  "source": "edit | callout | chat | widget",
  "status": "open | applied | wontfix"
}
```

---

## 7. Explanation contract, influence test and claim checker

### 7.1 The contract

Every artifact has the same shape. It is defined once in
`Refinery/Explain Style.md`, and each project can tune it in its `Profile.md`:

1. **ELI5:** 1–3 sentences, no jargon, an analogy only if it is accurate.
2. **What matters:** at most five points, each one sentence with an evidence link.
3. **So what:** the next decision. "Nothing" is a valid answer.
4. **Details:** collapsed callouts with tables, diagrams and method.
5. **Provenance:** sources, commits, runs, recipe, model, session, and the list of
   dropped points.

### 7.2 Influence test

Each candidate point is scored with structured output against the fact sheet:

| Question | Field | Decided by |
| --- | --- | --- |
| Which key metric or conclusion does it touch? | `affects` (non-empty) | model |
| Would the conclusion or decision change if this point were different? | `changes_decision`: yes / no / unclear | model |
| Is the effect larger than the noise? | `effect` vs `noise` | script |
| Does the evidence resolve? | `evidence` | script |

Each point is then routed:

- **Main text:** all four checks pass.
- **Context appendix:** at most three points, collapsed and labelled. These
  touch a metric but do not change the decision.
- **Dropped:** everything else. Dropped points are listed in the provenance
  section, so you can see what was cut and restore it.

Negative results qualify when they change a decision ("tried X, no effect, stop
pursuing X"). With K1, "Tried and dropped" is a direct source of them.

### 7.3 Claim checker

`refinery check-claims` extracts every number, comparison and identifier from a
draft and checks each one against the fact sheets and task records. Any claim
it cannot support sends the draft back to the writer, at most twice. After
that, the claim is marked `⚠ unverified` instead of being kept silently.

---

## 8. Workflows

### W1: Daily digest

```mermaid
sequenceDiagram
  participant Cron as Scheduled job, 07:00
  participant Col as refinery collect github
  participant Agent as Hermes + refinery-digest
  participant Vault as Refinery/Digests
  Cron->>Col: since = last successful digest
  Col-->>Agent: task records + milestone progress (JSON)
  Agent->>Agent: needs-you list (deterministic)
  Agent->>Agent: per pull request: ELI5 from the K1 sections
  Agent->>Agent: distill: worth your attention vs routine
  Agent->>Agent: check-claims
  Agent->>Vault: 2026-12-07 Digest.md
```

Structure of the digest:

1. **Needs you.** This list is computed, not written by the model:
   - pull requests marked ready;
   - open `decision` issues and ADR pull requests;
   - gates waiting for your triage;
   - tasks blocked only by a decision.

   For each item, one line says what it needs.
2. **ELI5 of the day** across projects.
3. **Worth your attention:** merged or ready pull requests that pass the
   influence test. Each has an ELI5, why it matters, its known issues, and a
   review signal (for example "2 blocking findings, fixed in round 2").
4. **Milestone progress:** tasks closed out of the total, blocked tasks and what
   blocks them, and kit-version lag.
5. **Routine:** collapsed. Bot pull requests are grouped.
6. **Provenance.**

On a quiet day there is no note, just one log line. This job is separate from
the manual planning brief.

### W2: Code atlas

1. Nightly, or when a pull request is merged: `refinery codemap` builds the code
   graph at HEAD and its structural diff against the last build. If nothing
   structural changed, the job stops with zero model cost.
2. `refinery-atlas` rewrites only the affected pages:
   - **Overview:** an ELI5 of the library, one architecture diagram with at
     most 15 nodes, and "start reading here".
   - **Subsystem pages:** purpose, key types, one data-flow diagram, and
     source links pinned to the commit.
   - **Milestone pages,** built at gate time: what the milestone changed in
     structure, linked to its plan, acceptance table and gate record.
3. Every node and edge in a diagram must exist in the code graph. Diagram
   syntax is validated, with at most two repair rounds.
4. The site is built incrementally. `Refinery/<project>/Code Atlas.md` in the
   vault gets the ELI5, the overview diagram (Mermaid renders in Obsidian) and
   a link to the site.

The site is private by default, served from Skynet over Tailscale. Publishing
it on GitHub Pages is a per-project opt-in.

### W3 and W4: Run analysis

1. Every ten minutes, a job with no model cost updates the run index from
   `run.json` files (K2). Projects without K2 can use adapters for existing
   layouts.
2. When a sweep finishes, or on request, `refinery-runs` picks a recipe. Recipes
   live in the project's `.refinery/recipes/` and are versioned with the code.
   If none fits, it drafts one and marks it `proposed`.
3. The recipe writes a fact sheet and figures. Baseline comparison and noise
   estimates are always included.
4. `refinery-distill` applies the influence test.
5. The living note `Refinery/<project>/Analyses/<date>-<slug>.md` is updated:
   ELI5, what matters, next decision, details and provenance. A dated
   **timeline** logs only changes to the conclusion. New findings land in
   `Findings.md` as `proposed`, and you accept or reject them by ticking boxes.
6. If an analysis leads to code work, it becomes a task in the kit's normal
   way. Refinery suggests the issue text, and you create it or ask an agent to.

### W5: Refinement and learning

**From your feedback, on any artifact:**

| Channel | Signal |
| --- | --- |
| Your edit of a generated section (detected by a stored hash and captured before any rewrite) | Strongest; it doubles as a style example |
| `> [!feedback] …` callout in the note | Explicit, anchored to a place |
| `/feedback` in a Hermes chat | Explicit |
| Buttons in a desktop preview | Quick |

`refinery-learn` rewrites the artifact with a **"What changed and why"**
callout that cites each feedback item.

**From the project's records, weekly.** Refinery mines the task records (§6.2)
for patterns:

| Signal in the kit's records | Pattern | Proposal |
| --- | --- | --- |
| The same class of blocking review finding across tasks | A rule the agents keep missing | A line under Lessons in the project's `AGENTS.md` |
| The same dead end in "Tried and dropped" or stop notes | Knowledge that isn't written down | A Lessons line, or a design question for an ADR |
| Repeated deviations of one kind, tasks often started over, second review rounds | A plan or kit skill that fits poorly | A kit change, as an issue or proposal in tetrafoundry |
| The same analysis steps in several runs | A missing recipe | A recipe in `.refinery/recipes/` |
| Your repeated corrections ("too long", "skip hardware detail") | A preference | A line in `Profile.md` under Learned preferences |

Proposals go to `Refinery/<project>/Proposals/` as notes with a checklist,
including any project-level Lessons line. Ticking "apply" and saying "apply
proposals" carries them out. A Lessons line then goes into the project through
the kit's own route, a small pull request that you merge, opened by an agent
only where `github_writes: lessons-prs` is set.

This makes Refinery a feedback loop for the kit itself: what goes wrong across
projects becomes evidence for the next kit version.

---

## 9. Components

### 9.1 `refinery` CLI (Python 3.11+, in `extensions/refinery/`)

| Command | Purpose |
| --- | --- |
| `refinery projects` | Resolve the registry and per-machine paths |
| `refinery collect github [--since]` | Task records and milestone progress through `gh`, including review findings, stop notes and K1 sections |
| `refinery codemap <project> [--base]` | Code graph using tree-sitter (Rust and Python first, then Julia and C++), with structural diff |
| `refinery diagram` | Validate and render Mermaid or D2, and return errors for repair |
| `refinery site build <project>` | Incremental static site |
| `refinery runs ingest` / `query` | Run index |
| `refinery analyze <project> <recipe> <runs>` | Run a recipe and write a fact sheet and figures |
| `refinery check-claims <draft>` | Claim checker |
| `refinery note write <path> <region>` | Safe vault writer: only `Refinery/`, only marked regions; captures your edits first |
| `refinery feedback harvest` | Callouts and edited regions in the vault |
| `refinery mine` | Weekly pattern mining over task records |

Collectors cache by commit and by GitHub `updated_at`, so they cost nothing when
nothing has changed.

### 9.2 Skills (open Agent Skills format, `extensions/refinery/skills/`)

| Skill | Purpose |
| --- | --- |
| `refinery` | Hub: registry and vault layout, explanation contract, influence test, safety rules, routing |
| `refinery-digest` | W1: needs-you rules, ELI5 per pull request from the K1 sections, digest template, good and bad examples |
| `refinery-atlas` | W2: choosing the 5–15 nodes that tell the story, page templates, diagram style |
| `refinery-runs` | W3: recipes, baselines, noise, figure conventions, the living note |
| `refinery-distill` | W4: the influence test, length budgets, examples of tangents to drop |
| `refinery-learn` | W5: feedback harvesting, mining patterns, proposal format, "what changed and why" |

Good and bad examples matter more than rules for ELI5 quality, so each skill
ships `references/` with worked examples.

### 9.3 Hermes integration

- **Plugin** `tetrafoundry-refinery`: exposes the CLI as tools; adds
  structured scoring through `ctx.llm.complete_structured` for the influence
  test; adds the slash commands `/explain <file|symbol|PR|run>`, `/feedback`,
  `/refine` and `/apply-proposals`. **No hooks.**
- **Skills** loaded through `skills.external_dirs`, so the Mac and Skynet share
  one git-versioned copy.
- **Scheduled jobs** (§10) with `skills`, `workdir`, pre-run scripts, and
  `no_agent` for jobs with no model cost.
- **Previews:** desktop widgets with feedback buttons.

---

## 10. Storage, scheduling and placement

### 10.1 Where records live

Refinery has **no work ledger of its own.** The record of the work is what the
kit already writes, in places that are versioned and shared:

| Record | Saved in | Written by |
| --- | --- | --- |
| Per-task summary (K1: achieved, approach, tried and dropped, known issues) | The task's pull request description, on GitHub | The coding agent, checked by the fidelity reviewer |
| Notes when a session stops before a task is finished | Comments on the task's issue, on GitHub | The coding agent |
| Review findings | Review comments on the pull request, on GitHub | The orchestrating agent, after checking each finding |
| Plans, decisions, deviations | `docs/plans/M<n>.md`, in the repository | Through pull requests |
| Gate records | `docs/reviews/M<n>.md`, in the repository | Through pull requests |
| ADRs | `docs/adr/`, in the repository | Through pull requests |
| Lessons | `AGENTS.md`, in the repository | Through small pull requests you merge |
| Run records (K2) | `run.json` beside each run's outputs | The run script |

This settles where records are saved, whether they are committed, and how
they sync. GitHub and the repository are the shared store. Every machine,
Skynet included, reads them through `gh` and `git`, so nothing needs a synced
folder. Refinery writes nothing into this layer, except Lessons pull requests
where a project allows it (§11).

Everything Refinery produces itself is either for you to read (the vault) or
a rebuildable cache (plugin data, below).

**Two gaps remain:**

1. **Work outside the task flow.** Exploratory analysis, quick experiments and
   one-off investigations that never become a task leave no summary anywhere.
   Run analyses get a living vault note (W3), but a plain exploratory session
   does not. Open question 10 asks how to handle this.
2. **Run data on several machines.** `run.json` files sit where the runs
   happened: the Mac, Skynet or an HPC cluster. Refinery can only ingest runs
   on a machine it runs on or can reach. Open question 3 asks how to handle
   this.

### 10.2 Storage of Refinery's own data

| Location | Contents | Notes |
| --- | --- | --- |
| Vault, `Refinery/` | Registry, Explain Style, digests, per-project Profile, Findings, Analyses, Code Atlas note, Proposals | Synced. Where you read and annotate |
| Project, `.refinery/recipes/` | Analysis recipes | Versioned with the code |
| Project, run directories | `run.json` and outputs (K2) | Ignored by git unless the project says otherwise |
| Hermes plugin data | Fact sheets, run index, code-graph cache, record cache, hashes of generated regions | Per machine, rebuildable |
| `~/sites/<project>/` | Generated site | Outside the vault, to avoid sync bloat |

The vault holds a `Refinery/` folder with `Projects.md`, `Explain Style.md`,
`Digests/` and one folder per project containing `Profile.md`, `Findings.md`,
`Analyses/`, `Code Atlas.md` and `Proposals/`.

Generated text sits between markers, so your text around it survives:

```markdown
<!-- refinery:begin what-matters v3 sha=… -->
…
<!-- refinery:end what-matters -->
```

### 10.3 Scheduling and placement

| Job | Where | When | Model? |
| --- | --- | --- | --- |
| Run ingest | The machine with the data | Every 10 min | No |
| Digest | Skynet | Daily, 07:00 | Yes |
| Code atlas | Skynet | Nightly, or on merge | Only if the structure changed |
| Mining and feedback harvest | Skynet | Weekly, and on request | Yes |
| Explain, analyse, refine | Wherever you chat | On request | Yes |

Skynet is always on, syncs the vault and runs a Hermes gateway. It needs `gh`
logged in with read access to the registered repositories.

---

## 11. Safety and governance

- **GitHub:** read-only unless a project sets `github_writes: lessons-prs`.
  Even then, Refinery only opens Lessons pull requests and follows kit rules 7
  and 8: no raw output, no host names, and the agent-session footer. It never
  merges, approves or comments as the maintainer.
- **Vault:** writes only under `Refinery/`, only in marked regions or files
  Refinery owns. It re-reads before writing, and skips and logs on a sync
  conflict.
- **Numbers:** never computed by the model. The claim checker runs on every
  artifact.
- **Public repositories:** Refinery's artifacts are private by default. The
  K1 sections are public on public repositories and follow the kit's rules
  on what may be posted.
- **Cost:** collectors short-circuit when nothing has changed. A cheaper model
  can score the influence test. Each job's cost is recorded in provenance.

---

## 12. How we know it works

| Measure | Target |
| --- | --- |
| Your edits per generated region | Falling over weeks |
| Open feedback per artifact | Falling |
| Claim-check pass rate on first draft | Rising |
| Wrongly dropped points (you restore one) | About zero |
| Time to read the daily digest | Under 2 minutes |
| "Needs you" items you found elsewhere first | Zero |
| Approved Lessons and kit changes that came from mining | At least one per month across projects |

A **golden set** guards against regressions: about ten past pull requests,
three analyses and one module, each with a hand-written ideal explanation. It
runs whenever skills or prompts change.

---

## 13. Repository layout

```
tetrafoundry/
  kit/                          # unchanged by this proposal, except K1 and K2
  proposals/0001-refinery.md    # this file
  extensions/refinery/
    README.md
    pyproject.toml              # package tetrafoundry-refinery, command refinery
    src/refinery/               # collectors, fact store, claims, vault writer, CLI
    skills/                     # refinery, refinery-digest, -atlas, -runs, -distill, -learn
    hermes/                     # plugin: tools, commands (no hooks)
    templates/vault/Refinery/   # note skeletons, Explain Style.md, Profile.md
    templates/site/
    recipes/examples/
    tests/golden/
```

The extension has its own version and changelog. It declares which kit
versions it reads (for example `kit >= 0.2`, the release that adds K1).

---

## 14. Roadmap

| Phase | Scope | Done when |
| --- | --- | --- |
| 0: Agreement | This proposal discussed and merged. K1 released as kit 0.2.0 | Two projects on kit 0.2.0 |
| 1: Digest | Registry, vault templates, the `refinery` hub skill, `collect github`, `note write`, `refinery-digest`, the daily job on Skynet | A week of digests you read instead of GitHub |
| 2: Runs | K2 in kit 0.3.0, `runs`, `analyze`, `refinery-distill`, `check-claims`, the living note | One real sweep (for example rlst) with every number verified |
| 3: Atlas | `codemap` (Rust and Python), `diagram`, `site build`, milestone pages | One repository's atlas stays current through a milestone without manual fixes |
| 4: Learning | Feedback harvesting, `mine`, proposals, the Lessons route | First approved Lessons or kit change from mining |
| 5: Polish | Preview widgets, Julia and C++ code maps, GitHub Pages publishing, a desktop overview pane | — |

---

## 15. Alternatives considered

| Alternative | Why not |
| --- | --- |
| **A step-by-step work log written by the agent through a skill** (Appendix A) | Built and tested: it works with Claude Code and Antigravity unprompted. But one summary per task, written into the pull request (K1), carries the same information that matters, at the size people read, checked by a reviewer, with no extra files. The log remains an option for exploratory repositories that don't use the kit |
| **Hooks in each coding agent** (`PostToolUse`, `Stop`, Hermes `post_tool_call`) | Different for every agent. They record *what* happened, not *why*. They break the kit's "nothing to install" promise |
| **Parsing agent transcripts** | A different format per agent, and Antigravity stores its sessions as undocumented binary data. Noisy and fragile |
| **Building Refinery into the kit** | The kit must stay instruction-only and useful on its own. Refinery is optional |
| **A separate repository for Refinery** | Possible later. For now, the extension and the kit change together (K1, K2), and one repository keeps the proposal, the kit change and the code reviewable in one place |

---

## 16. Open questions

1. **Projects in scope** for the digest and the atlas: which repositories, and
   whether organisation repositories are included.
2. **ELI5 audience** per project: you, students or collaborators.
3. **Runs:** where they live (local, Skynet or HPC) and whether existing layouts
   (Hydra, MLflow, plain CSV) need adapters before K2 is adopted. If runs are
   spread over several machines (§10.1, gap 2), there are three options:
   - (a) run ingest on each machine and share only the fact sheets;
   - (b) sync run directories to Skynet;
   - (c) have Refinery reach the other machines over SSH.
4. **Site hosting:** private over Tailscale only, or GitHub Pages for open
   projects.
5. **Delivery beyond Obsidian:** whether the "needs you" list should also go
   to a messaging channel.
6. **Skynet** as the scheduled-job host, with `gh` access to all registered
   repositories.
7. **Approval mechanism:** ticking boxes in proposal notes, or chat only.
8. **K1 wording:** the four section names, and whether "Tried and dropped" is
   required for trivial tasks.
9. **Command name:** `refinery` is a generic word. Keep it inside the package
   `tetrafoundry-refinery`, or choose a prefixed command such as `tf-refinery`.
10. **Work outside the task flow** (§10.1, gap 1): where the summary of
    exploratory work goes. Options:
    - (a) a short summary note in the vault, `Refinery/<project>/Notes/`,
      written by the agent at the end of the session;
    - (b) a lightweight "exploration" issue in the project, closed with a
      summary comment in the K1 shape;
    - (c) the step-by-step log from Appendix A, for repositories without the
      kit.

    Option (b) keeps everything on GitHub and needs no new mechanism, but it
    makes every exploration visible in the issue list.

---

## Decision

**Accepted on 2026-12-08.** The maintainer said to the agent in a session:
"Once resolved mark the proposal as accepted."

Answers to the open questions in §16, as the maintainer gave them to the agent
in a session on 2026-12-08:

| Question | Answer (maintainer's words) | What it means |
| --- | --- | --- |
| 1. Projects in scope | "b) tetraloma should be in scope first" | A curated list of repositories across tetracl and tbetcke. tetraloma comes first |
| 2. ELI5 audience | "answer c" | The ELI5 is written for PhD students and collaborators |
| 3. Runs | "b) Mac and Skynet" | Runs happen on the Mac and on Skynet. Each machine ingests its own runs, and only fact sheets are shared |
| 4. Site hosting | "c) But make sure that no secrets are contained in the code atlas or anywhere publicly accessible" | GitHub Pages by default for public repositories. Private repositories get a private site. Nothing published may contain a secret |
| 5. Delivery | "a) Obsidian only" | The digest and the "Needs you" list go to Obsidian only |
| 6. Scheduled-job host | "a)" | Skynet, with `gh` read access to the repositories in scope |
| 7. Approval mechanism | "a" | Approve by ticking boxes in proposal notes, or by saying so in chat |
| 8. K1 wording | "recommend a solution" | The agent's recommendation applies (see below). The maintainer may override it |
| 9. Command name | "b" | The command is `tf-refinery` |
| 10. Work outside the task flow | "recommend an option" | The agent's recommendation applies (see below). The maintainer may override it |

**The agent's recommendations, for questions 8 and 10:**

- **K1 wording.** Keep the four section names: "What was achieved",
  "Approach and why", "Tried and dropped", "Known issues and risks".
  - All four are required in every task's pull request, trivial tasks
    included. "None." is a valid answer.
  - Each section is at most 600 characters.
- **K3: exploration issues** (new kit change, minor version).
  - Exploratory work outside a milestone gets an issue with the label
    `exploration`.
  - It is closed with a comment under the same four headings as K1.
  - This closes gap 1 of §10.1 and needs no mechanism beyond the kit's
    instructions.

**Where the answers change the text above.** The proposal stays as it was
discussed. `docs/design.md` carries the decided version and is binding:

- §8, W2: the site is public on GitHub Pages for public repositories, behind
  a publication safety check, instead of private by default.
- §9 and throughout: the command is `tf-refinery`.
- §5: K3 is added and released together with K1.
- §10.1: gap 1 is closed by K3. Gap 2 is handled by ingesting on each machine
  and sharing fact sheets.

---

## Appendix A: the step-by-step work log prototype

A skill (`sci-ledger`) and a standalone CLI (`sciflow-log`) were built and
tested on 2026-12-07, before this proposal moved to the kit's records.

- **How it works.** The agent records four kinds of entry:
  - `intent` at the start of a task;
  - `move` for each meaningful step, dead ends included;
  - `decision` for real choices;
  - `outcome` at the end.

  The CLI adds the time, git state, changed files and agent name, caps field
  lengths, redacts token-like strings, keeps one ledger per repository across
  worktrees, and reports commits with no entry (`gaps`).
- **Test.** Claude Code (`claude -p`) and Antigravity CLI (`agy -p`) each got a
  plain coding task with no mention of the log. Both found the instruction in
  `AGENTS.md` and the skill, and logged intent, moves and outcome with evidence.
  Every commit was covered.
  - Claude Code honestly marked its task `partial` and logged a dead end
    (pytest not installed).
  - Antigravity found a working route (`uv run --with pytest`).
- **Lessons for this proposal.**
  - A skill plus a line in `AGENTS.md` is enough to make different agents
    record their work. No hooks are needed (principle 6).
  - Agents report failures honestly when told to.
  - The valuable content is intent, the dead ends and the outcome, which K1
    captures per task.
- **Status.** The prototype is not in this repository. If exploratory
  repositories without the kit need a work log later, it can be added as
  `extensions/refinery/ledger/`.
