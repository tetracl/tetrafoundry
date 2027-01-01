# Refinery

Refinery explains what happened in your research software projects, with
evidence for every claim. It writes notes in an Obsidian vault.

It has two parts. The command `tf-refinery` collects facts from GitHub, checks
claims and writes notes; it never calls a model. The Hermes plugin asks the model
you have chosen in Hermes for short texts and scores.

## What you need

- Python 3.11 or newer, `git`, and `gh` logged in with read access to your
  projects
- An Obsidian vault
- [Hermes Agent](https://github.com/NousResearch/hermes-agent), for everything
  that needs a model or a schedule

## Setup

1. Install the command, from a checkout of this repository:

       uv tool install ./extensions/refinery

2. Write two notes in the folder `Refinery/` of your vault. Each holds one YAML
   block.

   `Projects.md` lists your projects:

   ```yaml
   - name: example
     repo: owner/example
     role: maintainer     # follower, if you only follow the project
     digest: true
     path:
       <machine name>: ~/projects/example
   ```

   `Deployment.md` says who reads the texts, and what runs where and when. Start
   from [`examples/Deployment.md`](examples/Deployment.md). There is no default
   schedule.

3. Set two variables in the `.env` file of your Hermes home:

   - `REFINERY_VAULT`: the path of the vault. Without it, the plugin uses
     `OBSIDIAN_VAULT_PATH`.
   - `REFINERY_MACHINE`: the name this machine has in `Deployment.md`.

4. Link the plugin, and enable it:

       ln -s "$PWD/extensions/refinery/hermes" ~/.hermes/plugins/refinery
       hermes plugins enable refinery

5. Add the skills in the `config.yaml` of your Hermes home:

   ```yaml
   skills:
     external_dirs: [/path/to/tetrafoundry/extensions/refinery/skills]
   ```

6. Restart Hermes. To create the scheduled jobs of this machine, type
   `/refinery-schedule`. Jobs run only while the Hermes gateway runs
   (`hermes gateway install`, then `hermes gateway start`).

## Use

| In Hermes | What it does |
| --- | --- |
| "Write the digest" | Writes `Refinery/Digests/<date> Digest.md`: what changed and what needs you |
| `/explain [project] pr:12` | Explains a pull request from its summary |
| `/explain [project] path/to/file` | Explains a file at the newest commit of your checkout. The file goes to your model |
| `/refine-note <date or latest> [what to change]` | Rewrites the texts of a digest note |
| `/refinery-schedule` | Makes the scheduled jobs match `Deployment.md`. It changes only jobs whose name starts with `refinery-` |
| `/feedback`, `/apply-proposals` | Not available yet |

Two optional notes shape the texts: `Refinery/Explain Style.md` for all projects,
and `Refinery/<project>/Profile.md` for one.

Good to know:

- A digest starts where the last one ended. A quiet run writes no note.
- A second run on the same day replaces that day's note and covers both periods.
- Text you write outside the markers of a note stays as it is. If you change text
  between them, it is stored before the note is rewritten.
- A digest shows at most five points under "Worth your attention" and three under
  "Routine", over all projects. "Provenance" lists what was left out.
- `⚠ unverified` marks a claim that no record supports.
