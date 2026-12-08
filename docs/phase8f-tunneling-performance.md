# Phase 8F.4 — resource-constrained local rehearsal

## Accepted Phase 8F.2–8F.3 evidence (December 8, 2026)

Hub regression suite 8/8 PASS. Independent preflight verified 1,741 gzip shards, 200,881,533 compressed bytes, 1,424,023 pitch rows, 1,740 summaries, 1,542 fallback pitcher-seasons (1,541 with metrics), 10,787 metric records including counts and rank fields, and 101 unchanged legacy supplements. Public 2026 cohort: 100 pitchers, 259,110 pitches, 35,279,382 compressed bytes. Both seasons for those IDs would be 193 pitcher-seasons, 449,298 pitches, 62,520,803 bytes; not currently approved.

Dashboard regression suite 14/14 PASS. All 100 public API requests and served gzip hashes passed. Five excluded pitchers and five excluded historical seasons denied both API and direct shard access. Exact public/private equality for 100 full-season and six filtered responses. Full private scope restored (1,130 pitchers, 1,741 pitcher-seasons). No deployment occurred.

## Run the disposable benchmark

Use the existing Docker image built from the rehearsal branch. Keep the existing web service and PostgreSQL running. From the repository root in PowerShell:

```powershell
$env:TUNNELING_SITE_DIR = "$HOME\Downloads\mlb_pitch_tunneling_phase5\data\phase8\site_candidate"
$env:TUNNELING_MANIFEST_SHA256 = "106f8ee0509a08effbc6fe8651e51a9619a5604a5fc617a95629321e5355a464"
docker compose -f docker-compose.yml -f docker-compose.tunneling.yml -f docker-compose.tunneling-performance.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.tunneling.yml -f docker-compose.tunneling-performance.yml run -d --no-deps --name tunneling-performance-review -p 127.0.0.1:8081:8080 web
```

Use only a fresh container with this name; do not reuse a failed or warmed one. The existing image is sufficient; do not pass --build. Do not use the production database. Check that http://127.0.0.1:8081/api/v1/live responds (allow the first startup to finish), then:

```powershell
python scripts/tunneling_performance_audit.py --site "$env:TUNNELING_SITE_DIR" --output "$HOME\Downloads\tunneling-performance-audit.json"
```

Save the report even if it fails; inspect before retrying. Remove only the disposable container after collecting evidence: docker rm -f tunneling-performance-review. The private dashboard on port 8080 remains untouched.

## Scope and gates

The current Render free compute plan lists 0.1 CPU and 512 MB RAM (https://render.com/docs/compute-plans); this rehearsal imposes 0.1 CPU and 512 MiB, no swap, one Gunicorn worker with four threads, maintenance/migrations/seed disabled, and a PostgreSQL session read-only default via PGOPTIONS. The audit verifies the effective read-only setting on a fresh connection in the same container. A separate localhost-only container shares the existing local database; it does not use hosted Neon or modify the live service.

The bounded workload checks baseline profile/charts, cold manifest, full-season/cached summaries, cold/cached filters, four simultaneous distinct cold filters, 14 distinct large pitcher-season shards (exceeding the 12-shard cache), mixed requests, checksum-verified shard transfers and stable profile/charts after load. The 24-result cache is not fully saturated. Default 180-second workload budget and up to 35-second per-request timeout; startup, resource checks and cleanup add overhead. No repeated long runs. A timeout or incomplete run is not a pass.

Verify exact canonical summaries and league medians, filtered season references, cached response equality, profile/chart identity and pitch counts, unchanged stable JSON before/after, effective cgroup CPU and memory quotas, peak memory, anonymous/file memory, OOM events, unchanged worker PID and container identity, final liveness. Require zero new OOM events and no process restart; peak above 450 MiB requires headroom review even if under the hard 512 MiB limit. Latency percentiles are descriptive, not a proven hosted SLA. Same-image before/after measurements do not establish pre-integration performance equivalence. No local rehearsal guarantees hosted latency, data rights, public hosting, sustained capacity or full result-cache saturation.

No production configuration is changed. Redistribution clearance and controlled deployment remain separate gates.
