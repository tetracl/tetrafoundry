# Deployment

An example. Copy it to `Refinery/Deployment.md` in your vault and replace every value
with your own. Refinery never reads this file.

```yaml
audience: "PhD students and collaborators"      # who the short explanations are for
timezone: Europe/London                         # needed when any schedule is set
machines:                                       # names you choose, never host names
  laptop:
    jobs: [ingest]
    facts_dir: ~/Shared/refinery-facts/laptop   # optional
    site_dir: ~/sites                           # optional
  server:
    jobs: [ingest, digest, atlas, mine]
    facts_read: [~/Shared/refinery-facts/laptop] # optional
publish:                                        # optional
  require: [gitleaks]
schedule:                                       # minute hour day month weekday
  ingest: "*/10 * * * *"
  digest: "0 7 * * *"
```
