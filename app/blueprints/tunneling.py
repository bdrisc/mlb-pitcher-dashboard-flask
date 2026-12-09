"""Read-only local adapter for the canonical Pitch Tunneling Lab static candidate.

Production defaults off; explicit activation accepts only the pinned scoped package.
No pitch geometry or percentile calculations are duplicated here.
"""

import json
import math
import re
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from statistics import median

from flask import Blueprint, Response, abort, current_app, jsonify, request, send_file, url_for

from app.services.filters import FilterValidationError, parse_pitch_filters
from app.services.tunneling_filter_index import indexed_season
from app.services.tunneling_release_scope import public_cohort, restrict_candidate
from app.services.tunneling_scope import FEATURE_SHA256, filtered_season
from app.services.tunneling_scoped_package import AUDIT_SHA, SCOPE, load_package

tunneling_blueprint = Blueprint("tunneling", __name__)
SCHEMA = "tunneling-export-1"
METRICS = (
    "xz_distance",
    "angle_150",
    "angle_distance",
    "mean_150",
    "plate_sep",
    "gain",
    "flight_delta",
    "peak_150",
    "rate_150",
)
SHARD = re.compile(r"assets/pitches/(2025|2026)/([0-9]+)\.json\.gz")

# Phase 8B deliberately strips private filesystem provenance from its static
# summary. Bind this exact sanitized release back to the independently verified
# Phase 7 research inputs; do not accept arbitrary summaries with missing provenance.
# The classification-aligned revision passed independent acceptance: 951 exact
# label changes, 1,244 pair label changes, identical pitcher summaries, and
# 1,424,023 natural-key matches with zero differences in seven audited fields.
VALIDATED_SANITIZED_RELEASE = {
    "manifest_sha256": "30ae7dd66778ecf12e877f0347622d238bf2d4b13dce24ace775e9b56eac73d8",
    "summary_sha256": "c5e60b15f050cbf9e816676e07cd13c9344c49314f4dffe16b3019f2faf391a7",
    "source_report_sha256": "db81b19b3584ebca68a3c30010016e49e3f7b45fd1dbaba7f052fa3c37d4fdf8",
    "source_leaderboards_sha256": "320734dbdd5dec8cb88c2e755fc75c28374e7e6985e3805161ab4f1"
    "04446bc04",
    "source_audit_sha256": "18b05dff5b8c7e87d839aeda18e15e21421ff1e2ab68f4994144658ca1dc1db7",
    "feature_code_sha256": FEATURE_SHA256,
}


def _verified_filtered_engine(manifest, summary, manifest_digest):
    provenance = summary.get("source_feature_provenance")
    if provenance is not None:
        return provenance.get("feature_code_sha256") == FEATURE_SHA256 and provenance.get(
            "source_audit_sha256"
        ) == manifest.get("source_audit_sha256")
    expected = VALIDATED_SANITIZED_RELEASE
    return (
        manifest_digest == expected["manifest_sha256"]
        and manifest.get("leaderboards", {}).get("summary_sha256") == expected["summary_sha256"]
        and summary.get("source_report_sha256") == expected["source_report_sha256"]
        and summary.get("source_leaderboards_sha256") == expected["source_leaderboards_sha256"]
        and manifest.get("source_audit_sha256") == expected["source_audit_sha256"]
        and expected["feature_code_sha256"] == FEATURE_SHA256
    )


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
    if (manifest.get("schema"), manifest.get("status"), manifest.get("coverage")) != (
        SCHEMA,
        "PASS",
        "all",
    ):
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


def _scoped_package():
    # Ambiguous or mixed full/scoped configuration must fail closed.
    config = current_app.config
    local = config.get("APP_ENV") == "development"
    public = (
        config.get("APP_ENV") == "production"
        and config.get("TUNNELING_PUBLIC_ENABLED") is True
        and config.get("BEHIND_PROXY") is True
    )
    if (
        not (local or public)
        or config.get("TUNNELING_REHEARSAL_SCOPE") != "public100"
        or config.get("TUNNELING_SITE_DIR")
        or config.get("TUNNELING_FILTER_INDEX_DIR")
    ):
        raise ValueError("Invalid scoped package configuration")
    return load_package(config["TUNNELING_PACKAGE_DIR"], config.get("TUNNELING_PACKAGE_SHA256", ""))


