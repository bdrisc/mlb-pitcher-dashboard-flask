"""Re-evaluate a completed package workload without rerunning or editing it.

Requires complete diagnostics and all recorded workload/resource evidence.
Does not certify post-workload liveness; that remains a separate check.
"""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median

if __package__:
    from .tunneling_legacy_roundoff import evaluate
else:
    from tunneling_legacy_roundoff import evaluate

PACKAGE_SHA = "191b9b908831d7636fbd60ce6817fe1fde295af7fb6df4d66f40960bebdc0a36"
MIB = 1024**2
STAGES = {
    "dashboard_baseline": 2,
    "cold_manifest": 1,
    "full_season": 4,
    "cached_full": 4,
    "cold_filter": 2,
    "cached_filter": 2,
    "concurrent_cold_filters": 4,
    "cache_growth": 8,
    "mixed_load": 4,
    "shard_transfer": 4,
    "dashboard_after": 2,
}
CHECKPOINTS = [
    "startup",
    "dashboard_baseline",
    "cold_manifest",
    "full_season",
    "cached_full",
    "cold_filter",
    "cached_filter",
    "concurrent_cold_filters",
    "cache_growth_6",
    "cache_growth_10",
    "mixed_load",
    "shard_transfer",
    "dashboard_after",
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def recheck(r, result):
    require(
        r["status"] == "FAIL" and r["error"] == "Existing dashboard response changed",
        "Not the completed workload with isolated dashboard equality failure",
    )
    require(
        r["package_manifest_sha256"] == PACKAGE_SHA and r["package_only_mount_verified"] is True,
        "Package-only mount evidence missing",
    )
    require(
        r["database_read_only"] is True
        and r["database_identity"] == {"database": "mlb_tunneling_perf_100", "read_only": "on"}
        and r["database_pitcher_seasons"] == 100
        and r["database_pitch_rows"] == 259110,
        "Database evidence mismatch",
    )
    requests = r["requests"]
    require(
        Counter(x["stage"] for x in requests) == STAGES
        and all(x["status"] == "PASS" for x in requests),
        "Incomplete or failed requests",
    )
    checkpoints = r["checkpoints"]
    require([x["stage"] for x in checkpoints] == CHECKPOINTS, "Incomplete checkpoint evidence")
    a, b = r["container_start"], r["container_end"]
    require(
        a == b
        and a["running"]
        and not a["oom_killed"]
        and a["restart_count"] == 0
        and a["memory"] == 512 * MIB
        and a["memory_swap"] == 512 * MIB
        and a["nano_cpus"] == 100000000,
        "Container identity or limits changed",
    )
    initial = checkpoints[0]["worker_pids"]
    require(len(initial) == 1, "Unexpected worker count")
    resources = checkpoints + [r["failure_resources"]]
    for x in resources:
        require(
            x["worker_pids"] == initial
            and x["limit_bytes"] == 512 * MIB
            and x["swap_limit_bytes"] == 0
            and x["cpu_max"] == "10000 100000"
            and all(x["events"][k] == 0 for k in ("oom", "oom_kill", "oom_group_kill")),
            "Resource or worker evidence failed",
        )
    peak = max(x["peak_bytes"] for x in resources) / MIB
    require(peak <= 450, "Memory target not met")
    latency = {}
    for stage, target in (("cold_filter", 1000), ("concurrent_cold_filters", 3000)):
        actual = median(x["ms"] for x in requests if x["stage"] == stage)
        latency[stage] = {"median_ms": actual, "target_ms": target}
        require(actual <= target, "Latency target not met: " + stage)
    eq = evaluate(r["existing_dashboard_differences"])
    result.update(
        legacy_dashboard_equivalence=eq,
        peak_memory_mib=round(peak, 2),
        memory_headroom_mib=round(512 - peak, 2),
        latency_targets=latency,
        requests_verified=len(requests),
        checkpoints_verified=len(checkpoints),
    )
    require(eq["equivalent"], eq["reason"])
    result["status"] = "PASS_REEVALUATED_WORKLOAD"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if a.report.resolve() == a.output.resolve():
        p.error("Use a different output; original evidence must be preserved")
    result = {
        "status": "FAIL",
        "original_report_status": "FAIL",
        "scope": "offline re-evaluation of completed package workload",
        "limitations": [
            "Original strict byte/value comparison failed and remains recorded.",
            "No new HTTP workload executed; final liveness is separate.",
            "No production deployment or browser behavior verified.",
        ],
    }
    try:
        raw = a.report.read_bytes()
        result["original_report_sha256"] = sha256(raw).hexdigest()
        recheck(json.loads(raw), result)
    except Exception as exc:
        result["error"] = str(exc)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["status"] == "PASS_REEVALUATED_WORKLOAD" else 1)
