"""Step 7: Port of updateFinalProjections -> FINAL PROJECTIONS TEST.

Reads PROJECTIONS, COMBO DATA, FINAL PROJECTIONS (for existing header order),
Game Odds Snap, CHEAT SHEET, and DRAFTTABLE from NBA CHEAT SHEET AND PROPS and
writes to 'FINAL PROJECTIONS TEST'.

Deliberate fixes vs Apps Script:
- Uses the current game ODDS tab for Fav, Spread, O/U, and Opp, falling back to
  Game Odds Snap when current ODDS are unavailable.
- Uses actual current UTC time (now_utc) instead of the hardcoded
  '2026-01-26T19:11:00Z' timestamp when filtering upcoming Game Odds Snap rows.
- Guards column indices >= 0 before assigning into rows so missing optional
  columns cannot corrupt the last column in Python.
- Does not clear 'FINAL PROJECTIONS TEST' when PROJECTIONS is empty.
"""
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .sheets_helper import (
    MAIN_SPREADSHEET_ID,
    SheetsStore,
    StepSkipped,
    cell_str,
    cell_val,
    to_float,
)

LIVE_TAB = "FINAL PROJECTIONS"
DEFAULT_IMG = (
    "https://png.pngtree.com/png-vector/20220809/ourmid/"
    "pngtree-businessman-icon-from-commerce-set-administrator-clerk-male-vector-png-image_19450674.png"
)

TEAM_FULL_NAMES = {
    "ATL": "Atlanta Hawks", "BOS": "Boston Celtics", "BKN": "Brooklyn Nets",
    "CHA": "Charlotte Hornets", "CHI": "Chicago Bulls", "CLE": "Cleveland Cavaliers",
    "DAL": "Dallas Mavericks", "DEN": "Denver Nuggets", "DET": "Detroit Pistons",
    "GSW": "Golden State Warriors", "HOU": "Houston Rockets", "IND": "Indiana Pacers",
    "LAC": "Los Angeles Clippers", "LAL": "Los Angeles Lakers", "MEM": "Memphis Grizzlies",
    "MIA": "Miami Heat", "MIL": "Milwaukee Bucks", "MIN": "Minnesota Timberwolves",
    "NOP": "New Orleans Pelicans", "NYK": "New York Knicks", "OKC": "Oklahoma City Thunder",
    "ORL": "Orlando Magic", "PHI": "Philadelphia 76ers", "PHX": "Phoenix Suns",
    "POR": "Portland Trail Blazers", "SAC": "Sacramento Kings", "SAS": "San Antonio Spurs",
    "TOR": "Toronto Raptors", "UTA": "Utah Jazz", "WAS": "Washington Wizards",
}
REVERSE_TEAM_FULL_NAMES = {v: k for k, v in TEAM_FULL_NAMES.items()}

STAT_MAPPING = {
    "points": {"proj": "Points", "avg": "PTS Avg"},
    "rebounds": {"proj": "Rebounds", "avg": "REB Avg"},
    "assists": {"proj": "Assists", "avg": "AST Avg"},
    "threes": {"proj": "Threes"},
    "blocks": {"proj": "Blocks", "avg": "BLK Avg"},
    "steals": {"proj": "Steals", "avg": "STL Avg"},
    "turnovers": {"proj": "Turnovers", "avg": "TO Avg"},
    "points+rebounds+assists": {"proj": "PointsReboundsAssists"},
    "points+rebounds": {"proj": "PointsRebounds"},
    "points+assists": {"proj": "PointsAssists"},
    "rebounds+assists": {"proj": "ReboundsAssists"},
    "free throws attempts": {"proj": "FreeThrowsAttempts"},
    "free throws made": {"proj": "FreeThrowsMade"},
    "field goals": {"proj": "FieldGoals", "avg": "FG Avg"},
    "assists q1": {"proj": "AssistsQ1"},
    "rebounds q1": {"proj": "ReboundsQ1"},
    "points q1": {"proj": "PointsQ1"},
    "blocks+steals": {"proj": "BlocksSteals"},
    "fantasy points": {"proj": "Fantasy Score", "avg": "FPTS Avg"},
    "fantasy score": {"proj": "Fantasy Score", "avg": "FPTS Avg"},
}


def normalize_name(name: Any) -> str:
    s = str(name or "")
    return re.sub(
        r"\s+(II|III|IV|Jr\.?|Sr\.?|I|Esq\.?|O|&nbsp;|·\s*\$\d+|\s*FPTS\s*\d+\.\d+|\s*VALUE\s*\d+\.\d+x)",
        "",
        s,
        flags=re.IGNORECASE,
    ).strip()


