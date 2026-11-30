# Pitcher Dashboard video review

The Video section uses the existing applied profile filters and an optional result
filter, with chronological navigation through linked pitches. It is lazy-loaded.
It does not alter the pitch tables, schema migrations, metric code or frozen
reference files. Public mode uses official MLB page links only. Local development
can opt into inline playback and automatic advancement (only where authorized);
no video media is downloaded, proxied, cached or redistributed. An official page
match is not proof of playable video.

## Local preparation

From the dashboard root, activate its existing Python environment. Use the
existing video scouting workspace's exact-match CSV exports (not review rows).
Check the dashboard .env points to the loopback PostgreSQL database.

```powershell
python -m scripts.build_video_index --scope local --links "..\baseball-video-scouting\data\processed\video_matches\**\video_links_matched.csv"
python -m flask --app wsgi run --host 127.0.0.1 --port 8080
```

The builder compares pitch ID, game, pitcher and batter to dashboard records.
Out-of-scope rows are counted and skipped; any identity mismatch, conflicting
link, invalid URL or duplicate play ID aborts without replacing the existing
sidecar. It prints counts and creates outputs/video_links.sqlite3 (Git ignored).
No database write or migration is performed. Video is limited to the 2026
season in both versions; 2025 remains statistics-only. The existing local index
does not need rebuilding. Missing clips stay unavailable rather than guessed.

To enable optional inline playback, only after confirming permitted use, set
VIDEO_INLINE_ENABLED=1 in the local .env and restart. This is development-only
and restricted to loopback clients/hosts without proxy configuration.
Node.js 20 or newer must be available on PATH for local inline playback.
The helper uses the same ordinary fetch method as the standalone scouting app,
with no retries on denied requests; the public version does not require Node.
The browser plays the official clip URL directly; the original official page is
always available. If MLB changes its HTML or the clip fails, use the page link.
The flag cannot enable the resolver in production.

## Public candidate

Do not deploy this branch or alter the frozen production databases until the
controlled snapshot release checks pass. Use an independently verified copy
of the reviewed 50-pitcher 2026 public database (read-only connection).
Set VIDEO_SCOPE_DATABASE_URL in the shell to that scope database, without
committing credentials. Run the same builder with --scope public and the
matched CSV paths. It refuses a database that does not contain exactly 50
pitchers and only 2026. The file data/public_video_links.sqlite3 contains only
the intersection with this reviewed scope; inspect the counts and sample exact
links before explicitly approving distribution of that artifact. Never copy the
local sidecar into this path. The public loader verifies public scope metadata;
the runtime also checks all pitch identities against its own database.
The production image must contain the separately reviewed public index. It
does not access the private video scouting API, the local index or MLB pages
server-side. Until this artifact is approved and shipped, the UI honestly
reports that the index is not installed.

Do not commit any raw CSVs, private outputs, secrets, or media. Validate the
existing snapshot fingerprints, existing API parity, public access restrictions,
filter parity, absent-index behavior, video identity and browser playback before
merging. Follow docs/controlled-snapshot-release.md.
