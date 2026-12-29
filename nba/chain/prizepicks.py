"""Step 4: Port of fetchPrizePicksnfl (league 7 = NBA) -> Prizepicks TEST.

Calls PrizePicks partner API for NBA (league_id=7, single_stat=true) and writes
to 'Prizepicks TEST' (and 'FailedLeagues TEST' on failure) in
NBA CHEAT SHEET AND PROPS.

Deliberate fixes vs Apps Script:
- API key is read from env var PRIZEPICKS_API_KEY (never hardcoded). If unset or
  left at the placeholder 'YOUR_PRIZEPICKS_API_KEY', the step skips cleanly.
- Does NOT clear 'Prizepicks TEST' before fetching: keeps previous data if the
  request fails or returns no rows.
- Logs failures to 'FailedLeagues TEST' in the main workbook instead of the
  unrelated spreadsheet 1-Vc6fkKcCAa0PhySGXY4Whnds3fsVMniJHf5Mk9f_AU that
  checkForFailedLeagues referenced by mistake.
"""
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from .sheets_helper import MAIN_SPREADSHEET_ID, SheetsStore, StepSkipped, to_float

LIVE_TAB = "Prizepicks"
FAILED_LIVE_TAB = "FailedLeagues"
NBA_LEAGUE_ID = 7
NBA_LEAGUE_NAME = "NBA"
PRIZEPICKS_URL = f"https://partner-api.prizepicks.com/projections?league_id={NBA_LEAGUE_ID}&single_stat=true"

HEADERS = [
    "Source", "Sport", "Player ID", "Player Name", "Position", "Team",
    "Stat Type", "Line Score", "Adjusted Odds", "Implied Probability",
    "Date", "Start Time (CST)", "Status", "League", "Odds Type",
    "Headshot URL", "Data ID",
]

CST_FIXED = timezone(timedelta(hours=-6))


def calculate_implied_probability(odds: Any) -> Any:
    if odds is None or odds == "":
        return "N/A"
    num = to_float(odds)
    if num is None or num == 0:
        return "N/A"
    if num > 0:
        return 100.0 / (num + 100.0)
    return (-num) / (-num + 100.0)


def _format_cst(iso_str: str) -> tuple[str, str]:
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        cst = dt.astimezone(CST_FIXED)
        date_cst = cst.strftime("%Y-%m-%d")
        hour12 = cst.hour % 12 or 12
        ampm = "AM" if cst.hour < 12 else "PM"
        time_cst = f"{hour12}:{cst.minute:02d} {ampm}"
        return date_cst, time_cst
    except Exception:
        return "N/A", "N/A"