def _parse_dt(val: Any) -> datetime | None:
    if val is None or val == "":
        return None
    if isinstance(val, datetime):
        return val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, (int, float)) and 30000 < val < 100000:
        return datetime(1899, 12, 30, tzinfo=timezone.utc) + timedelta(days=float(val))
    s = str(val).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _idx(headers: list[Any], name: str) -> int:
    try:
        return headers.index(name)
    except ValueError:
        return -1


def _set(row: list[Any], idx: int, val: Any) -> None:
    if idx >= 0:
        row[idx] = val


def transform(
    proj_rows: list[list[Any]],
    combo_rows: list[list[Any]],
    existing_final_rows: list[list[Any]],
    odds_rows: list[list[Any]],
    cheat_rows: list[list[Any]],
    drafttable_rows: list[list[Any]],
    now_utc: datetime | None = None,
) -> list[list[Any]]:
    if len(proj_rows) < 2:
        return []

    existing_headers = list(existing_final_rows[0]) if existing_final_rows else []
    headers = list(existing_headers)
    if not headers or "Player Salary" not in headers:
        headers = list(proj_rows[0])
        if "DraftKings" not in headers:
            headers = ["DraftKings", "FanDuel", "PrizePicks", "Underdog", "Fav", "Spread", "O/U"] + headers
        if "Match Title (Underdog)" not in headers:
            ins = (headers.index("O/U") + 1) if "O/U" in headers else len(headers)
            headers[ins:ins] = [
                "Match Title (Underdog)", "Game Short Title (Underdog)",
                "Venue Name (Underdog)", "Venue Type (Underdog)",
                "Broadcasts (Underdog)", "Player Salary", "Player Image",
                "Tournament", "Game Start Time",
            ]

    # Deduplicate PROJECTIONS by normalized name | pos | team
    unique_data: list[list[Any]] = []
    seen: set[str] = set()
    for row in proj_rows[1:]:
        player = cell_str(row, 0)
        pos = cell_str(row, 1)
        team = cell_str(row, 2)
        key = f"{normalize_name(player)}|{pos}|{team}"
        if key not in seen:
            seen.add(key)
            unique_data.append(row)

    # DRAFTTABLE map
    dt_headers = drafttable_rows[0] if drafttable_rows else []
    dt_player_idx = _idx(dt_headers, "Player Name")
    dt_slate_idx = _idx(dt_headers, "Slate Type")
    dt_sal_idx = _idx(dt_headers, "Salary")
    dt_img_idx = _idx(dt_headers, "Player Image")
    dt_game_idx = _idx(dt_headers, "Game")
    dt_start_idx = _idx(dt_headers, "Game Start Time")
    dt_team_idx = _idx(dt_headers, "Team")
    dt_pos_idx = _idx(dt_headers, "Position")

    player_data_map: dict[str, dict[str, Any]] = {}
    player_image_map: dict[str, str] = {}
    if dt_player_idx >= 0:
        for row in drafttable_rows[1:]:
            player = cell_str(row, dt_player_idx)
            if not player:
                continue
            if player not in player_image_map:
                player_image_map[player] = cell_str(row, dt_img_idx) or DEFAULT_IMG
            if player not in player_data_map:
                player_data_map[player] = {
                    "tournament": cell_val(row, dt_game_idx, ""),
                    "gameStartTime": cell_val(row, dt_start_idx, ""),
                    "team": cell_val(row, dt_team_idx, "") if dt_team_idx >= 0 else "",
                    "position": cell_val(row, dt_pos_idx, "") if dt_pos_idx >= 0 else "",
                }
        for row in drafttable_rows[1:]:
            player = cell_str(row, dt_player_idx)
            slate_type = cell_str(row, dt_slate_idx)
            salary = cell_val(row, dt_sal_idx, "")
            if player and salary != "":
                entry = player_data_map[player]
                if not entry.get("salary") or (slate_type == "Classic" and not entry.get("hasClassic")):
                    entry["salary"] = salary
                    entry["hasClassic"] = (slate_type == "Classic")
        for player, img in player_image_map.items():
            player_data_map.setdefault(player, {})["playerImage"] = img

    proj_headers = proj_rows[0]
    proj_to_final = [_idx(headers, h) for h in proj_headers]
    final_data: list[list[Any]] = [headers]
    for row in unique_data:
        r = [""] * len(headers)
        for src_i, dst_i in enumerate(proj_to_final):
            if dst_i >= 0 and src_i < len(row):
                r[dst_i] = row[src_i]
        final_data.append(r)

    player_idx = _idx(headers, "Player")
    pos_idx = _idx(headers, "Position")
    team_idx = _idx(headers, "Team")
    opp_idx = _idx(headers, "Opp")
    sal_idx = _idx(headers, "Player Salary")
    img_idx = _idx(headers, "Player Image")
    tourn_idx = _idx(headers, "Tournament")
    gst_idx = _idx(headers, "Game Start Time")

    proj_players = {normalize_name(cell_str(r, 0)) for r in unique_data}
    for player, info in player_data_map.items():
        if normalize_name(player) not in proj_players:
            new_row = [""] * len(headers)
            _set(new_row, player_idx, player)
            _set(new_row, pos_idx, info.get("position") or "Unknown")
            _set(new_row, team_idx, info.get("team", ""))
            _set(new_row, sal_idx, info.get("salary", ""))
            _set(new_row, img_idx, info.get("playerImage", ""))
            _set(new_row, tourn_idx, info.get("tournament", ""))
            _set(new_row, gst_idx, info.get("gameStartTime", ""))
            final_data.append(new_row)

    # COMBO DATA averages
    player_stat_map: dict[str, dict[str, list[float]]] = {}
    for row in combo_rows[1:]:
        if len(row) < 24:
            continue
        market = str(row[5] or "").replace("player_", "").lower()
        player = str(row[6] or "")
        avg_line = to_float(row[15], 0.0)
        projection = to_float(row[23], 0.0)
        if avg_line is None or projection is None:
            continue
        stat = STAT_MAPPING.get(market)
        if not stat:
            continue
        fproj = (avg_line + projection) / 2.0
        pm = player_stat_map.setdefault(player, {})
        for key_col in (stat.get("proj"), stat.get("avg")):
            if key_col:
                pm.setdefault(key_col, []).append(fproj)

    # Game Odds Snap
    current_dt = now_utc or datetime.now(timezone.utc)
    team_odds_map: dict[str, dict[str, Any]] = {}
    for row in odds_rows[1:]:
        if len(row) < 14:
            continue
        commence_dt = _parse_dt(row[1])
        if commence_dt and commence_dt > current_dt and row[2]:
            team_ab = REVERSE_TEAM_FULL_NAMES.get(str(row[2]))
            opp_ab = REVERSE_TEAM_FULL_NAMES.get(str(row[3]), "")
            ou_val = row[5] or ""
            spread_val = row[13] or ""
            sp_num = to_float(spread_val)
            fav_val = "Yes" if (sp_num is not None and sp_num < 0) else "No"
            if team_ab and team_ab not in team_odds_map:
                team_odds_map[team_ab] = {"oppAb": opp_ab, "ou": ou_val, "spread": spread_val, "fav": fav_val}

    # CHEAT SHEET Underdog metadata
    cheat_headers = cheat_rows[0] if cheat_rows else []
    c_player_idx = _idx(cheat_headers, "Player")
    c_mt_idx = _idx(cheat_headers, "Match Title (Underdog)")
    c_gst_idx = _idx(cheat_headers, "Game Short Title (Underdog)")
    c_vn_idx = _idx(cheat_headers, "Venue Name (Underdog)")
    c_vt_idx = _idx(cheat_headers, "Venue Type (Underdog)")
    c_bc_idx = _idx(cheat_headers, "Broadcasts (Underdog)")
    cheat_player_map: dict[str, dict[str, Any]] = {}
    if c_player_idx >= 0:
        for row in cheat_rows[1:]:
            pl = cell_str(row, c_player_idx)
            if not pl:
                continue
            cm = cheat_player_map.setdefault(pl, {})
            cm["matchTitle"] = cm.get("matchTitle") or cell_val(row, c_mt_idx, "")
            cm["gameShortTitle"] = cm.get("gameShortTitle") or cell_val(row, c_gst_idx, "")
            cm["venueName"] = cm.get("venueName") or cell_val(row, c_vn_idx, "")
            cm["venueType"] = cm.get("venueType") or cell_val(row, c_vt_idx, "")
            cm["broadcasts"] = cm.get("broadcasts") or cell_val(row, c_bc_idx, "")

    header_idx = {h: i for i, h in enumerate(headers)}
    pts_avg_idx = header_idx.get("PTS Avg", -1)
    reb_avg_idx = header_idx.get("REB Avg", -1)
    orb_avg_idx = header_idx.get("ORB Avg", -1)
    drb_avg_idx = header_idx.get("DRB Avg", -1)
    ast_avg_idx = header_idx.get("AST Avg", -1)
    blk_avg_idx = header_idx.get("BLK Avg", -1)
    stl_avg_idx = header_idx.get("STL Avg", -1)
    to_avg_idx = header_idx.get("TO Avg", -1)

    for row in final_data[1:]:
        player = cell_str(row, player_idx)
        if player in player_stat_map:
            for col_name, vals in player_stat_map[player].items():
                ci = header_idx.get(col_name, -1)
                if ci >= 0 and vals:
                    row[ci] = sum(vals) / len(vals)

        team_ab = cell_str(row, team_idx).upper()
        if team_ab not in team_odds_map:
            from .game_odds import ALIASES
            team_ab = ALIASES.get(team_ab, team_ab)
        if team_ab in team_odds_map:
            oi = team_odds_map[team_ab]
            _set(row, opp_idx, oi["oppAb"])
            _set(row, header_idx.get("O/U", -1), oi["ou"])
            _set(row, header_idx.get("Spread", -1), oi["spread"])
            _set(row, header_idx.get("Fav", -1), oi["fav"])

        if player in cheat_player_map:
            ci = cheat_player_map[player]
            _set(row, header_idx.get("Match Title (Underdog)", -1), ci["matchTitle"])
            _set(row, header_idx.get("Game Short Title (Underdog)", -1), ci["gameShortTitle"])
            _set(row, header_idx.get("Venue Name (Underdog)", -1), ci["venueName"])
            _set(row, header_idx.get("Venue Type (Underdog)", -1), ci["venueType"])
            _set(row, header_idx.get("Broadcasts (Underdog)", -1), ci["broadcasts"])

        if player in player_data_map:
            di = player_data_map[player]
            _set(row, sal_idx, di.get("salary", ""))
            _set(row, img_idx, di.get("playerImage") or DEFAULT_IMG)
            _set(row, tourn_idx, di.get("tournament", ""))
            _set(row, gst_idx, di.get("gameStartTime", ""))

        pts = to_float(cell_val(row, pts_avg_idx, 0), 0.0) or 0.0
        reb = to_float(cell_val(row, reb_avg_idx, 0), 0.0) or 0.0
        if reb == 0.0:
            reb = (to_float(cell_val(row, orb_avg_idx, 0), 0.0) or 0.0) + (
                to_float(cell_val(row, drb_avg_idx, 0), 0.0) or 0.0
            )
        ast = to_float(cell_val(row, ast_avg_idx, 0), 0.0) or 0.0
        blk = to_float(cell_val(row, blk_avg_idx, 0), 0.0) or 0.0
        stl = to_float(cell_val(row, stl_avg_idx, 0), 0.0) or 0.0
        tov = to_float(cell_val(row, to_avg_idx, 0), 0.0) or 0.0
        if pts > 0 or reb > 0 or ast > 0 or blk > 0 or stl > 0 or tov > 0:
            dk = pts * 1.0 + reb * 1.25 + ast * 1.5 + stl * 2.0 + blk * 2.0 - tov * 0.5
            dbl = sum(1 for x in (pts, reb, ast, stl, blk) if x >= 10.0)
            if dbl >= 2:
                dk += 1.5
            if dbl >= 3:
                dk += 3.0
            fd_pp_ud = pts * 1.0 + reb * 1.2 + ast * 1.5 + stl * 3.0 + blk * 3.0 - tov * 1.0
            _set(row, header_idx.get("DraftKings", -1), dk)
            _set(row, header_idx.get("FanDuel", -1), fd_pp_ud)
            _set(row, header_idx.get("PrizePicks", -1), fd_pp_ud)
            _set(row, header_idx.get("Underdog", -1), fd_pp_ud)

    return final_data


