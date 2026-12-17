"""Bounded FanGraphs leaderboard acquisition, isolated from the web process."""

import json
import sys
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd

from app.services.fangraphs_stuff import CATEGORIES


def normalize_response(payload, season):
    rows = payload.get("data")
    if not isinstance(rows, list) or not rows:
        raise ValueError("FanGraphs returned no leaderboard data.")
    if len(rows) != int(payload.get("totalCount", -1)):
        raise ValueError("FanGraphs returned an incomplete leaderboard; cached data preserved.")
    if not all(
        all(key in row for key in ("sp_stuff", "sp_location", "sp_pitching", "xMLBAMID"))
        for row in rows
    ):
        raise ValueError("FanGraphs leaderboard schema changed.")
    records = []
    for row in rows:
        if row.get("Season") != season:
            raise ValueError("FanGraphs returned an unexpected season.")
        if not row.get("xMLBAMID"):
            continue
        record = {
            "IDfg": row["playerid"],
            "mlb_id": row["xMLBAMID"],
            "Season": season,
            "Stuff+": row["sp_stuff"],
            "Location+": row["sp_location"],
            "Pitching+": row["sp_pitching"],
        }
        for category in CATEGORIES:
            source_category = "FF" if category == "FA" else category
            for prefix, code in (("Stf+", "s"), ("Loc+", "l"), ("Pit+", "p")):
                record[f"{prefix} {category}"] = row.get(f"sp_{code}_{source_category}")
        records.append(record)
    return pd.DataFrame(records)


def fetch_grades(season):
    """Fetch the full season, rejecting incomplete or unstable pagination."""
    from time import sleep

    page_size = 100
    rows, fg_ids, mlb_ids = [], set(), set()
    total = None
    for page in range(1, 31):
        params = dict(
            pos="all",
            stats="pit",
            lg="all",
            qual=0,
            type=36,
            season=season,
            season1=season,
            ind=0,
            month=0,
            team=0,
            rost=0,
            pageitems=page_size,
            pagenum=page,
            sortstat="playerid",
            sortdir="asc",
        )
        request = Request(
            "https://www.fangraphs.com/api/leaders/major-league/data?" + urlencode(params),
            headers={"User-Agent": "MLB-Pitch-Intelligence/1.0", "Accept": "application/json"},
        )
        with urlopen(request, timeout=30) as response:
            payload = json.load(response)
        reported = int(payload["totalCount"])
        if total is None:
            total = reported
        if not 1 <= total <= 3000 or reported != total:
            raise ValueError("FanGraphs leaderboard total changed; cached data preserved.")
        batch = payload.get("data")
        if not isinstance(batch, list) or not batch or len(batch) > page_size:
            raise ValueError("Invalid FanGraphs leaderboard page; cached data preserved.")
        for row in batch:
            if row.get("Season") != season:
                raise ValueError("FanGraphs returned an unexpected season.")
            if row.get("playerid") is None:
                raise ValueError("FanGraphs player ID missing.")
            fg_id = int(row["playerid"])
            if fg_id <= 0 or fg_id in fg_ids:
                raise ValueError("Invalid or repeated FanGraphs player ID.")
            fg_ids.add(fg_id)
            if row.get("xMLBAMID"):
                mlb_id = int(row["xMLBAMID"])
                if mlb_id <= 0 or mlb_id in mlb_ids:
                    raise ValueError("Invalid or repeated MLBAM player ID.")
                mlb_ids.add(mlb_id)
            rows.append(row)
        if len(rows) == total:
            return normalize_response({"data": rows, "totalCount": total}, season)
        if len(rows) > total or len(batch) < page_size:
            raise ValueError("Incomplete FanGraphs leaderboard; cached data preserved.")
        sleep(0.4)
    raise ValueError("FanGraphs pagination limit reached; cached data preserved.")


if __name__ == "__main__":
    fetch_grades(int(sys.argv[1])).to_csv(sys.argv[2], index=False)
