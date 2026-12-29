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
class PPResponse:
    def __init__(self, status, payload=None, text="", headers=None):
        self.status_code = status
        self.payload = payload
        self.text = text
        self.headers = headers or {}

    def json(self):
        if self.payload is None:
            raise ValueError("not JSON")
        return self.payload


class PPSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, headers=None, timeout=30):
        self.calls.append((url, dict(headers or {})))
        if len(self.responses) > 1:
            return self.responses.pop(0)
        return self.responses[0]

def test_prizepicks_parses_payload_and_writes_without_key(monkeypatch):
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

    monkeypatch.delenv("PRIZEPICKS_API_KEY", raising=False)
    sess = PPSession([PPResponse(200, payload)])
    store = FakeStore()
    res = prizepicks.run(store, session=sess)
    assert res == {"tab": "Prizepicks TEST", "rows": 1}
    assert store.written[(sheets_helper.MAIN_SPREADSHEET_ID, "Prizepicks TEST")] == grid
    url, headers = sess.calls[0]
    assert url == "https://partner-api.prizepicks.com/projections?league_id=7&single_stat=true"
    assert "Authorization" not in headers
    assert headers["User-Agent"].startswith("Mozilla/5.0")
    assert headers["Accept"] == "application/json"
    assert headers["Referer"] == "https://app.prizepicks.com"
    assert headers["Origin"] == "https://app.prizepicks.com"


# ------------------------------------------------------------ Step 5: PROJECTIONS
def test_projections_weighted_average():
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

def test_projections_uses_remaining_sources_without_reading_sheets(capsys):
    class Resp:
        status_code = 200
        text = "<html>no projections</html>"

        def __init__(self, payload=None):
            self.payload = payload

        def json(self):
            return self.payload

    class Sess:
        def __init__(self, statapi):
            self.statapi = statapi

        def get(self, url, **kwargs):
            if url == projections.STATAPI_URL:
                return Resp({"players": self.statapi})
            if url == projections.SPORTSLINE_URL:
                return Resp()
            if url == projections.FANDUEL_URL:
                return Resp({"players": {}})
            raise AssertionError(url)

    class NoReadStore(FakeStore):
        def read_tab(self, *args, **kwargs):
            raise AssertionError("projections should not read any workbook")

    store = NoReadStore()
    statapi = {
        "1": {"name": "Nikola Jokic", "position": "C", "team": "DEN",
              "opponent": "LAL", "minutes": 36, "fantasy_pts": 60,
              "pts": 28, "reb": 12, "ast": 10}
    }
    res = projections.run(store, session=Sess(statapi))
    assert res == {
        "tab": "PROJECTIONS TEST",
        "rows": 1,
        "counts": {"statapi": 1, "sportsline": 0, "fanduel": 0},
    }
    assert store.written[(sheets_helper.MAIN_SPREADSHEET_ID, "PROJECTIONS TEST")][1][0] == "Nikola Jokic"
    assert capsys.readouterr().out == ""

    # If every source is empty, keep the previous TEST data.
    previous = dict(store.written)
    with pytest.raises(sheets_helper.StepSkipped):
        projections.run(store, session=Sess({}))
    assert store.written == previous


from chain import combo_data, final_projections  # noqa: E402


