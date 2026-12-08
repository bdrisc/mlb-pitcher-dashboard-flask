"""Read-only local adapter for the canonical Pitch Tunneling Lab static candidate.

Production remains disabled until a separately reviewed public release exists.
No pitch geometry or percentile calculations are duplicated here.
"""
from functools import lru_cache
from hashlib import sha256
import json
import math
import re
from statistics import median
from pathlib import Path

from flask import Blueprint, abort, current_app, jsonify, request, send_file, url_for

tunneling_blueprint = Blueprint("tunneling", __name__)
SCHEMA = "tunneling-export-1"
METRICS = ("xz_distance", "angle_150", "angle_distance", "mean_150",
           "plate_sep", "gain", "flight_delta", "peak_150", "rate_150")
SHARD = re.compile(r"assets/pitches/(2025|2026)/([0-9]+)\.json\.gz")


def _read(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Candidate path escapes its root")
    return path.read_bytes()


@lru_cache(maxsize=4)
def _load(root, expected):
    manifest_bytes = _read(root, "assets/manifest.json")
    if sha256(manifest_bytes).hexdigest() != expected:
        raise ValueError("Manifest hash mismatch")
    manifest = json.loads(manifest_bytes)
    if (manifest.get("schema"), manifest.get("status"), manifest.get("coverage")) != (SCHEMA, "PASS", "all"):
        raise ValueError("Full validated candidate required")
    if manifest.get("index_status", {}).get("mode") != "full":
        raise ValueError("Sample candidates are not supported")
    summary_bytes = _read(root, "assets/pitcher_tunneling_summary.json")
    if sha256(summary_bytes).hexdigest() != manifest["leaderboards"]["summary_sha256"]:
        raise ValueError("Summary hash mismatch")
    summary = json.loads(summary_bytes)
    if (summary.get("schema"), summary.get("scope")) != (SCHEMA, "FULL"):
        raise ValueError("Full canonical summary required")
    files = {(str(r["season"]), str(r["pitcher"])): r for r in manifest["files"]}
    if len(files) != len(manifest["files"]):
        raise ValueError("Duplicate pitcher-season")
    if set(summary["seasons"]) != {"2025", "2026"}:
        raise ValueError("Unsupported summary seasons")
    return manifest, summary, files


def _candidate():
    if current_app.config.get("APP_ENV") != "development":
        return None
    configured = current_app.config.get("TUNNELING_SITE_DIR")
    expected = current_app.config.get("TUNNELING_MANIFEST_SHA256", "")
    if not configured or not re.fullmatch(r"[0-9a-f]{64}", expected):
        return None
    try:
        root = Path(configured).resolve(strict=True)
        manifest, summary, files = _load(root, expected)
        return root, manifest, summary, files
    except (OSError, ValueError, KeyError, TypeError):
        current_app.logger.warning("Pitch tunneling candidate unavailable or invalid")
        return None


def _league_medians(rows, policy):
    """Neutral, pitcher-weighted same-season reference, not an effectiveness rank."""
    reference_min = policy.get("min_reference_pairs", 100)
    metric_min = policy.get("min_metric_pairs", 100)
    min_peers = policy.get("min_peers", 20)
    result = {}
    for key in ("plate_sep", "gain", "flight_delta"):
        values = []
        for row in rows.values():
            metrics = row.get("metrics", {})
            metric = metrics.get(key, {})
            value = metric.get("value")
            if (metrics.get("angle_150", {}).get("n", 0) >= reference_min
                    and metric.get("n", 0) >= metric_min
                    and isinstance(value, (int, float)) and math.isfinite(value)):
                values.append(value)
        result[key] = {"value": median(values) if len(values) >= min_peers else None,
                       "peer_n": len(values)}
    return result


@tunneling_blueprint.get("/api/v1/pitchers/<int:pitcher_id>/tunneling")
def pitcher_tunneling(pitcher_id):
    season = request.args.get("season", "all")
    if season not in ("all", "2025", "2026"):
        return jsonify(status="unavailable", message="Tunneling coverage is 2025–2026."), 200
    candidate = _candidate()
    if candidate is None:
        return jsonify(status="unavailable", message="Tunneling release is not configured."), 200
    _, manifest, summary, files = candidate
    pid = str(pitcher_id)
    years = ["2025", "2026"] if season == "all" else [season]
    rows = {y: summary["seasons"][y][pid] for y in years if pid in summary["seasons"][y]}
    replay = [y for y in years if (y, pid) in files and files[y, pid]["replay_eligible"] > 0]
    if not rows and not replay:
        return jsonify(status="unavailable", message="No tunneling data for this pitcher and season."), 200
    return jsonify(status="ok", scope="full_season", seasons=rows, replay_seasons=replay,
                   embed_url=url_for("tunneling.asset", relative="index.html"),
                   policy=summary["policy"], source_audit_sha256=manifest["source_audit_sha256"],
                   league_medians={y: _league_medians(summary["seasons"][y], summary["policy"]) for y in rows})


THEME = """<style>
body{background:#fff;color:#17202a}
main{padding:4px}
.panel,.viewerBar{background:#f7f8fa;border-color:#dce1e6}
h1,h2,h3,.sidebarTitle,.advancedGrid h3{color:#0b2438}
label,p,.muted,.tag,th,details,summary,.timelineDetails summary,.advanced summary{color:#66727e}
select,button,input[type=file]{background:#fff;color:#17202a;border-color:#c9d0d7}
button:hover{background:#eef1f4}
button.primary{background:#0b6877;color:white;border-color:#0b6877}
td,th{border-color:#dce1e6}th{background:#f7f8fa}
.timeReadout{color:#0b6877}a{color:#0b6877}
#stage{background:#101820;border-color:#c9d0d7}
#status,#playStatus{color:#66727e}
/* Dashboard-only: retain DOM hooks for the shared visualizer engine. */
#perceptualPanel,#researchLink,header h1 small{display:none!important}
header{margin-bottom:4px}
.workspace,.sidebar{gap:5px}
.workspaceLayout{gap:8px}
#stage:not(:fullscreen) canvas{aspect-ratio:2.85/1}
.grid>section{padding:7px;align-self:stretch;min-height:0}
#pitches{max-height:88px;overflow-y:auto}
.grid .scroll{max-height:100px;overflow:auto}
.grid .pitch{padding:3px 1px}
.grid td,.grid th{padding:3px 5px}
.replayPanel{padding:5px 8px}
.transport{gap:5px}
.transport button{padding:4px 7px;min-height:26px}
#scrub{margin-top:3px}
.timelineDetails{margin-top:3px}
.advanced{padding:6px 9px}
@media(max-width:850px){#stage:not(:fullscreen) canvas{aspect-ratio:2.2/1}}
</style>"""


@tunneling_blueprint.get("/pitch-tunneling/<path:relative>")
def asset(relative):
    candidate = _candidate()
    if candidate is None:
        abort(404)
    root, _, _, files = candidate
    fixed = {"index.html", "static_api.js", "assets/manifest.json", "assets/batter_names.json"}
    match = SHARD.fullmatch(relative)
    if relative not in fixed and not (match and tuple(match.groups()) in files):
        abort(404)
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        abort(404)
    if relative == "index.html":
        from flask import Response
        html = path.read_text(encoding="utf-8")
        response = Response(html.replace("</head>", THEME + "</head>", 1), mimetype="text/html")
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
    else:
        response = send_file(path, mimetype="application/gzip" if match else None)
    response.headers["Cache-Control"] = "no-store"
    return response
