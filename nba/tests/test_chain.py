"""Offline unit tests for the ported NBA Apps Script chain (TEST tabs only)."""
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chain import combine_props, drafttable, sheets_helper  # noqa: E402

CT = ZoneInfo("America/Chicago")


class FakeStore:
    """In-memory SheetsStore double that enforces TEST-tab-only writes."""

    def __init__(self, tabs=None, gids=None, indexes=None, denied=None):
        self.tabs = tabs or {}       # (ss_id, lower_title) -> grid
        self.gids = gids or {}       # (ss_id, gid) -> grid
        self.indexes = indexes or {} # (ss_id, idx) -> grid
        self.denied = set(denied or [])
        self.written = {}            # (ss_id, tab_name) -> grid

    def _check(self, ss_id):
        if ss_id in self.denied:
            raise sheets_helper.SheetAccessError(f"denied {ss_id}")

    def read_tab(self, spreadsheet_id, title, label=""):
        self._check(spreadsheet_id)
        return self.tabs.get((spreadsheet_id, title.strip().lower()), [])

    def read_tab_by_gid(self, spreadsheet_id, gid, fallback_title=None, label=""):
        self._check(spreadsheet_id)
        if (spreadsheet_id, gid) in self.gids:
            return self.gids[(spreadsheet_id, gid)]
        if fallback_title:
            return self.read_tab(spreadsheet_id, fallback_title, label=label)
        return []

    def read_tab_by_index(self, spreadsheet_id, index, label=""):
        self._check(spreadsheet_id)
        return self.indexes.get((spreadsheet_id, index), [])

    def write_test_tab(self, spreadsheet_id, live_tab_name, grid, label=""):
        self._check(spreadsheet_id)
        target = sheets_helper.test_tab_name(live_tab_name)
        assert target.endswith(" TEST")
        self.written[(spreadsheet_id, target)] = grid
        return target


# ------------------------------------------------------------ Step 1: DRAFTTABLE
def test_drafttable_parse_and_write():
    csv_text = "Player Name,Salary,Position,Team\nNikola Jokic,11500,C,DEN\n"
    grid = drafttable.parse_drafttable_csv(csv_text)
    assert grid[0] == ["Player Name", "Salary", "Position", "Team"]
    assert grid[1] == ["Nikola Jokic", "11500", "C", "DEN"]

    class FakeResp:
        status_code = 200
        text = csv_text

    class FakeSess:
        def get(self, url, timeout=30):
            assert "drafttable.csv?cb=" in url
            return FakeResp()

    store = FakeStore()
    res = drafttable.run(store, session=FakeSess())
    assert res == {"tab": "DRAFTTABLE TEST", "rows": 1}
    assert (sheets_helper.MAIN_SPREADSHEET_ID, "DRAFTTABLE TEST") in store.written


def test_drafttable_failure_does_not_clear_sheet():
    class FailResp:
        status_code = 500
        text = "boom"

    class FailSess:
        def get(self, url, timeout=30):
            return FailResp()

    store = FakeStore()
    with pytest.raises(RuntimeError, match="HTTP 500"):
        drafttable.run(store, session=FailSess())
    assert store.written == {}


# ------------------------------------------------------------ Step 2: Combined
def test_combine_props_merges_skips_goblins_and_averages():
    pp = [
        [
            "Source", "Sport", "Player ID", "Player Name", "Position", "Team",
            "Stat Type", "Line Score", "Adjusted Odds", "Implied Probability",
            "Date", "Start Time (CST)", "Status", "League", "Odds Type",
            "Headshot URL", "Data ID",
        ],
        [
            "PrizePicks", "NBA", "1", "Nikola Jokic", "C", "DEN",
            "Points", 27.5, -110, 0.5238, "2026-12-29", "7:00 PM",
            "pre_game", "NBA", "standard", "https://pp/jokic.png", "d1",
        ],
        [
            "PrizePicks", "NBA", "1", "Nikola Jokic", "C", "DEN",
            "Points", 24.5, -200, 0.6667, "2026-12-29", "7:00 PM",
            "pre_game", "NBA", "goblin", "https://pp/jokic.png", "d2",
        ],
    ]
    ud = [
        [
            "Player Name", "Stat Description", "Stat Value", "Higher Price",
            "Lower Price", "Match Title", "Game Short Title", "Venue Name",
            "Venue Type", "Broadcasts", "Player Position Name", "Player Image URL",
            "Match Date",
        ],
        [
            "Nikola Jokic", "Points", 26.5, -115, -105,
            "DEN @ LAL", "DEN @ LAL", "Crypto.com", "indoor", "TNT",
            "C", "https://ud/jokic.png", "12/29/2026",
        ],
    ]
    grid = combine_props.transform(pp, ud, now=datetime(2026, 12, 29, 18, 0, tzinfo=timezone.utc))
    assert grid[0] == combine_props.HEADERS
    assert len(grid) == 2
    row = grid[1]
    assert row[0] == "Nikola Jokic"
    assert row[1] == "Points"
    assert row[2] == 27.5
    assert row[3] == 26.5
    assert row[4] == "1.0"   # 27.5 - 26.5
    assert row[5] == "27.0"  # average
    assert row[8] == "12/29/2026"
    assert row[24] == "https://ud/jokic.png"