# ------------------------------------------------------------ Step 6: COMBO DATA
def test_combo_data_pairs_over_under_and_skips_yes_no():
    props = [
        ["Requests Used", 100, "", "", "", "", "", "", "", "", ""],
        ["Requests Remaining", 900, "", "", "", "", "", "", "", "", ""],
        ["", "", "", "", "", "", "", "", "", "", ""],
        ["id", "commence_time", "bookmaker", "last_update", "home_team", "away_team", "market", "label", "description", "price", "point"],
        ["e1", "2026-12-30T01:00:00Z", "fanduel", "2026-12-29T20:00:00Z", "Denver Nuggets", "Los Angeles Lakers", "player_points", "Over", "Nikola Jokic", -115, 27.5],
        ["e1", "2026-12-30T01:00:00Z", "fanduel", "2026-12-29T20:00:00Z", "Denver Nuggets", "Los Angeles Lakers", "player_points", "Under", "Nikola Jokic", -105, 27.5],
        ["e1", "2026-12-30T01:00:00Z", "fanduel", "2026-12-29T20:00:00Z", "Denver Nuggets", "Los Angeles Lakers", "player_double_double", "Yes", "Nikola Jokic", -400, ""],
    ]
    proj = [["Player", "Position", "Team"], ["Nikola Jokic", "C", "DEN"]]
    final_proj = [["Player", "Player Image", "Game Start Time", "Fav", "Spread", "O/U"], ["Nikola Jokic", "https://img/j.png", "8:00PM", "Yes", -5.5, 232.5]]
    ud = [["Player Name", "Game Short Title", "Scheduled At", "Match Progress", "Venue Name", "Venue Type", "Broadcasts"], ["Nikola Jokic", "LAL @ DEN", "2026-12-29T20:00:00Z", "Tue 8:00pm", "Ball Arena", "indoor", "TNT"]]
    logos = [["Id", "Platform", "Alt", "URL"], [1, "FanDuel", "", "https://logo/fd.png (png)"]]

    grid = combo_data.transform(props, proj, final_proj, ud, logos)
    assert grid[0] == combo_data.HEADERS
    assert len(grid) == 2
    row = grid[1]
    assert len(row) == 46
    assert row[5] == "player_points"
    assert row[6] == "Nikola Jokic"
    assert row[8] == -115 and row[9] == -105
    assert row[22] == "Over"       # Bet Tag
    assert row[29] == "Standard"   # Prop Type
    assert row[43] == "12/29/2026" # Date
    assert row[45] == "https://logo/fd.png"


# ------------------------------------------------------------ Step 7: FINAL PROJECTIONS
def test_final_projections_dedupes_merges_and_scores_fantasy():
    proj = [
        ["Player", "Position", "Team", "Opp", "PTS Avg", "REB Avg", "AST Avg", "STL Avg", "BLK Avg", "TO Avg"],
        ["Nikola Jokic", "C", "DEN", "", 28, 12, 10, 1, 1, 3],
        ["Nikola Jokic", "C", "DEN", "", 28, 12, 10, 1, 1, 3],
    ]
    dt = [
        ["Player Name", "Slate Type", "Salary", "Player Image", "Game", "Game Start Time", "Team", "Position"],
        ["Nikola Jokic", "Showdown", 16000, "https://img/j.png", "LAL @ DEN", "8:00PM", "DEN", "C"],
        ["Nikola Jokic", "Classic", 11500, "https://img/j.png", "LAL @ DEN", "8:00PM", "DEN", "C"],
        ["Jamal Murray", "Classic", 8200, "https://img/m.png", "LAL @ DEN", "8:00PM", "DEN", "PG"],
    ]
    odds = [
        ["id", "commence_time", "team", "opp", "x", "ou", "", "", "", "", "", "", "", "spread"],
        ["g1", "2026-12-30T02:00:00Z", "Denver Nuggets", "Los Angeles Lakers", "", 232.5, "", "", "", "", "", "", "", -5.5],
    ]
    grid = final_projections.transform(
        proj, [], [], odds, [], dt, now_utc=datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc)
    )
    h = grid[0]
    assert len(grid) == 3  # Jokic (deduped) + Murray (added from DRAFTTABLE)
    jokic = grid[1]
    assert jokic[h.index("Player Salary")] == 11500  # Classic prioritized over Showdown
    assert jokic[h.index("Opp")] == "LAL"
    assert jokic[h.index("Fav")] == "Yes"
    # Triple-double bonus (+1.5 DD + 3.0 TD = +4.5): 28 + 15 + 15 + 2 + 2 - 1.5 + 4.5 = 65.0
    assert pytest.approx(jokic[h.index("DraftKings")], rel=1e-6) == 65.0
    # FD/PP/UD: 28 + 14.4 + 15 + 3 + 3 - 3 = 60.4
    assert pytest.approx(jokic[h.index("PrizePicks")], rel=1e-6) == 60.4

from chain import cheat_sheet, lineups  # noqa: E402


