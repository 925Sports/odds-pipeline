"""Step 5: Port of combineNBAProjections -> PROJECTIONS TEST.

Combines STATAPI (GitHub JSON, weight 4.0), SportsLine (HTML table, weight 1.5),
and FanDuel (GitHub JSON, weight 1.5), falling back to RW ('NBA RW' in
1St-b_eslLL0wc7074fIayA-E-3BmsT1CUBqv4RFvpng, weight 0.5) only when both
SportsLine and FanDuel return 0 players. Writes to 'PROJECTIONS TEST' in
NBA CHEAT SHEET AND PROPS.

Deliberate fix vs Apps Script: does not clear 'PROJECTIONS TEST' if all sources
return 0 players.
"""
import html as html_lib
import re
from typing import Any

import requests

from .sheets_helper import (
    MAIN_SPREADSHEET_ID,
    RW_SPREADSHEET_ID,
    SheetAccessError,
    SheetsStore,
    StepSkipped,
    cell_str,
    js_fixed,
    to_float,
)

LIVE_TAB = "PROJECTIONS"
SPORTSLINE_URL = "https://www.sportsline.com/nba/expert-projections/simulation/"
FANDUEL_URL = "https://raw.githubusercontent.com/925Sports/nba-dfs-data/main/fanduel_nba_projections.json"
STATAPI_URL = "https://raw.githubusercontent.com/925Sports/nba-dfs-data/main/stat_api_nba.json"

TEAM_ABBR_MAP = {
    "ATL": "ATL", "BOS": "BOS", "BKN": "BKN", "BRK": "BKN", "BRO": "BKN",
    "CHA": "CHA", "CHI": "CHI", "CLE": "CLE", "DAL": "DAL", "DEN": "DEN",
    "DET": "DET", "GSW": "GSW", "GS": "GSW", "HOU": "HOU", "IND": "IND",
    "LAC": "LAC", "LAL": "LAL", "MEM": "MEM", "MIA": "MIA", "MIL": "MIL",
    "MIN": "MIN", "NOP": "NOP", "NO": "NOP", "NOR": "NOP", "NYK": "NYK",
    "NY": "NYK", "OKC": "OKC", "ORL": "ORL", "PHI": "PHI", "PHX": "PHX",
    "PHO": "PHX", "POR": "POR", "SAC": "SAC", "SAS": "SAS", "SA": "SAS",
    "TOR": "TOR", "UTA": "UTA", "UTH": "UTA", "WAS": "WAS", "WSH": "WAS",
}

SOURCE_WEIGHTS = {
    "STATAPI": 4.0,
    "SportsLine": 1.5,
    "FanDuel": 1.5,
    "RW": 0.5,
}

PER_GAME_CAPS = {
    "min": 48, "fpts": 120, "pts": 70, "reb": 30, "ast": 20, "stl": 5, "blk": 5, "to": 8,
}

STAT_LIST = ["ast", "blk", "drb", "fg", "fga", "fpts", "min", "orb", "pts", "reb", "stl", "to"]
HEADERS = ["Player", "Position", "Team", "Opp"] + [f"{s.upper()} Avg" for s in STAT_LIST]
POS_ORDER = {"PG": 1, "SG": 2, "SF": 3, "PF": 4, "C": 5, "G": 1, "F": 3}


def is_valid_full_name(name: str) -> bool:
    if not name or len(name.strip()) < 3:
        return False
    status_indicators = {"DTD", "OUT", "FA", "Q", "GTD", "PROB"}
    parts = name.strip().split(" ")
    last = parts[-1].upper()
    if last in TEAM_ABBR_MAP or last in status_indicators:
        parts.pop()
    return len(" ".join(parts).strip()) > 0


def is_per_game_value(stat: str, value: float | None) -> bool:
    if value is None or value <= 0:
        return False
    cap = PER_GAME_CAPS.get(stat)
    return cap is None or value <= cap


def normalize_name(name: Any) -> str:
    if not name:
        return ""
    n = str(name)
    n = html_lib.unescape(n)
    n = re.sub(r"['\x60\u2019\u2018\u02bc]", "", n)
    n = n.replace(".", "")
    n = re.sub(r"[-,]", " ", n)
    n = re.sub(r"\s+", " ", n).strip()
    n = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", n, flags=re.IGNORECASE).strip()
    n = re.sub(r"[^a-z\s]", "", n.lower())
    return re.sub(r"\s+", " ", n).strip()


def _strip_tags(s: str) -> str:
    return re.sub(r"<[^>]*>", "", s).strip()