def _candidate():
    if current_app.config.get("TUNNELING_PACKAGE_DIR"):
        try:
            package = _scoped_package()
            return (
                package.root / "replay",
                {**package.manifest, "source_audit_sha256": AUDIT_SHA},
                package.summary,
                package.files,
            )
        except (OSError, ValueError, KeyError, TypeError):
            current_app.logger.warning("Scoped tunneling package unavailable or invalid")
            return None
    # No full-root fallback in production, even when activation is enabled.
    if current_app.config.get("APP_ENV") != "development":
        return None
    configured = current_app.config.get("TUNNELING_SITE_DIR")
    expected = current_app.config.get("TUNNELING_MANIFEST_SHA256", "")
    if not configured or not re.fullmatch(r"[0-9a-f]{64}", expected):
        return None
    try:
        root = Path(configured).resolve(strict=True)
        manifest, summary, files = _load(root, expected)
        scope = current_app.config.get("TUNNELING_REHEARSAL_SCOPE", "all")
        if scope == "public100":
            counts, _ = public_cohort()
            _, files = restrict_candidate(manifest, files, counts)
        elif scope != "all":
            raise ValueError("Unknown rehearsal scope")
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
            if (
                metrics.get("angle_150", {}).get("n", 0) >= reference_min
                and metric.get("n", 0) >= metric_min
                and isinstance(value, (int, float))
                and math.isfinite(value)
            ):
                values.append(value)
        result[key] = {
            "value": median(values) if len(values) >= min_peers else None,
            "peer_n": len(values),
        }
    return result


