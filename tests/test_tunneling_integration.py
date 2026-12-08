"""Contract tests for the local-only canonical tunneling adapter."""
import hashlib
import json

import pytest
from flask import Flask

from app.blueprints.tunneling import tunneling_blueprint, _load, _league_medians, _verified_filtered_engine, VALIDATED_SANITIZED_RELEASE


@pytest.fixture
def candidate(tmp_path):
    root = tmp_path / "candidate"
    assets = root / "assets"
    assets.mkdir(parents=True)
    summary = {
        "schema": "tunneling-export-1", "scope": "FULL",
        "policy": {"min_metric_pairs": 100, "min_peers": 20},
        "seasons": {"2025": {"123": {
            "pairs": 130, "coverage_150": 120 / 130,
            "metrics": {"angle_150": {"n": 120, "value": 2.5,
                                      "percentile": 77, "peer_n": 688}}
        }}, "2026": {}}
    }
    body = json.dumps(summary).encode()
    (assets / "pitcher_tunneling_summary.json").write_bytes(body)
    manifest = {
        "schema": "tunneling-export-1", "status": "PASS", "coverage": "all",
        "index_status": {"mode": "full"},
        "source_audit_sha256": "a" * 64,
        "leaderboards": {"summary_sha256": hashlib.sha256(body).hexdigest()},
        "files": [
            {"season": 2025, "pitcher": 123, "replay_eligible": 200},
            {"season": 2026, "pitcher": 123, "replay_eligible": 1},
        ],
    }
    raw = json.dumps(manifest).encode()
    (assets / "manifest.json").write_bytes(raw)
    (root / "index.html").write_text("<html><head></head><body>Replay</body></html>")
    (root / "private.txt").write_text("not a replay asset")
    (assets / "pitches" / "2025").mkdir(parents=True)
    (assets / "pitches" / "2025" / "123.json.gz").write_bytes(b"fixture")
    app = Flask(__name__)
    app.config.update(TESTING=True, APP_ENV="development",
                      TUNNELING_SITE_DIR=str(root),
                      TUNNELING_MANIFEST_SHA256=hashlib.sha256(raw).hexdigest())
    app.register_blueprint(tunneling_blueprint)
    _load.cache_clear()
    yield app, root
    _load.cache_clear()


def test_exact_summary_and_season_scope(candidate):
    app, _ = candidate
    client = app.test_client()
    data = client.get("/api/v1/pitchers/123/tunneling?season=all").get_json()
    assert data["scope"] == "full_season"
    assert data["seasons"]["2025"]["metrics"]["angle_150"]["percentile"] == 77
    assert data["replay_seasons"] == ["2025", "2026"]
    assert "2026" not in data["seasons"]
    data = client.get("/api/v1/pitchers/123/tunneling?season=2026").get_json()
    assert data["status"] == "ok" and data["seasons"] == {}
    assert data["replay_seasons"] == ["2026"]
    assert client.get("/api/v1/pitchers/456/tunneling").get_json()["status"] == "unavailable"
    assert client.get("/api/v1/pitchers/123/tunneling?season=2027").get_json()["status"] == "unavailable"


def test_production_disabled_even_with_candidate(candidate):
    app, _ = candidate
    app.config["APP_ENV"] = "production"
    client = app.test_client()
    assert client.get("/api/v1/pitchers/123/tunneling").get_json()["status"] == "unavailable"
    assert client.get("/pitch-tunneling/index.html").status_code == 404


def test_hash_mismatch_fails_closed(candidate):
    app, root = candidate
    client = app.test_client()
    (root / "assets" / "pitcher_tunneling_summary.json").write_text("{}")
    assert client.get("/api/v1/pitchers/123/tunneling").get_json()["status"] == "unavailable"
    assert client.get("/pitch-tunneling/assets/manifest.json").status_code == 404
    app.config["TUNNELING_MANIFEST_SHA256"] = "0" * 64
    assert client.get("/pitch-tunneling/index.html").status_code == 404


