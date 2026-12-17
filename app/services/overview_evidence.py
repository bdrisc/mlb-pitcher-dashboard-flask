"""Read explicitly configured, checksum-pinned overview evidence; never publish private files."""

import hashlib
import json
import logging
import os
from functools import lru_cache
from math import isclose, isfinite
from pathlib import Path

from flask import current_app

LOG = logging.getLogger(__name__)
SOURCES = {
    "hitter": {
        "wrc_plus": ("fangraphs", "FanGraphs published season"),
        "woba_fg_weights": ("hitter_analysis", "existing hitter woba_fg_weights"),
    },
    "pitcher": {
        "era": ("MLB Stats API", "Official MLB Stats API season ERA"),
        "xera": ("savant", "Baseball Savant published xERA"),
        "k_minus_bb_pct": ("pitcher_profile", "Existing pitcher K-BB% calculation"),
    },
}


def finite(value):
    return type(value) in (int, float) and isfinite(value)


@lru_cache(maxsize=4)
def _read(path, digest, stamp, role, edition):
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Overview evidence checksum mismatch")
    data = json.loads(raw)
    if (
        data.get("schema_version") != 1
        or data.get("role") != role
        or data.get("edition") != edition
        or not isinstance(data.get("records"), dict)
    ):
        raise ValueError("Overview evidence scope mismatch")
    return data["records"]


def record(role, pid, year):
    path = os.getenv("T1_OVERVIEW_EVIDENCE_PATH")
    digest = os.getenv("T1_OVERVIEW_EVIDENCE_SHA256")
    # Production and sealed public hitter snapshots must never consume private data.
    public = (
        current_app.config.get("APP_ENV") == "production"
        or bool(current_app.config.get("PUBLIC_HITTER_SNAPSHOT_DIR"))
        or bool(current_app.config.get("HUB_PUBLIC_FRAME_ORIGIN"))
    )
    edition = "public" if public else "private"
    try:
        if public and not path and not digest:
            # Packaged release-only sidecar; private evidence remains opt-in.
            bundled = Path(__file__).resolve().parents[1] / "tier1_public_overview.json"
            path = str(bundled)
            digest = bundled.with_suffix(".sha256").read_text(encoding="ascii").strip()
        if not path or not digest:
            return {}
        file = Path(path)
        rows = _read(str(file), digest, file.stat().st_mtime_ns, role, edition)
        row = rows.get(f"{year}:{pid}", {})
        return row if isinstance(row, dict) else {}
    except (OSError, ValueError, TypeError, KeyError):
        LOG.warning("Overview evidence unavailable or incompatible")
        return {}


def apply_history(cards, evidence, role, year):
    if year != 2026:
        return cards
    pairs = evidence.get("comparisons", {})
    if not isinstance(pairs, dict):
        return cards
    for row in cards:
        key = row["key"]
        entry = pairs.get(key)
        if key not in SOURCES[role] or not isinstance(entry, dict):
            continue
        source, live_source = SOURCES[role][key]
        if (
            not row["qualified"]
            or row["side"] is not None
            or row["source"] != live_source
            or entry.get("source") != source
            or not finite(entry.get("current"))
            or not finite(entry.get("previous"))
            or not finite(row["value"])
            or not isclose(row["value"], entry["current"], rel_tol=0, abs_tol=1e-9)
        ):
            continue
        row["previous"] = {
            "season": 2025,
            "value": entry["previous"],
            "change": round(row["value"] - entry["previous"], row["digits"]),
        }
    return cards


# Explicitly supported, independently qualified season comparison cells.
DETAIL_SOURCES = {
    "hitter": {
        **dict.fromkeys(
            (
                "woba_fg_weights",
                "bb_pct",
                "chase_pct",
                "whiff_pct",
                "z_contact_pct",
                "barrel_pct",
                "hard_hit_pct",
            ),
            "hitter_analysis",
        ),
        "xwoba": "published_baseball_savant",
    },
    "pitcher": {
        **dict.fromkeys(
            ("k_minus_bb_pct", "walk_pct", "whiff_pct", "hard_hit_pct", "barrel_pct"),
            "pitcher_profile",
        ),
        "xera": "savant",
        "xwoba_against": "savant",
    },
}


def performance_history(evidence, role, year):
    """Return only certified display pairs; clients reconcile applied sample and value."""
    if year != 2026:
        return {}
    pairs = evidence.get("comparisons", {})
    pitches = evidence.get("pitch_rows")
    if not isinstance(pairs, dict) or type(pitches) is not int or pitches <= 0:
        return {}
    result = {}
    for key, source in DETAIL_SOURCES[role].items():
        pair = pairs.get(key)
        if (
            isinstance(pair, dict)
            and pair.get("source") == source
            and finite(pair.get("current"))
            and finite(pair.get("previous"))
        ):
            result[key] = {
                "current": pair["current"],
                "previous": pair["previous"],
                "source": source,
                "season": 2025,
                "pitch_rows": pitches,
            }
    return result
