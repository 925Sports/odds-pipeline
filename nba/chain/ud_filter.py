"""Step 3: Port of exportDataToUDFilter -> UD FILTER TEST.

Reads 'UNDERDOG FILTER' from the Underdog source workbook
(1_e5Vt_yLVWdj9dyFSYTt0dvGUZQfBMTCfuEB7jNEdRM), keeps NBA rows, computes
'Match Date' from 'Match Progress', and writes to 'UD FILTER TEST' in
NBA CHEAT SHEET AND PROPS.

Blocker until resolved by Eric: share 1_e5Vt_yLVWdj9dyFSYTt0dvGUZQfBMTCfuEB7jNEdRM
with github-sheets@sports-data-519219.iam.gserviceaccount.com (Viewer).
"""
import re
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .sheets_helper import (
    MAIN_SPREADSHEET_ID,
    UD_SOURCE_SPREADSHEET_ID,
    SheetsStore,
    StepSkipped,
    cell_val,
)

CT = ZoneInfo("America/Chicago")
SOURCE_TAB = "UNDERDOG FILTER"
LIVE_TAB = "UD FILTER"

DAY_MAP = {"SUN": 0, "MON": 1, "TUE": 2, "WED": 3, "THU": 4, "FRI": 5, "SAT": 6}


def _fmt_mdy(dt: datetime) -> str:
    return f"{dt.month}/{dt.day}/{dt.year}"


def parse_match_progress_date(value: Any, now_ct: datetime) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        dt = value.astimezone(CT) if value.tzinfo else value
        return _fmt_mdy(dt)
    if isinstance(value, (int, float)) and 30000 < value < 100000:
        dt = datetime(1899, 12, 30) + timedelta(days=float(value))
        return _fmt_mdy(dt)
    if not isinstance(value, str):
        return ""
    trimmed = value.strip()
    if not trimmed:
        return ""
    if re.match(r"^\d{4}-\d{2}-\d{2}$", trimmed):
        y, m, d = trimmed.split("-")
        return f"{int(m)}/{int(d)}/{int(y)}"

    parts = trimmed.split()
    if len(parts) == 2:
        day_abbr = parts[0].upper()
        time_str = parts[1]
        if day_abbr in DAY_MAP:
            m = re.match(r"^(\d{1,2}):(\d{2})(am|pm)$", time_str, re.IGNORECASE)
            if m:
                hh = int(m.group(1))
                mm = int(m.group(2))
                ampm = m.group(3).lower()
                if ampm == "pm" and hh != 12:
                    hh += 12
                if ampm == "am" and hh == 12:
                    hh = 0
                current_day = (now_ct.weekday() + 1) % 7  # Sun=0..Sat=6
                days_to_add = (DAY_MAP[day_abbr] - current_day + 7) % 7
                today_at = now_ct.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if days_to_add == 0 and today_at < now_ct:
                    days_to_add = 7
                candidate = (now_ct + timedelta(days=days_to_add)).replace(
                    hour=hh, minute=mm, second=0, microsecond=0
                )
                return _fmt_mdy(candidate)
    return ""


def transform(source_data: list[list[Any]], now_ct: datetime | None = None) -> list[list[Any]]:
    if not source_data:
        raise StepSkipped("Source tab 'UNDERDOG FILTER' is empty")
    headers = list(source_data[0])
    if "Match Progress" not in headers or "Sport ID" not in headers:
        raise ValueError("Required column ('Match Progress' or 'Sport ID') not found in UNDERDOG FILTER")
    match_progress_idx = headers.index("Match Progress")
    sport_id_idx = headers.index("Sport ID")
    if "Match Date" not in headers:
        headers.append("Match Date")
    match_date_idx = headers.index("Match Date")

    now = now_ct or datetime.now(CT)
    out: list[list[Any]] = [list(headers)]
    for raw in source_data[1:]:
        sport = str(cell_val(raw, sport_id_idx, "")).upper()
        if sport != "NBA":
            continue
        new_date = parse_match_progress_date(cell_val(raw, match_progress_idx, ""), now)
        row = list(raw)
        while len(row) < len(headers):
            row.append("")
        row[match_date_idx] = new_date
        out.append(row)
    return out


def run(store: SheetsStore, now_ct: datetime | None = None) -> dict:
    source_data = store.read_tab(
        UD_SOURCE_SPREADSHEET_ID, SOURCE_TAB, label="Underdog source (UNDERDOG FILTER)"
    )
    if not source_data:
        raise StepSkipped(f"Tab '{SOURCE_TAB}' not found or empty in {UD_SOURCE_SPREADSHEET_ID}")
    grid = transform(source_data, now_ct=now_ct)
    tab = store.write_test_tab(MAIN_SPREADSHEET_ID, LIVE_TAB, grid, label="NBA CHEAT SHEET AND PROPS")
    return {"tab": tab, "rows": len(grid) - 1}