def test_only_expected_assets_and_same_origin_frame(candidate):
    app, _ = candidate
    client = app.test_client()
    frame = client.get("/pitch-tunneling/index.html")
    assert frame.status_code == 200
    assert frame.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert frame.headers["Content-Security-Policy"] == "frame-ancestors 'self'"
    assert b"#0b6877" in frame.data
    assert b"#perceptualPanel,#researchLink,header h1 small{display:none!important}" in frame.data
    shard = client.get("/pitch-tunneling/assets/pitches/2025/123.json.gz")
    assert shard.status_code == 200 and shard.data == b"fixture"
    assert shard.mimetype == "application/gzip"
    assert not shard.headers.get("Content-Encoding")
    for path in ("private.txt", "assets/pitcher_tunneling_summary.json",
                 "assets/pitches/2025/456.json.gz", "../README.md"):
        assert client.get("/pitch-tunneling/" + path).status_code == 404


def test_neutral_league_medians_are_pitcher_weighted_and_metric_qualified():
    policy = {"min_reference_pairs": 100, "min_metric_pairs": 100, "min_peers": 20}
    rows = {}
    for i in range(20):
        rows[str(i)] = {"metrics": {
            "angle_150": {"n": 100},
            "plate_sep": {"n": 100 + i * 100, "value": 10 + i},
            "gain": {"n": 99 if i == 0 else 100, "value": i},
            "flight_delta": {"n": 100, "value": 30 + 2 * i},
        }}
    rows["below_threshold"] = {"metrics": {
        "angle_150": {"n": 99}, "plate_sep": {"n": 1000, "value": 1000},
        "flight_delta": {"n": 1000, "value": 1000},
    }}
    rows["nonfinite"] = {"metrics": {
        "angle_150": {"n": 100}, "plate_sep": {"n": 100, "value": float("nan")}
    }}
    ref = _league_medians(rows, policy)
    assert ref["plate_sep"] == {"value": 19.5, "peer_n": 20}
    assert ref["gain"] == {"value": None, "peer_n": 19}
    assert ref["flight_delta"] == {"value": 49.0, "peer_n": 20}


def test_sanitized_phase8b_engine_provenance_is_bound_to_exact_release():
    from copy import deepcopy
    expected = VALIDATED_SANITIZED_RELEASE
    manifest = {"leaderboards": {"summary_sha256": expected["summary_sha256"]},
                "source_audit_sha256": expected["source_audit_sha256"]}
    summary = {key: expected[key] for key in ("source_report_sha256", "source_leaderboards_sha256")}
    digest = expected["manifest_sha256"]
    assert _verified_filtered_engine(manifest, summary, digest)
    assert not _verified_filtered_engine(manifest, summary, "0" * 64)
    for key in summary:
        altered = dict(summary, **{key: "0" * 64})
        assert not _verified_filtered_engine(manifest, altered, digest)
    altered = deepcopy(manifest)
    altered["leaderboards"]["summary_sha256"] = "0" * 64
    assert not _verified_filtered_engine(altered, summary, digest)
    altered = dict(manifest, source_audit_sha256="0" * 64)
    assert not _verified_filtered_engine(altered, summary, digest)
    assert not _verified_filtered_engine(manifest, {}, digest)
    with_provenance = dict(summary, source_feature_provenance={
        "feature_code_sha256": expected["feature_code_sha256"],
        "source_audit_sha256": expected["source_audit_sha256"],
    })
    assert _verified_filtered_engine(manifest, with_provenance, digest)
    with_provenance["source_feature_provenance"]["feature_code_sha256"] = "0" * 64
    assert not _verified_filtered_engine(manifest, with_provenance, digest)


def test_embedded_camera_defaults_are_compact_and_only_change_fov():
    from app.blueprints.tunneling import compact_camera
    source = ("catcher:{eye:[0,-11.6,4.15],target:[0,18.8,1.35],fov:24},"
              "pitcher:{eye:[0,66.2,7.0],target:[0,3.4,2.35],fov:21}")
    assert compact_camera(source) == source.replace("fov:24", "fov:22").replace("fov:21", "fov:20")
    assert compact_camera("unrecognized camera preset") == "unrecognized camera preset"