def parse_sportsline_html(html_text: str) -> dict[str, dict[str, Any]]:
    data: dict[str, dict[str, Any]] = {}
    table_m = re.search(r"<table[\s\S]*?</table>", html_text, re.IGNORECASE)
    if not table_m:
        return data
    rows = re.findall(r"<tr[\s\S]*?</tr>", table_m.group(0), re.IGNORECASE)
    if rows:
        rows = rows[1:]
    for row in rows:
        cells = re.findall(r"<td[\s\S]*?</td>", row, re.IGNORECASE)
        if len(cells) < 19:
            continue
        player = _strip_tags(cells[0])
        if not is_valid_full_name(player):
            continue
        position = _strip_tags(cells[1])
        orig_team = _strip_tags(cells[2]).upper()
        team = TEAM_ABBR_MAP.get(orig_team, orig_team)
        if team not in TEAM_ABBR_MAP:
            continue
        game = _strip_tags(cells[3])
        opp_key = game.replace(orig_team, "").replace("@", "").strip().upper()
        opp = TEAM_ABBR_MAP.get(opp_key, "")
        stats = {
            "fpts": to_float(_strip_tags(cells[4]), 0.0) or 0.0,
            "pts": to_float(_strip_tags(cells[8]), 0.0) or 0.0,
            "min": to_float(_strip_tags(cells[9]), 0.0) or 0.0,
            "fg": to_float(_strip_tags(cells[10]), 0.0) or 0.0,
            "fga": to_float(_strip_tags(cells[11]), 0.0) or 0.0,
            "ast": to_float(_strip_tags(cells[12]), 0.0) or 0.0,
            "reb": to_float(_strip_tags(cells[13]), 0.0) or 0.0,
            "drb": to_float(_strip_tags(cells[14]), 0.0) or 0.0,
            "orb": to_float(_strip_tags(cells[15]), 0.0) or 0.0,
            "blk": to_float(_strip_tags(cells[16]), 0.0) or 0.0,
            "stl": to_float(_strip_tags(cells[17]), 0.0) or 0.0,
            "to": to_float(_strip_tags(cells[18]), 0.0) or 0.0,
        }
        data[normalize_name(player)] = {
            "info": {"player": player, "position": position, "team": team, "opp": opp},
            "stats": stats,
        }
    return data


