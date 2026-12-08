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

The optional overlay requires Docker Compose 2.24.4+ and binds the web port to localhost. The hash above is the user's validated full Phase 8B manifest; if using a different reviewed candidate, use its own report hash. Do not set development mode on a public host. Browse http://127.0.0.1:8080/savant-card?pitcher_id=700241&season=2026 . Verify pitcher/season switching, All Seasons (two separate season summaries, not pooled percentiles), game and PA playback, camera perspectives, comparison tray, and other dashboard sections. The iframe's light palette is scoped to the embedded viewer; the field rendering is unchanged. The dashboard's other sample filters are now applied to the cards and replay, as documented below. The replay retains its own controls for exploring within the dashboard sample.

Run `python -m pytest tests/test_tunneling_integration.py -q` in the repository's development environment with its existing dependencies and pytest. The new tests are authored, not yet executed against the user's checkout. Run the existing dashboard/parity tests before merging. Do not merge or deploy yet.

The local API validates the pinned manifest hash and summary hash on first access. Keep the candidate immutable while the app is running and restart after changing releases. The selected shard is checked by the canonical browser adapter. The full-season similarity percentiles are taken directly from the canonical summary (at least 100 valid 150-ms pairs and 100 metric-specific pairs, at least 20 peers), not recalculated on public samples or filtered reports. No effectiveness or deception score is introduced.

## Dashboard filter integration

The local adapter uses the validated canonical Phase 7.1 pair engine pinned to standalone commit 45cf8d600fc67f1108820eb763e6c7a74665a99e. The three vendored source files differ only in relative package imports. On filtered requests the source-feature provenance must match the candidate summary, or the sanitized Phase 8B candidate must match the exact independently verified manifest, summary, research report, leaderboard and source-audit digests in VALIDATED_SANITIZED_RELEASE. Each gzip shard must match its manifest hash, and the full-season pair count and nine metric counts/means must reconcile to the canonical summary before a filtered result is emitted. Means use the Phase 7 cache's ten-significant-digit serialization and float32 inputs; the parity tolerance is 2e-6 relative and absolute. This is not a new metric definition.

- Pitcher and season determine the available pitcher-season shards; All Seasons keeps years separate.
- Team uses the pitcher's team based on the batting half; home/away uses the same half-inning mapping as the dashboard SQL. Date bounds are inclusive. Pitch type, batter side, exact count and count groups apply to the second pitch of the observed pair. The previous pitch is selected from the unfiltered original sequence, never from neighboring filtered rows.
- Filtered replay game, PA and arsenal lists are restricted to matching current pitches. Actual predecessors are retained in a selected PA and marked “prior pitch” when outside the active filter. Additional viewer filters intersect the dashboard scope. Manual comparison trays are descriptive comparisons, not additional aggregate pairs.
- For filtered results, cards compare with the selected pitcher's unfiltered season means. Full-season league percentiles and league medians are not mislabeled as filtered references. No league-wide filtered ranking is claimed or calculated. Raw metrics with no valid observations remain unavailable; pair counts remain in tooltips.
- The dashboard's local candidate is unchanged. Production serving remains disabled until release approval. No rebuilding of the pitch dataset is needed. Cached results are per immutable release/pitcher/season/filter; an initial filter may need to compute the selected pitcher-season's pairs, not a league-wide scan.

### Validation checkpoint

Independent fixture audit of the canonical source and mirrored filter/aggregation logic: 189 pitches, 16 pitcher-season groups, 173 original pairs, 176 group/filter cases, 1,584 metric/count checks, 53 cases of retained real predecessors outside the filter. Synthetic Node transport test passed for scoped games, PAs, actual predecessor marking, arsenal, and intersection with viewer filters. These checks do not substitute for the user's full-season Docker API and browser confirmation. The repository regression tests are authored; run them in the configured development environment before merge.

The original static site builder strips `source_feature_provenance` before writing its public-facing candidate summary. The initial filtered endpoint incorrectly required that field. The corrected gate recognizes only the exact audited Phase 8B release when the field is absent; it continues rejecting unknown or altered releases and preserves full-season metric parity checks. No candidate modification or rebuild is required.
