from app.services.grade_reconciliation import reconcile_grades


def grades(st=None):
    return {
        "pitches": {"SL": 118, "ST": st, "FF": 101},
        "pitch_location": {"SL": 104},
        "pitch_pitching": {"SL": 112},
    }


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
