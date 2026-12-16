"""Compact, read-only season overview; no duplicate metric formulas."""
from math import isfinite


def finite(value):
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and isfinite(value)
    )


def card(key, label, value, digits, source, *, qualified=False, side=None, suffix=""):
    return {
        "key": key,
        "label": label,
        "value": value if finite(value) else None,
        "digits": digits,
        "source": source,
        "qualified": bool(qualified and finite(value)),
        "side": side,
        "suffix": suffix,
    }


def compare_cards(current, previous, prior_season):
    """Only compare identical metric definitions and independently qualified rows."""
    lookup = {(row["key"], row["side"]): row for row in previous}
    for row in current:
        old = lookup.get((row["key"], row["side"]))
        if (
            old
            and row["qualified"]
            and old["qualified"]
            and row["source"]
            and row["source"] == old["source"]
            and row["digits"] == old["digits"]
            and row["suffix"] == old["suffix"]
        ):
            row["previous"] = {
                "season": prior_season,
                "value": old["value"],
                "change": round(row["value"] - old["value"], row["digits"]),
            }
    return current
