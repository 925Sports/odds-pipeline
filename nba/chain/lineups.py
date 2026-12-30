"""Step 9: Port of processData -> STARTING LINEUPS PROJECTION TEST.

Reads STARTING LINEUP, INJURIES, and FINAL PROJECTIONS from
NBA CHEAT SHEET AND PROPS and writes to 'STARTING LINEUPS PROJECTION TEST'.
"""
import unicodedata
from typing import Any

from .sheets_helper import MAIN_SPREADSHEET_ID, SheetsStore, StepSkipped, cell_str, cell_val

LIVE_TAB = "STARTING LINEUPS PROJECTION"

TEAM_ABBR = {
    "Atlanta Hawks": "ATL", "Boston Celtics": "BOS", "Brooklyn Nets": "BKN",
    "Charlotte Hornets": "CHA", "Chicago Bulls": "CHI", "Cleveland Cavaliers": "CLE",
    "Dallas Mavericks": "DAL", "Denver Nuggets": "DEN", "Detroit Pistons": "DET",
    "Golden State Warriors": "GSW", "Houston Rockets": "HOU", "Indiana Pacers": "IND",
    "Los Angeles Clippers": "LAC", "Los Angeles Lakers": "LAL", "Memphis Grizzlies": "MEM",
    "Miami Heat": "MIA", "Milwaukee Bucks": "MIL", "Minnesota Timberwolves": "MIN",
    "New Orleans Pelicans": "NOP", "New York Knicks": "NYK", "Oklahoma City Thunder": "OKC",
    "Orlando Magic": "ORL", "Philadelphia 76ers": "PHI", "Phoenix Suns": "PHX",
    "Portland Trail Blazers": "POR", "Sacramento Kings": "SAC", "San Antonio Spurs": "SAS",
    "Toronto Raptors": "TOR", "Utah Jazz": "UTA", "Washington Wizards": "WAS",
}


def get_team_abbr(team: str) -> str:
    key = team.strip()
    if key == "LA Clippers":
        key = "Los Angeles Clippers"
    return TEAM_ABBR.get(key, key)


def normalize_name(name: Any) -> str:
    if not name:
        return ""
    s = str(name).lower().strip().replace(".", "").replace("'", "")
    for suf in (" jr", " sr", " ii", " iii", " iv", " v"):
        if s.endswith(suf):
            s = s[: -len(suf)].strip()
    s = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")


def transform(
    starting_rows: list[list[Any]],
    injuries_rows: list[list[Any]],
    projections_rows: list[list[Any]],
) -> list[list[Any]]:
    if not starting_rows:
        return []

    player_injuries: dict[str, dict[str, Any]] = {}
    for row in injuries_rows[1:]:
        name = cell_str(row, 0).strip()
        team = cell_str(row, 5).strip()
        key = f"{team}|{normalize_name(name)}"
        player_injuries[key] = {
            "estReturn": cell_val(row, 2, ""),
            "status": cell_val(row, 3, ""),
            "comment": cell_val(row, 4, ""),
            "injTeam": team,
        }

    team_projections: dict[str, dict[str, Any]] = {}
    for row in projections_rows[1:]:
        proj_team = cell_str(row, 2).strip()
        proj_player = cell_str(row, 0).strip()
        min_avg = cell_val(row, 10, "")
        if proj_team and proj_player:
            team_projections.setdefault(proj_team, {})[normalize_name(proj_player)] = min_avg

    header = list(starting_rows[0]) + ["EST. Return Date", "Status", "Comment", "Team", "MIN Avg"]
    out: list[list[Any]] = [header]

    for row in starting_rows[1:]:
        team = cell_str(row, 0).strip()
        player = cell_str(row, 3).strip()
        clean_name = normalize_name(player)
        inj = player_injuries.get(f"{team}|{clean_name}")
        est_return = inj["estReturn"] if inj else ""
        status = inj["status"] if inj else ""
        comment = inj["comment"] if inj else ""
        inj_team = inj["injTeam"] if inj else ""

        abbr = get_team_abbr(team)
        min_avg = (team_projections.get(abbr) or {}).get(clean_name, "")
        # Sheets API omits trailing empty cells; Apps Script returns full rows.
        base = list(row)
        width = len(starting_rows[0])
        if len(base) < width:
            base.extend([""] * (width - len(base)))
        out.append(base + [est_return, status, comment, inj_team, min_avg])
    return out


def run(store: SheetsStore) -> dict:
    starting = store.read_tab(MAIN_SPREADSHEET_ID, "STARTING LINEUP", label="NBA CHEAT SHEET AND PROPS")
    injuries = store.read_tab(MAIN_SPREADSHEET_ID, "INJURIES", label="NBA CHEAT SHEET AND PROPS")
    projections = store.read_tab(MAIN_SPREADSHEET_ID, "FINAL PROJECTIONS", label="NBA CHEAT SHEET AND PROPS")
    if not starting or not injuries or not projections:
        raise StepSkipped("One or more required tabs (STARTING LINEUP, INJURIES, FINAL PROJECTIONS) are missing/empty")
    grid = transform(starting, injuries, projections)
    if len(grid) <= 1:
        raise StepSkipped("STARTING LINEUPS PROJECTION produced 0 rows; keeping previous tab")
    tab = store.write_test_tab(MAIN_SPREADSHEET_ID, LIVE_TAB, grid, label="NBA CHEAT SHEET AND PROPS")
    return {"tab": tab, "rows": len(grid) - 1}
