from app.services.overview_contract import card
from app.services.overview_evidence import apply_history


def test_evidence_requires_matching_current_value_source_and_qualification():
    row = card("era", "ERA", 2.5, 2, "Official MLB Stats API season ERA", qualified=True)
    pair = {"current": 2.5, "previous": 3.1, "source": "MLB Stats API"}
    evidence = {"comparisons": {"era": pair}}
    assert apply_history([row], evidence, "pitcher", 2026)[0]["previous"] == {
        "season": 2025, "value": 3.1, "change": -0.6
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
