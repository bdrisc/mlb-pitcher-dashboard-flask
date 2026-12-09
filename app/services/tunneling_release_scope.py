"""Local simulation of the existing public 2026 top-100 coverage contract.

This is not production authorization. Never use it to expose the full candidate
on a public host. Keep the original league summary as the percentile reference.
"""

import json
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

COHORT_PATH = Path(__file__).resolve().parents[2] / "data" / "public_release_2026_top100.json"


@lru_cache(maxsize=1)
def public_cohort():
    raw = COHORT_PATH.read_bytes()
    source = json.loads(raw)
    if (
        source.get("release") != "public-2026-top100"
        or source.get("season") != 2026
        or source.get("pitchers") != 100
    ):
        raise ValueError("Unexpected public cohort definition")
    rows = source["cohort"]
    counts = {str(r["mlbam_id"]): r["pitch_rows"] for r in rows}
    if len(rows) != 100 or len(counts) != 100 or sum(counts.values()) != source["pitch_rows"]:
        raise ValueError("Invalid public cohort")
    return counts, sha256(raw).hexdigest()


def restrict_candidate(manifest, files, counts):
    """Require the exact public count for every selected pitcher; no partial scope."""
    selected = {k: v for k, v in files.items() if k[0] == "2026" and k[1] in counts}
    if {k[1]: v["rows"] for k, v in selected.items()} != counts:
        raise ValueError("Public pitcher-season coverage mismatch")
    # Only the replay index is restricted. Reference calculations use the
    # original canonical summary before any selection.
    view = {**manifest, "files": list(selected.values())}
    view["coverage"] = "public100-rehearsal"
    view["index_status"] = {
        **manifest["index_status"],
        "mode": "public100-rehearsal",
        "seasons": [{"season": 2026, "rows": sum(counts.values())}],
    }
    # No league leaderboard download through the restricted replay adapter.
    view.pop("leaderboards", None)
    return view, selected