@tunneling_blueprint.get("/api/v1/pitchers/<int:pitcher_id>/tunneling")
def pitcher_tunneling(pitcher_id):
    season = request.args.get("season", "all")
    if season not in ("all", "2025", "2026"):
        return jsonify(status="unavailable", message="Tunneling coverage is 2025–2026."), 200
    args = request.args.copy()
    if season == "all":
        args.pop("season", None)
    try:
        filters = parse_pitch_filters(args, forbidden=frozenset({"pitcher"}))
    except FilterValidationError as exc:
        return jsonify(
            status="unavailable", message="Invalid tunneling filters.", details=exc.errors
        ), 400
    filtered = any(k != "season" for k in filters.to_dict())
    candidate = _candidate()
    if candidate is None:
        return jsonify(status="unavailable", message="Tunneling release is not configured."), 200
    root, manifest, summary, files = candidate
    pid = str(pitcher_id)
    years = ["2025", "2026"] if season == "all" else [season]
    rows = {
        y: summary["seasons"][y][pid]
        for y in years
        if (y, pid) in files and pid in summary["seasons"][y]
    }
    replay = [y for y in years if (y, pid) in files and files[y, pid]["replay_eligible"] > 0]
    if not rows and not replay:
        return jsonify(
            status="unavailable", message="No tunneling data for this pitcher and season."
        ), 200
    scoped = summary.get("scope") == SCOPE
    if filtered:
        if not scoped and not _verified_filtered_engine(
            manifest, summary, current_app.config.get("TUNNELING_MANIFEST_SHA256")
        ):
            return jsonify(
                status="unavailable", message="Filtered engine version does not match this release."
            ), 200
        result, selected_years, scope = {}, [], {"current": [], "previous": {}}
        try:
            for y in years:
                file = files.get((y, pid))
                if file is None:
                    continue
                index_root = current_app.config.get("TUNNELING_FILTER_INDEX_DIR")
                if scoped:
                    row, identities = _scoped_package().filtered(y, pid, filters)
                elif index_root:
                    # Never silently fall back to expensive geometry if an index
                    # is configured but invalid. Fail closed.
                    row, identities = indexed_season(
                        index_root,
                        current_app.config["TUNNELING_MANIFEST_SHA256"],
                        manifest["leaderboards"]["summary_sha256"],
                        y,
                        pid,
                        file,
                        filters,
                        rows.get(y),
                    )
                else:
                    row, identities = filtered_season(
                        root,
                        y,
                        pid,
                        file["gzip_sha256"],
                        file["rows"],
                        filters,
                        json.dumps(rows.get(y), sort_keys=True),
                    )
                result[y] = row
                scope["current"].extend(identities["current"])
                scope["previous"].update(identities["previous"])
                if identities["current"] and file["replay_eligible"] > 0:
                    selected_years.append(y)
        except (ValueError, OSError, KeyError, TypeError, AssertionError, OverflowError):
            current_app.logger.exception("Filtered tunneling parity or source validation failed")
            return jsonify(
                status="unavailable", message="Filtered tunneling could not be validated."
            ), 200
        return jsonify(
            status="ok",
            scope="filtered",
            seasons=result,
            season_reference=rows,
            replay_seasons=selected_years,
            replay_scope=scope,
            embed_url=url_for("tunneling.asset", relative="index.html"),
            policy=summary["policy"],
            source_audit_sha256=manifest["source_audit_sha256"],
        )
    return jsonify(
        status="ok",
        scope="full_season",
        seasons=rows,
        replay_seasons=replay,
        embed_url=url_for("tunneling.asset", relative="index.html"),
        policy=summary["policy"],
        source_audit_sha256=manifest["source_audit_sha256"],
        league_medians={
            y: (
                summary["league_medians"][y]
                if scoped
                else _league_medians(summary["seasons"][y], summary["policy"])
            )
            for y in rows
        },
    )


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
.metricDetails{display:none!important}
header{margin-bottom:4px}
.workspace,.sidebar{gap:5px}
.workspaceLayout{gap:8px}
#stage:not(:fullscreen){width:86%;max-width:1000px;margin-inline:auto}
#stage:not(:fullscreen) canvas{aspect-ratio:2.5/1}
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
@media(max-width:850px){#stage:not(:fullscreen){width:100%;max-width:none}#stage:not(:fullscreen) canvas{aspect-ratio:2.2/1}}
</style>"""  # noqa: E501 -- preserve exact embedded browser source


# The dashboard adapter restricts the static transport by verified current-pitch
# keys, never by dropping rows before the canonical sequence calculation.
# The standalone source and the on-disk candidate stay unchanged.
SCOPE_JS = """
 const dashboardParams = new URLSearchParams(location.search);
 let dashboardScopePromise;
 function dashboardScope(){
  if(dashboardParams.get('scope')!=='filtered')return Promise.resolve(null);
  if(!dashboardScopePromise){
   const p=dashboardParams.get('pitcher');
   if(!/^\\d+$/.test(p||''))return Promise.reject(Error('Invalid pitcher scope'));
   const q=new URLSearchParams(dashboardParams);
   for(const k of ['pitcher','embed','scope'])q.delete(k);
   const u=new URL('../api/v1/pitchers/'+p+'/tunneling',root);u.search=q.toString();
   dashboardScopePromise=fetch(u).then(async r=>{
    if(!r.ok)throw Error('Dashboard scope request failed');
    const d=await r.json();
    if(d.status!=='ok'||d.scope!=='filtered'||!d.replay_scope)throw Error('Unvalidated dashboard scope');
    return {current:new Set(d.replay_scope.current),previous:d.replay_scope.previous};
   }).catch(e=>{dashboardScopePromise=null;throw e});
  }
  return dashboardScopePromise;
 }
 const scopeKey=r=>[r.game_pk,r.at_bat_number,r.pitch_number].map(Number).join(':');
 async function scopeRows(rows,path,q){
  const scope=await dashboardScope();
  if(!scope)return rows;
  if(path!=='pitches')return rows.filter(r=>scope.current.has(scopeKey(r)));
  const keep=new Set(), current=new Set();
  for(const r of rows){
   const k=scopeKey(r);
   if(scope.current.has(k)&&String(r.game_pk)===String(q.game)&&String(r.at_bat_number)===String(q.pa)&&String(ident(r.batter))===String(q.batter)&&matches(r,q)){
    keep.add(k);current.add(k);
    if(scope.previous[k])keep.add(scope.previous[k]);
   }
  }
  return rows.filter(r=>keep.has(scopeKey(r))).map(r=>({...r,dashboard_context:!current.has(scopeKey(r))}));
 }
"""  # noqa: E501 -- preserve exact embedded browser source
SCOPE_MARKER = "let lookup=await names()"
ROW_MARKER = ".flat().sort(keycmp);"


def scoped_transport(source):
    # Pin the expected adapter structure; never silently serve an unscoped
    # visualizer if a later canonical release changes these hooks.
    if source.count(SCOPE_MARKER) != 1 or source.count(ROW_MARKER) != 1:
        raise ValueError("Unsupported static transport structure")
    anchor = " async function api(path,q={})"
    if source.count(anchor) != 1:
        raise ValueError("Unsupported static transport API")
    return source.replace(anchor, SCOPE_JS + anchor, 1).replace(
        ROW_MARKER, ROW_MARKER + "rows=await scopeRows(rows,path,q);", 1
    )


def compact_camera(html):
    """Adjust the embedded camera defaults without modifying pitch geometry."""
    for old, new in (
        (
            "catcher:{eye:[0,-11.6,4.15],target:[0,18.8,1.35],fov:24}",
            "catcher:{eye:[0,-11.6,4.15],target:[0,18.8,1.35],fov:22}",
        ),
        (
            "pitcher:{eye:[0,66.2,7.0],target:[0,3.4,2.35],fov:21}",
            "pitcher:{eye:[0,66.2,7.0],target:[0,3.4,2.35],fov:20}",
        ),
    ):
        if html.count(old) == 1:
            html = html.replace(old, new, 1)
    return html


def _asset_text(raw):
    """Match Path.read_text universal newlines AFTER checking original bytes."""
    return raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")


@tunneling_blueprint.get("/pitch-tunneling/<path:relative>")
def asset(relative):
    candidate = _candidate()
    if candidate is None:
        abort(404)
    root, manifest, summary, files = candidate
    scoped = summary.get("scope") == SCOPE
    fixed = {"index.html", "static_api.js", "assets/manifest.json", "assets/batter_names.json"}
    match = SHARD.fullmatch(relative)
    if relative not in fixed and not (match and tuple(match.groups()) in files):
        abort(404)
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        abort(404)
    raw = None
    if scoped:
        try:
            raw = _scoped_package().asset(relative)
        except (ValueError, OSError, KeyError, TypeError):
            abort(503)
    if scoped and relative == "assets/manifest.json":
        # The pinned 8F.5 package predates the nested browser startup status.
        # Only project PASS after the package and raw manifest have been verified.
        view = json.loads(raw)
        index_status = view.get("index_status", {})
        if (
            view.get("status") != "PASS"
            or index_status.get("mode") != SCOPE
            or index_status.get("seasons") != [{"season": 2026, "rows": 259110}]
            or index_status.get("status", "PASS") != "PASS"
        ):
            abort(503)
        response = jsonify({**view, "index_status": {**index_status, "status": "PASS"}})
    elif scoped and relative not in ("index.html", "static_api.js"):
        response = Response(raw, mimetype="application/gzip" if match else "application/json")
    elif (
        relative == "assets/manifest.json"
        and current_app.config.get("TUNNELING_REHEARSAL_SCOPE") == "public100"
    ):
        counts, _ = public_cohort()
        view, _ = restrict_candidate(manifest, files, counts)
        response = jsonify(view)
    elif relative == "index.html":
        html = compact_camera(_asset_text(raw) if scoped else path.read_text(encoding="utf-8"))
        if request.args.get("scope") == "filtered":
            marker = "l.append(c,dot,tx);return l"
            if html.count(marker) != 1:
                abort(503)
            html = html.replace(
                marker,
                "if(p.raw?.dashboard_context&&!$('blind').checked)tx.textContent+=' · prior pitch';"
                + marker,
                1,
            )
        response = Response(html.replace("</head>", THEME + "</head>", 1), mimetype="text/html")
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
    elif relative == "static_api.js":
        try:
            response = Response(
                scoped_transport(_asset_text(raw) if scoped else path.read_text(encoding="utf-8")),
                mimetype="application/javascript",
            )
        except ValueError:
            abort(503)
    else:
        response = send_file(path, mimetype="application/gzip" if match else None)
    response.headers["Cache-Control"] = "no-store"
    return response