def parse_prizepicks_payload(payload: dict[str, Any]) -> list[list[Any]]:
    projections = payload.get("data")
    if not isinstance(projections, list):
        raise ValueError("PrizePicks payload missing valid 'data' list")
    included = payload.get("included") or []

    player_map: dict[str, dict[str, Any]] = {}
    team_map: dict[str, dict[str, Any]] = {}
    league_map: dict[str, str] = {}
    game_map: dict[str, dict[str, Any]] = {}

    for item in included:
        t = item.get("type")
        iid = item.get("id")
        attrs = item.get("attributes") or {}
        rels = item.get("relationships") or {}
        if t == "new_player":
            player_map[iid] = {
                "name": attrs.get("name") or "Unknown",
                "position": attrs.get("position") or "N/A",
                "teamId": ((rels.get("team_data") or {}).get("data") or {}).get("id"),
                "imageUrl": attrs.get("image_url") or "N/A",
            }
        elif t == "team":
            team_map[iid] = {
                "name": attrs.get("team_name") or "N/A",
                "abbreviation": attrs.get("abbreviation") or "N/A",
            }
        elif t == "league":
            league_map[iid] = attrs.get("name") or "N/A"
        elif t == "game":
            game_map[iid] = attrs

    rows: list[list[Any]] = [HEADERS]
    for proj in projections:
        attrs = proj.get("attributes") or {}
        rels = proj.get("relationships") or {}
        player_id = ((rels.get("new_player") or {}).get("data") or {}).get("id")
        player = player_map.get(player_id) if player_id else None
        if player is None:
            player = {"name": "Unknown", "position": "N/A", "teamId": None, "imageUrl": "N/A"}
        team_id = player.get("teamId")
        team = (team_map.get(team_id) or {}).get("abbreviation", "N/A") if team_id else "N/A"

        date_cst, start_time_cst = "N/A", "N/A"
        game_id = ((rels.get("game") or {}).get("data") or {}).get("id")
        if game_id and game_id in game_map and game_map[game_id].get("start_time"):
            date_cst, start_time_cst = _format_cst(str(game_map[game_id]["start_time"]))
        elif attrs.get("start_time"):
            date_cst, start_time_cst = _format_cst(str(attrs["start_time"]))

        league_id = ((rels.get("league") or {}).get("data") or {}).get("id")
        adj_odds = attrs.get("adjusted_odds")
        line_score = attrs.get("line_score")
        rows.append([
            "PrizePicks",
            NBA_LEAGUE_NAME,
            player_id or "N/A",
            player["name"],
            player["position"],
            team,
            attrs.get("stat_type") or "N/A",
            line_score if line_score not in (None, "") else "N/A",
            adj_odds if adj_odds not in (None, "") else "N/A",
            calculate_implied_probability(adj_odds),
            date_cst,
            start_time_cst,
            attrs.get("status") or "N/A",
            league_map.get(league_id, "N/A") if league_id else "N/A",
            attrs.get("odds_type") or "N/A",
            player["imageUrl"],
            proj.get("id") or "N/A",
        ])
    return rows


def fetch_prizepicks(api_key: str, session=None, max_retries: int = 3, sleep_fn=time.sleep) -> dict[str, Any]:
    sess = session or requests
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
        ),
        "Authorization": f"Bearer {api_key}",
    }
    last_err = ""
    for attempt in range(1, max_retries + 1):
        try:
            resp = sess.get(PRIZEPICKS_URL, headers=headers, timeout=30)
        except Exception as e:
            last_err = str(e)
            if attempt < max_retries:
                sleep_fn(2 ** attempt)
            continue
        if resp.status_code == 429:
            last_err = "HTTP 429 rate limited"
            if attempt < max_retries:
                sleep_fn(2 ** attempt)
            continue
        if resp.status_code != 200:
            raise RuntimeError(f"PrizePicks NBA failed with HTTP {resp.status_code}")
        return resp.json()
    raise RuntimeError(f"PrizePicks NBA failed after {max_retries} attempts: {last_err}")


def run(store: SheetsStore, api_key: str | None = None, session=None) -> dict:
    key = (api_key if api_key is not None else os.environ.get("PRIZEPICKS_API_KEY", "")).strip()
    if not key or key == "YOUR_PRIZEPICKS_API_KEY":
        raise StepSkipped(
            "PRIZEPICKS_API_KEY secret is not set (add repo secret PRIZEPICKS_API_KEY)"
        )
    try:
        payload = fetch_prizepicks(key, session=session)
        grid = parse_prizepicks_payload(payload)
    except Exception:
        store.write_test_tab(
            MAIN_SPREADSHEET_ID,
            FAILED_LIVE_TAB,
            [["League ID", "League Name"], [NBA_LEAGUE_ID, NBA_LEAGUE_NAME]],
            label="NBA CHEAT SHEET AND PROPS",
        )
        raise
    if len(grid) <= 1:
        raise StepSkipped("PrizePicks returned 0 NBA props; keeping previous 'Prizepicks TEST'")
    tab = store.write_test_tab(MAIN_SPREADSHEET_ID, LIVE_TAB, grid, label="NBA CHEAT SHEET AND PROPS")
    return {"tab": tab, "rows": len(grid) - 1}