# ------------------------------------------------------------ Step 8: CHEAT SHEET
def test_cheat_sheet_infers_combo_scores_out_zero_and_sorts():
    combined = [
        ["Player Name", "Stat Type", "Combined Date", "PrizePicks Start Time", "Match Title (Underdog)"],
        ["Nikola Jokic", "Points", "12/29", "8:00 PM", "LAL @ DEN"],
    ]
    combo = [
        ["description", "market", "True Point Average Line", "Date", "Scheduled At", "Game Short Title"],
        ["Nikola Jokic", "player_points", 28.0, "12/29", "8:00 PM", "LAL @ DEN"],
        ["Nikola Jokic", "player_points_rebounds", 40.0, "12/29", "8:00 PM", "LAL @ DEN"],  # infers Rebounds=12
    ]
    dt = [
        ["Player Name", "Position", "Team", "Salary", "Draftable ID", "Player Image", "Slate Type", "Slate Header", "Date", "Game Start Time", "Status"],
        ["Nikola Jokic", "C", "DEN", 11500, 1001, "https://img/j.png", "Classic", "Main", "12/29", "8:00PM", ""],
        ["Injured Guy", "PG", "DEN", 7000, 1002, "https://img/i.png", "Classic", "Main", "12/29", "8:00PM", "OUT"],
    ]
    fp = [
        ["Player", "Position", "Team", "DraftKings"],
        ["Nikola Jokic", "C", "DEN", 60.0],
        ["Injured Guy", "PG", "DEN", 35.0],
    ]
    grid = cheat_sheet.transform(combined, combo, dt, fp)
    assert grid[0] == cheat_sheet.HEADERS
    assert len(grid) == 3
    # Sorted descending by Combined FP: Jokic first, OUT player has 0.00 Projected FP
    assert grid[1][0] == "Nikola Jokic"
    assert float(grid[1][8]) > 43.0  # 28 + 12*1.25 + DD bonus > 43
    assert grid[2][0] == "Injured Guy"
    assert grid[2][8] == "0.00"


# ------------------------------------------------------------ Step 9: STARTING LINEUPS PROJECTION
def test_lineups_joins_injuries_and_min_avg():
    starting = [
        ["Team", "Pos", "Inj", "Player", "Salary"],
        ["LA Clippers", "SF", "", "Kawhi Leonard", 9000],
    ]
    injuries = [
        ["Name", "Pos", "EST. Return Date", "Status", "Comment", "Team"],
        ["Kawhi Leonard", "SF", "Dec 29", "Questionable", "Knee", "LA Clippers"],
    ]
    projections = [
        ["Player", "Position", "Team", "Opp", "C4", "C5", "C6", "C7", "C8", "C9", "MIN Avg"],
        ["Kawhi Leonard", "SF", "LAC", "DEN", "", "", "", "", "", "", 34.5],
    ]
    grid = lineups.transform(starting, injuries, projections)
    assert grid[0][-5:] == ["EST. Return Date", "Status", "Comment", "Team", "MIN Avg"]
    assert grid[1][-5:] == ["Dec 29", "Questionable", "Knee", "LA Clippers", 34.5]

from chain import dfs_cheat_sheet, pp_combo  # noqa: E402


# ------------------------------------------------------------ Step 10: NBA DFS CHEAT SHEET
def test_dfs_cheat_sheet_combines_and_enriches():
    cheat = [
        ["Player Name", "Position", "Team", "Salary"],
        ["Nikola Jokic", "C", "DEN", 11500],
    ]
    final_proj = [
        ["Player", "Position", "Team", "Opp", "PrizePicks", "MIN Avg"],
        ["Nikola Jokic", "C", "DEN", "LAL", 60.4, 36.0],
    ]
    base = dfs_cheat_sheet.combine_sheets_safely(cheat, final_proj)
    assert base[0] == ["Player Name", "Position", "Team", "Salary", "Player", "Opp", "PrizePicks", "MIN Avg"]

    injuries = [["Name", "EST. Return Date", "Status", "Comment"], ["Nikola Jokic", "", "Probable", "Rest"]]
    lineups = [["Player"], ["Nikola Jokic"]]
    ud = [["Player Name", "Stat Description", "Stat Value"], ["Nikola Jokic", "Fantasy Points", 58.5]]
    averages = [["Player", "MP", "Pos", "Fantasy Score"], ["Nikola Jokic", 36.0, "C", 59.0]]
    opp = [["Pos", "Team", "FANTASY SCORE"], ["C", "LAL", 2.0]]
    dvp = [["Pos", "Key", "FTPS", "FTPS DVP RANK"], ["C", "LALC", 64.0, 25]]
    fantasy = [["Player", "Score"], ["Nikola Jokic", 61.0]]

    enriched = dfs_cheat_sheet.enrich_with_pp_fantasy(base, injuries, lineups, final_proj, ud, averages, opp, dvp, fantasy)
    assert enriched[0][-15:] == dfs_cheat_sheet.COLUMNS_TO_ADD
    row = enriched[1]
    assert row[-15:][3] == "Yes"       # Starter
    assert row[-15:][7] == pytest.approx(48.0)  # (64/48)*36
    assert row[-15:][10] == pytest.approx(59.0) # Average Projected
    assert row[-15:][11] == pytest.approx(61.0) # DVP Adjusted (59 + 2)
    assert row[-15:][13] == 58.5       # Underdog Line
    assert row[-15:][14] == 61.0       # NBA Fantasy Score


