"""Bounded localhost-only Phase 8F performance audit. Python stdlib + Docker CLI.

Run against a fresh disposable performance container. No DB writes, downloads,
or trajectory model changes. Report is written even when a gate fails.
"""

import argparse
import json
import math
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from statistics import median
from urllib.request import urlopen

if __package__:
    from .tunneling_legacy_roundoff import evaluate
else:
    from tunneling_legacy_roundoff import evaluate

BASE = "http://127.0.0.1:18081"
MIB = 1024 * 1024
LIMIT = 512 * MIB
CONTAINER = "tunneling-performance-review"
MANIFEST_SHA = "30ae7dd66778ecf12e877f0347622d238bf2d4b13dce24ace775e9b56eac73d8"
SUMMARY_SHA = "c5e60b15f050cbf9e816676e07cd13c9344c49314f4dffe16b3019f2faf391a7"
PACKAGE_SHA = "191b9b908831d7636fbd60ce6817fe1fde295af7fb6df4d66f40960bebdc0a36"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def docker(*args, timeout=20):
    r = subprocess.run(
        ["docker", *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )
    return r.stdout.strip()


def inspect():
    data = json.loads(docker("inspect", CONTAINER))[0]
    config, state = data["HostConfig"], data["State"]
    return {
        "id": data["Id"],
        "running": state["Running"],
        "oom_killed": state["OOMKilled"],
        "restart_count": data["RestartCount"],
        "memory": config["Memory"],
        "memory_swap": config["MemorySwap"],
        "nano_cpus": config["NanoCpus"],
        "started_at": state["StartedAt"],
    }


def resources():
    # Linux cgroup v2 actual counters; fail closed if peak/OOM evidence is absent.
    code = (
        "import json,pathlib; p=pathlib.Path('/sys/fs/cgroup'); "
        "keys=['memory.current','memory.peak','memory.max','memo"
        "ry.swap.max','memory.events','memory.stat','cpu.max','c"
        "pu.stat']; "
        "out={k:(p/k).read_text().strip() for k in keys}; "
        "out['workers']=pathlib.Path('/proc/1/task/1/children').read_text().split(); "
        "print(json.dumps(out))"
    )
    raw = json.loads(docker("exec", CONTAINER, "python", "-c", code))

    def pairs(s):
        return {k: int(v) for k, v in (line.split() for line in s.splitlines())}

    stat = pairs(raw["memory.stat"])
    return {
        "current_bytes": int(raw["memory.current"]),
        "peak_bytes": int(raw["memory.peak"]),
        "limit_bytes": int(raw["memory.max"]),
        "swap_limit_bytes": int(raw["memory.swap.max"]),
        "events": pairs(raw["memory.events"]),
        "anonymous_bytes": stat["anon"],
        "file_bytes": stat["file"],
        "cpu_max": raw["cpu.max"],
        "cpu_stat": pairs(raw["cpu.stat"]),
        "worker_pids": sorted(raw["workers"]),
    }


def assert_resources(r, initial):
    require(r["limit_bytes"] == LIMIT and r["swap_limit_bytes"] == 0, "Memory/swap limit mismatch")
    quota, period = map(int, r["cpu_max"].split())
    require(math.isclose(quota / period, 0.1), "CPU quota mismatch")
    require(
        len(initial["worker_pids"]) == 1 and r["worker_pids"] == initial["worker_pids"],
        "Gunicorn worker changed or unexpected worker count",
    )
    for key in ("oom", "oom_kill", "oom_group_kill"):
        require(r["events"].get(key, 0) == initial["events"].get(key, 0), "OOM event: " + key)


def load_pinned(path, digest):
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == digest, "Candidate hash mismatch: " + path.name)
    return json.loads(raw)


def percentile(values, p):
    v = sorted(values)
    return v[max(0, math.ceil(p * len(v)) - 1)]


def stable(value):
    if isinstance(value, dict):
        return {
            k: stable(v)
            for k, v in value.items()
            if k not in ("generated_at", "updated_at") and not k.endswith("_updated_at")
        }
    if isinstance(value, list):
        return [stable(v) for v in value]
    return value


