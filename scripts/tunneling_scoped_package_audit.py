"""Independent local package and HTTP contract audit (no Docker or DB needed)."""

import argparse
import gzip
import json
import sys
import time
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flask import Flask

from app.blueprints.tunneling import tunneling_blueprint

PACKAGE_SHA = "191b9b908831d7636fbd60ce6817fe1fde295af7fb6df4d66f40960bebdc0a36"
SOURCE_SHA = "30ae7dd66778ecf12e877f0347622d238bf2d4b13dce24ace775e9b56eac73d8"
SUMMARY_SHA = "c5e60b15f050cbf9e816676e07cd13c9344c49314f4dffe16b3019f2faf391a7"
INDEX_SHA = "09f5b8edc92785dcd3381bdc296ecf387bf496502392fcfbfcb53fe78c130a77"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def read_json(path, expected=None):
    raw = path.read_bytes()
    require(expected is None or digest(raw) == expected, "Hash mismatch: " + str(path))
    return json.loads(raw)


def make_app(**config):
    app = Flask(__name__, static_folder=None)
    app.config.update(TESTING=True, APP_ENV="development", TUNNELING_REHEARSAL_SCOPE="public100")
    app.config.update(config)
    app.register_blueprint(tunneling_blueprint)
    return app


def api(client, pid, query):
    with client.get(f"/api/v1/pitchers/{pid}/tunneling?" + query) as r:
        require(r.status_code == 200, "Unexpected API status")
        return r.get_json()


def asset(client, relative, status=200):
    with client.get("/pitch-tunneling/" + relative) as r:
        require(r.status_code == status, f"Unexpected asset status {r.status_code}: {relative}")
        return r.data, dict(r.headers)


def compare_asset(report, label, actual, expected):
    """Require exact HTTP bytes and retain useful diagnostics on mismatch."""
    if actual == expected:
        report.setdefault("visual_assets_exact", []).append(label)
        return
    first = next(
        (i for i, (a, b) in enumerate(zip(actual, expected)) if a != b),
        min(len(actual), len(expected)),
    )
    report["visual_asset_difference"] = {
        "asset": label,
        "first_differing_byte": first,
        "scoped_bytes": len(actual),
        "reference_bytes": len(expected),
        "scoped_sha256": digest(actual),
        "reference_sha256": digest(expected),
        "scoped_crlf": actual.count(b"\r\n"),
        "reference_crlf": expected.count(b"\r\n"),
        "scoped_excerpt": repr(actual[max(0, first - 40) : first + 80]),
        "reference_excerpt": repr(expected[max(0, first - 40) : first + 80]),
    }
    raise ValueError("Visual HTTP asset drift: " + label)


