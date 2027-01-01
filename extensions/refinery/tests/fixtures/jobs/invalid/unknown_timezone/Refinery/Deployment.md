# Deployment

```yaml
audience: "PhD students and collaborators"
timezone: Europe/Atlantis
machines:
  laptop:
    jobs: [ingest]
  server:
    jobs: [ingest, digest, atlas, mine]
schedule:
  ingest: "*/10 * * * *"
  digest: "0 7 * * *"
```
