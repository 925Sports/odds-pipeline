"""Current NBA game lines calculated directly from the game odds workbook."""
import csv
import io
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .sheets_helper import SheetsStore, cell_str, cell_val

GAME_SPREADSHEET_ID = "1IZuFF0Cx640LsuzmmcgSfKJ93MVG6IWWJN2zagZ9cFE"
CT = ZoneInfo("America/Chicago")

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
FULL_TO_ABBR = {v: k for k, v in TEAM_FULL_NAMES.items()}
ALIASES = {
    "GS": "GSW", "NO": "NOP", "NOR": "NOP", "NY": "NYK", "SA": "SAS",
    "UTAH": "UTA", "UTH": "UTA", "WSH": "WAS", "PHO": "PHX", "BRK": "BKN",
    "CHO": "CHA",
}

SNAP_HEADERS = [
    "Week", "Commence Time", "Team", "Opponent", "Location", "Average Total Line",
    "Average Over Price", "Average Under Price", "Best Total Bet", "Best Total Bookmaker",
    "Best Total Odds", "Total Bet Edge (%)", "Why Best Total Bet", "Average Team Spread",
]
EXPORT_HEADERS = [
    "Commence Time", "Date", "Team", "Team Name", "Opponent", "Opponent Name",
    "Location", "Fav", "Spread", "O/U",
]


def team_abbr(value: Any) -> str:
    s = str(value or "").strip()
    if s in FULL_TO_ABBR:
        return FULL_TO_ABBR[s]
    s = s.upper()
    return ALIASES.get(s, s)


