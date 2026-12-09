from copy import deepcopy

import pytest

from scripts.tunneling_legacy_roundoff import evaluate


def differences():
    a, b = 1.3987283236994215, 1.398728323699423
    examples = [
        {"path": p, "before": a, "after": b, "absolute_difference": abs(a - b)}
        for p in (
            "/arsenal/0/role_values/run_value_per_100/value",
            "/pitch_roles/rows/5/cells/0/value",
        )
    ]
    return {
        "profile": {"total": 2, "numeric": 2, "other": 0, "examples": examples},
        "charts": {"total": 0, "numeric": 0, "other": 0, "examples": []},
    }


def test_only_paired_legacy_roundoff_is_accepted():
    result = evaluate(differences())
    assert result["equivalent"] and not result["exact_match"]
    assert result["accepted_differences"] == 2 and result["unique_role_values"] == 1
    assert result["max_absolute_difference"] < 1e-12


def test_exact_response_is_still_distinguished():
    d = differences()
    d["profile"] = deepcopy(d["charts"])
    r = evaluate(d)
    assert r["equivalent"] and r["exact_match"]


@pytest.mark.parametrize(
    "case",
    [
        "material",
        "unexpected",
        "rank",
        "count",
        "truncated",
        "duplicate",
        "inconsistent",
        "chart",
        "nonfinite",
        "missing_copy",
        "other",
    ],
)
def test_unexpected_or_material_changes_fail(case):
    d = differences()
    p = d["profile"]
    x, y = p["examples"]
    if case == "material":
        for e in (x, y):
            e["after"] += 1e-9
            e["absolute_difference"] = abs(e["before"] - e["after"])
    elif case == "unexpected":
        x["path"] = "/tunneling/metrics/angle_150/value"
    elif case == "rank":
        x["path"] = "/pitch_roles/rows/5/cells/0/percentile"
    elif case == "count":
        x["path"] = "/pitch_roles/rows/5/cells/0/sample"
    elif case == "truncated":
        p["total"] = p["numeric"] = 3
    elif case == "duplicate":
        y["path"] = x["path"]
    elif case == "inconsistent":
        y["after"] += 1e-14
        y["absolute_difference"] = abs(y["before"] - y["after"])
    elif case == "chart":
        d["charts"] = deepcopy(p)
    elif case == "nonfinite":
        x["after"] = float("inf")
    elif case == "missing_copy":
        p["examples"].pop()
        p["total"] = p["numeric"] = 1
    elif case == "other":
        p["other"] = 1
    assert not evaluate(d)["equivalent"]
