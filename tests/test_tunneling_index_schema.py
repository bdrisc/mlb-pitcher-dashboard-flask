"""Compact index v1 writer/reader contract: distinct metric sentinels."""

import gzip
import importlib
import json
from pathlib import Path

import pandas as pd
import pytest

from app.services.filters import PitchFilters
from app.services.tunneling_filter_index import select_index, validate_payload

# Deliberately independent literal: never derive expected positions from the
# production schema, so a shared accidental reorder fails this regression.
V1 = (
    "angle_150",
    "angle_distance",
    "xz_distance",
    "mean_150",
    "peak_150",
    "rate_150",
    "plate_sep",
    "gain",
    "flight_delta",
)


def test_writer_reader_contract(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    writer = importlib.import_module("tunneling_filter_index")
    rows = [
        dict(
            game_pk=100,
            at_bat_number=1,
            pitch_number=i,
            game_year=2026,
            pitcher=123,
            batter=456,
            player_name="Test Pitcher",
            game_date="2026-05-02",
            pitch_type=t,
            stand="L",
            balls=0,
            strikes=i - 1,
            inning_topbot="Top",
            home_team="BOS",
            away_team="NYY",
            description="ball",
        )
        for i, t in ((1, "FF"), (2, "SL"))
    ]
    fields = list(rows[0])
    raw = gzip.compress(
        json.dumps(
            {
                "schema": "tunneling-export-1",
                "fields": fields,
                "rows": [[r[k] for k in fields] for r in rows],
            }
        ).encode()
    )
    shard = {"season": 2026, "pitcher": 123, "rows": 2, "gzip_sha256": "a" * 64}
    values = {m: float(i) for i, m in enumerate(V1, 1)}
    features = pd.DataFrame([dict(game=100, pa=1, pn=2, batter=456, unusual=0, **values)])
    reference = {"pairs": 1, "metrics": {m: {"value": v, "n": 1} for m, v in values.items()}}
    packed, n, p = writer.encode(shard, raw, features, reference)
    assert (n, p) == (2, 1)
    data = json.loads(gzip.decompress(packed))
    assert tuple(data["metrics"]) == V1
    assert data["pairs"] == [["100:1:2", *values.values()]]
    entry = {
        "season": 2026,
        "pitcher": 123,
        "source_shard_sha256": "a" * 64,
        "source_rows": 2,
        "actual_pitches": 2,
        "pairs": 1,
    }
    validate_payload(data, entry, reference)
    result, scope = select_index(data, PitchFilters(pitch_types=("SL",)))
    assert result["metrics"] == reference["metrics"]
    assert scope == {"current": ["100:1:2"], "previous": {"100:1:2": "100:1:1"}}
    empty, scope = select_index(data, PitchFilters(pitch_types=("FF",)))
    assert empty["pairs"] == 0 and scope["previous"] == {}
    assert all(v == {"value": None, "n": 0} for v in empty["metrics"].values())
    data["metrics"][0], data["metrics"][1] = data["metrics"][1], data["metrics"][0]
    with pytest.raises(ValueError, match="metric-column order"):
        validate_payload(data, entry, reference)