# ------------------------------------------------------------ Step 11: PP+CD
def test_pp_combo_merges_calculates_edge_and_callout():
    pp = [
        ["Source", "Sport", "Player ID", "Player Name", "Position", "Team", "Stat Type", "Line Score", "Start Time (CST)", "Odds Type"],
        ["PrizePicks", "NBA", "1", "Nikola Jokic", "C", "DEN", "Points", 26.5, "8:00 PM", "standard"],
        ["PrizePicks", "NBA", "1", "Nikola Jokic", "C", "DEN", "Points", 29.5, "8:00 PM", "demon"],
    ]
    combo = [
        [
            "description", "market", "home_team", "away_team",
            "Average Line", "Average No-Vig Over %", "Average No-Vig Under %", "Percent Difference",
            "Max No-Vig %", "Bet Tag", "Player Image", "Game Start Time", "Fav", "Spread", "O/U",
            "Game Short Title", "Scheduled At", "Match Progress", "Venue Name", "Venue Type",
            "Broadcasts", "Max No-Vig % Price", "True Price", "Date", "True Point Average Line",
        ],
        [
            "Nikola Jokic", "player_points", "Denver Nuggets", "Los Angeles Lakers",
            28.5, 53.0, 47.0, 1.0,
            53.0, "Over", "https://img/j.png", "8:00PM", "Yes", -5.5, 232.5,
            "LAL @ DEN", "2026-12-29", "Tue 8:00pm", "Ball Arena", "indoor",
            "TNT", -113, -113, "12/29/2026", 29.0,
        ],
    ]
    injuries = [["Name", "EST. Return Date", "Status", "Comment"]]
    lineups = [["Player"], ["Nikola Jokic"]]
    fp = [["Player", "Opp", "PrizePicks", "MIN Avg"], ["Nikola Jokic", "LAL", 60.0, 36.0]]
    dvp = [["Pos", "Key", "PTS", "PTS DVP RANK"], ["C", "LALC", 38.0, 20]]
    averages = [["Player", "MP", "Pos", "PTS"], ["Nikola Jokic", 36.0, "C", 29.0]]
    dvp2 = [["Pos", "PTS"], ["C", 20.0]]
    opp = [["Pos", "Team", "POINTS"], ["C", "LAL", 1.5]]
    ud = [["Player Name", "Stat Description", "Stat Value"], ["Nikola Jokic", "Points", 27.5]]
    fantasy = [["Player", "Score"], ["Nikola Jokic", 61.0]]

    grid = pp_combo.transform(pp, combo, injuries, lineups, fp, dvp, averages, dvp2, opp, ud, fantasy)
    h = grid[0]
    assert len(grid) == 3
    std_row = grid[1]
    assert std_row[h.index("Bet Tag")] == "Over"
    assert std_row[h.index("Edge %")] > 54.0
    assert std_row[h.index("Callout Bet Tag")] == "Ideal Bet"
    demon_row = grid[2]
    assert demon_row[h.index("Bet Tag")] == "Over"
    assert demon_row[h.index("Edge % Under")] == ""

import nba_chain  # noqa: E402


# ------------------------------------------------------------ Orchestrator
def test_chain_quiet_hours_and_skip_handling(monkeypatch):
    store = FakeStore()
    # 3 AM CT -> quiet hours skipped unless force=True
    q_now = datetime(2026, 12, 29, 3, 0, tzinfo=CT).astimezone(timezone.utc)
    res_q = nba_chain.run_chain(store, now_utc=q_now, force=False)
    assert res_q["quiet"] is True

    # 2 PM CT -> runs selected step; StepSkipped is recorded cleanly (not failed)
    day_now = datetime(2026, 12, 29, 14, 0, tzinfo=CT).astimezone(timezone.utc)
    monkeypatch.delenv("PRIZEPICKS_API_KEY", raising=False)
    monkeypatch.setattr(prizepicks.requests, "get", PPSession([PPResponse(200, {"data": []})]).get)
    monkeypatch.setattr(prizepicks.time, "sleep", lambda _: None)
    res = nba_chain.run_chain(store, now_utc=day_now, only_steps=["prizepicks"])
    assert res["quiet"] is False
    assert len(res["skipped"]) == 1 and res["skipped"][0][0] == "prizepicks"
    assert res["failed"] == []