def parse_stat_api_json(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    data: dict[str, dict[str, Any]] = {}
    players = payload.get("players") or {}
    for p in players.values():
        name = p.get("name")
        if not name:
            continue
        mins = to_float(p.get("minutes"), 0.0) or 0.0
        if mins <= 0:
            continue
        data[normalize_name(name)] = {
            "info": {
                "player": name,
                "position": p.get("position") or "",
                "team": p.get("team") or "",
                "opp": p.get("opponent") or "",
            },
            "stats": {
                "min": mins,
                "fpts": to_float(p.get("fantasy_pts"), 0.0) or 0.0,
                "pts": to_float(p.get("pts"), 0.0) or 0.0,
                "reb": to_float(p.get("reb"), 0.0) or 0.0,
                "ast": to_float(p.get("ast"), 0.0) or 0.0,
            },
        }
    return data


def parse_fanduel_json(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return payload.get("players") or {}


def parse_rw_rows(rw_values: list[list[Any]]) -> dict[str, dict[str, Any]]:
    data: dict[str, dict[str, Any]] = {}
    if len(rw_values) < 3:
        return data
    headers = [str(h).lower().strip() for h in rw_values[1]]

    def _i(col: str) -> int:
        return headers.index(col) if col in headers else -1

    name_idx, team_idx = _i("name"), _i("team")
    if name_idx < 0 or team_idx < 0:
        return data
    opp_idx, pos_idx = _i("opp"), _i("pos")
    col_map = {
        "min": _i("min"), "pts": _i("pts"), "reb": _i("reb"), "ast": _i("ast"),
        "stl": _i("stl"), "blk": _i("blk"), "to": _i("to"), "fg": _i("fgm"),
        "fga": _i("fga"), "orb": _i("oreb"), "drb": _i("dreb"),
    }
    for row in rw_values[2:]:
        player = cell_str(row, name_idx).strip()
        if not player or not is_valid_full_name(player):
            continue
        team_raw = cell_str(row, team_idx).strip().upper()
        team = TEAM_ABBR_MAP.get(team_raw, team_raw)
        if team not in TEAM_ABBR_MAP:
            continue
        opp_raw = cell_str(row, opp_idx).strip().upper() if opp_idx >= 0 else ""
        opp = TEAM_ABBR_MAP.get(opp_raw, "")
        position = cell_str(row, pos_idx).strip() if pos_idx >= 0 else ""
        stats = {
            k: (to_float(row[idx], 0.0) or 0.0) if (idx >= 0 and idx < len(row)) else 0.0
            for k, idx in col_map.items()
        }
        stats["fpts"] = (
            stats["pts"] + 1.2 * stats["reb"] + 1.5 * stats["ast"]
            + 3.0 * stats["stl"] + 3.0 * stats["blk"] - stats["to"]
        )
        if stats["min"] <= 0:
            continue
        data[normalize_name(player)] = {
            "info": {"player": player, "position": position, "team": team, "opp": opp},
            "stats": stats,
        }
    return data


def combine_sources(
    statapi: dict[str, dict[str, Any]],
    sportsline: dict[str, dict[str, Any]],
    fanduel: dict[str, dict[str, Any]],
    rw: dict[str, dict[str, Any]] | None = None,
) -> list[list[Any]]:
    all_data: dict[str, dict[str, Any]] = {}
    for source_name, src in (("STATAPI", statapi), ("SportsLine", sportsline), ("FanDuel", fanduel)):
        for pdata in (src or {}).values():
            info = pdata.get("info") or {}
            stats = pdata.get("stats") or {}
            norm_key = normalize_name(info.get("player", ""))
            if not norm_key:
                continue
            if norm_key not in all_data:
                all_data[norm_key] = {"sources": {}, "info": info}
            all_data[norm_key]["sources"][source_name] = stats
            if source_name == "STATAPI":
                all_data[norm_key]["info"] = info

    if not sportsline and not fanduel and rw:
        for pdata in rw.values():
            info = pdata.get("info") or {}
            stats = pdata.get("stats") or {}
            norm_key = normalize_name(info.get("player", ""))
            if not norm_key:
                continue
            if norm_key not in all_data:
                all_data[norm_key] = {"sources": {}, "info": info}
            all_data[norm_key]["sources"]["RW"] = stats
            if not all_data[norm_key]["info"].get("team"):
                all_data[norm_key]["info"] = info

    player_list = []
    for pdata in all_data.values():
        info = pdata["info"]
        averages = {}
        for stat in STAT_LIST:
            weighted_sum = 0.0
            weight_total = 0.0
            for src_name, stats in pdata["sources"].items():
                val = to_float(stats.get(stat))
                if is_per_game_value(stat, val):
                    w = SOURCE_WEIGHTS.get(src_name, 1.0)
                    weighted_sum += val * w
                    weight_total += w
            averages[stat] = js_fixed(weighted_sum / weight_total, 2) if weight_total > 0 else ""
        player_list.append({
            "player": info.get("player", ""),
            "position": info.get("position", ""),
            "team": info.get("team", ""),
            "opp": info.get("opp", "") or "",
            "averages": averages,
        })

    player_list.sort(
        key=lambda p: (
            POS_ORDER.get(p["position"], 99),
            -(to_float(p["averages"].get("fpts"), 0.0) or 0.0),
        )
    )

    rows: list[list[Any]] = [HEADERS]
    for p in player_list:
        rows.append([p["player"], p["position"], p["team"], p["opp"]] + [p["averages"][s] for s in STAT_LIST])
    return rows


def run(store: SheetsStore, session=None) -> dict:
    sess = session or requests
    statapi: dict[str, dict[str, Any]] = {}
    sportsline: dict[str, dict[str, Any]] = {}
    fanduel: dict[str, dict[str, Any]] = {}
    rw: dict[str, dict[str, Any]] = {}

    try:
        r = sess.get(STATAPI_URL, timeout=30)
        if r.status_code == 200:
            statapi = parse_stat_api_json(r.json())
    except Exception as e:
        print(f"  PROJECTIONS warning: STATAPI fetch failed: {e}")

    try:
        r = sess.get(
            SPORTSLINE_URL,
            timeout=30,
            headers={"User-Agent": "Mozilla/5.0 (compatible; 925Sports-pipeline/1.0)"},
        )
        if r.status_code == 200:
            sportsline = parse_sportsline_html(r.text)
        else:
            print(f"  PROJECTIONS warning: SportsLine HTTP {r.status_code} (continuing with other sources)")
    except Exception as e:
        print(f"  PROJECTIONS warning: SportsLine fetch failed: {e}")

    try:
        r = sess.get(FANDUEL_URL, timeout=30)
        if r.status_code == 200:
            fanduel = parse_fanduel_json(r.json())
    except Exception as e:
        print(f"  PROJECTIONS warning: FanDuel JSON fetch failed: {e}")

    if not sportsline and not fanduel:
        try:
            rw_rows = store.read_tab(RW_SPREADSHEET_ID, "NBA RW", label="RW projections fallback")
            rw = parse_rw_rows(rw_rows)
        except SheetAccessError as e:
            print(f"  PROJECTIONS warning: RW fallback unavailable ({e})")

    grid = combine_sources(statapi, sportsline, fanduel, rw=rw)
    if len(grid) <= 1:
        raise StepSkipped("PROJECTIONS returned 0 players from all sources; keeping previous tab")
    tab = store.write_test_tab(MAIN_SPREADSHEET_ID, LIVE_TAB, grid, label="NBA CHEAT SHEET AND PROPS")
    return {
        "tab": tab,
        "rows": len(grid) - 1,
        "counts": {"statapi": len(statapi), "sportsline": len(sportsline), "fanduel": len(fanduel), "rw": len(rw)},
    }
