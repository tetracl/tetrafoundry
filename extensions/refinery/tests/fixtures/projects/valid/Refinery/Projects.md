# Projects

Registered repositories for Refinery.

```yaml
- name: example
  repo: owner/example
  path:
    server: ~/src/example
    laptop: ~/projects/example
  key_metrics: [time_s, rel_error]
  runs:
    server: [~/server-runs/example]
    laptop: [~/runs/example]
  role: maintainer
  site: auto
  digest: true
  github_writes: lessons-prs

- name: sample-lib
  repo: org/sample-lib
  path:
    server: ~/src/sample-lib
  key_metrics: []
  role: follower
  site: off
  digest: false
  github_writes: none
```