import requests  # noqa: E402


@pytest.mark.parametrize("response,expected", [
    (PPResponse(403, text="Forbidden"), "HTTP 403"),
    (PPResponse(429, text="Too many requests"), "HTTP 429"),
    (PPResponse(503, text="<html>Cloudflare challenge</html>"), "Cloudflare"),
    (PPResponse(200, text="<html>PerimeterX px-captcha</html>"), "PerimeterX"),
    (PPResponse(200, text="<html></html>", headers={"cf-mitigated": "challenge"}), "Cloudflare"),
    (PPResponse(200, {"data": []}), "empty data"),
])
def test_prizepicks_unavailable_records_failure_and_keeps_previous_data(monkeypatch, response, expected):
    monkeypatch.delenv("PRIZEPICKS_API_KEY", raising=False)
    sleeps = []
    monkeypatch.setattr(prizepicks.time, "sleep", sleeps.append)
    main = sheets_helper.MAIN_SPREADSHEET_ID
    previous = [["Player Name"], ["Previous Player"]]
    store = FakeStore()
    store.written[(main, "Prizepicks TEST")] = previous
    sess = PPSession([response])

    monkeypatch.setattr(prizepicks.requests, "get", sess.get)
    monkeypatch.setattr(nba_chain, "STEPS", [
        ("prizepicks", prizepicks.run),
        ("next", lambda s: {"tab": "NEXT TEST", "rows": 1}),
    ])
    day_now = datetime(2026, 12, 29, 14, 0, tzinfo=CT).astimezone(timezone.utc)
    res = nba_chain.run_chain(store, now_utc=day_now)

    assert len(sess.calls) == 3
    assert sleeps == [2, 4]
    assert res["failed"] == []
    assert len(res["skipped"]) == 1
    assert expected in res["skipped"][0][1]
    assert [name for name, _ in res["ok"]] == ["next"]
    assert store.written[(main, "Prizepicks TEST")] == previous
    assert store.written[(main, "FailedLeagues TEST")] == [["League ID", "League Name"], [7, "NBA"]]
    assert all(tab.endswith(" TEST") for _, tab in store.written)


def test_prizepicks_retries_transient_error_and_supports_optional_key():
    class Flaky(PPSession):
        def get(self, url, headers=None, timeout=30):
            if not self.calls:
                self.calls.append((url, dict(headers or {})))
                raise requests.Timeout("timed out")
            return super().get(url, headers=headers, timeout=timeout)

    payload = {"data": [{"id": "1", "attributes": {}}]}
    sess = Flaky([PPResponse(200, payload)])
    sleeps = []
    assert prizepicks.fetch_prizepicks(session=sess, sleep_fn=sleeps.append) == payload
    assert len(sess.calls) == 2
    assert sleeps == [2]

    keyed = PPSession([PPResponse(200, payload)])
    prizepicks.fetch_prizepicks("test-only-key", session=keyed)
    assert keyed.calls[0][1]["Authorization"] == "Bearer test-only-key"

# ------------------------------------------------------------ regression fixes
@pytest.mark.parametrize("value,expected", [
    ("2026-12-30T01:00:00Z", "12/29/2026"),
    ("2026-12-29T23:30:00Z", "12/29/2026"),
    ("2026-07-02T03:00:00Z", "7/1/2026"),
    ("2026-12-29", "12/29/2026"),
    ("12/29/2026", "12/29/2026"),
    (46385, "12/29/2026"),
])
def test_combo_data_date_uses_central_time(value, expected):
    assert combo_data._format_scheduled_date(value) == expected


def test_prizepicks_false_adjusted_odds_becomes_na():
    from chain import prizepicks
    payload = {"data": [
        {"id": "1", "attributes": {"line_score": "10.5", "adjusted_odds": False}},
        {"id": "2", "attributes": {"line_score": "11.5", "adjusted_odds": True}},
        {"id": "3", "attributes": {"line_score": "12.5", "adjusted_odds": -110}},
    ], "included": []}
    rows = prizepicks.parse_prizepicks_payload(payload)
    idx = prizepicks.HEADERS.index("Adjusted Odds")
    assert [r[idx] for r in rows[1:]] == ["N/A", True, -110]