def response_differences(before, after, limit=60):
    """Exact comparison after existing timestamp normalization; never waive numeric drift."""
    examples = []
    counts = {"total": 0, "numeric": 0, "other": 0}

    def add(path, a, b, numeric=False):
        counts["total"] += 1
        counts["numeric" if numeric else "other"] += 1
        if len(examples) < limit:
            entry = {"path": path, "before": a, "after": b}
            if numeric:
                entry["absolute_difference"] = abs(a - b)
            examples.append(entry)

    def visit(path, a, b):
        if type(a) is not type(b):
            add(path, str(type(a)), str(type(b)))
        elif isinstance(a, dict):
            for k in sorted(a.keys() | b.keys()):
                if k not in a or k not in b:
                    add(
                        path + "/" + k,
                        "present" if k in a else "missing",
                        "present" if k in b else "missing",
                    )
                else:
                    visit(path + "/" + k, a[k], b[k])
        elif isinstance(a, list):
            if len(a) != len(b):
                add(path + "/length", len(a), len(b), True)
            for i, (x, y) in enumerate(zip(a, b)):
                visit(path + "/" + str(i), x, y)
        elif a != b:
            add(path, a, b, isinstance(a, (int, float)) and not isinstance(a, bool))

    visit("", stable(before), stable(after))
    return {**counts, "examples": examples}


