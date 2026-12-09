# Phase 8F.5 — release preparation (2026-12-08)

## Accepted technical baseline

- Corrected replay manifest: 30ae7dd66778ecf12e877f0347622d238bf2d4b13dce24ace775e9b56eac73d8
- Corrected summary: c5e60b15f050cbf9e816676e07cd13c9344c49314f4dffe16b3019f2faf391a7
- Compact index manifest: 09f5b8edc92785dcd3381bdc296ecf387bf496502392fcfbfcb53fe78c130a77
- Actual-data parity: 1,741 index hashes, 18 pitcher-seasons recomputed, 35,067 pairs, 315,603 pair-metric checks, 618 filter cases, 5,562 filtered metric checks, maximum filtered mean gap 0.
- Local public100 workload: 37/37 requests, 268.10 MiB peak / 512 MiB limit, 243.90 MiB headroom, 0.1 CPU, 0 OOM events or restarts, 532.19 ms uncached median, 1,567.79 ms concurrent uncached median. Profile and chart exact normalized before/after agreement in the passing run. Original discrepancy cause not established. Existing dashboard cold endpoints remain slow; hosted latency and sustained capacity are untested.
- Public cohort is the existing 2026 top 100, 259,110 pitches and 192,110 pairs. Private full coverage remains 1,424,023 pitches / 1,741 pitcher-seasons.

## Rights gate

Public accessibility is not a redistribution license. Review the specific rights and agreements applicable to each source and use. References consulted 2026-12-08:

- https://gdx.mlb.com/components/copyright.txt
- https://www.mlb.com/official-information/terms-of-use
- https://www.copyright.gov/help/faq/faq-protect.html
- https://baseballsavant.mlb.com/csv-docs

The US Copyright Office distinguishes facts from original expression/compilations. This does not settle contractual or other rights restrictions. No affirmative permission established for bulk Statcast replay or per-pair indexes, automated refresh acquisition, or the proposed full publication of derived season aggregates. Seek written scope-specific clearance or qualified legal review. Original code, original methodology and genuinely synthetic demonstrations are separate from redistribution of tracking data. Do not infer permission from other public hobby projects. No permission request has been sent.

## Local quarantine (not deployable)

Run scripts/tunneling_quarantine_package.py outside tracked repository directories. Copy only the exact selected replay and compact index shards, selected summary rows and batter identities appearing in selected replay rows. Preserve league-wide reference values from the accepted full summary, not recomputed from top 100. Separate replay and server-only data. Source pins, file hashes and inventory checked; no Git push of datasets, Pages configuration, Render deploy, database changes or authorization toggles. The generated manifest explicitly records public_release_approved=false and deployment_enabled=false. It is not an authorization token.

Current full-root runtime must remain development-only. Quarantine is intentionally not directly consumable by that runtime. Next implement and test scoped-root adapter, verify every allowed and excluded route and file, and design independent release approval controls. Never expose server-only or a full candidate tree through a static host. Test iframe policy with the exact approved Hub and dashboard origins; do not use wildcard framing. Use explicit approved release hashes and immutable versioned artifacts. Never rely on hiding UI links.

## Remaining gates

1. Execute and independently audit the local quarantine builder; validate actual scoped payload and browser transport.
2. Implement scoped-root runtime; independently test boundary, no private artifacts, metric/replay parity, rollback and local performance. Do not weaken existing production default-off.
3. Obtain scope-specific clearance and owner approval before any live data deployment. If clearance is absent, retain local mode and consider a separate synthetic portfolio demonstration.
4. Controlled release only after gates: preserve existing production services and snapshot; explicit version selection, pinned package inventory, health and statistical parity checks, rollback procedure; no automatic database migrations/seeding/maintenance changes.
5. Post-deploy access and performance verification; later automate refresh with source permissions, classification reconciliation, full parity and release gating.

No production change in this phase. No additional recurring cost authorized.
