# Changelog

Versions of the kit (`kit/`). The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
the rules in [WORKFLOW.md](WORKFLOW.md#versions-and-releases).

## Unreleased

### Changed

- Default reviewer model in `kit/AGENTS.md` (`Reviewers`): switched from
  Claude Opus at extra-high effort to Codex Astra at high reasoning effort.
  To adopt this change, projects merge the `Reviewers` section of `AGENTS.md`
  by hand.
- `kit/AGENTS.md` (`Orchestration`): agents now close every `rex` tab or pane
  they opened for a helper agent or reviewer once it has finished and its
  result is saved, and close only what they opened themselves. To adopt this
  change, projects merge the `Orchestration` section of `AGENTS.md` by hand.

## 0.2.0

### Added

- Pull request summary sections (K1): `implement-task` step 5 now requires
  four level-2 summary headings (`What was achieved`, `Approach and why`,
  `Tried and dropped`, `Known issues and risks`) in every task pull request
  (including trivial tasks), and `review/references/fidelity.md` checks
  them against the code and checks that ran. To adopt this change, projects
  copy `.agents/` from the release.
- Exploration issues (K3): `kit/AGENTS.md` updates the `Skills` intro
  sentence, adds the `"Explore ..."`, `"Look into ..."` skills-table row,
  adds the `Exploration` section (three rules for exploratory work outside
  a milestone, including `gh label create exploration --force` if missing,
  closed with a K1 summary comment), and adds the exploration issue format
  and `exploration` label under "Conventions on GitHub". To adopt this
  change, projects merge these `kit/AGENTS.md` changes by hand (and create
  the `exploration` label once on GitHub if not already present).

### Fixed

- Narrowed the K1 numbers check in `review/references/fidelity.md` to
  `What was achieved` so it matches design §5 and `implement-task`. To adopt
  this change, projects copy `.agents/` from the release.

### Repository

- tetrafoundry now follows its own workflow: a pinned copy of kit 0.1.0 at
  the repository root, with rules that keep `kit/` from being read as
  instructions. No change for projects.

## 0.1.0

First versioned release, as tetrafoundry (previously
`agent-workflow-template`).

### Added

- Version comment at the top of `kit/AGENTS.md`, so that each project
  records the kit version it follows.
- Licences: MIT for the repository, MIT No Attribution for `kit/`.
- `CITATION.cff`, `CHANGELOG.md` and `proposals/` for proposed extensions.

### Changed

- The kit moved into `kit/`. Projects are created by copying `kit/` of a
  release tag instead of using a GitHub template, so that repository files
  are no longer copied into projects. `WORKFLOW.md` describes the new steps.
- `kit/README.md` links to the workflow description in this repository.

### Rules and skills

- Unchanged from the last `agent-workflow-template` commit (d48e456).
