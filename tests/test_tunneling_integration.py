"""Contract tests for the local-only canonical tunneling adapter."""

import hashlib
import json

import pytest
from flask import Flask

from app.blueprints.tunneling import (
    VALIDATED_SANITIZED_RELEASE,
    _league_medians,
    _load,
    _verified_filtered_engine,
    tunneling_blueprint,
)


@pytest.fixture
def candidate(tmp_path):
    root = tmp_path / "candidate"
    assets = root / "assets"
    assets.mkdir(parents=True)
    summary = {
        "schema": "tunneling-export-1",
        "scope": "FULL",
        "policy": {"min_metric_pairs": 100, "min_peers": 20},
        "seasons": {
            "2025": {
                "123": {
                    "pairs": 130,
                    "coverage_150": 120 / 130,
                    "metrics": {
                        "angle_150": {"n": 120, "value": 2.5, "percentile": 77, "peer_n": 688}
                    },
                }
            },
            "2026": {},
        },
    }
    body = json.dumps(summary).encode()
    (assets / "pitcher_tunneling_summary.json").write_bytes(body)
    manifest = {
        "schema": "tunneling-export-1",
        "status": "PASS",
        "coverage": "all",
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
    app.config.update(
        TESTING=True,
        APP_ENV="development",
        TUNNELING_SITE_DIR=str(root),
        TUNNELING_MANIFEST_SHA256=hashlib.sha256(raw).hexdigest(),
    )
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
    assert (
        client.get("/api/v1/pitchers/123/tunneling?season=2027").get_json()["status"]
        == "unavailable"
    )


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
    for path in (
        "private.txt",
        "assets/pitcher_tunneling_summary.json",
        "assets/pitches/2025/456.json.gz",
        "../README.md",
    ):
        assert client.get("/pitch-tunneling/" + path).status_code == 404


def test_neutral_league_medians_are_pitcher_weighted_and_metric_qualified():
    policy = {"min_reference_pairs": 100, "min_metric_pairs": 100, "min_peers": 20}
    rows = {}
    for i in range(20):
        rows[str(i)] = {
            "metrics": {
                "angle_150": {"n": 100},
                "plate_sep": {"n": 100 + i * 100, "value": 10 + i},
                "gain": {"n": 99 if i == 0 else 100, "value": i},
                "flight_delta": {"n": 100, "value": 30 + 2 * i},
            }
        }
    rows["below_threshold"] = {
        "metrics": {
            "angle_150": {"n": 99},
            "plate_sep": {"n": 1000, "value": 1000},
            "flight_delta": {"n": 1000, "value": 1000},
        }
    }
    rows["nonfinite"] = {
        "metrics": {"angle_150": {"n": 100}, "plate_sep": {"n": 100, "value": float("nan")}}
    }
    ref = _league_medians(rows, policy)
    assert ref["plate_sep"] == {"value": 19.5, "peer_n": 20}
    assert ref["gain"] == {"value": None, "peer_n": 19}
    assert ref["flight_delta"] == {"value": 49.0, "peer_n": 20}


def test_sanitized_phase8b_engine_provenance_is_bound_to_exact_release():
    from copy import deepcopy

    expected = VALIDATED_SANITIZED_RELEASE
    manifest = {
        "leaderboards": {"summary_sha256": expected["summary_sha256"]},
        "source_audit_sha256": expected["source_audit_sha256"],
    }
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
    with_provenance = dict(
        summary,
        source_feature_provenance={
            "feature_code_sha256": expected["feature_code_sha256"],
            "source_audit_sha256": expected["source_audit_sha256"],
        },
    )
    assert _verified_filtered_engine(manifest, with_provenance, digest)
    with_provenance["source_feature_provenance"]["feature_code_sha256"] = "0" * 64
    assert not _verified_filtered_engine(manifest, with_provenance, digest)


def test_embedded_camera_defaults_are_compact_and_only_change_fov():
    from app.blueprints.tunneling import compact_camera

    source = (
        "catcher:{eye:[0,-11.6,4.15],target:[0,18.8,1.35],fov:24},"
        "pitcher:{eye:[0,66.2,7.0],target:[0,3.4,2.35],fov:21}"
    )
    assert compact_camera(source) == source.replace("fov:24", "fov:22").replace("fov:21", "fov:20")
    assert compact_camera("unrecognized camera preset") == "unrecognized camera preset"


def test_public_rehearsal_limits_api_and_direct_shard_access(candidate, monkeypatch):
    from app.blueprints import tunneling

    app, root = candidate
    path = root / "assets/manifest.json"
    manifest = json.loads(path.read_bytes())
    manifest["files"][0]["rows"] = 200
    manifest["files"][1]["rows"] = 1
    manifest["files"].append({"season": 2026, "pitcher": 456, "rows": 2, "replay_eligible": 1})
    raw = json.dumps(manifest).encode()
    path.write_bytes(raw)
    p2026 = root / "assets/pitches/2026"
    p2026.mkdir()
    (p2026 / "123.json.gz").write_bytes(b"allowed fixture")
    (p2026 / "456.json.gz").write_bytes(b"excluded fixture")
    app.config.update(
        TUNNELING_REHEARSAL_SCOPE="public100",
        TUNNELING_MANIFEST_SHA256=hashlib.sha256(raw).hexdigest(),
    )
    monkeypatch.setattr(tunneling, "public_cohort", lambda: ({"123": 1}, "fixture"))
    client = app.test_client()
    result = client.get("/api/v1/pitchers/123/tunneling?season=all").get_json()
    assert result["status"] == "ok" and result["replay_seasons"] == ["2026"]
    assert result["seasons"] == {}
    for url in (
        "/api/v1/pitchers/123/tunneling?season=2025",
        "/api/v1/pitchers/456/tunneling?season=2026",
    ):
        assert client.get(url).get_json()["status"] == "unavailable"
    view = client.get("/pitch-tunneling/assets/manifest.json").get_json()
    assert view["coverage"] == "public100-rehearsal"
    assert [(x["season"], x["pitcher"]) for x in view["files"]] == [(2026, 123)]
    assert "leaderboards" not in view
    allowed = client.get("/pitch-tunneling/assets/pitches/2026/123.json.gz")
    assert allowed.status_code == 200 and allowed.data == b"allowed fixture"
    for url in (
        "/pitch-tunneling/assets/pitches/2025/123.json.gz",
        "/pitch-tunneling/assets/pitches/2026/456.json.gz",
    ):
        assert client.get(url).status_code == 404
    app.config["APP_ENV"] = "production"
    assert client.get("/pitch-tunneling/assets/manifest.json").status_code == 404
    assert client.get("/api/v1/pitchers/123/tunneling").get_json()["status"] == "unavailable"


def test_public_rehearsal_preserves_reference_and_rejects_missing_rows():
    from app.services.tunneling_release_scope import restrict_candidate

    manifest = {
        "index_status": {"mode": "full"},
        "leaderboards": {"summary_sha256": "original"},
        "files": [],
    }
    files = {
        ("2025", "123"): {"rows": 200, "season": 2025, "pitcher": 123},
        ("2026", "123"): {"rows": 300, "season": 2026, "pitcher": 123},
        ("2026", "456"): {"rows": 400, "season": 2026, "pitcher": 456},
    }
    view, selected = restrict_candidate(manifest, files, {"123": 300})
    assert set(selected) == {("2026", "123")}
    assert view["index_status"]["seasons"] == [{"season": 2026, "rows": 300}]
    assert manifest["leaderboards"]["summary_sha256"] == "original"
    assert manifest["index_status"]["mode"] == "full"
    with pytest.raises(ValueError, match="coverage mismatch"):
        restrict_candidate(manifest, files, {"123": 301})
    with pytest.raises(ValueError, match="coverage mismatch"):
        restrict_candidate(manifest, files, {"999": 300})


def test_verified_scoped_text_matches_full_runtime_newline_handling(candidate, monkeypatch):
    from types import SimpleNamespace

    from app.blueprints import tunneling

    app, root = candidate
    # Preserve the original bytes; compare actual route outputs, not just
    # normalized output from the audit. Include bare CR and CRLF.
    html = b"<html>\r\n<head></head>\r<body>Replay\r\nl.append(c,dot,tx);return l</body></html>\r\n"
    js = (
        b"const StaticPitchAPI=(()=>{\r\n async function api(path,q={}){"
        b"let rows=[]; rows=rows.flat().sort(keycmp);\rlet lookup=await names();"
        b"return rows;}\r\n})();"
    )
    (root / "index.html").write_bytes(html)
    (root / "static_api.js").write_bytes(js)
    client = app.test_client()
    routes = ("index.html", "index.html?scope=filtered", "static_api.js")
    original = {}
    for route in routes:
        response = client.get("/pitch-tunneling/" + route)
        assert response.status_code == 200
        original[route] = response.data
    package = SimpleNamespace(asset=lambda relative: (root / relative).read_bytes())
    monkeypatch.setattr(tunneling, "_scoped_package", lambda: package)
    monkeypatch.setattr(tunneling, "_candidate", lambda: (root, {}, {"scope": tunneling.SCOPE}, {}))
    for route in routes:
        response = client.get("/pitch-tunneling/" + route)
        assert response.status_code == 200
        assert response.data == original[route]
    assert (root / "index.html").read_bytes() == html
    assert (root / "static_api.js").read_bytes() == js


@pytest.mark.parametrize("nested_status,expected_http", [(None, 200), ("PASS", 200), ("FAIL", 503)])
def test_scoped_manifest_preserves_browser_startup_status(
    candidate, monkeypatch, nested_status, expected_http
):
    from types import SimpleNamespace

    from app.blueprints import tunneling

    app, root = candidate
    manifest = {
        "schema": "tunneling-export-1",
        "status": "PASS",
        "coverage": tunneling.SCOPE,
        "files": [],
        "index_status": {"mode": tunneling.SCOPE, "seasons": [{"season": 2026, "rows": 259110}]},
    }
    if nested_status is not None:
        manifest["index_status"]["status"] = nested_status
    raw = json.dumps(manifest).encode()
    path = root / "assets/manifest.json"
    path.write_bytes(raw)
    monkeypatch.setattr(
        tunneling,
        "_scoped_package",
        lambda: SimpleNamespace(asset=lambda rel: (root / rel).read_bytes()),
    )
    monkeypatch.setattr(
        tunneling, "_candidate", lambda: (root, manifest, {"scope": tunneling.SCOPE}, {})
    )
    response = app.test_client().get("/pitch-tunneling/assets/manifest.json")
    assert response.status_code == expected_http
    if expected_http == 200:
        # StaticPitchAPI.api('status') returns this object; startExplorer
        # requires status PASS before enumerating pitchers or loading replay.
        view = response.get_json()
        assert view["index_status"] == {
            "status": "PASS",
            "mode": tunneling.SCOPE,
            "seasons": [{"season": 2026, "rows": 259110}],
        }
        assert view["files"] == manifest["files"]
    assert path.read_bytes() == raw


def test_scoped_package_accepts_only_verified_cohort_line_ending_alias():
    from app.services.tunneling_release_scope import COHORT_PATH
    from app.services.tunneling_scoped_package import (
        COHORT_CRLF_SHA,
        COHORT_LF_SHA,
        cohort_digest_matches,
    )

    raw = COHORT_PATH.read_bytes().replace(b"\r\n", b"\n")
    lf = hashlib.sha256(raw).hexdigest()
    crlf = hashlib.sha256(raw.replace(b"\n", b"\r\n")).hexdigest()
    assert lf == COHORT_LF_SHA
    assert crlf == COHORT_CRLF_SHA
    assert cohort_digest_matches(crlf, crlf)
    assert cohort_digest_matches(lf, crlf)
    altered = hashlib.sha256(raw + b" ").hexdigest()
    assert not cohort_digest_matches(altered, crlf)
    assert not cohort_digest_matches(lf, "0" * 64)
    assert not cohort_digest_matches(crlf, lf)