def run(site, index, package, report):
    start = time.monotonic()
    record = read_json(package / "quarantine_manifest.json", PACKAGE_SHA)
    manifest = read_json(site / "assets/manifest.json", SOURCE_SHA)
    summary = read_json(site / "assets/pitcher_tunneling_summary.json", SUMMARY_SHA)
    im = read_json(index / "manifest.json", INDEX_SHA)
    cohort = read_json(Path("data/public_release_2026_top100.json"), record["cohort_sha256"])
    counts = {str(r["mlbam_id"]): r["pitch_rows"] for r in cohort["cohort"]}
    keys = {("2026", p) for p in counts}
    sources = {(str(r["season"]), str(r["pitcher"])): r for r in manifest["files"]}
    indexes = {(str(r["season"]), str(r["pitcher"])): r for r in im["files"]}
    require(
        len(sources) == len(indexes) == 1741 and sources.keys() == indexes.keys(),
        "Source inventory mismatch",
    )
    require(len(counts) == 100 and sum(counts.values()) == 259110, "Cohort mismatch")
    paths = {f"replay/assets/pitches/2026/{p}.json.gz" for p in counts}
    paths |= {f"server-only/filter-index/2026/{p}.json.gz" for p in counts}
    paths |= {
        "replay/index.html",
        "replay/static_api.js",
        "replay/assets/manifest.json",
        "replay/assets/batter_names.json",
        "server-only/summary.json",
        "server-only/filter-index/manifest.json",
        "DO_NOT_PUBLISH.txt",
    }
    require(paths == set(record["files"]), "Unexpected package inventory")
    require(
        paths | {"quarantine_manifest.json"}
        == {p.relative_to(package).as_posix() for p in package.rglob("*") if p.is_file()},
        "Disk inventory mismatch",
    )
    for rel in sorted(paths):
        raw = (package / rel).read_bytes()
        require(
            record["files"][rel] == {"sha256": digest(raw), "bytes": len(raw)},
            "Package bytes drift: " + rel,
        )
    report["package_files_verified"] = len(paths) + 1
    report["package_bytes_verified"] = sum(
        p.stat().st_size for p in package.rglob("*") if p.is_file()
    )
    scoped_summary = read_json(package / "server-only/summary.json")
    require(scoped_summary["policy"] == summary["policy"], "Policy drift")
    require(
        scoped_summary["seasons"] == {"2026": {p: summary["seasons"]["2026"][p] for p in counts}},
        "Summary drift",
    )
    names = read_json(site / "assets/batter_names.json")
    selected_names = set()
    pitch_rows = pair_rows = 0
    for y, p in sorted(keys):
        rel = f"{y}/{p}.json.gz"
        raw = (package / "replay/assets/pitches" / rel).read_bytes()
        require(
            digest(raw) == sources[y, p]["gzip_sha256"]
            and raw == (site / "assets/pitches" / rel).read_bytes(),
            "Replay source bytes differ",
        )
        data = json.loads(gzip.decompress(raw))
        yi, pi, bi = map(data["fields"].index, ("game_year", "pitcher", "batter"))
        require(
            len(data["rows"]) == counts[p]
            and all(str(r[yi]) == y and str(r[pi]) == p for r in data["rows"]),
            "Replay population mismatch",
        )
        selected_names.update(str(int(r[bi])) for r in data["rows"] if r[bi] is not None)
        pitch_rows += len(data["rows"])
        raw = (package / "server-only/filter-index" / rel).read_bytes()
        require(
            digest(raw) == indexes[y, p]["gzip_sha256"] and raw == (index / rel).read_bytes(),
            "Index source bytes differ",
        )
        d = json.loads(gzip.decompress(raw))
        require(
            str(d["season"]) == y and str(d["pitcher"]) == p and d["source_rows"] == counts[p],
            "Index identity mismatch",
        )
        pair_rows += len(d["pairs"])
    require(pitch_rows == 259110 and pair_rows == 192110, "Scoped population drift")
    require(
        read_json(package / "replay/assets/batter_names.json")
        == {p: names[p] for p in selected_names}
        and len(selected_names) == 644,
        "Batter lookup drift",
    )
    for name in ("index.html", "static_api.js"):
        require(
            (package / "replay" / name).read_bytes() == (site / name).read_bytes(),
            "Visual asset drift",
        )
    report.update(
        pitch_rows_verified=pitch_rows,
        pairs_verified=pair_rows,
        batter_names_verified=len(selected_names),
        summary_rows_verified=len(counts),
    )
    print("Package inventory, source bytes, scoped summaries and names: PASS", flush=True)
    # The scoped app has no full-root config; the other client is our previous
    # accepted indexed rehearsal and is only used as a reference.
    app = make_app(TUNNELING_PACKAGE_DIR=str(package), TUNNELING_PACKAGE_SHA256=PACKAGE_SHA)
    ref = make_app(
        TUNNELING_SITE_DIR=str(site),
        TUNNELING_FILTER_INDEX_DIR=str(index),
        TUNNELING_MANIFEST_SHA256=SOURCE_SHA,
    )
    client, reference = app.test_client(), ref.test_client()
    view = json.loads(asset(client, "assets/manifest.json")[0])
    require(
        view["status"] == "PASS"
        and view["index_status"]["status"] == "PASS"
        and view["index_status"]["mode"] == "public100-rehearsal"
        and view["index_status"]["seasons"] == [{"season": 2026, "rows": 259110}],
        "Browser startup index status contract failed",
    )
    report["browser_startup_manifest_contract"] = True
    require(
        {(str(r["season"]), str(r["pitcher"])) for r in view["files"]} == keys
        and len(view["files"]) == 100
        and "leaderboards" not in view,
        "API manifest leaks scope",
    )
    require(
        json.loads(asset(client, "assets/batter_names.json")[0])
        == {p: names[p] for p in selected_names},
        "Batter API drift",
    )
    html, headers = asset(client, "index.html")
    require(
        headers["X-Frame-Options"] == "SAMEORIGIN"
        and headers["Content-Security-Policy"] == "frame-ancestors 'self'",
        "Frame policy drift",
    )
    compare_asset(report, "index.html", html, asset(reference, "index.html")[0])
    for route in ("index.html?scope=filtered", "static_api.js"):
        compare_asset(report, route, asset(client, route)[0], asset(reference, route)[0])
    n = 0
    for y, p in sorted(keys):
        for query in ("season=all", "season=2026", "season=2026&batter_side=L"):
            actual = api(client, p, query)
            expected = api(reference, p, query)
            require(
                actual["status"] == "ok" and actual == expected,
                "API result drift: " + p + " " + query,
            )
            n += 1
        raw, h = asset(client, f"assets/pitches/{y}/{p}.json.gz")
        require(
            digest(raw) == sources[y, p]["gzip_sha256"]
            and h["Content-Type"] == "application/gzip"
            and "Content-Encoding" not in h,
            "Replay route drift",
        )
    for p in ("668909", "700241", "645261"):
        if p not in counts:
            continue
        for q in (
            "pitch_type=KC",
            "pitch_type=CU",
            "pitch_type=SI&batter_side=L",
            "count_group=two_strikes",
            "home_away=home",
            "date_from=2026-06-01&date_to=2026-07-01",
        ):
            query = "season=2026&" + q
            a, b = api(client, p, query), api(reference, p, query)
            require(a["status"] == "ok" and a == b, "Combined-filter API drift")
            n += 1
    report.update(allowed_api_exact_matches=n, allowed_replay_shards_verified=100)
    print(f"{n} exact allowed API matches and 100 replay shards: PASS", flush=True)
    denied = 0
    for y, p in sorted(sources.keys() - keys):
        require(
            api(client, p, "season=" + y)["status"] == "unavailable", "Excluded summary accessible"
        )
        require(
            api(client, p, "season=" + y + "&batter_side=L")["status"] == "unavailable",
            "Excluded filtered result accessible",
        )
        asset(client, f"assets/pitches/{y}/{p}.json.gz", 404)
        denied += 3
    for rel in (
        "server-only/summary.json",
        "server-only/filter-index/manifest.json",
        "server-only/filter-index/2026/645261.json.gz",
        "assets/pitcher_tunneling_summary.json",
        "assets/leaderboards.csv.gz",
        "quarantine_manifest.json",
        "DO_NOT_PUBLISH.txt",
        "../server-only/summary.json",
        "%2e%2e/server-only/summary.json",
        "assets/pitches/2026/000645261.json.gz",
    ):
        asset(client, rel, 404)
        denied += 1
    report["excluded_route_checks"] = denied
    print(f"{denied} excluded route checks: PASS", flush=True)
    for change in (
        {"APP_ENV": "production"},
        {"TUNNELING_PACKAGE_SHA256": "0" * 64},
        {"TUNNELING_REHEARSAL_SCOPE": "all"},
        {"TUNNELING_SITE_DIR": str(site)},
        {"TUNNELING_FILTER_INDEX_DIR": str(index)},
    ):
        settings = {
            "TUNNELING_PACKAGE_DIR": str(package),
            "TUNNELING_PACKAGE_SHA256": PACKAGE_SHA,
            **change,
        }
        blocked = make_app(**settings).test_client()
        require(
            api(blocked, "645261", "season=2026")["status"] == "unavailable",
            "Invalid config served API",
        )
        asset(blocked, "assets/manifest.json", 404)
    report.update(
        status="PASS",
        invalid_configuration_checks=10,
        elapsed_seconds=round(time.monotonic() - start, 2),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--site", type=Path, required=True)
    p.add_argument("--index", type=Path, required=True)
    p.add_argument("--package", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    report = {
        "status": "FAIL",
        "scope": "local physically scoped runtime and package audit",
        "package_manifest_sha256": PACKAGE_SHA,
        "limitations": [
            "Flask test client, not actual hosted or Docker workload.",
            "Production activation and browser iframe behavior tested separately.",
        ],
    }
    try:
        run(
            a.site.resolve(strict=True),
            a.index.resolve(strict=True),
            a.package.resolve(strict=True),
            report,
        )
    except Exception as exc:
        report["error"] = str(exc)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["status"] == "PASS" else 1)
