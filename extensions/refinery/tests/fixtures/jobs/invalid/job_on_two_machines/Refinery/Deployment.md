# Deployment

```yaml
audience: "PhD students and collaborators"
timezone: Europe/London
machines:
  laptop:
    jobs: [ingest, digest]
  server:
    jobs: [ingest, digest, atlas, mine]
schedule:
  ingest: "*/10 * * * *"
  digest: "0 7 * * *"
```
