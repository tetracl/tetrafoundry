# tetrafoundry

Tools and skills that turn coding agents into dependable lab tools for
scientific software and scientific computing.

The foundation is an **agent workflow made of instructions only**: one
`AGENTS.md` and five skills that any coding agent (Claude Code, Antigravity,
Codex, Hermes, …) follows. Work is split into milestones and tasks. One task
is one small pull request with tests written first, reviewed by fresh
read-only reviewers before the maintainer reads it, and every design change
is a recorded decision. Nothing to install.

| | |
| --- | --- |
| [WORKFLOW.md](WORKFLOW.md) | How to start a project with the kit, and how to use it day to day |
| [`kit/`](kit/) | What a project receives |
| [CHANGELOG.md](CHANGELOG.md) | Kit versions |
| [`proposals/`](proposals/) | Proposed extensions, for example [0001: Refinery](proposals/0001-refinery.md) |

Status: version 0.1.0. The workflow has not yet been run through a full
milestone on a real project; 1.0.0 follows once it has.

Licence: MIT for the repository, MIT No Attribution for the kit, so that
projects can copy the kit without a licence notice. If you use tetrafoundry in
academic work, please cite it ([CITATION.cff](CITATION.cff)).
