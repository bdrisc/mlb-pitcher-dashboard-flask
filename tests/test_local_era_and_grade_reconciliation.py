from app.services.grade_reconciliation import reconcile_grades
from app.services.official_era import normalize_split, acquire, write_cache, local_era, cache_path
import pytest


def split(pid=100, season=2026, outs=300, er=40, era="3.60"):
    return {"player": {"id": pid}, "season": str(season), "sport": {"id": 1},
            "stat": {"outs": outs, "earnedRuns": er, "era": era}}


def test_era_reconciliation_and_zero_outs():
    assert normalize_split(split(), 2026)[1]["era"] == 3.6
    assert normalize_split(split(outs=0, er=1, era="-.--"), 2026)[1]["era"] is None
    assert normalize_split(split(er=0, era="0.00"), 2026)[1]["era"] == 0
    with pytest.raises(ValueError):
        normalize_split(split(era="3.99"), 2026)
    with pytest.raises(ValueError):
        normalize_split(split(season=2025), 2026)


def test_complete_paged_acquisition_and_duplicate_rejection():
    def response(params):
        off = params["offset"]
        return {"stats": [{"group": {"displayName": "pitching"}, "type": {"displayName": "season"},
                           "totalSplits": 401, "splits": [split(pid=i+1) for i in range(off, min(off+200, 401))]}]}
    assert len(acquire(2026, response)["records"]) == 401
    def duplicate(params):
        return response({**params, "offset": 0})
    with pytest.raises(ValueError):
        acquire(2026, duplicate)


def test_local_cache_scope(app, tmp_path, monkeypatch):
    monkeypatch.setattr(app, "instance_path", str(tmp_path))
    payload = {"schema_version": 1, "source": "MLB Stats API", "season": 2026,
               "sport_id": 1, "game_type": "R", "records": {"100": normalize_split(split(), 2026)[1]}}
    write_cache(cache_path(tmp_path, 2026), payload)
    with app.app_context():
        app.config["APP_ENV"] = "development"
        assert local_era(100, 2026) == {"era": 3.6, "era_qualified": True}
        assert local_era(100, 2025) is None
        app.config["APP_ENV"] = "production"
        assert local_era(100, 2026) is None


def grades(st=None):
    return {"pitches": {"SL": 118, "ST": st, "FF": 101},
            "pitch_location": {"SL": 104}, "pitch_pitching": {"SL": 112}}


def test_family_references_never_become_exact_grades():
    for pitch in ("SL", "ST", "SV"):
        exact, refs = reconcile_grades(pitch, {"SL", "ST", "SV"}, grades())
        assert exact["stuff_plus"] is None
        assert refs["stuff_plus"]["value"] == 118
        assert refs["location_plus"]["value"] == 104
        assert refs["pitching_plus"]["value"] == 112
    exact, refs = reconcile_grades("ST", {"ST"}, grades())
    assert exact["stuff_plus"] is None and refs["stuff_plus"]["value"] == 118
    exact, refs = reconcile_grades("SL", {"SL"}, grades())
    assert exact["stuff_plus"] == 118 and refs == {}
    exact, refs = reconcile_grades("FF", {"SL", "ST"}, grades())
    assert exact["stuff_plus"] == 101 and refs == {}


def test_per_metric_separate_sweeper_grade_takes_precedence():
    exact, refs = reconcile_grades("ST", {"SL", "ST"}, grades(st=125))
    assert exact["stuff_plus"] == 125 and "stuff_plus" not in refs
    assert refs["location_plus"]["value"] == 104
    exact, refs = reconcile_grades("SL", {"SL", "ST"}, grades(st=125))
    assert exact["stuff_plus"] == 118 and "stuff_plus" not in refs
    assert exact["location_plus"] is None
