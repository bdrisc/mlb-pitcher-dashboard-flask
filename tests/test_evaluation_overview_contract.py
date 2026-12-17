from app.services.overview_contract import card, compare_cards


def test_qualified_comparison_and_percentage_point_delta():
    current = [card("kbb", "K-BB%", 20.1, 1, "same", qualified=True, suffix="%")]
    previous = [card("kbb", "K-BB%", 17.6, 1, "same", qualified=True, suffix="%")]
    assert compare_cards(current, previous, 2025)[0]["previous"] == {
        "season": 2025,
        "value": 17.6,
        "change": 2.5,
    }


def test_no_comparison_for_ineligible_missing_or_different_source():
    for old in (
        card("x", "X", 10, 0, "same"),
        card("x", "X", 10, 0, "different", qualified=True),
        card("x", "X", None, 0, "same", qualified=True),
    ):
        current = [card("x", "X", 12, 0, "same", qualified=True)]
        assert "previous" not in compare_cards(current, [old], 2025)[0]


def test_swing_scores_never_compare_opposite_sides():
    current = [card("c", "cSwing+", 110, 0, "model", qualified=True, side="L")]
    previous = [card("c", "cSwing+", 100, 0, "model", qualified=True, side="R")]
    assert "previous" not in compare_cards(current, previous, 2025)[0]


def test_missing_and_nonfinite_remain_unavailable():
    for value in (None, float("nan"), float("inf"), True):
        result = card("x", "X", value, 0, "same", qualified=True)
        assert result["value"] is None and not result["qualified"]