def parse_time(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    try:
        if isinstance(value, datetime):
            dt = value
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            if not 30000 < value < 100000:
                return None
            dt = (datetime(1899, 12, 30) + timedelta(days=float(value))).replace(tzinfo=CT)
        else:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    except (ValueError, TypeError):
        return None


def _number(value: Any) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (ValueError, TypeError):
        return None
    return n if math.isfinite(n) else None


def _average(values: list[float]) -> int | float | str:
    if not values:
        return ""
    mean = sum(values) / len(values)
    rounded = math.copysign(math.floor(abs(mean) * 10 + 0.5) / 10, mean)
    if rounded == 0:
        return 0
    return int(rounded) if rounded.is_integer() else rounded


def current_game_lines(odds: list[list[Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Average upcoming spread and total points per team, earliest game first."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    hi = next((i for i, r in enumerate(odds or [])
               if r and "commence_time" in r and "home_team" in r and "market" in r), None)
    if hi is None:
        return []
    h = odds[hi]
    required = ["commence_time", "home_team", "away_team", "market", "label", "point"]
    if any(c not in h for c in required):
        return []
    ix = {c: h.index(c) for c in required}
    games: dict[tuple, dict[str, Any]] = {}
    for row in odds[hi + 1:]:
        market = cell_str(row, ix["market"])
        if market not in ("spreads", "totals"):
            continue
        point = _number(cell_val(row, ix["point"], ""))
        start = parse_time(cell_val(row, ix["commence_time"], ""))
        home = cell_str(row, ix["home_team"]).strip()
        away = cell_str(row, ix["away_team"]).strip()
        if point is None or start is None or start <= now:
            continue
        if home not in FULL_TO_ABBR or away not in FULL_TO_ABBR or home == away:
            continue
        key = (start, home, away)
        if key not in games:
            games[key] = {"spreads": {home: [], away: []}, "totals": []}
        g = games[key]
        if market == "totals":
            g["totals"].append(point)
        else:
            label = cell_str(row, ix["label"]).strip()
            if label in (home, away):
                g["spreads"][label].append(point)

    out: list[dict[str, Any]] = []
    for (start, home, away), g in sorted(games.items(), key=lambda kv: kv[0][0]):
        for team, opp, location in ((home, away, "Home"), (away, home, "Away")):
            spread = _average(g["spreads"][team])
            total = _average(g["totals"])
            if spread == "" and total == "":
                continue
            fav = ("Yes" if spread < 0 else "No") if spread != "" else ""
            out.append({
                "start": start,
                "Commence Time": start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "Date": start.astimezone(CT).strftime("%Y-%m-%d"),
                "Team": FULL_TO_ABBR[team],
                "Team Name": team,
                "Opponent": FULL_TO_ABBR[opp],
                "Opponent Name": opp,
                "Location": location,
                "Fav": fav,
                "Spread": spread,
                "O/U": total,
            })
    return out


def load_current_game_lines(store: SheetsStore, now: datetime | None = None) -> list[dict[str, Any]]:
    try:
        odds = store.read_tab(GAME_SPREADSHEET_ID, "ODDS", label="NBA GAME ODDS - SCHEDULE")
        lines = current_game_lines(odds, now)
    except Exception as e:
        print(f"  Game odds warning: could not read ODDS ({type(e).__name__}); using Game Odds Snap")
        return []
    if not lines:
        print("  Game odds warning: ODDS has no upcoming game lines; using Game Odds Snap")
    return lines


def merge_snapshot(lines: list[dict[str, Any]], snapshot: list[list[Any]]) -> list[list[Any]]:
    """Put current ODDS first; retain Game Odds Snap for teams without current ODDS."""
    if not lines:
        return snapshot
    out = [list(SNAP_HEADERS)]
    covered = set()
    for line in lines:
        row: list[Any] = [""] * len(SNAP_HEADERS)
        row[0] = "N/A"
        row[1] = line["Commence Time"]
        row[2] = line["Team Name"]
        row[3] = line["Opponent Name"]
        row[4] = line["Location"]
        row[5] = line["O/U"]
        row[13] = line["Spread"]
        out.append(row)
        covered.add(line["Team"])
    for row in (snapshot or [])[1:]:
        team = FULL_TO_ABBR.get(cell_str(row, 2))
        if team not in covered:
            out.append(list(row))
    return out


def _slate_date(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        dt = datetime(1899, 12, 30) + timedelta(days=float(value))
        return dt.strftime("%Y-%m-%d")
    s = str(value).strip()
    for fmt, text in (
        ("%a %b %d %Y %H:%M:%S", s[:24]),
        ("%m/%d/%Y", s.split(" ")[0]),
        ("%Y-%m-%d", s[:10]),
    ):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def apply_to_dfs(grid: list[list[Any]], lines: list[dict[str, Any]]) -> list[list[Any]]:
    """Replace DFS game lines with matching current lines, leaving other rows unchanged."""
    if not grid or not lines:
        return grid
    h = grid[0]
    if any(c not in h for c in ("Team", "Date", "Fav", "Spread", "O/U")):
        return grid
    ti, di = h.index("Team"), h.index("Date")
    cols = {c: h.index(c) for c in ("Fav", "Spread", "O/U")}
    opps = [i for i, c in enumerate(h) if c == "Opp"]
    by_team: dict[tuple[str, str], dict[str, Any]] = {}
    for line in lines:
        by_team.setdefault((line["Team"], line["Date"]), line)
    out = [list(grid[0])]
    filled = 0
    for source in grid[1:]:
        row = list(source)
        line = by_team.get((team_abbr(cell_str(row, ti)), _slate_date(cell_val(row, di, "")) or ""))
        if line:
            row.extend([""] * (len(h) - len(row)))
            for c, i in cols.items():
                row[i] = line[c]
            for i in opps:
                row[i] = line["Opponent"]
            filled += 1
        out.append(row)
    print(f"  NBA DFS CHEAT SHEET: current ODDS game lines applied to {filled} of {len(grid) - 1} rows")
    return out


def apply_to_combo(grid, lines, final_proj, proj, normalize):
    """Set COMBO DATA lines from the player's team perspective for the same game."""
    if not grid or not lines:
        return grid
    h = list(grid[0])
    needed = ["commence_time", "home_team", "away_team", "description", "Fav", "Spread", "O/U"]
    if any(c not in h for c in needed):
        return grid
    players: dict[str, str] = {}
    for source in (proj, final_proj):
        if source and "Team" in source[0] and "Player" in source[0]:
            pi, ti = source[0].index("Player"), source[0].index("Team")
            for r in source[1:]:
                t = team_abbr(cell_str(r, ti))
                if t:
                    players[normalize(cell_str(r, pi))] = t
    mapping = {(l["Team"], l["Opponent Name"], l["Date"]): l for l in lines}
    ci, hi, ai, di = (h.index(c) for c in needed[:4])
    fi, si, oi = (h.index(c) for c in needed[4:])
    times: dict[Any, str | None] = {}
    out = [list(h)]
    filled = 0
    for source in grid[1:]:
        row = list(source)
        team = players.get(normalize(cell_str(row, di)))
        if team and team in TEAM_FULL_NAMES:
            c = cell_str(row, ci)
            if c not in times:
                dt = parse_time(cell_val(row, ci, ""))
                times[c] = dt.astimezone(CT).strftime("%Y-%m-%d") if dt else None
            full = TEAM_FULL_NAMES[team]
            home, away = cell_str(row, hi), cell_str(row, ai)
            opp = away if full == home else home if full == away else ""
            line = mapping.get((team, opp, times[c]))
            if line and len(row) > max(fi, si, oi):
                row[fi], row[si], row[oi] = line["Fav"], line["Spread"], line["O/U"]
                filled += 1
        out.append(row)
    print(f"  COMBO DATA: current ODDS game lines applied to {filled} of {len(grid) - 1} rows")
    return out


def export_if_configured(lines: list[dict[str, Any]]) -> None:
    path = os.environ.get("GAME_ODDS_CSV_PATH", "").strip()
    if not path or not lines:
        return
    try:
        buf = io.StringIO(newline="")
        w = csv.writer(buf, lineterminator=chr(10))
        w.writerow(EXPORT_HEADERS)
        for line in lines:
            w.writerow([line[c] for c in EXPORT_HEADERS])
        data = buf.getvalue().encode("utf-8")
        p = Path(path)
        if p.exists() and p.read_bytes() == data:
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        print(f"Game odds CSV saved: {path} ({len(lines)} teams)")
    except Exception as e:
        print(f"  Game odds warning: CSV export failed ({type(e).__name__})")
