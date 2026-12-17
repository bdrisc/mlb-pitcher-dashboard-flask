"""Local-only official MLB regular-season ERA cache; never fetch in a web request."""
import json
import logging
import math
import os
import tempfile
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from flask import current_app

LOG = logging.getLogger(__name__)
URL = "https://statsapi.mlb.com/api/v1/stats"
MIN_COMPARISON_OUTS = 150  # 50 IP; display all defined ERA values.


def cache_path(instance_path, season):
    return Path(instance_path) / f"official_era_{season}.json"


def _local_allowed():
    return not (
        current_app.config.get("APP_ENV") == "production"
        or current_app.config.get("PUBLIC_HITTER_SNAPSHOT_DIR")
        or current_app.config.get("HUB_PUBLIC_FRAME_ORIGIN")
    )


def normalize_split(split, season):
    if str(split.get("season")) != str(season):
        raise ValueError("Unexpected MLB season")
    if split.get("sport", {}).get("id", 1) != 1:
        raise ValueError("Unexpected sport")
    pid = split["player"]["id"]
    stat = split["stat"]
    outs, er = stat["outs"], stat["earnedRuns"]
    if type(pid) is not int or pid <= 0 or type(outs) is not int or type(er) is not int or min(outs, er) < 0:
        raise ValueError("Invalid MLB player ID or counting stats")
    if outs == 0:
        return str(pid), {"era": None, "outs": outs, "earned_runs": er}
    era = Decimal(str(stat["era"]))
    expected = (Decimal(27) * er / outs).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if not era.is_finite() or abs(era - expected) > Decimal("0.01"):
        raise ValueError(f"Published ERA does not reconcile for {pid}")
    return str(pid), {"era": float(era), "outs": outs, "earned_runs": er}


def acquire(season, fetch=None):
    """Require a complete, unique MLBAM leaderboard; refuse partial replacements."""
    if fetch is None:
        def fetch(params):
            request = Request(URL + "?" + urlencode(params), headers={"User-Agent": "MLB-Pitch-Dashboard/1.0"})
            with urlopen(request, timeout=45) as response:
                return json.load(response)
    records = {}
    offset = 0
    total = None
    while True:
        payload = fetch(dict(stats="season", group="pitching", season=season, sportIds=1,
                             gameType="R", playerPool="ALL", limit=200, offset=offset))
        groups = payload["stats"]
        if len(groups) != 1 or groups[0]["group"]["displayName"].lower() != "pitching" or groups[0]["type"]["displayName"].lower() != "season":
            raise ValueError("Unexpected MLB stats response")
        group = groups[0]
        reported = int(group["totalSplits"])
        if total is None:
            total = reported
        if reported != total or total < 400 or total > 3000:
            raise ValueError("Unexpected or changing MLB leaderboard size")
        splits = group["splits"]
        if not splits or len(splits) > 200:
            raise ValueError("Incomplete MLB leaderboard page")
        for split in splits:
            pid, row = normalize_split(split, season)
            if pid in records:
                raise ValueError("Duplicate MLBAM ID; refusing team splits or repeated pages")
            records[pid] = row
        offset += len(splits)
        if offset >= total:
            if offset != total or len(records) != total:
                raise ValueError("MLB leaderboard total mismatch")
            break
    return {"schema_version": 1, "source": "MLB Stats API", "season": season,
            "sport_id": 1, "game_type": "R", "records": records}


def write_cache(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".era-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True, allow_nan=False)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@lru_cache(maxsize=8)
def _read(path, stamp, season):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if (payload.get("schema_version") != 1 or payload.get("source") != "MLB Stats API"
            or payload.get("season") != season or payload.get("sport_id") != 1
            or payload.get("game_type") != "R" or not isinstance(payload.get("records"), dict)):
        raise ValueError("Invalid ERA cache scope")
    return payload["records"]


def local_era(pid, season):
    if not _local_allowed():
        return None
    path = cache_path(current_app.instance_path, season)
    try:
        row = _read(str(path), path.stat().st_mtime_ns, season).get(str(pid))
        if not isinstance(row, dict):
            return None
        value, outs, er = row.get("era"), row.get("outs"), row.get("earned_runs")
        if type(outs) is not int or type(er) is not int or min(outs, er) < 0:
            raise ValueError("Invalid cached counts")
        if outs == 0:
            return {"era": None, "era_qualified": False}
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError("Invalid cached ERA")
        expected = (Decimal(27) * er / outs).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if abs(Decimal(str(value)) - expected) > Decimal("0.01"):
            raise ValueError("Cached ERA does not reconcile")
        return {"era": value, "era_qualified": outs >= MIN_COMPARISON_OUTS}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, KeyError):
        LOG.warning("Local official ERA cache unavailable or invalid")
        return None
