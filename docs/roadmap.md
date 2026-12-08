# tetrafoundry: roadmap

Milestones in intended order. Their state is on GitHub, not in this file.

## M1: Kit 0.2.0 (K1 and K3) and repository checks

Depends on: none
Design: 3, 4, 5, 6
Acceptance:
- The `quick`, `full` and `milestone` tiers in the root `AGENTS.md` are filled in, and `quick` and `full` exit 0 on the milestone's final commit.
- The kit consistency test fails on a fixture change that edits a file under `kit/` without changing `CHANGELOG.md`, and passes when `CHANGELOG.md` gains an entry under "Unreleased".
- The pinned-copy test fails when any file under the root `.agents/` differs from `kit/.agents/` at the tag named in the root version comment.
- `kit/.agents/skills/implement-task/SKILL.md` names the four K1 headings of design section 5 in the stated order.
- `kit/.agents/skills/review/references/fidelity.md` names all four K1 headings in its checks.
- For each of the 8 fixture descriptions in the parser test set (complete; each of the four sections missing; a heading at level 3; "None." in every section; one section of 601 characters), `tf-refinery parse-summary` reports exactly the problems in that fixture's expected file.
- `kit/AGENTS.md` lists the label `exploration` and has a section "Exploration" with the three rules of design section 6.
- Copying `kit/` at the milestone's final commit into an empty git repository gives five links in `.claude/skills` that resolve, and a version comment naming 0.2.0.
- `kit/AGENTS.md`, `CITATION.cff` and the newest version heading in `CHANGELOG.md` all name 0.2.0.
- In the milestone check, one Claude Code run and one Antigravity run of `implement-task` on the fixture kit project each produce a pull request description for which `tf-refinery parse-summary` reports no problems.
Out of scope: K2 (M5); tagging and the root kit update to 0.2.0, which follow the gate on the maintainer's instruction; GitHub Actions that enforce K1.
Runs: headless Claude Code and Antigravity runs on a scratch fixture project, once, at the gate

## M2: Refinery core: registry, records, claims, vault writer, routing

Depends on: M1
Design: 3, 8, 9, 10, 11, 12
Acceptance:
- `tf-refinery projects --machine laptop` on the fixture registry and deployment prints the expected `refinery.projects/1`, with paths resolved for `laptop`.
- `tf-refinery projects` exits 2 for each fixture with a duplicate name, an unknown key, a malformed `repo` or a missing `role`, when no machine name is given, and when the machine name is not in the deployment.
- `tf-refinery collect github` on the recorded `gh` fixtures for a kit project prints records equal to the expected `refinery.records/1`.
- A second `collect github` with unchanged fixtures makes at most one list request per object type, counted by the fake `gh`.
- Review comments in the fixture set that do not parse are skipped and counted in `unparsed_review_lines`, with the expected count.
- `tf-refinery check-claims` on the fixture draft resolves exactly the claims marked resolved in its expected file; "2.1x" resolves against 2.0937 and "2.3x" does not.
- `tf-refinery note write` exits 3 for a path outside `Refinery/`, and leaves the vault unchanged.
- After `note write`, every byte of the note outside the region's markers equals the bytes before.
- When a region's text no longer matches its stored hash, `note write` stores the edited text as a feedback item and reports `edited: true`.
- When the note changed between reading and writing, or a conflict copy exists beside it, `note write` exits 1 and the note is unchanged.
- `tf-refinery distill` on the routing fixtures gives exactly the expected main, appendix and dropped lists, with at most 5 main and at most 3 appendix points.
- Two runs of `distill` on the same inputs print byte-identical output.
Out of scope: model steps, skills and the plugin (M3); code maps (M4); runs (M5).
Runs: none

## M3: Digest

Depends on: M2
Design: 12, 13, 18, 19
Acceptance:
- `tf-refinery jobs --machine server` on the fixture deployment prints exactly the expected jobs, and a job without a schedule entry is not among them.
- `tf-refinery jobs` exits 2 for each fixture deployment with a non-ingest job on two machines, an invalid cron expression, an unknown time zone, an unknown job or an invalid machine name.
- Running `/refinery-schedule` twice on the fixture deployment leaves the host's scheduled jobs equal to `tf-refinery jobs` after the first run and unchanged by the second, and it never changes a job whose name lacks the prefix `refinery-`.
- No file under `extensions/refinery/` outside `examples/` and `tests/` contains a machine name, a time zone or a cron expression, as checked by a test over the source tree.
- `tf-refinery digest data` on the fixture set lists in `needs_you` exactly the expected items: ready pull requests, open `decision` issues, open `ADR-` pull requests, milestones with a due gate, and tasks blocked only by decisions.
- Items from a fixture project with `role: follower` appear under "Waiting for the maintainer" and never in `needs_you`.
- `--since` defaults to the time of the newest digest note in the fixture vault, and to 24 hours before the fixture clock when there is none.
- On the quiet fixture (no change, empty `needs_you`), the digest job writes no note.
- A pull request without a K1 summary appears with the text "No summary (pull request predates kit 0.2.0)".
- With recorded model outputs, the digest job writes a note whose sections appear in the order of design section 13 and whose claims all pass `check-claims`.
- The plugin loads through Hermes plugin discovery in a temporary `HERMES_HOME` and registers its tools and the commands `/explain`, `/feedback`, `/refine` and `/apply-proposals`.
- The golden set holds at least 10 pull requests with ideal digest entries whose field `approved` is `true`.
Out of scope: delivery outside Obsidian; the atlas (M4); learning (M6).
Runs: one digest over one registered kit project, in the maintainer's deployment, once, at the gate, for the maintainer's review against the golden set

## M4: Code atlas and publication safety

