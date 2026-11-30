# MLB Pitcher Dashboard

[![CI](https://github.com/bdrisc/mlb-pitcher-dashboard-flask/actions/workflows/ci.yml/badge.svg)](https://github.com/bdrisc/mlb-pitcher-dashboard-flask/actions/workflows/ci.yml)

**[Live Pitcher Report](https://mlb-pitch-intelligence.onrender.com/savant-card)** ·
**[Pitcher API](https://mlb-pitch-intelligence.onrender.com/api/v1/pitchers)**

A production Flask and PostgreSQL application for pitcher evaluation and advance scouting.
The dashboard combines MLB Statcast data, published pitching metrics, full-league reference
models, interactive visualizations, and pitch-level video review in a filterable report.

**Stack:** Python · Flask · PostgreSQL · SQLAlchemy · Alembic · JavaScript · Plotly · SQLite
(video-link index) · Docker · GitHub Actions · Render

## Features

- **Performance evaluation:** run prevention, plate discipline, contact quality, expected
  outcomes, batted-ball profile, and platoon and times-through-the-order splits.
- **Arsenal analysis:** pitch usage, velocity, spin, release characteristics, movement,
  approach angles, results, and league-relative pitch roles. Published FanGraphs
  Stuff+, Location+, and Pitching+ and Savant metrics are identified as source references,
  not recalculated as arbitrary filtered metrics.
- **Pitch design and sequencing:** movement and approach-angle comparisons, release gap,
  pitch separation, tunneling, transition matrices, pitch-pair effectiveness, and
  league-relative location performance.
- **Interactive scouting:** filter by pitcher, season, team, pitch type, batter handedness,
  count, venue, and date range. Explore interactive charts and heatmaps, with independently
  collapsible report sections and denominator-aware metrics.
- **Integrated video review:** review chronologically ordered, filter-matched 2026 pitches,
  select any row in a color-coded queue, narrow results to whiffs, called strikes,
  hard contact, or home runs, and open the corresponding official MLB Film Room page.
  The private local application additionally supports optional inline playback, automatic
  advancement, and Theater Mode with a live scrollable pitch queue.

![Earlier dashboard screenshot](docs/images/mlb-pitch-intelligence-dashboard.jpg)

*Existing screenshot from an earlier interface revision; the live report reflects the current design.*

## Verified data scope

The reviewed regular-season snapshot is frozen. Local and public installations share the
statistical code and applicable league references, but use separate databases.

| Coverage | Local development | Public portfolio demo |
| --- | ---: | ---: |
| Seasons | 2025–2026 | 2026 |
| 2025 pitches | 709,909 | — |
| 2026 pitches | 714,114 | 142,141 |
| Total pitches | 1,424,023 | 142,141 |
| 2026 pitchers | 868 | 50 |
| 2026 matched official video pages | 713,636 | 142,075 |
| Inline playback and Theater Mode | Optional, local only | Disabled |

The public cohort retains the reviewed pitch histories of 50 selected pitchers rather than
randomly sampling individual pitches. Full-league reference data are not derived from the
50-pitcher public subset. Video coverage refers to matched official pages, not guaranteed
playable clips. Video is available for 2026 only; 2025 remains statistics-only.

The hosted portfolio demo uses Render's free infrastructure and may have a cold start.

## Video review

The video-link index is a separate read-only SQLite sidecar. Pitch identity, game,
pitcher, and batter are checked against the corresponding PostgreSQL records. The
public application ships only its reviewed 2026 index (`data/public_video_links.sqlite3`).
The full local index lives outside Git (`outputs/video_links.sqlite3`).

Production is link-only. The optional resolver is restricted to development on loopback,
without a proxy, and is disabled by default. It cannot be enabled by a production flag
alone. No media is downloaded, stored, proxied, or redistributed by the application.
Use only authorized playback and fall back to the official page when a clip is unavailable.

See [video review setup and index preparation](docs/video-review.md). Existing verified
indexes do not need rebuilding for UI updates.

## Architecture and methodology

- Flask application factory, API/browser blueprints, Jinja templates, shared filter validation.
- SQLAlchemy and PostgreSQL for event storage and SQL-level aggregates; Alembic migrations.
- Reproducible Statcast ingestion with resumable cached downloads, validated inputs,
  stable pitch IDs, and transactional upserts.
- Versioned reference datasets and publisher-sourced metrics. Missing measurements
  are not treated as zero; source-specific limitations and sample denominators are disclosed.
- Separate browser visualization and video-review modules, automated Python and
  JavaScript regression tests, PostgreSQL smoke tests, and a production Docker build.

Selected methodology and validation documents:

- [Metric calculation audit](docs/metric-calculation-audit-2026-11.md)
- [Run value validation](docs/rv100-validation.md) and [custom contact-adjusted xRV](docs/expected_run_value.md)
- [Approach angles](docs/approach-angle-validation.md), [VAAAdj](docs/vaa-adj.md), and [HAA above expected](docs/haaaa.md)
- [Pitch separation](docs/pitch-separation.md), [tunneling](docs/pitch-tunneling.md), and [arsenal roles](docs/pitch_arsenal_roles.md)
- [Controlled snapshot release](docs/controlled-snapshot-release.md) and [release rehearsal](docs/release-rehearsal.md)

Custom xRV is a descriptive, contact-adjusted metric, not an official Savant or FanGraphs
statistic or a demonstrated superior predictor of future run value.

## Run locally

Use Python 3.10 or 3.12, PostgreSQL, and an isolated development database. From PowerShell:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

For a new installation, create a disposable PostgreSQL database and set its connection
in `.env`. Do not use production credentials or overwrite an existing local configuration.
Set `STARTUP_MAINTENANCE_ENABLED=0` and verify that the database is disposable before
running migrations or ingestion commands:

```powershell
python -m flask --app wsgi db upgrade
python -m flask --app wsgi statcast ingest data\sample_statcast.csv
python -m flask --app wsgi run --host 127.0.0.1 --port 8080
```

Open [http://127.0.0.1:8080/savant-card](http://127.0.0.1:8080/savant-card).
The bundled sample is fictional and is intended only for local smoke testing.
Real full-league data and the private video index are not included in Git.
For a verified existing installation, do not re-ingest the sample or refresh data.
Optional local video playback requires Node.js 20+ and `VIDEO_INLINE_ENABLED=1`
in a loopback-only development environment; see the video review guide.

### API examples

| Endpoint | Purpose |
| --- | --- |
| `GET /api/v1/pitchers` | Pitcher directory |
| `GET /api/v1/pitchers/605400/profile?season=2026` | Filtered statistical report |
| `GET /api/v1/pitchers/605400/charts?season=2026` | Filtered visualization data |
| `GET /api/v1/pitchers/605400/videos?season=2026` | Filter-matched official video pages |
| `GET /api/v1/live` | Liveness check |

## Tests and release validation

```powershell
python -m ruff check .
python -m ruff format --check .
node --test tests/js/*.test.cjs
python -m pytest
```

Use a dedicated test database. GitHub Actions runs the Python 3.10/3.12 suites,
browser-logic tests, PostgreSQL migration/ingestion smoke tests, and the Docker build.

**November 30, 2026 release:** [UI refinement release](https://github.com/bdrisc/mlb-pitcher-dashboard-flask/pull/78),
commit `182b6b0`. Both database fingerprints matched their sealed baselines and
the post-release profile/chart audit passed **660/660 comparisons** (644 non-empty,
16 matching empty; zero field differences, index differences, or errors).
This is verified API parity for the tested cases, not a claim that every possible
filter or upstream source value has been independently verified.

Production startup data refresh and scheduled data synchronization are disabled.
Preserve the sealed baseline and follow the [controlled release runbook](docs/controlled-snapshot-release.md)
for future data changes. Do not enable legacy maintenance against a verified database.

For the extensive earlier implementation notes, historical setup commands, and
metric-by-metric development history, see the
[archived README at the verified release commit](https://github.com/bdrisc/mlb-pitcher-dashboard-flask/blob/182b6b0ad4bed1f66bb1efdbbd0613a96c0c2249/README.md).
Its historical refresh instructions and data counts are superseded by the current
snapshot and release runbook.

## Related projects

[Baseball Video Scouting Workspace](https://github.com/bdrisc/baseball-video-scouting)
for dedicated film review and scouting workflows ·
[MLB Hitter Dashboard](https://github.com/bdrisc/mlb-hitter-dashboard-flask)
for interactive hitting analysis and player development.
