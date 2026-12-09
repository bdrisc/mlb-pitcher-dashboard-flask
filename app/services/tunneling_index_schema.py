"""Versioned compact filter index wire contract.

The v1 metric order is immutable: rows are positional, not keyed by metric.
Changing it requires a new format version and new accepted release hashes.
"""

SCHEMA = "tunneling-filter-index-1"
METRICS = (
    "angle_150",
    "angle_distance",
    "xz_distance",
    "mean_150",
    "peak_150",
    "rate_150",
    "plate_sep",
    "gain",
    "flight_delta",
)
FILTER_FIELDS = (
    "key",
    "game_date",
    "pitch_type",
    "stand",
    "balls",
    "strikes",
    "inning_topbot",
    "home_team",
    "away_team",
)