Depends on: M2
Design: 14, 15, 18
Acceptance:
- `tf-refinery codemap` on the fixture Rust workspace and the fixture Python package prints the expected nodes and edges.
- Every node and edge `codemap` prints has one of the kinds of design section 14, checked against the schema.
- With `--base`, `codemap` reports exactly the added, removed and changed nodes of the fixture diff, and an empty diff for two equal commits.
- `tf-refinery diagram render` exits 2 for a fixture spec with a node absent from the code graph, one with an edge that has no graph edge, and one with more than 15 nodes.
- For each valid fixture spec, `diagram render` writes D2 text equal to the expected file and an SVG that `d2` produced without error.
- With gitleaks installed, `tf-refinery scan` finds every fixture secret and every fixture home path and host name, exits 3, and lists the scanners `gitleaks` and `builtin-private`.
- With gitleaks hidden from the path, `scan` finds every fixture secret through `builtin-secrets` and every fixture home path and host name, and exits 3.
- No excerpt in a scan report shows more than 4 characters before the ellipsis.
- `tf-refinery scan` exits 0 on the clean fixture site, with and without gitleaks.
- `tf-refinery site publish` exits 3 and publishes nothing for a private fixture repository, for `site: private`, for a site containing a fixture secret, and when the deployment requires gitleaks and it is not installed.
- After a change to one fixture module, `site build` rewrites only the pages whose inputs changed.
- Every source link in the built fixture site points to a file at the build commit.
Out of scope: languages other than Rust and Python (M8); private hosting; runs (M5).
Runs: the atlas of one registered public kit project at one pinned commit, built and scanned in the maintainer's deployment, once, at the gate; publication only on the maintainer's instruction

## M5: Kit 0.3.0 (K2) and run analysis

Depends on: M2
Design: 7, 10, 12, 16
Acceptance:
- `kit/AGENTS.md` has the optional section "Runs" with the two rules of design section 7, and names 0.3.0 in its version comment, as do `CITATION.cff` and `CHANGELOG.md`.
- `tf-refinery runs validate` accepts every valid fixture `run.json` and exits 2 for each invalid fixture (missing field, bad `run_id`, absolute or `..` output path, secret pattern).
- `tf-refinery runs ingest --machine laptop` indexes exactly the valid runs in the fixture run directories listed for `laptop`, and reports the invalid ones.
- A second ingest with no new `run.json` adds no rows.
- `analyze` writes fact sheets only to the machine's `facts_dir`, and the digest and analysis reads find fact sheets in every directory of `facts_read`, on the fixture deployment.
- `tf-refinery analyze` with the example recipe writes a fact sheet equal to the expected one, including baseline and noise for every metric.
- `analyze` stops a recipe that runs longer than 600 seconds and exits 1.
- `analyze` gives the same fact sheet with the example Python recipe and with an equivalent fixture recipe written as a shell script, and exits 1 for a fixture recipe that prints invalid output.
- The analysis note's Timeline gains an entry when the routed main points change, and no entry otherwise, on the fixture sequence of three ingests.
Out of scope: run launchers; run adapters (M7); moving data between machines.
Runs: one real sweep from a registered project, in the maintainer's deployment, once, at the gate

## M6: Feedback and learning

Depends on: M3
Design: 11, 17
Acceptance:
- `tf-refinery feedback harvest` on the fixture vault returns exactly the expected items from edited regions and `[!feedback]` callouts.
- `tf-refinery mine` on the fixture records reports exactly the expected patterns, with the thresholds of design section 17.
- `tf-refinery proposals apply` changes nothing for a proposal whose box is not ticked.
- For a ticked preference proposal, `proposals apply` adds exactly one line under "Learned preferences" in the fixture `Profile.md`.
- For a project with `github_writes: none`, `proposals apply` opens no pull request; for `lessons-prs`, the fake `gh` receives exactly one pull request that adds one Lessons line and ends with the agent-session footer.
Out of scope: automatic changes to the kit or to Refinery's skills; delivery outside Obsidian.
Runs: one mining run over one registered kit project's records, in the maintainer's deployment, once, at the gate

## M7: Run adapters

Depends on: M5
Design: 16, 21
Acceptance:
- `tf-refinery runs adapters` on the fixture Criterion output prints exactly the expected run records.
- `runs adapters` on the fixture pytest-benchmark output prints exactly the expected run records.
- `runs adapters` on each fixture generic layout (parameters from folder names; parameters from a file; metrics from CSV; metrics from JSON) prints exactly the expected run records.
- `runs adapters` exits 2 for a fixture `runs.yaml` with an unknown kind, a missing required key, or a pattern that matches nothing.
- After `runs adapters` and `runs ingest`, a hash of every file in the fixture project equals the hash before.
- `runs ingest` indexes adapter records and `run.json` records from the same run directory without duplicates.
Out of scope: Hydra and MLflow adapters; remote layouts.
Runs: ingest of one registered project's existing benchmark output, in the maintainer's deployment, once, at the gate

## M8: Code map for C, C++, Julia and Fortran

Depends on: M4
Design: 14
Acceptance:
- `tf-refinery codemap` on the fixture C project prints the expected nodes and edges.
- `codemap` on the fixture C++ project prints the expected nodes and edges.
- `codemap` on the fixture Julia package prints the expected nodes and edges.
- `codemap` on the fixture Fortran project prints the expected nodes and edges.
- For each of the four fixtures, every node and edge has one of the kinds of design section 14, checked against the schema.
- `codemap` on a fixture project mixing Rust, Python, C++ and Julia files includes nodes from all four languages and ignores a file in a language without an extractor.
Out of scope: other languages; call graphs beyond `uses` and `implements`.
Runs: the code map of one registered project in one of these languages, in the maintainer's deployment, once, at the gate
