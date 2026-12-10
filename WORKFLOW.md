# tetrafoundry: the agent workflow

A development workflow for coding agents that is nothing but instructions:
one `AGENTS.md` and five skills. No scripts, nothing to install. It assumes
one maintainer who starts every task, and agents that work through the
maintainer's own GitHub login.

What a project receives is the **kit**, the `kit/` folder of this repository.
The kit is versioned: each release is a git tag `v<major>.<minor>.<patch>`, and
each project records the version it follows in a comment at the top of its
`AGENTS.md`. What changed between versions is in [CHANGELOG.md](CHANGELOG.md).

- [Start a new project](#start-a-new-project)
- [Add it to an existing project](#add-it-to-an-existing-project)
- [Claude Code](#claude-code)
- [Day to day](#day-to-day)
- [What agents remember](#what-agents-remember)
- [When you do not want to merge](#when-you-do-not-want-to-merge)
- [What is in the repository](#what-is-in-the-repository)
- [What it does not do](#what-it-does-not-do)
- [Keeping projects up to date](#keeping-projects-up-to-date)
- [Versions and releases](#versions-and-releases)

## What it gives you

- One task is one small pull request, with tests written first.
- Every pull request is reviewed by fresh, read-only reviewers before you
  read it, and every finished milestone gets a gate review.
- Tasks are GitHub issues: sub-issues of their milestone, marked as blocked
  by what they need. A merged pull request closes its task.
- Design changes come to you as ADRs with options. Your answer is recorded
  as you gave it.
- You merge, or tell the agent to merge a named pull request.

## Start a new project

You need `git` and the GitHub command line `gh`, version 2.94 or newer,
logged in. Replace `<owner>` and `<project>` throughout.

**1. Create the repository and copy in the kit**

    gh repo create <owner>/<project> --private --clone
    cd <project>
    git clone --quiet --depth 1 --branch v0.1.0 https://github.com/tetracl/tetrafoundry.git ../tetrafoundry-kit
    cp -R ../tetrafoundry-kit/kit/. .
    rm -rf ../tetrafoundry-kit

Use `--public` for a public project, and the newest release tag instead of
`v0.1.0`. `cp -R` keeps the links that let Claude Code find the skills (see
[Claude Code](#claude-code)); `ls -l .claude/skills` shows them.

**2. Make it this project's**

- `README.md`: replace it with the project's own.
- `AGENTS.md`: fill in the four placeholders. Keep the comment line with the
  kit version under the title.

| Placeholder in `AGENTS.md` | What to write |
| --- | --- |
| The opening paragraph | What the project is and who uses it |
| Rule 11 | The project's own rules, for example "no unsafe code" |
| Checks | The commands for the `quick`, `full` and `milestone` tiers. Leave them empty if there is no build yet: the first task of the first milestone will propose them |
| Protected paths | What must never change, and the test or command that checks it; or delete the example row |

**3. Write the design and the roadmap**

Open an agent in the repository and say:

> Draft the design and roadmap.

It asks you what it cannot look up, then writes `docs/design.md` and
`docs/roadmap.md`. Read both. Check that every limit is a number, that each
acceptance bullet is something one test can decide, and that everything you
have not decided is under Open questions.

**4. Make the first commit**

    git add -A
    git commit -m "Project setup, design and roadmap"
    git push

This is the only commit that goes straight to the main branch.

**5. Optional: require pull requests on the main branch**

In the repository's settings on GitHub, under Branches or Rules, require a
pull request before merging into `main`. No approvals are needed. This is
the one safeguard GitHub enforces for a single account. It is available on
public repositories, and on private ones with a paid plan.

**6. Plan the first milestone**

> Plan milestone M1.

The agent writes the plan as a pull request. Read it, then:

> Merge pull request 1.

> Create the issues for M1.

It creates the milestone issue and one issue per task, and reports the list.
The labels it needs are created on the way.

**7. Start working**

> Do the next task.

From here on, see [Day to day](#day-to-day).

If you use Claude Code, ask it once in the new repository: "What skills are
available?" It should name all five.

**Checklist for a new project**

- [ ] Repository created, kit of a release tag copied in
- [ ] `README.md` replaced
- [ ] `AGENTS.md`: opening paragraph, project rules, checks, protected paths
- [ ] `docs/design.md` and `docs/roadmap.md` written and read
- [ ] First commit pushed
- [ ] Pull requests required on `main` (optional)
- [ ] Milestone M1 planned, plan merged, issues created
- [ ] With Claude Code: it names the five skills when asked

## Add it to an existing project

For an existing repository:

1. If the project already has agent instructions or skill folders, such as
   an older `CLAUDE.md`, `.claude/skills` or `.claude/agents`, remove them
   first, and keep their project-specific rules to put into `AGENTS.md`.
   Otherwise the agent finds two sets of instructions.
2. Copy `AGENTS.md`, `CLAUDE.md`, `.agents/`, `.claude/` and
   `docs/adr/README.md` from `kit/` of a release tag into the project's
   root, as in step 1 of "Start a new project". Leave out the kit's
   `README.md` and `.gitignore` if the project has its own.
3. Create the links for Claude Code, as described under
   [Claude Code](#claude-code).
4. Fill in `AGENTS.md` as in step 2 of "Start a new project".
5. Keep the existing design and roadmap documents. Give the next
   milestone's roadmap entry the five fields and testable acceptance
   bullets; the rules are in
   `.agents/skills/draft-design/references/design-and-roadmap.md`. An agent
   can do this: "Restructure the roadmap entry for the next milestone to fit
   the structure rules."
6. Commit through a pull request, then continue with step 6 of "Start a new
   project".

## Claude Code

Claude Code looks for skills only in `.claude/skills`, not in
`.agents/skills`. So the repository carries one link per skill in
`.claude/skills`, each pointing at the skill's folder in `.agents/skills`.
There is still only one copy of every skill: editing through either path
changes the same file, and other agents are not affected.

**Create the links** (once, in the root of the repository; they are already
there when the kit was copied with `cp -R`):

    mkdir -p .claude/skills
    for s in draft-design plan-milestone implement-task review decision; do
      ln -s ../../.agents/skills/$s .claude/skills/$s
    done
    git add .claude/skills

**Check.** Open Claude Code in the repository and ask "What skills are
available?" It should name all five. If it names none, look at
`ls -l .claude/skills`: each entry should show an arrow to
`../../.agents/skills/<name>`.

**Good to know**

- Link each skill, not the whole `skills` folder.
- A new skill needs its own link. Deleting a skill leaves a dangling link
  to remove.
- The links work on macOS and Linux. On Windows they need symlink support
  switched on in git; without it Claude Code finds no skills there.
- A zip file does not reliably keep links. After unpacking one, create the
  links with the commands above. Once committed, git carries them.
- Without the links Claude Code still gets the workflow: `CLAUDE.md` imports
  `AGENTS.md`, whose table names each skill file and says when to read it.
  The links make the skills show up in Claude Code as skills.
- Claude Code may ask before running `git` and `gh` outside its sandbox.
  Allowing them in its sandbox settings removes the repeated prompts.

## Day to day

Open an agent in the repository and say one of these. Use a fresh session
for each task.

| You say | What happens |
| --- | --- |
| "Plan milestone M1." | A plan as a pull request |
| "Create the issues for M1." | After the plan is merged: the milestone issue and one issue per task |
| "Do the next task." | The agent picks the first unblocked task, labels it `in-progress`, writes the tests first, implements, opens a draft pull request, has it reviewed, and marks it ready |
| "Continue." | The agent picks up the task of the branch it is on, including your comments on its pull request |
| "Merge pull request 12." | The agent checks that it is ready and merges it |
| "Review pull request 12." | A review by fresh read-only reviewers, on its own |
| "Run the gate for M1." | Evidence, two independent review passes, a review record, and a triage with you |
| "Draft an ADR for ..." | An ADR with options as a pull request; affected tasks are marked blocked until you decide |
| "Explore ...", "Look into ..." | Exploratory work outside a milestone, tracked in an `exploration` issue closed with a K1 summary |

When the agent stops and asks, answer in the session. A design question is
recorded with your answer word for word.

If your agent runs in a sandbox, let it run `git` and `gh` outside it.
Everything else can stay inside.

## What agents remember

Agents may keep their own memory, but nothing the next session needs lives
only there. `AGENTS.md` tells them where things go instead:

| Kind of information | Where it goes |
| --- | --- |
| Where a task stands: what is done, what is left, what failed | A comment on the task's issue, written whenever a session stops before the task is finished |
| Something true for the whole project | A line under Lessons in `AGENTS.md`, through a small pull request that you merge |
| A decision of yours | The plan's Decisions table or the ADR |
| Your personal preferences | The agent's own memory, or your own user-level instructions |

This is what lets a different agent continue a task: "Continue." makes it
read the issue's comments first. On a public repository these notes are
public; the rules against host names, paths and raw output apply to them.

## When you do not want to merge

A closed pull request alone tells the agent nothing, and it will ask. Say
which of these you mean:

| You want | Do |
| --- | --- |
| Changes to the same work | Comment on the pull request, leave it open, and say "Continue." |
| The task done again from scratch | Say "Start task #<n> over." The agent removes the `in-progress` label and leaves the old branch in place |
| The task dropped | Say "Drop task #<n>." The plan is changed in a pull request and the issues are brought in line with it |

## What is in the repository

This repository:

| File | Purpose |
| --- | --- |
| `kit/` | What a project receives (below) |
| `AGENTS.md`, `CLAUDE.md`, `.agents/`, `.claude/`, `docs/adr/` | This repository's own copy of the kit, pinned to a release: tetrafoundry is developed with its own workflow |
| `WORKFLOW.md` | This file |
| `CHANGELOG.md` | What changed in each kit version |
| `proposals/` | Proposed extensions and larger changes, discussed before they are built |
| `extensions/` | Optional extensions shipped alongside the kit (first: Refinery in `extensions/refinery/`) |
| `tests/` | Repository checks for the kit, protected paths, and milestone agent harness |
| `pyproject.toml`, `uv.lock` | Python workspace configuration and lockfile for repository checks and extensions |
| `LICENSE` | MIT, for the repository |
| `LICENSE-KIT` | MIT No Attribution, for `kit/`: projects copy the kit without a licence notice, and the kit brings no licence file into a project |
| `CITATION.cff` | How to cite tetrafoundry |

The kit, as a project receives it:

| File | Purpose |
| --- | --- |
| `AGENTS.md` | The rules, the list of skills, your check commands and protected paths. Its first comment line records the kit version |
| `CLAUDE.md` | One line that makes Claude Code read `AGENTS.md` |
| `.claude/skills/` | One link per skill, so that Claude Code finds them (see [Claude Code](#claude-code)) |
| `.agents/skills/draft-design/` | Drafting the design and roadmap, with the structure rules and an example |
| `.agents/skills/plan-milestone/` | Planning a milestone and creating its issues, with the plan template and an example |
| `.agents/skills/implement-task/` | One task from start to a reviewed pull request |
| `.agents/skills/review/` | Task review and milestone gate, with the four reviewer briefs |
| `.agents/skills/decision/` | Short decisions and ADRs, with the ADR template |
| `docs/adr/README.md` | The index of decisions |
| `README.md` | A placeholder for the project's own README |

Agents that read `AGENTS.md` need nothing more: it lists the skills and
where they are. Agents that look for skills in `.agents/skills` also find
them there by name, and Claude Code finds them through the links.

## What it does not do

- It does not stop two sessions from working on the same task. You start
  the tasks; the `in-progress` label is a marker, not a lock.
- It enforces nothing against an agent that ignores its instructions. The
  safeguards are the rules, your reading of each pull request, and pull
  requests being required on the main branch.
- It does not filter what agents post. `AGENTS.md` forbids raw output and
  secrets; on public repositories GitHub's secret scanning is the backstop.
- It has no status view across projects. Use the issue lists, or a GitHub
  project board with the milestone issues.

## Keeping projects up to date

A project does not follow the kit by itself. To bring a project to a newer
version:

1. Read the versions between the project's (the comment under the title of
   its `AGENTS.md`) and the newest in [CHANGELOG.md](CHANGELOG.md).
2. On a branch, copy the new release's `kit/.agents/` into the project.
   The links in `.claude/skills` need no update unless a skill was added or
   removed.
3. Merge the changes to `kit/AGENTS.md` by hand, because each project's copy
   has its own rules, checks and protected paths. Update the version
   comment.
4. Open a pull request.

A rule you find yourself explaining to an agent more than once belongs in
`AGENTS.md`: in the project's copy if it is about the project, in
`kit/AGENTS.md` here if it is about the workflow.

## Versions and releases

Kit versions follow semantic versioning, read for instructions:

| Part | Raised when | A project must |
| --- | --- | --- |
| major | A rule, a GitHub convention (labels, titles, branches) or a file location changes, so that projects and agents on the old version would disagree | Merge `AGENTS.md` by hand and check open tasks |
| minor | A skill, a section or an optional convention is added; nothing existing changes meaning | Copy `.agents/` and merge the new `AGENTS.md` sections |
| patch | Wording, examples and fixes that change no behaviour | Copy `.agents/` when convenient |

Before 1.0.0, a minor version may also change rules: the workflow has not yet
been through a full milestone on a real project.

To release, on the main branch: move the entries under "Unreleased" in
`CHANGELOG.md` to a new version heading, set the same version in the comment
in `kit/AGENTS.md`, in `CITATION.cff`, and in `README.md`, commit, then

    git tag -a v<version> -m "tetrafoundry kit v<version>"
    git push origin v<version>

Larger changes and extensions start as a proposal in `proposals/`, numbered
`NNNN-<short-name>.md`, and are merged as a pull request whether accepted or
not, so that the reasoning is kept.

## Where it comes from

The rules are what test runs with real agents showed to matter: tests
first, a task never changes its own checks, a deviation from the design
needs a decision, reviewers read a pinned commit, an agent never writes as
the maintainer. This version itself has not yet been run by an agent.
