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
