"""Expose provider family references without misrepresenting them as pitch-specific grades."""

SLIDER_FAMILY = frozenset(("SL", "ST", "SV"))
METRIC_MAP = {
    "stuff_plus": "pitches",
    "location_plus": "pitch_location",
    "pitching_plus": "pitch_pitching",
}


def reconcile_grades(pitch_type, season_types, grades):
    """Keep exact grades and separately identify non-separable slider-family references.

    Statcast counts are not proof of FanGraphs per-pitch classification. Even a
    single observed family member receives an explicitly labeled source reference,
    not a claimed independently measured grade. Separate ST grades take precedence.
    """
    exact, family = {}, {}
    for metric, key in METRIC_MAP.items():
        values = grades[key]
        direct = values.get(pitch_type)
        slider = values.get("SL")
        unresolved = {"SV"} & season_types
        if "ST" in season_types and values.get("ST") is None:
            unresolved.add("ST")
        if pitch_type == "SL" and unresolved:
            direct = None
        if pitch_type in SLIDER_FAMILY and direct is None and slider is not None:
            # A separately graded sweeper must not inherit the slider value.
            if pitch_type != "ST" or values.get("ST") is None:
                family[metric] = {
                    "value": slider,
                    "source_category": "SL",
                    "scope": "full_season_slider_family_reference",
                    "statcast_family_types": sorted(SLIDER_FAMILY & season_types),
                }
        exact[metric] = direct
    return exact, family
