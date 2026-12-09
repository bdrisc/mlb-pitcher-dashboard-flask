"""Narrow numerical equivalence policy for legacy raw pitch-role RV values.

No rounding of API data. Never applies to tunneling, charts, ranks, sample
counts, qualification, ordering, or any other profile field.
"""

import math
import re

ABS_TOL = 1e-12
ARSENAL = re.compile(
    r"/arsenal/(0|[1-9][0-9]*)/role_values/(run_value_per_100|expected_run_value_per_100)/value"
)
TABLE = re.compile(r"/pitch_roles/rows/([56])/cells/(0|[1-9][0-9]*)/value")
METRICS = {"5": "run_value_per_100", "6": "expected_run_value_per_100"}


def identity(path):
    m = ARSENAL.fullmatch(path)
    if m:
        return (m[1], m[2]), "arsenal"
    m = TABLE.fullmatch(path)
    if m:
        return (m[2], METRICS[m[1]]), "table"
    return None, None


def evaluate(differences):
    """Fail closed on truncated diagnostics, unexpected paths or material drift."""
    result = {
        "policy": "legacy-role-rv-roundoff-1",
        "absolute_tolerance": ABS_TOL,
        "exact_match": False,
        "equivalent": False,
        "max_absolute_difference": None,
        "accepted_differences": 0,
        "reason": None,
    }
    try:
        if set(differences) != {"profile", "charts"}:
            raise ValueError("Unexpected dashboard comparison types")
        p, c = differences["profile"], differences["charts"]
        if any(c[k] != 0 for k in ("total", "numeric", "other")) or c["examples"]:
            raise ValueError("Chart differences must be zero")
        if p["other"] != 0 or p["numeric"] != p["total"] or len(p["examples"]) != p["total"]:
            raise ValueError("Nonnumeric or incomplete profile diagnostics")
        groups = {}
        paths = set()
        gaps = []
        for item in p["examples"]:
            path = item["path"]
            key, location = identity(path)
            a, b = item["before"], item["after"]
            if key is None or path in paths:
                raise ValueError("Unexpected or duplicate profile difference: " + path)
            paths.add(path)
            if type(a) is not float or type(b) is not float or not all(map(math.isfinite, (a, b))):
                raise ValueError("Nonfinite or non-float role value")
            gap = abs(a - b)
            if not 0 < gap <= ABS_TOL or gap != item["absolute_difference"]:
                raise ValueError("Role difference exceeds numerical policy or is inconsistent")
            gaps.append(gap)
            groups.setdefault(key, {})[location] = (a, b)
        for key, group in groups.items():
            if set(group) != {"arsenal", "table"} or group["arsenal"] != group["table"]:
                raise ValueError("Duplicated role values do not agree: " + str(key))
        result.update(
            exact_match=not paths,
            equivalent=True,
            max_absolute_difference=max(gaps, default=0.0),
            accepted_differences=len(paths),
            unique_role_values=len(groups),
        )
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        result["reason"] = str(exc)
    return result
