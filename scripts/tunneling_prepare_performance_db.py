"""Prepare a disposable public-100 PostgreSQL performance database.

Restores the sealed December 2 backup into a NEW unexposed Docker container.
Verifies exact pitch keys and seven audited fields against the corrected
candidate. Does not alter the existing Docker database, host DB, or Neon.
"""

import argparse
import csv
import json
import subprocess
import time
from hashlib import sha256
from pathlib import Path

from tunneling_database_reconciliation import SQL, compare_group, database_groups, source_rows

CONTAINER = "tunneling-performance-db"
DATABASE = "mlb_tunneling_perf_100"
DUMP_SHA = "e5a306237b688fcae4ce5327e86199659167f052a45727658a588d87bc48ba0b"
MANIFEST_SHA = "30ae7dd66778ecf12e877f0347622d238bf2d4b13dce24ace775e9b56eac73d8"
SUMMARY_SHA = "c5e60b15f050cbf9e816676e07cd13c9344c49314f4dffe16b3019f2faf391a7"


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def docker(*args, timeout=60):
    r = subprocess.run(
        ["docker", *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )
    return r.stdout.strip()


def file_sha(path):
    h = sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def prepare(site, dump, report):
    require(file_sha(dump) == DUMP_SHA, "Backup checksum mismatch; refusing restore")
    require(file_sha(site / "assets/manifest.json") == MANIFEST_SHA, "Wrong corrected candidate")
    require(
        file_sha(site / "assets/pitcher_tunneling_summary.json") == SUMMARY_SHA,
        "Wrong corrected summary",
    )
    report.update(dump_sha256=DUMP_SHA, manifest_sha256=MANIFEST_SHA, summary_sha256=SUMMARY_SHA)
    manifest = json.loads((site / "assets/manifest.json").read_bytes())
    cohort = json.loads(Path("data/public_release_2026_top100.json").read_bytes())
    counts = {r["mlbam_id"]: r["pitch_rows"] for r in cohort["cohort"]}
    require(len(counts) == 100 and sum(counts.values()) == 259110, "Wrong cohort")
    shards = {
        (r["season"], r["pitcher"]): r
        for r in manifest["files"]
        if r["season"] == 2026 and r["pitcher"] in counts
    }
    require(
        {p: r["rows"] for (_, p), r in shards.items()} == counts, "Manifest/cohort count mismatch"
    )
    web = docker("compose", "-f", "docker-compose.yml", "ps", "-q", "web")
    require(bool(web) and len(web.splitlines()) == 1, "Expected one existing Compose web container")
    networks = json.loads(docker("inspect", "--format", "{{json .NetworkSettings.Networks}}", web))
    require(len(networks) == 1, "Expected a single Compose network")
    network = next(iter(networks))
    require(
        CONTAINER not in docker("ps", "-a", "--format", "{{.Names}}").splitlines(),
        "Performance DB container already exists; not replacing it",
    )
    # No published database port and no shared data volume.
    cid = docker(
        "run",
        "-d",
        "--name",
        CONTAINER,
        "--network",
        network,
        "-e",
        "POSTGRES_DB=" + DATABASE,
        "-e",
        "POSTGRES_USER=postgres",
        "-e",
        "POSTGRES_PASSWORD=postgres",
        "postgres:17-alpine",
        timeout=90,
    )
    report.update(
        database_container=CONTAINER, container_id=cid, network=network, database=DATABASE
    )
    end = time.monotonic() + 90
    while time.monotonic() < end:
        r = subprocess.run(
            [
                "docker",
                "exec",
                CONTAINER,
                "pg_isready",
                "-h",
                "127.0.0.1",
                "-U",
                "postgres",
                "-d",
                DATABASE,
            ],
            capture_output=True,
        )
        if r.returncode == 0:
            break
        time.sleep(2)
    else:
        raise RuntimeError("New database did not become ready")
    docker("cp", str(dump.resolve()), CONTAINER + ":/tmp/candidate.dump", timeout=120)
    require(
        docker("exec", CONTAINER, "sha256sum", "/tmp/candidate.dump").split()[0] == DUMP_SHA,
        "Restored archive copy checksum mismatch",
    )
    print("Restoring verified top-100 archive into isolated container", flush=True)
    docker(
        "exec",
        CONTAINER,
        "pg_restore",
        "-U",
        "postgres",
        "-d",
        DATABASE,
        "--single-transaction",
        "--exit-on-error",
        "--no-owner",
        "--no-privileges",
        "/tmp/candidate.dump",
        timeout=300,
    )
    report["restore_completed"] = True
    # Independently compare every restored pitch, including any unexpected season.
    query = SQL.replace("WHERE g.season IN (2025,2026)", "")
    require(query != SQL, "Failed to remove season restriction")
    command = [
        "docker",
        "exec",
        "-e",
        "PGOPTIONS=-c default_transaction_read_only=on",
        CONTAINER,
        "psql",
        "-X",
        "-q",
        "-v",
        "ON_ERROR_STOP=1",
        "-U",
        "postgres",
        "-d",
        DATABASE,
        "-c",
        query,
    ]
    seen = set()
    matched = 0
    discrepancies = []
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True, encoding="utf-8") as proc:
        try:
            for key, regular, other in database_groups(csv.reader(proc.stdout)):
                require(
                    key in shards and key not in seen,
                    "Unexpected database pitcher/season: " + str(key),
                )
                seen.add(key)
                source = source_rows(site, shards[key])
                c, d = compare_group(source, regular, other)
                matched += c["matched_keys"]
                if d is not None:
                    discrepancies.append({"season": key[0], "pitcher": key[1], **d})
            require(proc.wait() == 0, "PostgreSQL COPY failed")
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            raise
    report.update(
        pitcher_seasons_verified=len(seen), matched_pitch_keys=matched, discrepancies=discrepancies
    )
    require(
        seen == set(shards) and matched == 259110 and not discrepancies,
        "Restored public snapshot differs from corrected candidate",
    )
    report["status"] = "PASS"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--site", type=Path, required=True)
    p.add_argument("--dump", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    report = {
        "status": "FAIL",
        "scope": "disposable local public100 database rehearsal",
        "public_release_approved": False,
        "limitations": [
            "Seven selected fields and pitch keys, not all stored metric columns.",
            "Local Docker performance is not hosted Neon latency.",
            "Existing databases and live services are not changed.",
        ],
    }
    try:
        prepare(a.site, a.dump, report)
    except Exception as exc:
        report["error"] = str(exc)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "discrepancies"}, indent=2))
    print("Report:", a.output)
    raise SystemExit(0 if report["status"] == "PASS" else 1)
