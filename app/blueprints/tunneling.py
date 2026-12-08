"""Read-only local adapter for the canonical Pitch Tunneling Lab static candidate.

Production remains disabled until a separately reviewed public release exists.
No pitch geometry or percentile calculations are duplicated here.
"""
from functools import lru_cache
from hashlib import sha256
import json
import re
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
                   policy=summary["policy"], source_audit_sha256=manifest["source_audit_sha256"])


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
#perceptualPanel,#researchLink{display:none!important}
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
