# Changelog

Versions of the kit (`kit/`). The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
the rules in [WORKFLOW.md](WORKFLOW.md#versions-and-releases).

## Unreleased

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
