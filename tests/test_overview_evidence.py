from app.services.overview_contract import card
from app.services.overview_evidence import apply_history


def test_evidence_requires_matching_current_value_source_and_qualification():
    row = card("era", "ERA", 2.5, 2, "Official MLB Stats API season ERA", qualified=True)
    pair = {"current": 2.5, "previous": 3.1, "source": "MLB Stats API"}
    evidence = {"comparisons": {"era": pair}}
    assert apply_history([row], evidence, "pitcher", 2026)[0]["previous"] == {
        "season": 2025,
        "value": 3.1,
        "change": -0.6,
    }
    for changes in ({"qualified": False}, {"source": "other"}, {"value": 2.6}):
        invalid = {**row, **changes}
        invalid.pop("previous", None)
        assert "previous" not in apply_history([invalid], evidence, "pitcher", 2026)[0]


def test_evidence_never_uses_wrong_year_or_unsupported_models():
    row = card("decision_plus", "Decision+", 120, 0, "model", qualified=True)
    evidence = {"comparisons": {"decision_plus": {"current": 120, "previous": 100}}}
    assert "previous" not in apply_history([row], evidence, "hitter", 2026)[0]
    row = card("era", "ERA", 2.5, 2, "Official MLB Stats API season ERA", qualified=True)
    assert "previous" not in apply_history([row], {}, "pitcher", 2025)[0]


def test_detail_history_requires_certified_scope_and_sample():
    from app.services.overview_evidence import performance_history

    evidence = {
        "pitch_rows": 1000,
        "comparisons": {
            "whiff_pct": {"current": 25.1, "previous": 27.2, "source": "pitcher_profile"},
            "stuff_plus": {"current": 110, "previous": 100, "source": "fangraphs"},
            "barrel_pct": {"current": 4, "previous": 5, "source": "wrong"},
        },
    }
    result = performance_history(evidence, "pitcher", 2026)
    assert set(result) == {"whiff_pct"}
    assert result["whiff_pct"]["pitch_rows"] == 1000
    assert result["whiff_pct"]["season"] == 2025
    assert performance_history(evidence, "pitcher", 2025) == {}
    assert performance_history({**evidence, "pitch_rows": None}, "pitcher", 2026) == {}
