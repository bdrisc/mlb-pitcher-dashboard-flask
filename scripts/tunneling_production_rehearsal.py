"""Short production configuration rehearsal against the accepted local package.

No Docker rebuild, database reads/writes, network access or publication.
Uses the real Flask factory and its response header hooks.
"""

import argparse
import json
import sys
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app

PACKAGE_SHA = "191b9b908831d7636fbd60ce6817fe1fde295af7fb6df4d66f40960bebdc0a36"
HUB = "https://my-mlb-hub.onrender.com"
ORIGIN = "https://mlb-pitch-intelligence.onrender.com"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def client(package, **overrides):
    config = dict(
        TESTING=True,
        APP_ENV="production",
        BEHIND_PROXY=True,
        SECRET_KEY="local-production-rehearsal-only",
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_ENGINE_OPTIONS={},
        TUNNELING_PUBLIC_ENABLED=True,
        TUNNELING_REHEARSAL_SCOPE="public100",
        TUNNELING_PACKAGE_DIR=str(package),
        TUNNELING_PACKAGE_SHA256=PACKAGE_SHA,
        TUNNELING_SITE_DIR="",
        TUNNELING_FILTER_INDEX_DIR="",
        TUNNELING_MANIFEST_SHA256="",
        HUB_PUBLIC_FRAME_ORIGIN=HUB,
    )
    config.update(overrides)
    return create_app(config).test_client()


def get(c, path):
    return c.get(path, base_url=ORIGIN)


def run(package, report):
    json.loads((package / "quarantine_manifest.json").read_bytes())
    c = client(package)
    dev = client(package, APP_ENV="development", TUNNELING_PUBLIC_ENABLED=False)
    base = "/pitch-tunneling/"
    route = "/api/v1/pitchers/645261/tunneling?season=2026"
    count = 0
    for query in ("", "&batter_side=L", "&pitch_type=SI&count_group=two_strikes"):
        a, b = get(c, route + query), get(dev, route + query)
        require(
            a.status_code == 200
            and a.get_json()["status"] == "ok"
            and a.get_json() == b.get_json(),
            "Production API drift",
        )
        count += 1
    response = get(c, base + "assets/manifest.json")
    m = response.get_json()
    require(
        response.status_code == 200
        and m["index_status"]["status"] == "PASS"
        and len(m["files"]) == 100
        and sum(f["rows"] for f in m["files"]) == 259110,
        "Production browser manifest mismatch",
    )
    f = next(f for f in m["files"] if f["pitcher"] == 645261)
    r = get(c, base + "assets/pitches/2026/645261.json.gz")
    require(
        r.status_code == 200 and sha256(r.data).hexdigest() == f["gzip_sha256"],
        "Production replay bytes drift",
    )
    for path in (
        "server-only/summary.json",
        "server-only/filter-index/manifest.json",
        "assets/pitches/2025/645261.json.gz",
        "quarantine_manifest.json",
    ):
        require(get(c, base + path).status_code == 404, "Private path accessible: " + path)
    require(
        get(c, route.replace("season=2026", "season=2025")).get_json()["status"] == "unavailable",
        "Historical data unexpectedly accessible",
    )
    for path, expected in (
        ("/savant-card?hub_embed=1", "frame-ancestors " + HUB),
        (base + "index.html?embed=1", "frame-ancestors 'self' " + HUB),
        (base + "index.html?embed=1&scope=filtered", "frame-ancestors 'self' " + HUB),
    ):
        r = get(c, path)
        require(
            r.status_code == 200
            and r.headers.get("Content-Security-Policy") == expected
            and "X-Frame-Options" not in r.headers
            and r.headers.get("Cache-Control") == "no-store",
            "Nested framing contract failed: " + path,
        )
    for path in (
        base + "index.html",
        base + "index.html?embed=0",
        base + "index.html?embed=1&embed=1",
    ):
        r = get(c, path)
        require(
            r.status_code == 200
            and r.headers.get("X-Frame-Options") == "SAMEORIGIN"
            and r.headers.get("Content-Security-Policy") == "frame-ancestors 'self'",
            "Unrequested frame permission",
        )
    for origin in ("", "*", HUB + ".example.invalid"):
        r = get(client(package, HUB_PUBLIC_FRAME_ORIGIN=origin), base + "index.html?embed=1")
        require(
            r.status_code == 200 and r.headers.get("X-Frame-Options") == "SAMEORIGIN",
            "Invalid origin accepted",
        )
    blocked = 0
    for config in (
        {"TUNNELING_PUBLIC_ENABLED": False},
        {"BEHIND_PROXY": False},
        {"TUNNELING_PACKAGE_SHA256": "0" * 64},
        {"TUNNELING_REHEARSAL_SCOPE": "all"},
        {"TUNNELING_SITE_DIR": str(package)},
        {"TUNNELING_FILTER_INDEX_DIR": str(package)},
        {"TUNNELING_PACKAGE_DIR": "", "TUNNELING_SITE_DIR": str(package)},
        {"TUNNELING_PACKAGE_DIR": ""},
    ):
        other = client(package, **config)
        require(
            get(other, route).get_json()["status"] == "unavailable"
            and get(other, base + "index.html?embed=1").status_code == 404,
            "Invalid production configuration accepted",
        )
        blocked += 2
    report.update(
        status="PASS",
        production_api_exact_matches=count,
        public_pitchers=100,
        public_pitch_rows=259110,
        public_replay_hash_verified=True,
        denied_private_routes=5,
        frame_policy_checks=9,
        invalid_configuration_checks=blocked,
        package_manifest_sha256=PACKAGE_SHA,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--package", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    report = {
        "status": "FAIL",
        "scope": "local production config and header rehearsal",
        "limitations": [
            "No actual hosted deployment or nested browser session.",
            "No database endpoints exercised. Existing performance evidence remains separate.",
        ],
    }
    try:
        run(a.package.resolve(strict=True), report)
    except Exception as exc:
        report["error"] = str(exc)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["status"] == "PASS" else 1)
