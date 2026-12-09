"""Physically scoped top-100 package adapter. No full candidate dependency.

Accept only the exact locally validated package. Verify inventory and metadata
on first use; verify the bytes of every requested shard before use. Production
activation is separate from this local rehearsal.
"""

import gzip
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .tunneling_filter_index import (
    FEATURE_SHA256,
    INDEX_SHA,
    SOURCE_SHA,
    SUMMARY_SHA,
    checked,
    require,
    select_index,
    validate_payload,
)
from .tunneling_release_scope import public_cohort

PACKAGE_SHA = "191b9b908831d7636fbd60ce6817fe1fde295af7fb6df4d66f40960bebdc0a36"
AUDIT_SHA = "18b05dff5b8c7e87d839aeda18e15e21421ff1e2ab68f4994144658ca1dc1db7"
SCOPE = "public100-rehearsal"
FIXED = {"index.html", "static_api.js", "assets/manifest.json", "assets/batter_names.json"}

# Git normalizes the checked-in cohort to LF on Linux. The accepted Windows
# package records the CRLF digest of precisely the same inventory.
COHORT_CRLF_SHA = "a3b8a7fe009ac46a0c4d4e986fbfd057893787f35199b02d8deeb2d8c16f1b9e"
COHORT_LF_SHA = "3e1d2ddb0b5dd88001159b5dc3a1a61e84a3537dfe0a02b8d81f3c3f70fc67e1"


def cohort_digest_matches(actual, expected):
    return actual == expected or (actual, expected) == (COHORT_LF_SHA, COHORT_CRLF_SHA)


def inventory(rows):
    result = {(str(r["season"]), str(r["pitcher"])): r for r in rows}
    require(len(result) == len(rows), "Duplicate scoped pitcher-season")
    return result


@dataclass(frozen=True)
class ScopedPackage:
    root: Path
    record: dict
    manifest: dict
    summary: dict
    files: dict
    indexes: dict

    def read(self, relative):
        e = self.record["files"][relative]
        return checked(self.root, relative, e["sha256"], e["bytes"])

    def asset(self, relative):
        allowed = FIXED | {f"assets/pitches/{y}/{p}.json.gz" for y, p in self.files}
        require(relative in allowed, "Not a public replay asset")
        return self.read("replay/" + relative)

    def filtered(self, season, pitcher, filters):
        key = str(season), str(pitcher)
        e = self.indexes[key]
        raw = self.read(f"server-only/filter-index/{key[0]}/{key[1]}.json.gz")
        data = json.loads(gzip.decompress(raw))
        validate_payload(data, e, self.summary["seasons"][key[0]][key[1]])
        return select_index(data, filters)


@lru_cache(maxsize=1)
def load_package(root, expected):
    root = Path(root).resolve(strict=True)
    require(expected == PACKAGE_SHA, "Unaccepted package manifest")
    record = json.loads(checked(root, "quarantine_manifest.json", expected))
    counts, cohort_digest = public_cohort()
    require(
        (
            record["schema"],
            record["status"],
            record["source_manifest_sha256"],
            record["source_summary_sha256"],
            record["source_index_manifest_sha256"],
        )
        == ("tunneling-quarantine-1", "PASS", SOURCE_SHA, SUMMARY_SHA, INDEX_SHA)
        and cohort_digest_matches(cohort_digest, record["cohort_sha256"]),
        "Scoped package provenance mismatch",
    )
    require(
        record["public_release_approved"] is False and record["deployment_enabled"] is False,
        "Unexpected rehearsal release flags",
    )
    require(
        (
            record["pitchers"],
            record["pitch_rows"],
            record["consecutive_pairs"],
            record["batter_names"],
            record["summary_rows"],
        )
        == (100, 259110, 192110, 644, 100),
        "Scoped package population mismatch",
    )
    paths = {"replay/" + r for r in FIXED}
    paths.update(
        {"server-only/summary.json", "server-only/filter-index/manifest.json", "DO_NOT_PUBLISH.txt"}
    )
    for pid in counts:
        paths.update(
            {
                f"replay/assets/pitches/2026/{pid}.json.gz",
                f"server-only/filter-index/2026/{pid}.json.gz",
            }
        )
    require(set(record["files"]) == paths, "Scoped package manifest inventory mismatch")
    disk = set()
    for path in root.rglob("*"):
        require(not path.is_symlink(), "Symlink in scoped package")
        if path.is_file():
            disk.add(path.relative_to(root).as_posix())
    require(disk == paths | {"quarantine_manifest.json"}, "Unexpected or missing package file")

    def meta(relative):
        e = record["files"][relative]
        return json.loads(checked(root, relative, e["sha256"], e["bytes"]))

    manifest = meta("replay/assets/manifest.json")
    summary = meta("server-only/summary.json")
    im = meta("server-only/filter-index/manifest.json")
    require(
        (manifest["schema"], manifest["status"], manifest["coverage"])
        == ("tunneling-export-1", "PASS", SCOPE)
        and "leaderboards" not in manifest,
        "Unexpected scoped replay manifest",
    )
    require(
        (summary["schema"], summary["scope"], summary["source_summary_sha256"])
        == ("tunneling-scoped-summary-1", SCOPE, SUMMARY_SHA),
        "Unexpected scoped summary",
    )
    require(
        (
            im["schema"],
            im["status"],
            im["coverage"],
            im["source_manifest_sha256"],
            im["source_summary_sha256"],
            im["source_index_manifest_sha256"],
            im["feature_code_sha256"],
        )
        == (
            "tunneling-filter-index-1",
            "PASS",
            SCOPE,
            SOURCE_SHA,
            SUMMARY_SHA,
            INDEX_SHA,
            FEATURE_SHA256,
        ),
        "Unexpected scoped index manifest",
    )
    files, indexes = inventory(manifest["files"]), inventory(im["files"])
    expected_keys = {("2026", p) for p in counts}
    require(files.keys() == indexes.keys() == expected_keys, "Scoped pitcher coverage mismatch")
    require(
        set(summary["seasons"]) == {"2026"} and set(summary["seasons"]["2026"]) == set(counts),
        "Scoped summary coverage mismatch",
    )
    require(
        summary["league_medians"] == {"2026": record["league_medians"]}, "League reference mismatch"
    )
    require(sum(e["pairs"] for e in indexes.values()) == 192110, "Scoped pair population mismatch")
    for (y, p), f in files.items():
        e = indexes[y, p]
        require(
            f["rows"] == e["source_rows"] == counts[p]
            and e["source_shard_sha256"] == f["gzip_sha256"]
            and e["pairs"] == summary["seasons"][y][p]["pairs"],
            "Scoped source binding mismatch",
        )
        for rel, entry in (
            (f"replay/assets/pitches/{y}/{p}.json.gz", f),
            (f"server-only/filter-index/{y}/{p}.json.gz", e),
        ):
            require(
                record["files"][rel]
                == {"sha256": entry["gzip_sha256"], "bytes": entry["gzip_bytes"]},
                "Scoped file hash binding mismatch",
            )
    return ScopedPackage(root, record, manifest, summary, files, indexes)
