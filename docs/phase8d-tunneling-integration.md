# Phase 8D — local integration checkpoint

This development branch replaces the browser's Pitch Separation section with full-season trajectory similarity metric cards and the same validated 3D replay. The old API field remains for backward compatibility and existing parity tests until the controlled release is reviewed. Other dashboard sections are unchanged.

The canonical Phase 8B candidate is mounted read-only; no database rebuild, new Statcast download, or new model fit. No generated pitch or summary files are committed to this repository. Production deliberately does not serve unapproved candidate files. The public release and nested Hub framing policy are separate gates.

## Local test (PowerShell)

From this repository, set the **existing** site candidate folder (the folder containing index.html, static_api.js, and assets/manifest.json). Do not point at the standalone source clone unless it contains your already-built candidate.

```powershell
$env:TUNNELING_SITE_DIR = Read-Host "Full path to existing data/phase8/site_candidate"
$env:TUNNELING_MANIFEST_SHA256 = "106f8ee0509a08effbc6fe8651e51a9619a5604a5fc617a95629321e5355a464"
Get-FileHash (Join-Path $env:TUNNELING_SITE_DIR "assets/manifest.json") -Algorithm SHA256
docker compose -f docker-compose.yml -f docker-compose.tunneling.yml config --quiet
docker compose -f docker-compose.yml -f docker-compose.tunneling.yml up -d --build web
```

The optional overlay requires Docker Compose 2.24.4+ and binds the web port to localhost. The hash above is the user's validated full Phase 8B manifest; if using a different reviewed candidate, use its own report hash. Do not set development mode on a public host. Browse http://127.0.0.1:8080/savant-card?pitcher_id=700241&season=2026 . Verify pitcher/season switching, All Seasons (two separate season summaries, not pooled percentiles), game and PA playback, camera perspectives, comparison tray, and other dashboard sections. The iframe's light palette is scoped to the embedded viewer; the field rendering is unchanged. The dashboard's other filters are intentionally not applied to these season-level summary cards or replay: the replay retains its own filters.

Run `python -m pytest tests/test_tunneling_integration.py -q` in the repository's development environment with its existing dependencies and pytest. The new tests are authored, not yet executed against the user's checkout. Run the existing dashboard/parity tests before merging. Do not merge or deploy yet.

The local API validates the pinned manifest hash and summary hash on first access. Keep the candidate immutable while the app is running and restart after changing releases. The selected shard is checked by the canonical browser adapter. The full-season similarity percentiles are taken directly from the canonical summary (at least 100 valid 150-ms pairs and 100 metric-specific pairs, at least 20 peers), not recalculated on public samples or filtered reports. No effectiveness or deception score is introduced.
