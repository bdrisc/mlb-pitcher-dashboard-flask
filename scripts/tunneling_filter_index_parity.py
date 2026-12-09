"""Bounded independent comparison of compact index vs canonical geometry engine.

Checks all index checksums and shard bindings; recomputes geometry ONCE for each
selected pitcher-season (not once per filter). No DB, downloads, or writes to
source data. Run before activating the indexed performance rehearsal.
"""

import argparse
import json
import math
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gzip

import numpy as np

from app.services.filters import PitchFilters
from app.services.tunneling_engine.phase7_features import actual, pack_pairs
from app.services.tunneling_filter_index import (
    INDEX_SHA,
    SOURCE_SHA,
    SUMMARY_SHA,
    checked,
    index_manifest,
    select_index,
    validate_payload,
)
from app.services.tunneling_index_schema import FILTER_FIELDS, METRICS
from app.services.tunneling_scope import _aggregate, load_shard, matches, pitch_key


def require(ok, message):
    if not ok:
        raise ValueError(message)


def filters_for(rows, year):
    types = sorted({r["pitch_type"] for r in rows if actual(r)})
    days = sorted({r["game_date"] for r in rows if r.get("game_date")})
    teams = sorted(
        {
            r["home_team"] if str(r["inning_topbot"]).lower() == "top" else r["away_team"]
            for r in rows
            if r.get("home_team") and r.get("away_team")
        }
    )
    filters = [
        PitchFilters(season=year),
        PitchFilters(season=year, batter_sides=("L",)),
        PitchFilters(season=year, batter_sides=("R",)),
        PitchFilters(season=year, home_away="home"),
        PitchFilters(season=year, home_away="away"),
    ]
    filters += [
        PitchFilters(season=year, pitch_types=(t,))
        for t in sorted(set(types) | {"KC", "CU", "ST", "SL"})
    ]
    filters += [PitchFilters(season=year, balls=b, strikes=s) for b in range(4) for s in range(3)]
    filters += [
        PitchFilters(season=year, count_group=c) for c in ("ahead", "behind", "even", "two_strikes")
    ]
    filters += [PitchFilters(season=year, team=t) for t in teams[:2]]
    if types:
        filters += [
            PitchFilters(
                season=year, pitch_types=(types[0],), batter_sides=("L",), count_group="two_strikes"
            ),
            PitchFilters(
                season=year, pitch_types=tuple(types[:2]), home_away="away", batter_sides=("R",)
            ),
        ]
    if days:
        mid = date.fromisoformat(days[len(days) // 2])
        filters += [
            PitchFilters(season=year, date_from=mid, date_to=mid),
            PitchFilters(season=year, date_from=mid, home_away="home"),
            PitchFilters(season=year, date_to=mid, batter_sides=("L",)),
        ]
    return filters


def run(site, index, report):
    start = time.monotonic()
    manifest = json.loads(checked(site, "assets/manifest.json", SOURCE_SHA))
    summary = json.loads(checked(site, "assets/pitcher_tunneling_summary.json", SUMMARY_SHA))
    shards = {(str(r["season"]), str(r["pitcher"])): r for r in manifest["files"]}
    entries = index_manifest(index, SOURCE_SHA, SUMMARY_SHA)
    require(shards.keys() == entries.keys(), "Index/shard inventory drift")
    expected = {str(y) + "/" + p + ".json.gz" for y, p in entries}
    actual_paths = {str(p.relative_to(index)).replace("\\", "/") for p in index.rglob("*.json.gz")}
    require(actual_paths == expected, "Unexpected or missing index files")
    for (y, p), entry in entries.items():
        shard = shards[y, p]
        require(
            entry["source_shard_sha256"] == shard["gzip_sha256"]
            and entry["source_rows"] == shard["rows"],
            "Index source binding mismatch",
        )
        checked(index, Path(y) / (p + ".json.gz"), entry["gzip_sha256"], entry["gzip_bytes"])
    report["index_shards_verified"] = len(entries)
    print("All 1741 compact index hashes and source bindings verified", flush=True)
    # All fourteen pitchers exercised by the constrained workload, two major
    # reclassifications, the prior regression pitcher and a no-pair case.
    cohort = json.loads(Path("data/public_release_2026_top100.json").read_bytes())
    public = sorted(cohort["cohort"], key=lambda r: (-r["pitch_rows"], r["mlbam_id"]))
    cases = {(2026, r["mlbam_id"]) for r in public[:14]}
    cases.update({(2026, 668909), (2026, 676254), (2026, 700241), (2025, 700241), (2025, 641658)})
    checks = 0
    metric_checks = 0
    max_gap = 0.0
    pair_checks = 0
    pair_metric_checks = 0
    for year, pid in sorted(cases):
        report["current_case"] = {"season": year, "pitcher": pid}
        key = str(year), str(pid)
        shard, entry = shards[key], entries[key]
        reference = summary["seasons"][key[0]].get(key[1])
        rows = load_shard(site, *key, shard["gzip_sha256"], shard["rows"])
        frame, _ = pack_pairs(rows)
        data = json.loads(
            gzip.decompress(
                checked(
                    index,
                    Path(key[0]) / (key[1] + ".json.gz"),
                    entry["gzip_sha256"],
                    entry["gzip_bytes"],
                )
            )
        )
        validate_payload(data, entry, reference)
        expected_pitches = [
            [pitch_key(r), *[r[f] for f in FILTER_FIELDS[1:]]] for r in rows if actual(r)
        ]
        require(data["pitches"] == expected_pitches, "Actual pitch filter fields differ")
        keys = (
            [
                f"{int(g)}:{int(pa)}:{int(pn)}"
                for g, pa, pn in zip(frame["game"], frame["pa"], frame["pn"])
            ]
            if len(frame)
            else []
        )
        require([r[0] for r in data["pairs"]] == keys, "Pair identity/order drift")
        pair_checks += len(keys)
        for i, r in enumerate(data["pairs"]):
            old = frame.iloc[i]
            for j, m in enumerate(METRICS, 1):
                v = old[m]
                if old["unusual"] != 0 or np.isnan(v):
                    require(r[j] is None, "Pair metric missingness drift")
                else:
                    expected_value = float(np.float32(float(format(float(v), ".10g"))))
                    require(
                        r[j] is not None
                        and math.isclose(r[j], expected_value, rel_tol=2e-6, abs_tol=2e-6),
                        "Pair metric value drift: " + m,
                    )
                pair_metric_checks += 1
        for filters in filters_for(rows, year):
            matching = {pitch_key(r) for r in rows if actual(r) and matches(r, filters)}
            mask = [k in matching for k in keys]
            selected = frame.loc[mask] if len(frame) else frame
            old = _aggregate(selected, rows[0].get("player_name", "") if rows else "")
            previous = {
                k: k.rsplit(":", 1)[0] + ":" + str(int(k.rsplit(":", 1)[1]) - 1)
                for k, keep in zip(keys, mask)
                if keep
            }
            new, scope = select_index(data, filters)
            require(
                scope == {"current": sorted(matching), "previous": previous},
                "Replay selection mismatch",
            )
            require(
                (old["name"], old["pairs"], old["coverage_150"])
                == (new["name"], new["pairs"], new["coverage_150"]),
                "Filtered denominator mismatch",
            )
            for m in METRICS:
                a, b = old["metrics"][m], new["metrics"][m]
                require(
                    a["n"] == b["n"] and (a["value"] is None) == (b["value"] is None),
                    "Filtered metric coverage mismatch",
                )
                if a["value"] is not None:
                    max_gap = max(max_gap, abs(a["value"] - b["value"]))
                    require(
                        math.isclose(a["value"], b["value"], rel_tol=2e-6, abs_tol=2e-6),
                        "Filtered metric mean mismatch: " + m,
                    )
                metric_checks += 1
            checks += 1
        print(f"{year} {pid}: exact pitch and pair identities; filter parity passed", flush=True)
        load_shard.cache_clear()
        report.update(
            pitcher_seasons_completed=report.get("pitcher_seasons_completed", 0) + 1,
            pair_identities_verified=pair_checks,
            pair_metric_values_verified=pair_metric_checks,
            filter_cases_verified=checks,
            filtered_metric_checks=metric_checks,
        )
    report.pop("current_case", None)
    report.update(
        status="PASS",
        pitcher_seasons_recomputed=len(cases),
        pair_identities_verified=pair_checks,
        pair_metric_values_verified=pair_metric_checks,
        filter_cases_verified=checks,
        filtered_metric_checks=metric_checks,
        max_absolute_filtered_mean_gap=max_gap,
        elapsed_seconds=round(time.monotonic() - start, 2),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--site", type=Path, required=True)
    p.add_argument("--index", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    report = {
        "status": "FAIL",
        "scope": "local compact engine parity",
        "public_release_approved": False,
        "index_manifest_sha256": INDEX_SHA,
        "limitations": [
            "All index file hashes checked; geometry recomputed on "
            "bounded representative pitcher-season sample.",
            "Runtime integration and constrained performance remain separate gates.",
        ],
    }
    try:
        run(a.site.resolve(), a.index.resolve(), report)
    except Exception as exc:
        report["error"] = str(exc)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print("Report:", a.output)
    raise SystemExit(0 if report["status"] == "PASS" else 1)