from chain import prizepicks, projections, ud_filter  # noqa: E402


# ------------------------------------------------------------ Step 3: UD FILTER
def test_ud_filter_keeps_nba_and_computes_match_date():
    now_ct = datetime(2026, 12, 29, 14, 0, tzinfo=CT)  # Tue Dec 29, 2026
    src = [
        ["Player Name", "Sport ID", "Match Progress", "Stat Value"],
        ["Nikola Jokic", "NBA", "Tue 7:30pm", 27.5],
        ["Josh Allen", "NFL", "Sun 1:00pm", 250.5],
        ["Jayson Tatum", "nba", "2026-12-30", 28.5],
    ]
    grid = ud_filter.transform(src, now_ct=now_ct)
    assert grid[0] == ["Player Name", "Sport ID", "Match Progress", "Stat Value", "Match Date"]
    assert len(grid) == 3
    assert grid[1][0] == "Nikola Jokic" and grid[1][4] == "12/29/2026"
    assert grid[2][0] == "Jayson Tatum" and grid[2][4] == "12/30/2026"


def test_ud_filter_skips_cleanly_when_source_denied():
    store = FakeStore(denied=[sheets_helper.UD_SOURCE_SPREADSHEET_ID])
    with pytest.raises(sheets_helper.SheetAccessError):
        ud_filter.run(store)


# ------------------------------------------------------------ Step 4: PrizePicks
def test_prizepicks_parses_payload_and_skips_without_key():
    payload = {
        "data": [{
            "id": "proj-1",
            "attributes": {
                "stat_type": "Points",
                "line_score": 27.5,
                "adjusted_odds": -115,
                "status": "pre_game",
                "odds_type": "standard",
                "start_time": "2026-12-30T01:00:00Z",
            },
            "relationships": {
                "new_player": {"data": {"id": "p1"}},
                "league": {"data": {"id": "7"}},
                "game": {"data": {"id": "g1"}},
            },
        }],
        "included": [
            {"type": "new_player", "id": "p1", "attributes": {"name": "Nikola Jokic", "position": "C", "image_url": "https://img/j.png"}, "relationships": {"team_data": {"data": {"id": "t1"}}}},
            {"type": "team", "id": "t1", "attributes": {"team_name": "Nuggets", "abbreviation": "DEN"}},
            {"type": "league", "id": "7", "attributes": {"name": "NBA"}},
            {"type": "game", "id": "g1", "attributes": {"start_time": "2026-12-30T01:00:00Z"}},
        ],
    }
    grid = prizepicks.parse_prizepicks_payload(payload)
    assert grid[0] == prizepicks.HEADERS
    assert len(grid) == 2
    row = grid[1]
    assert row[3] == "Nikola Jokic"
    assert row[5] == "DEN"
    assert row[7] == 27.5
    assert pytest.approx(row[9], rel=1e-4) == 115 / 215
    assert row[10] == "2026-12-29"
    assert row[11] == "7:00 PM"

    store = FakeStore()
    with pytest.raises(sheets_helper.StepSkipped, match="PRIZEPICKS_API_KEY"):
        prizepicks.run(store, api_key="")


# ------------------------------------------------------------ Step 5: PROJECTIONS
def test_projections_weighted_average_and_rw_fallback():
    statapi = projections.parse_stat_api_json({
        "players": {
            "1": {"name": "Nikola Jokic", "position": "C", "team": "DEN", "opponent": "LAL", "minutes": 36, "fantasy_pts": 60, "pts": 28, "reb": 12, "ast": 10}
        }
    })
    fanduel = {
        "jokic": {"info": {"player": "Nikola Jokic", "position": "C", "team": "DEN", "opp": "LAL"}, "stats": {"min": 34, "fpts": 56, "pts": 26, "reb": 11, "ast": 9}}
    }
    grid = projections.combine_sources(statapi, {}, fanduel)
    assert grid[0] == projections.HEADERS
    assert len(grid) == 2
    pts_idx = projections.HEADERS.index("PTS Avg")
    assert grid[1][pts_idx] == "27.45"

    rw = projections.parse_rw_rows([
        ["Title"],
        ["Name", "Team", "Opp", "Pos", "Min", "Pts", "Reb", "Ast", "Stl", "Blk", "To"],
        ["Jayson Tatum", "BOS", "NYK", "SF", 35, 27, 8, 5, 1, 1, 2],
    ])
    grid_rw = projections.combine_sources({}, {}, {}, rw=rw)
    assert len(grid_rw) == 2
    assert grid_rw[1][0] == "Jayson Tatum"