@pytest.mark.parametrize("value,expected", [
    ("50%", 50.0), ("12.5 points", 12.5), ("-3", -3.0),
    (".25x", 0.25), ("abc", None), ("d5", None),
])
def test_to_float_parses_numeric_prefix(value, expected):
    assert sheets_helper.to_float(value) == expected


class _FormatWS:
    def __init__(self, title, wid):
        self.title = title
        self.id = wid
        self.row_count = 100
        self.col_count = 10
        self.writes = []

    def update(self, values, range_name, value_input_option):
        self.writes.append(values)

    def batch_clear(self, ranges):
        self.writes.append(ranges)


class _FormatBook:
    def __init__(self):
        self.live = _FormatWS("PP+CD", 1)
        self.test = _FormatWS("PP+CD TEST", 2)
        self.batches = []

    def open_by_key(self, key):
        return self

    def worksheet(self, title):
        for ws in (self.live, self.test):
            if ws.title == title:
                return ws
        raise AssertionError(title)

    def fetch_sheet_metadata(self, params):
        assert params["ranges"][0].startswith("'PP+CD'!")
        date = {"numberFormat": {"type": "DATE", "pattern": "m/d/yyyy"}}
        return {"sheets": [{
            "properties": {"sheetId": 1},
            "data": [{"rowData": [
                {"values": [
                    {"userEnteredValue": {"stringValue": h},
                     "userEnteredFormat": {"textFormat": {"bold": True}}}
                    for h in ["Date", "Start Time (CST)", "True Price", "Scheduled At"]
                ]},
                {"values": [
                    {"userEnteredValue": {"numberValue": 46385}, "userEnteredFormat": date},
                    {"userEnteredValue": {"numberValue": 0.5},
                     "userEnteredFormat": {"numberFormat": {"type": "TIME", "pattern": "h:mm am/pm"}}},
                    {"userEnteredValue": {"numberValue": -101}, "userEnteredFormat": date},
                    {"userEnteredValue": {"stringValue": "2026-12-30T01:00:00Z"}},
                ]},
            ]}],
        }]}

    def batch_update(self, body):
        self.batches.extend(body["requests"])


def test_writer_preserves_dates_and_formats_only_test_tab():
    book = _FormatBook()
    store = sheets_helper.SheetsStore(book)
    grid = [
        ["Date", "Start Time (CST)", "True Price", "Scheduled At"],
        [46385, 0.5, -101, "2026-12-30T01:00:00Z"],
        ["2026-12-29", "1:00 PM", -110, "2026-12-30T01:00:00Z"],
    ]
    store.write_test_tab("book", "PP+CD", grid)
    assert book.live.writes == []
    written = book.test.writes[0]
    assert written[1][0] == 46385
    assert written[2] == [46385, 13 / 24, -110, "2026-12-30T01:00:00Z"]
    assert book.batches
    assert {r["repeatCell"]["range"]["sheetId"] for r in book.batches} == {2}

    formats = {}
    for req in book.batches:
        rc = req["repeatCell"]
        if rc["range"]["startRowIndex"] == 1:
            formats[rc["range"]["startColumnIndex"]] = rc["cell"]["userEnteredFormat"].get("numberFormat")
    assert formats[0] == {"type": "DATE", "pattern": "m/d/yyyy"}
    assert formats[1]["type"] == "TIME"
    assert formats[2]["type"] == "NUMBER"

    from chain import tab_format
    with pytest.raises(ValueError, match="non-TEST"):
        tab_format.format_requests(book.live, "PP+CD", grid, {})


def test_date_normalization_for_draftkings_and_injuries():
    from chain import cheat_sheet, tab_format
    grid = [
        ["Date", "Game Start Time (DRAFTTABLE)", "EST. Return Date", "Player"],
        ["12/29", "12/29/2026 08:00PM", "Oct 1", "12/29"],
        ["n/a", "", "", "2026-12-29"],
    ]
    out = tab_format.normalize_date_columns(grid, now=datetime(2026, 12, 29, tzinfo=CT))
    assert out[1][0] == 46385
    assert out[1][1] == pytest.approx(46385 + 20 / 24)
    assert out[1][2] == 46296
    assert out[1][3] == "12/29"
    assert out[2] == grid[2]
    assert cheat_sheet._display_date("46385") == "Tue Dec 29 2026 00:00:00 GMT-0600 (Central Standard Time)"
    assert cheat_sheet._display_date("12/29") == "12/29"
