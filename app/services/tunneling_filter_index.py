"""Read-only compact filter index for the accepted classification-aligned release.

No trajectory fitting in the request path. The full raw replay shards and the
original geometry engine remain separate. Never serve index files as assets.
"""

import gzip
import json
import math
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from .tunneling_index_schema import FILTER_FIELDS, METRICS, SCHEMA
from .tunneling_scope import FEATURE_SHA256, matches

INDEX_SHA = "09f5b8edc92785dcd3381bdc296ecf387bf496502392fcfbfcb53fe78c130a77"
SOURCE_SHA = "30ae7dd66778ecf12e877f0347622d238bf2d4b13dce24ace775e9b56eac73d8"
SUMMARY_SHA = "c5e60b15f050cbf9e816676e07cd13c9344c49314f4dffe16b3019f2faf391a7"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def checked(root, relative, digest, size=None):
    path = (root / relative).resolve()
    require(path.is_relative_to(root), "Index path escapes root")
    raw = path.read_bytes()
    require(sha256(raw).hexdigest() == digest, "Filter index checksum mismatch")
    require(size is None or len(raw) == size, "Filter index size mismatch")
    return raw


@lru_cache(maxsize=1)
def index_manifest(root, source_digest, summary_digest):
    root = Path(root).resolve(strict=True)
    require(
        source_digest == SOURCE_SHA and summary_digest == SUMMARY_SHA,
        "Filter index source release mismatch",
    )
    m = json.loads(checked(root, "manifest.json", INDEX_SHA))
    require(
        (
            m["schema"],
            m["status"],
            m["source_manifest_sha256"],
            m["source_summary_sha256"],
            m["feature_code_sha256"],
        )
        == (SCHEMA, "PASS", SOURCE_SHA, SUMMARY_SHA, FEATURE_SHA256),
        "Filter index provenance mismatch",
    )
    files = {(str(r["season"]), str(r["pitcher"])): r for r in m["files"]}
    require(
        len(files) == len(m["files"]) == 1741
        and sum(r["source_rows"] for r in files.values()) == 1424023
        and sum(r["pairs"] for r in files.values()) == 1056650,
        "Filter index population mismatch",
    )
    return files


def aggregate(pairs, name):
    # The index stores exact finite float32 cache values as JSON numbers.
    # math.fsum computes the same mean in double precision without pandas frames.
    result = {}
    for i, key in enumerate(METRICS, 1):
        values = [r[i] for r in pairs if r[i] is not None]
        result[key] = {
            "value": math.fsum(values) / len(values) if values else None,
            "n": len(values),
        }
    return {
        "name": name,
        "pairs": len(pairs),
        "coverage_150": result["angle_150"]["n"] / len(pairs) if pairs else None,
        "metrics": result,
    }


def validate_payload(data, entry, reference):
    require(
        (
            data["schema"],
            data["season"],
            data["pitcher"],
            data["source_shard_sha256"],
            data["source_rows"],
        )
        == (
            SCHEMA,
            entry["season"],
            entry["pitcher"],
            entry["source_shard_sha256"],
            entry["source_rows"],
        ),
        "Filter index shard identity mismatch",
    )
    require(
        tuple(data["filter_fields"]) == FILTER_FIELDS, "Filter index filter-column order mismatch"
    )
    require(tuple(data["metrics"]) == METRICS, "Filter index metric-column order mismatch")
    pitches, pairs = data["pitches"], data["pairs"]
    require(
        len(pitches) == entry["actual_pitches"] and len(pairs) == entry["pairs"],
        "Filter index row counts mismatch",
    )
    require(
        all(len(r) == len(FILTER_FIELDS) for r in pitches)
        and all(len(r) == len(METRICS) + 1 for r in pairs),
        "Filter index row width mismatch",
    )
    keys = {r[0] for r in pitches}
    require(
        len(keys) == len(pitches) and len({r[0] for r in pairs}) == len(pairs),
        "Duplicate index pitch or pair key",
    )
    for r in pairs:
        k = r[0]
        prefix, pn = k.rsplit(":", 1)
        require(
            k in keys and prefix + ":" + str(int(pn) - 1) in keys,
            "Filter index predecessor missing",
        )
        require(
            all(v is None or (type(v) in (int, float) and math.isfinite(v)) for v in r[1:]),
            "Nonfinite filter index metric",
        )
    full = aggregate(pairs, data["name"])
    if reference is None:
        require(not pairs, "Unexpected unreferenced pairs")
    else:
        require(full["pairs"] == reference["pairs"], "Index reference pair count mismatch")
        for k in METRICS:
            a, b = full["metrics"][k], reference["metrics"][k]
            require(
                a["n"] == b["n"]
                and (
                    (a["value"] is None and b["value"] is None)
                    or (
                        a["value"] is not None
                        and b["value"] is not None
                        and math.isclose(a["value"], b["value"], rel_tol=2e-6, abs_tol=2e-6)
                    )
                ),
                "Index reference metric mismatch: " + k,
            )


def select_index(data, filters):
    matching = {r[0] for r in data["pitches"] if matches(dict(zip(FILTER_FIELDS, r)), filters)}
    selected = [r for r in data["pairs"] if r[0] in matching]
    previous = {}
    for row in selected:
        k = row[0]
        prefix, pn = k.rsplit(":", 1)
        previous[k] = prefix + ":" + str(int(pn) - 1)
    return aggregate(selected, data["name"]), {"current": sorted(matching), "previous": previous}


# No large decoded-shard cache. One request loads only a compact pitcher-season,
# validates its contents, aggregates, then releases it. This avoids retaining
# twelve full geometry shards or 24 large response objects under memory pressure.
def indexed_season(root, source_digest, summary_digest, season, pitcher, shard, filters, reference):
    root = Path(root).resolve(strict=True)
    entry = index_manifest(root, source_digest, summary_digest)[(str(season), str(pitcher))]
    require(
        entry["source_shard_sha256"] == shard["gzip_sha256"]
        and entry["source_rows"] == shard["rows"],
        "Index/replay shard mismatch",
    )
    raw = checked(
        root,
        Path(str(season)) / (str(pitcher) + ".json.gz"),
        entry["gzip_sha256"],
        entry["gzip_bytes"],
    )
    data = json.loads(gzip.decompress(raw))
    validate_payload(data, entry, reference)
    return select_index(data, filters)