def run(site, report, budget, package=None):
    start = time.monotonic()
    requests, checkpoints = report["requests"], report["checkpoints"]
    initial_container = inspect()
    report["container_start"] = initial_container
    require(
        initial_container["running"] and not initial_container["oom_killed"],
        "Container not healthy",
    )
    require(
        initial_container["memory"] == LIMIT
        and initial_container["memory_swap"] == LIMIT
        and initial_container["nano_cpus"] == 100_000_000,
        "Docker limits not applied",
    )
    if package is not None:
        config = json.loads(docker("inspect", CONTAINER))[0]
        env = dict(v.split("=", 1) for v in config["Config"]["Env"] if "=" in v)
        require(
            env.get("TUNNELING_PACKAGE_DIR") == "/tunneling-package"
            and env.get("TUNNELING_PACKAGE_SHA256") == PACKAGE_SHA
            and env.get("TUNNELING_REHEARSAL_SCOPE") == "public100"
            and env.get("APP_ENV") == "development"
            and not env.get("TUNNELING_SITE_DIR")
            and not env.get("TUNNELING_FILTER_INDEX_DIR"),
            "Not the package-only local runtime",
        )
        mounts = config["Mounts"]
        require(
            len(mounts) == 1
            and mounts[0]["Destination"] == "/tunneling-package"
            and mounts[0]["Type"] == "bind"
            and mounts[0]["RW"] is False,
            "Package-only mount boundary failed",
        )
        record = load_pinned(package / "quarantine_manifest.json", PACKAGE_SHA)
        relative = "replay/assets/manifest.json"
        expected_manifest = load_pinned(package / relative, record["files"][relative]["sha256"])
        # The verified package-only browser projection adds the required nested status.
        require(expected_manifest["status"] == "PASS", "Unvalidated package manifest")
        expected_manifest["index_status"]["status"] = "PASS"
        report["package_manifest_sha256"] = PACKAGE_SHA
        report["package_only_mount_verified"] = True
    else:
        expected_manifest = None
    db_check = (
        "import os,psycopg; "
        "c=psycopg.connect(os.environ['DATABASE_URL'].replace('p"
        "ostgresql+psycopg://','postgresql://',1)); "
        "import json; "
        "print(json.dumps({'database':c.execute('SELECT current_database()').fetchone()[0],"
        "'read_only':c.execute('SHOW transaction_read_only').fetchone()[0],"
        "'cohort':c.execute('SELECT "
        "g.season,g.game_type,p.pitcher_id,COUNT(*) FROM pitches "
        "p JOIN games g USING(game_pk) GROUP BY 1,2,3 ORDER BY "
        "1,2,3').fetchall()})); c.close()"
    )
    database = json.loads(docker("exec", CONTAINER, "python", "-c", db_check, timeout=45))
    report["database_identity"] = {k: v for k, v in database.items() if k != "cohort"}
    require(database["read_only"] == "on", "Database is not read-only")
    require(
        database["database"] == "mlb_tunneling_perf_100", "Incorrect performance database target"
    )
    report["database_read_only"] = True
    initial = resources()
    require(
        initial["events"].get("oom", 0) == 0 and initial["events"].get("oom_kill", 0) == 0,
        "Prior OOM in disposable container",
    )
    assert_resources(initial, initial)
    checkpoints.append({"stage": "startup", **initial})
    source = load_pinned(site / "assets/manifest.json", MANIFEST_SHA)
    summary = load_pinned(site / "assets/pitcher_tunneling_summary.json", SUMMARY_SHA)
    cohort = json.loads(Path("data/public_release_2026_top100.json").read_text(encoding="utf-8"))
    ids = {r["mlbam_id"] for r in cohort["cohort"]}
    eligible = sorted(
        (r for r in source["files"] if r["season"] == 2026 and r["pitcher"] in ids),
        key=lambda r: (-r["rows"], r["pitcher"]),
    )
    require(len(eligible) == 100 and sum(r["rows"] for r in eligible) == 259110, "Wrong cohort")
    lookup = {r["pitcher"]: r for r in eligible}
    if expected_manifest is not None:
        fields = (
            "season",
            "pitcher",
            "name",
            "rows",
            "replay_eligible",
            "gzip_sha256",
            "gzip_bytes",
        )
        require(
            sorted(expected_manifest["files"], key=lambda r: r["pitcher"])
            == sorted([{k: r[k] for k in fields} for r in eligible], key=lambda r: r["pitcher"]),
            "Package manifest/source coverage drift",
        )
    expected_db = sorted([[2026, "R", p, r["rows"]] for p, r in lookup.items()])
    require(sorted(database["cohort"]) == expected_db, "Performance database cohort mismatch")
    report["database_pitcher_seasons"] = len(database["cohort"])
    report["database_pitch_rows"] = sum(r[3] for r in database["cohort"])
    rows = summary["seasons"]["2026"]
    ref = {}
    for k in ("plate_sep", "gain", "flight_delta"):
        vals = [
            r["metrics"][k]["value"]
            for r in rows.values()
            if r["metrics"]["angle_150"]["n"] >= 100
            and r["metrics"][k]["n"] >= 100
            and r["metrics"][k]["value"] is not None
        ]
        ref[k] = {"value": median(vals), "peer_n": len(vals)}

    def path(p, q=""):
        return f"/api/v1/pitchers/{p}/tunneling?season=2026" + ("&" + q if q else "")

    pitchers = [r["pitcher"] for r in eligible]
    largest = pitchers[0]

    def request(job):
        label, route, kind, pid = job
        remaining = budget - (time.monotonic() - start)
        t = time.perf_counter()
        record = {"stage": label, "path": route, "kind": kind}
        try:
            require(remaining > 0, "Audit wall-clock budget exhausted")
            with urlopen(BASE + route, timeout=min(35, remaining)) as resp:
                raw = resp.read(20_000_001)
                require(resp.status == 200 and len(raw) <= 20_000_000, "HTTP/size failure")
            record.update(ms=round((time.perf_counter() - t) * 1000, 2), bytes=len(raw))
            if kind == "shard":
                require(
                    sha256(raw).hexdigest() == lookup[pid]["gzip_sha256"], "Shard checksum mismatch"
                )
                value = None
            else:
                value = json.loads(raw)
                if kind in ("full", "filter"):
                    require(value["status"] == "ok", "Tunneling unavailable")
                    require(
                        value["scope"] == ("full_season" if kind == "full" else "filtered"),
                        "Wrong response scope",
                    )
                    if kind == "full":
                        require(
                            value["seasons"] == {"2026": rows[str(pid)]}, "Full-season metric drift"
                        )
                        require(value["league_medians"]["2026"] == ref, "Reference drift")
                    else:
                        require(
                            value["season_reference"] == {"2026": rows[str(pid)]},
                            "Filter reference drift",
                        )
                        require(
                            "2026" in value["seasons"] and "replay_scope" in value,
                            "Missing filtered result",
                        )
                if kind in ("profile", "charts"):
                    require(
                        value["sample"]["pitches"] == lookup[pid]["rows"], "Dashboard sample drift"
                    )
                    if kind == "profile":
                        require(value["pitcher"]["mlb_id"] == pid, "Profile identity drift")
                    else:
                        require(value["pitcher_id"] == pid, "Chart identity drift")
                if kind == "manifest":
                    require(
                        value["index_status"]["status"] == "PASS", "Browser startup status missing"
                    )
                    if expected_manifest is not None:
                        require(value == expected_manifest, "Scoped public manifest drift")
                    else:
                        require(
                            sorted(value["files"], key=lambda r: r["pitcher"])
                            == sorted(eligible, key=lambda r: r["pitcher"]),
                            "Public manifest drift",
                        )
            record["status"] = "PASS"
            return record, value
        except Exception as exc:
            record.update(
                status="FAIL", error=str(exc), ms=round((time.perf_counter() - t) * 1000, 2)
            )
            return record, None

    def batch(stage, jobs, workers=1):
        require(time.monotonic() - start < budget, "Audit wall-clock budget exhausted")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(request, jobs))
        requests.extend(r for r, _ in results)
        print(
            f"{stage}: {sum(r['status'] == 'PASS' for r, _ in results)}/"
            f"{len(results)} requests passed",
            flush=True,
        )
        check = resources()
        checkpoints.append({"stage": stage, **check})
        assert_resources(check, initial)
        require(check["peak_bytes"] < LIMIT, "Memory ceiling reached")
        require(all(r["status"] == "PASS" for r, _ in results), "Request failure in " + stage)
        return [v for _, v in results]

    dashboard = [
        (kind, f"/api/v1/pitchers/{largest}/{kind}?season=2026", kind, largest)
        for kind in ("profile", "charts")
    ]
    before = batch("dashboard_baseline", [("dashboard_baseline", *x[1:]) for x in dashboard])
    batch(
        "cold_manifest",
        [("cold_manifest", "/pitch-tunneling/assets/manifest.json", "manifest", None)],
    )
    batch("full_season", [("full_season", path(p), "full", p) for p in pitchers[:4]])
    batch("cached_full", [("cached_full", path(p), "full", p) for p in pitchers[:4]], workers=4)
    cold = [("cold_filter", path(p, "batter_side=L"), "filter", p) for p in pitchers[:2]]
    cold_values = batch("cold_filter", cold)
    cached_values = batch("cached_filter", [("cached_filter", *x[1:]) for x in cold], workers=2)
    require(cold_values == cached_values, "Cached filtered response differs from initial result")
    batch(
        "concurrent_cold_filters",
        [("concurrent_cold_filters", path(p, "batter_side=L"), "filter", p) for p in pitchers[2:6]],
        workers=4,
    )
    # Bounded pressure: 14 distinct large shards, beyond the 12-shard cache.
    # This exceeds the 12-shard cache, but does not exhaust the 24-result cache.
    # Stop on any resource failure rather than extend the workload.
    for offset in (6, 10):
        batch(
            "cache_growth_" + str(offset),
            [
                ("cache_growth", path(p, "count_group=two_strikes"), "filter", p)
                for p in pitchers[offset : offset + 4]
            ],
            workers=2,
        )
    batch(
        "mixed_load",
        [
            ("mixed_load", path(largest, "batter_side=L"), "filter", largest),
            ("mixed_load", path(pitchers[1], "pitch_type=FF"), "filter", pitchers[1]),
            (
                "mixed_load",
                f"/pitch-tunneling/assets/pitches/2026/{largest}.json.gz",
                "shard",
                largest,
            ),
            ("mixed_load", dashboard[0][1], "profile", largest),
        ],
        workers=4,
    )
    batch(
        "shard_transfer",
        [
            ("shard_transfer", f"/pitch-tunneling/assets/pitches/2026/{p}.json.gz", "shard", p)
            for p in pitchers[:4]
        ],
        workers=4,
    )
    after = batch("dashboard_after", [("dashboard_after", *x[1:]) for x in dashboard])
    report["existing_dashboard_differences"] = {
        kind: response_differences(a, b) for kind, a, b in zip(("profile", "charts"), before, after)
    }
    report["existing_dashboard_exact_stable_match"] = stable(before) == stable(after)
    report["existing_dashboard_numerical_equivalence"] = evaluate(
        report["existing_dashboard_differences"]
    )
    require(
        report["existing_dashboard_numerical_equivalence"]["equivalent"],
        "Existing dashboard response changed",
    )
    # Health and fresh container identity are checked after the last workload.
    with urlopen(BASE + "/api/v1/live", timeout=10) as resp:
        require(resp.status == 200, "Final liveness check failed")
    final = inspect()
    report["container_end"] = final
    require(
        final["id"] == initial_container["id"]
        and final["restart_count"] == initial_container["restart_count"]
        and final["running"]
        and not final["oom_killed"],
        "Container restart or OOM kill",
    )
    report["elapsed_seconds"] = round(time.monotonic() - start, 2)
    report["peak_memory_mib"] = round(max(r["peak_bytes"] for r in checkpoints) / MIB, 2)
    report["memory_headroom_mib"] = round(512 - report["peak_memory_mib"], 2)
    report["status"] = "PASS" if report["peak_memory_mib"] <= 450 else "REVIEW_MEMORY_HEADROOM"
    if package is not None:
        for stage, target in (("cold_filter", 1000), ("concurrent_cold_filters", 3000)):
            actual = median(r["ms"] for r in requests if r["stage"] == stage)
            report.setdefault("package_latency_targets", {})[stage] = {
                "median_ms": actual,
                "target_ms": target,
                "pass": actual <= target,
            }
        if report["status"] == "PASS" and not all(
            v["pass"] for v in report["package_latency_targets"].values()
        ):
            report["status"] = "REVIEW_LATENCY"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site", type=Path, required=True)
    ap.add_argument(
        "--package",
        type=Path,
        help="Accepted scoped package; full site used on host only for expected values",
    )
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--budget-seconds", type=int, default=180, choices=range(60, 301))
    a = ap.parse_args()
    report = {
        "status": "FAIL",
        "scope": "local public100 performance rehearsal",
        "public_release_approved": False,
        "requests": [],
        "checkpoints": [],
        "limitations": [
            "Isolated restored 2026 public100 database, not hosted Neon latency",
            "Cold application caches, not a Render idle spin-up; "
            "database cohort preflight warms database pages",
            "Bounded load, not maximum sustained capacity or full 24-result cache saturation",
            "Dashboard baseline is before/after load in the same "
            "integrated image, not a pre-integration benchmark",
            "Docker cgroup peak includes filesystem cache and audit exec overhead",
        ],
    }
    try:
        run(a.site, report, a.budget_seconds, a.package)
    except Exception as exc:
        report["error"] = str(exc)
        if "wall-clock budget exhausted" in str(exc):
            report["status"] = "INCOMPLETE_BUDGET"
        try:
            report["container_end"] = inspect()
            report["failure_resources"] = resources()
        except Exception as evidence_error:
            report["failure_evidence_error"] = str(evidence_error)
    finally:
        groups = {}
        for r in report["requests"]:
            if r["status"] == "PASS":
                groups.setdefault(r["stage"], []).append(r["ms"])
        report["latency_ms"] = {
            k: {"n": len(v), "p50": round(median(v), 2), "p95": percentile(v, 0.95), "max": max(v)}
            for k, v in groups.items()
        }
        a.output.parent.mkdir(parents=True, exist_ok=True)
        a.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(
            json.dumps(
                {k: v for k, v in report.items() if k not in ("requests", "checkpoints")}, indent=2
            )
        )
        print("Report:", a.output)
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
