"""
Configuration for the NBA odds pilot.

Everything Eric might want to tune lives in this file. Nothing here is secret:
the Odds API key and the Google service account JSON come from environment
variables (GitHub secrets) and are never written to disk or printed.
"""
import os

# ---------------------------------------------------------------- sport / API
SPORT_KEY = "basketball_nba"
API_BASE = "https://api.the-odds-api.com/v4"
ODDS_FORMAT = "american"   # same as the Apps Script
DATE_FORMAT = "iso"        # same as the Apps Script

# All 23 markets the current NBA props getOdds pulls. Eric asked to KEEP all of
# them, including the yes/no ones (double_double, triple_double, first_basket,
# first_team_basket, method_of_first_basket). Do not trim this list.
PROPS_MARKETS = [
    "player_points", "player_points_q1",
    "player_rebounds", "player_rebounds_q1",
    "player_assists", "player_assists_q1",
    "player_threes", "player_blocks", "player_steals", "player_blocks_steals",
    "player_turnovers",
    "player_points_rebounds_assists", "player_points_rebounds",
    "player_points_assists", "player_rebounds_assists",
    "player_field_goals", "player_frees_made", "player_frees_attempts",
    "player_first_basket", "player_first_team_basket",
    "player_double_double", "player_triple_double",
    "player_method_of_first_basket",
]

GAME_MARKETS = ["h2h", "spreads", "totals"]   # same as the game odds getOdds

# The 7 regions both Apps Scripts use today.
REGIONS = ["us", "us2", "au", "uk", "eu", "us_dfs", "us_ex"]

# Books that came back in the PLAYER PROPS tab on Dec 29, 2026 (45 books).
# 39 of them appear on Over/Under markets; kalshi, polymarket_us, swiftbet, tab,
# tabtouch and unibet_uk only appeared on the yes/no markets, so they are kept
# too (Eric wants those markets kept).
# Cost: every 10 books count as 1 region, so 45 books = 5 regions (was 7).
# To trim later, delete books from this list. 41-50 books = 5 regions,
# 31-40 books = 4 regions, 21-30 books = 3 regions.
PROPS_BOOKMAKERS = [
    "ballybet", "betmgm", "betonlineag", "betopenly", "betparx", "betright",
    "betrivers", "betway", "betwhale", "bovada", "coral", "courtside",
    "dabble_au", "dabble_us_dfs", "draftkings", "espnbet", "fanatics",
    "fanduel", "fliff", "hardrockbet", "kalshi", "ladbrokes_au", "ladbrokes_uk",
    "neds", "novig", "paddypower", "parlayplay", "pick6", "pinnacle",
    "pointsbetau", "polymarket", "polymarket_us", "prizepicks", "prophetx",
    "rebet", "sport888", "sportsbet", "swiftbet", "tab", "tabtouch",
    "underdog", "unibet", "unibet_uk", "williamhill", "williamhill_us",
]

# Game odds: the ODDS tab had 81 books on Dec 29, 2026. Listing 81 books would
# cost 9 regions, MORE than the 7 regions used today, so game odds keep using
# REGIONS by default. Put book keys here only if Eric trims to 70 or fewer.
GAME_BOOKMAKERS = []

# ---------------------------------------------------------------- sheets
PROPS_SPREADSHEET_ID = "1zjrYfKHJBPnH6oW73aZc_bt_NRSP6XNFg0UDt1J_7-o"   # raw NBA props (TEST tab + state)
# Live props go straight into NBA CHEAT SHEET AND PROPS, the workbook that
# copyPlayerProps used to copy into, so getOdds + copyPlayerProps can both be retired.
PROPS_LIVE_SPREADSHEET_ID = "1zYQqcsZ_XNeKpIgpX5SgPUTJ0FQfWH9c01bbV7YcTEo"
GAME_SPREADSHEET_ID = "1IZuFF0Cx640LsuzmmcgSfKJ93MVG6IWWJN2zagZ9cFE"    # NBA GAME ODDS - SCHEDULE

PROPS_TAB_TEST = "PLAYER PROPS TEST"
PROPS_TAB_LIVE = "PLAYER PROPS"
GAME_TAB_TEST = "ODDS TEST"
GAME_TAB_LIVE = "ODDS"

# State (last pull times) is kept in its own tab so it survives between runs.
STATE_SPREADSHEET_ID = PROPS_SPREADSHEET_ID
STATE_TAB = "NBA ODDS PILOT STATE"

# ---------------------------------------------------------------- pacing (US Central)
TIMEZONE = "America/Chicago"

# How often the workflow wakes up. Used only for the "grace" below.
TICK_MINUTES = 5
# A pull counts as due this many minutes early, so a slightly late GitHub run
# doesn't push every pull a whole tick later.
GRACE_MINUTES = 2

# Props, per game: (more than this many hours until tip, pull at most every N minutes).
# Checked top to bottom; the last row is the fallback for games under 1 hour away.
#   > 8 h  -> every 120 min
#   3-8 h  -> every 60 min
#   1-3 h  -> every 30 min
#   < 1 h  -> every 10 min
PROPS_TIERS = [
    (8.0, 120),
    (3.0, 60),
    (1.0, 30),
    (0.0, 10),
]
# Don't pull props for a game that starts more than this many hours from now.
# None = no limit (same as the Apps Script, which pulls every listed game).
PROPS_MAX_HOURS_AHEAD = 36

# Quiet hours [start, end) in CT. During quiet hours nothing is pulled unless
# some game starts within QUIET_OVERRIDE_HOURS.
QUIET_START_HOUR = 2
QUIET_END_HOUR = 6
QUIET_OVERRIDE_HOURS = 8

# Game odds (one bulk call): every 60 min early, every 15 min once the next
# game still to start is within 3 hours.
GAME_EARLY_INTERVAL_MIN = 60
GAME_NEAR_INTERVAL_MIN = 15
GAME_NEAR_HOURS = 3
# Keep refreshing game odds until this many hours after the last tip of the
# slate (the Apps Script kept live games in the ODDS tab). 0 = stop at tip.
GAME_KEEP_LIVE_HOURS = 4

# ---------------------------------------------------------------- run modes
def env_flag(name, default=False):
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    return str(v).strip().lower() in ("1", "true", "yes", "y", "on")

# Pilot writes to the TEST tabs unless WRITE_TO_LIVE_TABS=true.
WRITE_TO_LIVE_TABS = env_flag("WRITE_TO_LIVE_TABS", False)
# DRY_RUN=true: decide and fetch, but write CSVs to ./out instead of Google Sheets.
DRY_RUN = env_flag("DRY_RUN", False)
# FORCE=true: ignore pacing and pull everything once (manual test runs).
FORCE = env_flag("FORCE", False)

# The Odds API rejects more than 40 bookmakers in one call (INVALID_BOOKMAKERS).
MAX_BOOKMAKERS_PER_CALL = 40
