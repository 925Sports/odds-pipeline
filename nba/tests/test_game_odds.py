import csv
from datetime import datetime, timezone

from chain import combo_data, final_projections, game_odds
from chain.sheets_helper import MAIN_SPREADSHEET_ID

NOW = datetime(2026, 12, 30, 16, 0, tzinfo=timezone.utc)
ODDS = [
    ["Requests Used", 100],
    ["Requests Remaining", 900],
    [],
    ["id", "commence_time", "bookmaker", "last_update", "home_team", "away_team",
     "market", "label", "description", "price", "point"],
    ["g1", "2026-12-31T00:10:00Z", "fanduel", "", "Detroit Pistons", "New Orleans Pelicans", "spreads", "Detroit Pistons", "", -110, -9],
    ["g1", "2026-12-31T00:10:00Z", "fanduel", "", "Detroit Pistons", "New Orleans Pelicans", "spreads", "New Orleans Pelicans", "", -110, 9],
    ["g1", "2026-12-31T00:10:00Z", "draftkings", "", "Detroit Pistons", "New Orleans Pelicans", "spreads", "Detroit Pistons", "", -110, -10],
    ["g1", "2026-12-31T00:10:00Z", "draftkings", "", "Detroit Pistons", "New Orleans Pelicans", "spreads", "New Orleans Pelicans", "", -110, 10],
    ["g1", "2026-12-31T00:10:00Z", "fanduel", "", "Detroit Pistons", "New Orleans Pelicans", "totals", "Over", "", -110, 220],
    ["g1", "2026-12-31T00:10:00Z", "fanduel", "", "Detroit Pistons", "New Orleans Pelicans", "totals", "Under", "", -110, 220.4],
    ["g0", "2026-12-30T00:10:00Z", "fanduel", "", "Chicago Bulls", "Atlanta Hawks", "spreads", "Chicago Bulls", "", -110, 5.5],
    ["g1", "2026-12-31T00:10:00Z", "fanduel", "", "Detroit Pistons", "New Orleans Pelicans", "h2h", "Detroit Pistons", "", -370, ""],
]


class Store:
    def __init__(self, fail_odds=False):
        self.fail_odds = fail_odds
        self.written = {}

    def read_tab(self, sid, title, label=""):
        if sid == game_odds.GAME_SPREADSHEET_ID and title == "ODDS":
            if self.fail_odds:
                raise RuntimeError("unavailable")
            return ODDS
        assert sid == MAIN_SPREADSHEET_ID
        if title == "PROJECTIONS":
            return [["Player", "Position", "Team", "Opp"], ["Cade Cunningham", "PG", "DET", ""],
                    ["Zion Williamson", "F", "NO", ""]]
        if title.lower() == "final projections":
            return [final_headers()]
        if title == "Game Odds Snap":
            return stale_snapshot()
        return []

    def write_test_tab(self, sid, title, grid, label=""):
        self.written[title] = grid
        return title + " TEST"


def final_headers():
    return ["Player", "Position", "Team", "Opp", "Fav", "Spread", "O/U", "Player Salary",
            "Match Title (Underdog)"]


def stale_snapshot():
    row = [""] * 14
    row[1:6] = ["2026-12-30T00:10:00Z", "Chicago Bulls", "Atlanta Hawks", "Home", 233.5]
    row[13] = 5.5
    return [list(game_odds.SNAP_HEADERS), row]


def test_current_odds_preserve_format_and_ignore_past_games():
    lines = game_odds.current_game_lines(ODDS, NOW)
    assert [(l["Team"], l["Opponent"], l["Fav"], l["Spread"], l["O/U"]) for l in lines] == [
        ("DET", "NOP", "Yes", -9.5, 220.2),
        ("NOP", "DET", "No", 9.5, 220.2),
    ]
    assert all(l["Date"] == "2026-12-30" for l in lines)


def test_final_projections_use_current_odds_when_snapshot_is_stale(tmp_path, monkeypatch):
    path = tmp_path / "game_odds.csv"
    monkeypatch.setenv("GAME_ODDS_CSV_PATH", str(path))
    store = Store()
    final_projections.run(store, now_utc=NOW)
    grid = store.written["FINAL PROJECTIONS"]
    h = grid[0]
    assert h == final_headers()
    rows = {r[0]: r for r in grid[1:]}
    for name, expected in {
        "Cade Cunningham": ["NOP", "Yes", -9.5, 220.2],
        "Zion Williamson": ["DET", "No", 9.5, 220.2],
    }.items():
        assert [rows[name][h.index(c)] for c in ["Opp", "Fav", "Spread", "O/U"]] == expected
    with path.open(newline="") as f:
        exported = list(csv.DictReader(f))
    assert [r["Team"] for r in exported] == ["DET", "NOP"]
    assert exported[0]["Fav"] == "Yes"


def test_snapshot_fallback_when_odds_unavailable():
    store = Store(fail_odds=True)
    assert game_odds.load_current_game_lines(store, NOW) == []
    snapshot = stale_snapshot()
    assert game_odds.merge_snapshot([], snapshot) is snapshot
    earlier = datetime(2026, 12, 29, 16, 0, tzinfo=timezone.utc)
    proj = [["Player", "Position", "Team", "Opp"], ["Player One", "PG", "CHI", ""]]
    out = final_projections.transform(proj, [], [final_headers()], snapshot, [], [], now_utc=earlier)
    assert out[1][out[0].index("Spread")] == 5.5
    merged = game_odds.merge_snapshot(game_odds.current_game_lines(ODDS, NOW), snapshot)
    assert merged[-1] == snapshot[1]


def test_dfs_replaces_stale_lines_only_for_matching_date():
    lines = game_odds.current_game_lines(ODDS, NOW)
    original = [
        ["Player Name", "Team", "Date", "Opp", "Fav", "Spread", "O/U", "Opp"],
        ["A", "DET", "Wed Dec 30 2026 00:00:00 GMT-0600 (Central Standard Time)", "", "", "", "", ""],
        ["B", "NO", 46386, "X", "Yes", -1, 200, "X"],
        ["C", "DET", "Thu Dec 31 2026 00:00:00 GMT-0600 (Central Standard Time)", "", "", "", "", ""],
    ]
    before = [list(r) for r in original]
    out = game_odds.apply_to_dfs(original, lines)
    assert original == before
    assert out[0] == original[0]
    assert out[1][3:] == ["NOP", "Yes", -9.5, 220.2, "NOP"]
    assert out[2][3:] == ["DET", "No", 9.5, 220.2, "DET"]
    assert out[3] == original[3]


def test_combo_uses_players_team_perspective():
    lines = game_odds.current_game_lines(ODDS, NOW)
    h = list(combo_data.HEADERS)

    def row(player):
        r = [""] * len(h)
        for k, v in {"commence_time": "2026-12-31T00:10:00Z", "home_team": "Detroit Pistons",
                     "away_team": "New Orleans Pelicans", "description": player}.items():
            r[h.index(k)] = v
        return r

    final = [final_headers(), ["Cade Cunningham", "PG", "DET"]]
    proj = [["Player", "Position", "Team"], ["Zion Williamson", "F", "NOP"]]
    grid = [h, row("Cade Cunningham"), row("Zion Williamson"), row("Unknown Player")]
    out = game_odds.apply_to_combo(grid, lines, final, proj, combo_data._norm_player)
    assert [[r[h.index(c)] for c in ["Fav", "Spread", "O/U"]] for r in out[1:]] == [
        ["Yes", -9.5, 220.2], ["No", 9.5, 220.2], ["", "", ""]
    ]
