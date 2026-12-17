import io
import json
from urllib.parse import parse_qs, urlparse

import pytest

from app.services.fangraphs_fetch import fetch_grades


def row(i):
    return {
        "playerid": i,
        "xMLBAMID": 600000 + i,
        "Season": 2026,
        "sp_stuff": 100,
        "sp_location": 101,
        "sp_pitching": 102,
    }


def payload(rows, total=101):
    return {"data": rows, "totalCount": total}


@pytest.mark.parametrize(
    "scenario",
    ["complete", "single", "duplicate_fg", "duplicate_mlb", "total", "empty", "short", "season"],
)
def test_pagination(monkeypatch, scenario):
    full = [row(i) for i in range(1, 101)]
    last = [row(101)]
    cases = {
        "complete": [payload(full), payload(last)],
        "single": [payload(last, 1)],
        "duplicate_fg": [payload(full), payload([row(1)])],
        "duplicate_mlb": [payload(full), payload([{**last[0], "xMLBAMID": 600001}])],
        "total": [payload(full), payload(last, 102)],
        "empty": [payload(full), payload([])],
        "short": [payload(full[:20])],
        "season": [payload([{**last[0], "Season": 2025}], 1)],
    }
    pages = cases[scenario]
    seen = []

    def fake_open(request, timeout):
        query = parse_qs(urlparse(request.full_url).query)
        assert query["pageitems"] == ["100"]
        assert query["sortstat"] == ["playerid"]
        assert query["sortdir"] == ["asc"]
        page = int(query["pagenum"][0])
        seen.append(page)
        return io.StringIO(json.dumps(pages[page - 1]))

    monkeypatch.setattr("app.services.fangraphs_fetch.urlopen", fake_open)
    monkeypatch.setattr("time.sleep", lambda _: None)
    if scenario in ("complete", "single"):
        result = fetch_grades(2026)
        assert len(result) == pages[0]["totalCount"]
        assert result["mlb_id"].is_unique
        assert len(seen) == len(pages)
    else:
        with pytest.raises(ValueError):
            fetch_grades(2026)
