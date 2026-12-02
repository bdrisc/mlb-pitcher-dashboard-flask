"""Frozen, audited Savant full-season xwOBA. Never use for filtered samples."""

import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def load_reference():
    path = Path(__file__).resolve().parents[1] / "published_xwoba_2025_2026.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))["records"]


def published_full_xwoba(pitcher_id, filters, overview, metrics):
    if filters.season not in (2025, 2026) or filters.to_dict() != {"season": filters.season}:
        return None
    r = load_reference().get(f"{pitcher_id}-{filters.season}")
    if not r:
        return None
    if (
        overview["pitch_count"] != r["pitch_rows"]
        or overview["regular_pitch_rows"] != r["pitch_rows"]
        or overview["plate_appearances"] != r["local_pa"]
        or metrics["xwoba_eligible_pa"] != r["eligible_pa"]
        or metrics["xwoba_scored_pa"] != r["scored_pa"]
    ):
        return None
    return r["xwoba"]
