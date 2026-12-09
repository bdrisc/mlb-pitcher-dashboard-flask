"""Filtered view of the pinned canonical tunneling engine.

Filters apply to the current (second) pitch, never to both pitches or to a
prefiltered sequence. Raw pitch identities are retained for replay.
"""

import gzip
import json
import math
from functools import lru_cache
from hashlib import sha256

import numpy as np

from .tunneling_engine.phase7_features import actual, pack_pairs

METRICS = (
    "xz_distance",
    "angle_150",
    "angle_distance",
    "mean_150",
    "plate_sep",
    "gain",
    "flight_delta",
    "peak_150",
    "rate_150",
)
FEATURE_SHA256 = "608529570aaf1249025d6701a8671863d0936bd88fc5ec7c09e51af198baaf1f"


def pitch_key(row):
    return f"{int(row['game_pk'])}:{int(row['at_bat_number'])}:{int(row['pitch_number'])}"


def int_or_none(value):
    try:
        n = float(value)
        return int(n) if math.isfinite(n) and n.is_integer() else None
    except (TypeError, ValueError, OverflowError):
        return None


def matches(row, filters):
    half = str(row.get("inning_topbot") or "").lower()
    venue = "home" if half == "top" else "away" if half in ("bot", "bottom") else None
    team = str(row.get(venue + "_team") or "").upper() if venue else None
    date = str(row.get("game_date") or "")
    balls, strikes = int_or_none(row.get("balls")), int_or_none(row.get("strikes"))
    return (
        (not filters.team or team == filters.team)
        and (not filters.home_away or venue == filters.home_away)
        and (not filters.pitch_types or row.get("pitch_type") in filters.pitch_types)
        and (not filters.batter_sides or row.get("stand") in filters.batter_sides)
        and (not filters.date_from or bool(date) and date >= filters.date_from.isoformat())
        and (not filters.date_to or bool(date) and date <= filters.date_to.isoformat())
        and (filters.balls is None or balls == filters.balls)
        and (filters.strikes is None or strikes == filters.strikes)
        and (not filters.count_pairs or (balls, strikes) in filters.count_pairs)
    )


@lru_cache(maxsize=12)
def load_shard(root, season, pitcher, digest, expected_rows):
    path = (root / "assets" / "pitches" / str(season) / (str(pitcher) + ".json.gz")).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Shard path escapes candidate")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Pitch shard checksum mismatch")
    data = json.loads(gzip.decompress(raw))
    fields = data["fields"]
    if (
        data["schema"] != "tunneling-export-1"
        or len(data["rows"]) != expected_rows
        or len(set(fields)) != len(fields)
    ):
        raise ValueError("Pitch shard schema/count mismatch")
    rows = []
    for values in data["rows"]:
        if len(values) != len(fields):
            raise ValueError("Malformed pitch row")
        row = dict(zip(fields, values))
        if int(row["game_year"]) != int(season) or int(row["pitcher"]) != int(pitcher):
            raise ValueError("Pitch shard identity mismatch")
        rows.append(row)
    rows.sort(key=lambda r: (int(r["game_pk"]), int(r["at_bat_number"]), int(r["pitch_number"])))
    if len({pitch_key(r) for r in rows}) != len(rows):
        raise ValueError("Duplicate pitch identity")
    return rows


def _aggregate(frame, name):
    pairs = len(frame)
    result = {}
    for key in METRICS:
        values = frame.loc[frame["unusual"].eq(0), key].dropna().to_numpy() if pairs else []
        # The Phase 7 cache writes 10 significant digits, then loads float32.
        # Match that input precision before aggregating; retain raw counts.
        values = np.asarray([float(format(float(v), ".10g")) for v in values], dtype=np.float32)
        if not np.isfinite(values).all():
            raise ValueError("Nonfinite metric")
        result[key] = {
            "value": float(values.mean(dtype=np.float64)) if len(values) else None,
            "n": len(values),
        }
    return {
        "name": name,
        "pairs": pairs,
        "coverage_150": result["angle_150"]["n"] / pairs if pairs else None,
        "metrics": result,
    }


def select_scope(rows, filters, reference=None):
    matching = {pitch_key(r) for r in rows if actual(r) and matches(r, filters)}
    frame, _ = pack_pairs(rows)
    # Validate the complete recomputation against the pinned full-season summary
    # before using any filtered result. A mismatch fails closed.
    name = rows[0].get("player_name", "") if rows else ""
    full = _aggregate(frame, name)
    if reference is None:
        if full["pairs"]:
            raise ValueError("Unexpected unreferenced consecutive pairs")
    else:
        if full["pairs"] != reference["pairs"]:
            raise ValueError("Canonical full-season pair count mismatch")
        for key in METRICS:
            a, b = full["metrics"][key], reference["metrics"][key]
            if a["n"] != b["n"] or (a["value"] is None) != (b["value"] is None):
                raise ValueError("Canonical metric coverage mismatch: " + key)
            if a["value"] is not None and not math.isclose(
                a["value"], b["value"], rel_tol=2e-6, abs_tol=2e-6
            ):
                raise ValueError("Canonical metric mean mismatch: " + key)
    keys = (
        [
            f"{int(g)}:{int(pa)}:{int(pn)}"
            for g, pa, pn in zip(frame["game"], frame["pa"], frame["pn"])
        ]
        if len(frame)
        else []
    )
    mask = [k in matching for k in keys]
    selected = frame.loc[mask] if len(frame) else frame
    previous = {}
    for k, keep in zip(keys, mask):
        if keep:
            prefix, pn = k.rsplit(":", 1)
            previous[k] = prefix + ":" + str(int(pn) - 1)
    return _aggregate(selected, name), {"current": sorted(matching), "previous": previous}


@lru_cache(maxsize=24)
def filtered_season(root, season, pitcher, digest, expected_rows, filters, reference_json):
    rows = load_shard(root, season, pitcher, digest, expected_rows)
    return select_scope(rows, filters, json.loads(reference_json))
