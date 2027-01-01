# Golden set

Examples of good digest entries (design section 18). They are compared with what the
host's model writes at milestone gates, and whenever a skill or a prompt changes.

`pull_requests/pr-<n>.json` holds one merged pull request of a project:

| Field | Content |
| --- | --- |
| `project` | The project the pull request belongs to |
| `input` | The pull request's record as Refinery collected it, with its title |
| `ideal.eli5` | What changed, in one to three sentences without jargon |
| `ideal.why` | What it means for the reader, in one sentence, like the one a digest shows for an entry |
| `ideal.routing` | Where the entry belongs: `main`, `appendix` or `dropped` |
| `approved` | `true` once the maintainer has edited and accepted the entry |

- The reader is a PhD student or collaborator who uses the project but does not
  develop it.
- The texts say only what `input` says. They hold no quantities, no comparisons and no
  Markdown: a digest would mark or remove them.
- `main`: the reader would do something differently. `appendix`: it affects what the
  reader uses or what is planned for it, but changes no decision. `dropped`: the reader
  need not know. Each pull request is judged alone, without the limits on how many
  entries a digest shows.
- An agent drafts an entry with `approved: false`. Only the maintainer sets it to
  `true`. Entries that are not approved are not used.
