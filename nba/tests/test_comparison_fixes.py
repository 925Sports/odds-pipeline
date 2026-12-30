import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import nba_chain
from chain import combine_props, dfs_cheat_sheet, lineups, pp_combo, sheets_helper
from chain.sheets_helper import MAIN_SPREADSHEET_ID, SheetsStore
from tests.test_reliability import _Book, _WS


@pytest.mark.parametrize("value,digits,expected", [
    (0.25, 1, "0.3"), (2.25, 1, "2.3"), (22.25, 1, "22.3"),
    (51.25, 1, "51.3"), (-0.25, 1, "-0.3"), (-0.35, 1, "-0.3"),
    (0.35, 1, "0.3"), (1.005, 2, "1.00"), (0.125, 2, "0.13"),
    (0, 1, "0.0"), (123.456, 0, "123"),
])
def test_rounding_matches_javascript(value, digits, expected):
    assert sheets_helper.js_fixed(value, digits) == expected


def test_combined_rounds_quarter_lines_like_apps_script():
    pp = [
        ["Player Name", "Stat Type", "Line Score", "Date"],
        ["Austin Reaves", "Fantasy Score", 39.5, "2026-12-29"],
    ]
    ud = [
        ["Player Name", "Stat Description", "Stat Value", "Match Date"],
        ["Austin Reaves", "Fantasy Points", 39.25, "2026-12-29"],
    ]
    out = combine_props.transform(pp, ud)
    row = dict(zip(out[0], out[1]))
    assert row["Line Difference"] == "0.3"
    assert row["Average Line"] == "39.4"


def test_lineups_pad_trailing_blank_cells_omitted_by_sheets():
    starting = [["Team", "Position", "Injury", "Player", "Salary"],
                ["Miami Heat", "C", "", "Bam Adebayo"]]
    injuries = [["Name", "POS", "EST. Return Date", "Status", "Comment", "Team"],
                ["Bam Adebayo", "C", "Oct 1", "Day-To-Day", "Back", "Miami Heat"]]
    fp = [["a"] * 11,
          ["Bam Adebayo", "C", "MIA", "", "", "", "", "", "", "", 33.5]]
    out = lineups.transform(starting, injuries, fp)
    assert out[1] == ["Miami Heat", "C", "", "Bam Adebayo", "",
                      "Oct 1", "Day-To-Day", "Back", "Miami Heat", 33.5]


def test_dfs_pads_trailing_blank_cheat_cells():
    cheat = [["Player Name", "Position", "Team", "Date"], ["A Player", "PG", "MIA"]]
    final = [["Player", "Position", "Team", "MIN Avg"], ["A Player", "PG", "MIA", 30]]
    out = dfs_cheat_sheet.combine_sheets_safely(cheat, final)
    assert out[0] == ["Player Name", "Position", "Team", "Date", "Player", "MIN Avg"]
    assert out[1] == ["A Player", "PG", "MIA", "", "A Player", 30]


PP_HEADERS = ["Source", "Sport", "Player ID", "Team", "Date", "Start Time (CST)",
              "Data ID", "Game Start Time", "Scheduled At"]


def test_pp_game_start_serial_is_eastern_wall_time():
    # 12/29/2026 20:00 Eastern = 12/30/2026 01:00 UTC.
    grid = [PP_HEADERS, ["PrizePicks", "NBA", 1, "MIA", "2026-12-29", "1:00 PM",
                         10, 46385 + 20 / 24, ""]]
    out = pp_combo.correct_pp_times(grid)
    written = sheets_helper.preserve_iso_columns(out, "PP+CD")
    assert written[1][5] == "7:00 PM"
    assert written[1][7] == "2026-12-30T01:00:00Z"


def test_pp_missing_game_info_uses_corrected_prizepicks_or_odds():
    grid = [
        PP_HEADERS,
        ["PrizePicks", "NBA", 1, "DET", 46386, "12:00 PM", 10, "", ""],
        ["PrizePicks", "NBA", 2, "NOP", "2026-12-30", "12:00 PM", 11, 46386, ""],
        ["PrizePicks", "NBA", 3, "MIA", "2026-12-30", "1:00 PM", 12, "", ""],
        ["PrizePicks", "NBA", 4, "MIA", "2026-12-29", "1:00 PM", 13, "", "2026-12-30T01:00:00Z"],
    ]
    corrected = [
        ["Date", "Start Time (CST)", "Data ID"],
        [46386, 18 / 24, "10"],
        [46385, 19.5 / 24, "13"],
    ]
    combo = [
        ["commence_time", "home_team", "away_team"],
        ["2026-12-31T00:10:00Z", "Detroit Pistons", "New Orleans Pelicans"],
    ]
    out = pp_combo.correct_pp_times(grid, corrected_pp=corrected, combo=combo)
    assert out[0] == PP_HEADERS
    assert out[1][5:6] + out[1][7:8] == ["6:00 PM", "2026-12-31T00:00:00Z"]
    assert out[2][5:6] + out[2][7:8] == ["6:10 PM", "2026-12-31T00:10:00Z"]
    assert out[3][5] == "1:00 PM" and out[3][7] == ""
    assert out[4][5] == "7:00 PM" and out[4][7] == "2026-12-30T01:00:00Z"


def test_empty_live_snapshot_uses_same_run_output_without_live_write():
    final = _WS("FINAL PROJECTIONS", 1, [["Player", "MIN Avg"]])
    test = _WS("FINAL PROJECTIONS TEST", 2, [])
    book = _Book([final, test])
    store = SheetsStore(book)
    current = [["Player", "MIN Avg"], ["A Player", 30]]
    store.write_test_tab(MAIN_SPREADSHEET_ID, "FINAL PROJECTIONS", current)
    assert store.read_tab(MAIN_SPREADSHEET_ID, "FINAL PROJECTIONS") == current
    assert final.ops == []


def test_empty_live_snapshot_is_reread(monkeypatch):
    final = _WS("FINAL PROJECTIONS", 1, [["Player"]])
    book = _Book([final])
    store = SheetsStore(book)
    monkeypatch.setattr(time, "sleep", lambda _: None)

    def refreshed(value_render_option):
        final.ops.append("read")
        return [["Player"], ["A Player"]]

    final.get_values = refreshed
    assert store.read_tab(MAIN_SPREADSHEET_ID, "FINAL PROJECTIONS") == [["Player"], ["A Player"]]
    assert final.ops == ["read"]


def test_summary_logs_existing_test_gid_when_step_skips(monkeypatch, capsys):
    dfs = _WS("NBA DFS CHEAT SHEET TEST", 12345)
    store = SheetsStore(_Book([_WS("NBA DFS CHEAT SHEET", 242480999), dfs]))

    def skip(s):
        s.read_tab(MAIN_SPREADSHEET_ID, "DRAFTTABLE")
        raise sheets_helper.StepSkipped("missing input")

    monkeypatch.setattr(nba_chain, "STEPS", [("dfs_cheat_sheet", skip)])
    nba_chain.run_chain(store, force=True)
    out = capsys.readouterr().out
    assert "gid NBA DFS CHEAT SHEET TEST: 12345 (existing tab; not written this run)" in out