def run(store: SheetsStore, now_utc: datetime | None = None) -> dict:
    proj = store.read_tab(MAIN_SPREADSHEET_ID, "PROJECTIONS", label="NBA CHEAT SHEET AND PROPS")
    combo = store.read_tab(MAIN_SPREADSHEET_ID, "COMBO DATA", label="NBA CHEAT SHEET AND PROPS")
    existing_final = store.read_tab(MAIN_SPREADSHEET_ID, "FINAL PROJECTIONS", label="NBA CHEAT SHEET AND PROPS")
    odds = store.read_tab(MAIN_SPREADSHEET_ID, "Game Odds Snap", label="NBA CHEAT SHEET AND PROPS")
    cheat = store.read_tab(MAIN_SPREADSHEET_ID, "CHEAT SHEET", label="NBA CHEAT SHEET AND PROPS")
    dt = store.read_tab(MAIN_SPREADSHEET_ID, "DRAFTTABLE", label="NBA CHEAT SHEET AND PROPS")
    if len(proj) < 2:
        raise StepSkipped("'PROJECTIONS' is empty or missing")
    from .game_odds import export_if_configured, load_current_game_lines, merge_snapshot
    current = load_current_game_lines(store, now_utc)
    export_if_configured(current)
    odds = merge_snapshot(current, odds)
    grid = transform(proj, combo, existing_final, odds, cheat, dt, now_utc=now_utc)
    if len(grid) <= 1:
        raise StepSkipped("FINAL PROJECTIONS produced 0 rows; keeping previous tab")
    tab = store.write_test_tab(MAIN_SPREADSHEET_ID, LIVE_TAB, grid, label="NBA CHEAT SHEET AND PROPS")
    return {"tab": tab, "rows": len(grid) - 1}
