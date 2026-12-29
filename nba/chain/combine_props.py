"""Step 2: Port of combinePropData -> Combined TEST.

Combines PrizePicks ('Prizepicks') and Underdog ('UD FILTER') props from
NBA CHEAT SHEET AND PROPS into 'Combined TEST'.

Deliberate fix vs Apps Script:
- Removed stale hardcoded 'Thu 08:00pm' -> '7/31/2025' special case; weekday+time
  strings compute the next occurrence dynamically instead.
- If column AA (index 26) is out of range on a UD FILTER row, falls back to the
  'Match Date' header column when present.
"""
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .sheets_helper import (
    MAIN_SPREADSHEET_ID,
    SheetsStore,
    StepSkipped,
    cell_val,
    js_fixed,
    to_float,
)

LIVE_TAB = "Combined"

HEADERS = [
    "Player Name",
    "Stat Type",
    "PrizePicks Line",
    "Underdog Line",
    "Line Difference",
    "Average Line",
    "Team (PrizePicks)",
    "Position (PrizePicks)",
    "Combined Date",
    "PrizePicks Date",
    "PrizePicks Start Time",
    "Underdog Date",
    "Higher Price (Underdog)",
    "Lower Price (Underdog)",
    "Match Title (Underdog)",
    "Game Short Title (Underdog)",
    "Venue Name (Underdog)",
    "Venue Type (Underdog)",
    "Broadcasts (Underdog)",
    "Player Position Name (Underdog)",
    "Player Image URL (Underdog)",
    "Odds Type (PrizePicks)",
    "Headshot URL (PrizePicks)",
    "Data ID (PrizePicks)",
    "Combined Headshot URL",
]

STAT_TYPE_MAPPINGS = {
    "passing tds": "Passing TDs",
    "pass tds": "Passing TDs",
    "rushing": "Rushing Yards",
    "rush": "Rushing Yards",
    "rush yards": "Rushing Yards",
    "fantasy points": "Fantasy Score",
    "fantasy score": "Fantasy Score",
    "player_rush_yds": "Rushing Yards",
    "rushing yards": "Rushing Yards",
    "passing yards": "Passing Yards",
    "pass yards": "Passing Yards",
    "rush + rec yards": "Rush+Rec Yards",
    "rush+rec yards": "Rush+Rec Yards",
    "rush + rec tds": "Anytime TD",
    "player_anytime_td": "Anytime TD",
    "passing attempts": "Passing Attempts",
    "pass attempts": "Passing Attempts",
}

# JS getDay(): Sun=0 .. Sat=6
DAY_MAP = {"Sun": 0, "Mon": 1, "Tue": 2, "Wed": 3, "Thu": 4, "Fri": 5, "Sat": 6}


def normalize_stat_type(stat_type: Any) -> str:
    if not stat_type or not isinstance(stat_type, str):
        return ""
    normalized = stat_type.strip().lower()
    mapped = STAT_TYPE_MAPPINGS.get(normalized, normalized)
    return re.sub(r"\s+", "", mapped).lower()


def normalize_date(date_input: Any, now: datetime | None = None) -> str | None:
    if date_input is None or date_input == "":
        return None
    if isinstance(date_input, datetime):
        dt = date_input.astimezone(timezone.utc) if date_input.tzinfo else date_input
        return f"{dt.month}/{dt.day}/{dt.year}"
    # Google Sheets serial date number (if UNFORMATTED_VALUE returns a numeric date)
    if isinstance(date_input, (int, float)) and 30000 < date_input < 100000:
        dt = datetime(1899, 12, 30, tzinfo=timezone.utc) + timedelta(days=float(date_input))
        return f"{dt.month}/{dt.day}/{dt.year}"

    s = str(date_input).strip()
    if not s:
        return None
    parts = s.split(" ")
    if len(parts) >= 2 and parts[0] in DAY_MAP:
        current = now or datetime.now(timezone.utc)
        target_day = DAY_MAP[parts[0]]
        current_day = (current.weekday() + 1) % 7  # Sun=0..Sat=6
        days_to_add = (target_day - current_day + 7) % 7 or 7
        target_date = current + timedelta(days=days_to_add)
        return f"{target_date.month}/{target_date.day}/{target_date.year}"

    date_part = re.split(r"[T ]", s)[0]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", date_part):
        y, m, d = date_part.split("-")
        return f"{int(m)}/{int(d)}/{y}"
    if re.match(r"^\d{1,2}/\d{1,2}/\d{4}$", date_part):
        return date_part
    return date_part


