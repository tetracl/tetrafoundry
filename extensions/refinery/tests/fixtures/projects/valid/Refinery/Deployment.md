# Deployment

```yaml
audience: "PhD students and collaborators"
timezone: Europe/London
machines:
  laptop:
    jobs: [ingest]
    facts_dir: ~/Shared/refinery-facts/laptop
    site_dir: ~/sites
  server:
    jobs: [ingest, digest, atlas, mine]
    facts_read: [~/Shared/refinery-facts/laptop]
publish:
  require: [gitleaks]
schedule:
  ingest: "*/10 * * * *"
  digest: "0 7 * * *"
```
