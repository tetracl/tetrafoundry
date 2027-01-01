# Golden set

Examples of good digest entries (design section 18). They are compared with what the
host's model writes at milestone gates, and whenever a skill or a prompt changes.

`pull_requests/pr-<n>.json` holds one merged pull request of a project:

| Field | Content |
| --- | --- |
| `project` | The project the pull request belongs to |
| `input` | Number, title, state and K1 summary, as Refinery collected them |
| `ideal.eli5` | What changed, in one to three sentences without jargon |
| `ideal.why` | Why it matters to the reader, in one to three sentences |
| `ideal.routing` | Where the entry belongs: `main`, `appendix` or `dropped` |
| `approved` | `true` once the maintainer has edited and accepted the entry |

- The reader is a PhD student or collaborator who uses the project but does not
  develop it.
- The texts say only what `input` says. They hold no quantities and no comparisons,
  because a digest would mark those as unverified.
- `main`: the reader would do something differently. `appendix`: it affects the reader,
  but changes no decision. `dropped`: the reader need not know. Each pull request is
  judged alone, without the limits on how many entries a digest shows.
- An agent drafts an entry with `approved: false`. Only the maintainer sets it to
  `true`. Entries that are not approved are not used.