def _idx(headers: list[Any], name: str) -> int:
    try:
        return headers.index(name)
    except ValueError:
        return -1


def transform(
    pp_rows: list[list[Any]],
    ud_rows: list[list[Any]],
    now: datetime | None = None,
) -> list[list[Any]]:
    pp_headers = pp_rows[0] if pp_rows else []
    pp_data = pp_rows[1:] if len(pp_rows) > 1 else []
    ud_headers = ud_rows[0] if ud_rows else []
    ud_data = ud_rows[1:] if len(ud_rows) > 1 else []

    pp_player_idx = _idx(pp_headers, "Player Name")
    pp_stat_idx = _idx(pp_headers, "Stat Type")
    pp_line_idx = _idx(pp_headers, "Line Score")
    pp_team_idx = _idx(pp_headers, "Team")
    pp_pos_idx = _idx(pp_headers, "Position")
    pp_date_idx = _idx(pp_headers, "Date")
    pp_start_idx = _idx(pp_headers, "Start Time (CST)")
    pp_odds_idx = _idx(pp_headers, "Odds Type")
    pp_headshot_idx = _idx(pp_headers, "Headshot URL")
    pp_data_id_idx = _idx(pp_headers, "Data ID")

    ud_player_idx = _idx(ud_headers, "Player Name")
    ud_stat_idx = _idx(ud_headers, "Stat Description")
    ud_val_idx = _idx(ud_headers, "Stat Value")
    ud_match_date_idx = _idx(ud_headers, "Match Date")
    ud_date_idx = 26 if len(ud_headers) > 26 else ud_match_date_idx
    ud_higher_idx = _idx(ud_headers, "Higher Price")
    ud_lower_idx = _idx(ud_headers, "Lower Price")
    ud_match_title_idx = _idx(ud_headers, "Match Title")
    ud_game_short_idx = _idx(ud_headers, "Game Short Title")
    ud_venue_name_idx = _idx(ud_headers, "Venue Name")
    ud_venue_type_idx = _idx(ud_headers, "Venue Type")
    ud_broadcasts_idx = _idx(ud_headers, "Broadcasts")
    ud_pos_name_idx = _idx(ud_headers, "Player Position Name")
    ud_img_idx = _idx(ud_headers, "Player Image URL")

    pp_props: dict[str, dict[str, Any]] = {}
    ud_props: dict[str, dict[str, Any]] = {}
    all_keys: set[str] = set()

    for row in pp_data:
        player_name = cell_val(row, pp_player_idx, "")
        stat_type = cell_val(row, pp_stat_idx, "")
        odds_type = cell_val(row, pp_odds_idx, "")
        if odds_type in ("goblin", "demon"):
            continue
        if not player_name or not stat_type:
            continue
        norm_date = normalize_date(cell_val(row, pp_date_idx, ""), now=now)
        if not norm_date:
            continue
        stat_str = str(stat_type)
        key = f"{player_name}|{normalize_stat_type(stat_str)}|{norm_date}"
        pp_props[key] = {
            "line": cell_val(row, pp_line_idx, ""),
            "originalStatType": STAT_TYPE_MAPPINGS.get(stat_str.lower(), stat_str),
            "team": cell_val(row, pp_team_idx, ""),
            "position": cell_val(row, pp_pos_idx, ""),
            "date": norm_date,
            "startTime": cell_val(row, pp_start_idx, ""),
            "oddsType": odds_type,
            "headshotURL": cell_val(row, pp_headshot_idx, ""),
            "dataID": cell_val(row, pp_data_id_idx, ""),
        }
        all_keys.add(key)

    for row in ud_data:
        player_name = cell_val(row, ud_player_idx, "")
        stat_desc = cell_val(row, ud_stat_idx, "")
        if not player_name or not stat_desc:
            continue
        raw_date = cell_val(row, ud_date_idx, "")
        if raw_date == "" and ud_match_date_idx >= 0 and ud_match_date_idx != ud_date_idx:
            raw_date = cell_val(row, ud_match_date_idx, "")
        norm_date = normalize_date(raw_date, now=now)
        if not norm_date:
            continue
        stat_str = str(stat_desc)
        key = f"{player_name}|{normalize_stat_type(stat_str)}|{norm_date}"
        ud_props[key] = {
            "line": cell_val(row, ud_val_idx, ""),
            "originalStatType": STAT_TYPE_MAPPINGS.get(stat_str.lower(), stat_str),
            "udDate": norm_date,
            "higherPrice": cell_val(row, ud_higher_idx, ""),
            "lowerPrice": cell_val(row, ud_lower_idx, ""),
            "matchTitle": cell_val(row, ud_match_title_idx, ""),
            "gameShortTitle": cell_val(row, ud_game_short_idx, ""),
            "venueName": cell_val(row, ud_venue_name_idx, ""),
            "venueType": cell_val(row, ud_venue_type_idx, ""),
            "broadcasts": cell_val(row, ud_broadcasts_idx, ""),
            "playerPositionName": cell_val(row, ud_pos_name_idx, ""),
            "playerImageURL": cell_val(row, ud_img_idx, ""),
        }
        all_keys.add(key)

    out: list[list[Any]] = [HEADERS]
    for key in sorted(all_keys):
        player_name, _stat_norm, date_str = key.split("|", 2)
        pp = pp_props.get(key)
        ud = ud_props.get(key)
        stat_type = pp["originalStatType"] if pp else (ud["originalStatType"] if ud else "")
        pp_line = pp["line"] if pp else ""
        ud_line = ud["line"] if ud else ""
        pp_num = to_float(pp_line) if pp_line != "" else None
        ud_num = to_float(ud_line) if ud_line != "" else None

        line_diff = js_fixed(pp_num - ud_num, 1) if (pp_num is not None and ud_num is not None) else ""
        if pp_num is not None and ud_num is not None:
            avg_line = js_fixed((pp_num + ud_num) / 2.0, 1)
        elif pp_num is not None:
            avg_line = js_fixed(pp_num, 1)
        elif ud_num is not None:
            avg_line = js_fixed(ud_num, 1)
        else:
            avg_line = ""

        ud_img = (ud and ud["playerImageURL"]) or "n/a"
        pp_img = (pp and pp["headshotURL"]) or "n/a"
        combined_img = ud_img if (ud_img and ud_img != "n/a") else (pp_img if (pp_img and pp_img != "n/a") else "n/a")

        out.append([
            player_name,
            stat_type,
            pp_line,
            ud_line,
            line_diff,
            avg_line,
            (pp and pp["team"]) or "n/a",
            (pp and pp["position"]) or "n/a",
            date_str,
            (pp and pp["date"]) or "n/a",
            (pp and pp["startTime"]) or "n/a",
            (ud and ud["udDate"]) or "n/a",
            (ud and ud["higherPrice"]) or "n/a",
            (ud and ud["lowerPrice"]) or "n/a",
            (ud and ud["matchTitle"]) or "n/a",
            (ud and ud["gameShortTitle"]) or "n/a",
            (ud and ud["venueName"]) or "n/a",
            (ud and ud["venueType"]) or "n/a",
            (ud and ud["broadcasts"]) or "n/a",
            (ud and ud["playerPositionName"]) or "n/a",
            ud_img,
            (pp and pp["oddsType"]) or "n/a",
            pp_img,
            (pp and pp["dataID"]) or "n/a",
            combined_img,
        ])
    return out


def run(store: SheetsStore, now: datetime | None = None) -> dict:
    pp_rows = store.read_tab(MAIN_SPREADSHEET_ID, "Prizepicks", label="NBA CHEAT SHEET AND PROPS")
    ud_rows = store.read_tab(MAIN_SPREADSHEET_ID, "UD FILTER", label="NBA CHEAT SHEET AND PROPS")
    if not pp_rows and not ud_rows:
        raise StepSkipped("Both 'Prizepicks' and 'UD FILTER' are missing or empty")
    grid = transform(pp_rows, ud_rows, now=now)
    tab = store.write_test_tab(MAIN_SPREADSHEET_ID, LIVE_TAB, grid, label="NBA CHEAT SHEET AND PROPS")
    return {"tab": tab, "rows": len(grid) - 1}
