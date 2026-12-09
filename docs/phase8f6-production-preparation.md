# Phase 8F.6 — controlled production preparation

## Local acceptance (2026-12-08)

- Physically scoped package manifest: 191b9b908831d7636fbd60ce6817fe1fde295af7fb6df4d66f40960bebdc0a36
- 208 files, 52,361,210 bytes, 100 pitchers, 259,110 pitches, 192,110 consecutive pairs, 644 batter names.
- Independent package audit: 318 exact API comparisons, all 100 replay hashes, 4,933 excluded-route checks, 10 invalid configurations, exact HTML/filtered HTML/JS parity. 16.84 seconds.
- Package-only constrained workload: 37/37 requests, 13 checkpoints, 270.62 MiB peak, 241.38 MiB headroom, uncached filter median 643.545 ms, concurrent uncached median 987.49 ms, no OOM/restart. Initial manifest 8.8 s. Original strict profile comparison failed on 26 duplicated raw legacy role values; 13 unique values, maximum absolute difference 1.7763568394002505e-15. Separate offline recheck passed using the narrowly scoped 1e-12 policy (no change to data or calculations). Original report SHA a1371bc4298ee4c934db927a5b6d741f8f96ef8080663c4eea2f06b880b683f9. Final container health and liveness passed.
- Startup manifest projection fix restores nested index_status.status=PASS only after verification. 32 regression tests passed; rebuilt container healthy, browser manifest PASS. User confirmed local playback, filters and fullscreen work after correction. The resource benchmark predates this small projection fix; no repeat required merely for this change.

## Production configuration (default OFF)

Existing main and live deployment remain untouched. Production accepts ONLY the exact scoped package; development continues to support the full private root. No fallback to full site/index in production.

Required configuration for a future controlled activation:
- APP_ENV=production
- BEHIND_PROXY=true (trusted platform proxy)
- TUNNELING_PUBLIC_ENABLED=true (explicit activation)
- TUNNELING_REHEARSAL_SCOPE=public100
- TUNNELING_PACKAGE_DIR=<immutable deployed package path outside static web root>
- TUNNELING_PACKAGE_SHA256=191b9b908831d7636fbd60ce6817fe1fde295af7fb6df4d66f40960bebdc0a36
- TUNNELING_SITE_DIR and TUNNELING_FILTER_INDEX_DIR unset/empty
- HUB_PUBLIC_FRAME_ORIGIN=https://my-mlb-hub.onrender.com (existing report framing opt-in)

The package's historical local validation flags are not modified; operational enablement is separately controlled by the explicit production setting. It does not itself establish permission to redistribute.

Nested framing permits only the exact trusted Hub origin plus self, only for the validated visualizer HTML route with a single embed=1, and only if the original security headers match the expected restrictive policy. Other routes retain their previous policy. Do not use wildcards. The local production rehearsal script verifies real factory header behavior and sampled API parity without a real database or deployment.

## Deployment checklist

1. Pass unit tests and local production configuration rehearsal against actual package.
2. Decide and implement artifact delivery before activation. Repository is public; do not accidentally commit the entire package or server-only data to it. Render currently builds from repository Dockerfile; local bind mounts do not exist on hosted service. Verify delivery mechanism, cost and immutable checksum availability. No hosting plan upgrade authorized. Do not claim hosted package availability until verified.
3. Record exact current production deploy commit/image, settings and rollback plan for pitcher app and Hub. Preserve production database and existing public cohort. No schema change is needed for tunneling. Avoid migrations, seeding or refresh in the controlled rehearsal.
4. Run release validation and obtain explicit deployment approval. Deploy only versioned approved package and code. Do not merge an unavailable feature that would replace the existing Pitch Separation UI with an empty section.
5. Verify hosted exact metrics and replay, excluded routes, direct browser playback, nested Hub browser playback/fullscreen, health and memory. If failure occurs, turn off activation and roll back code/deploy to saved baseline as necessary (turning off feature alone does not restore old UI).
6. Coordinate Hub fallback publication separately, then automated refresh from canonical inputs. No recurring cost assumption until confirmed.

No deployment, hosting changes, dataset upload, or new expenses performed in this phase.
