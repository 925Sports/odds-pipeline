"""Step 11: Port of mergePPandCombo -> PP+CD TEST in PRIZEPICKS NBA CHEAT SHEET WITH PROPS.

Reads from NBA CHEAT SHEET AND PROPS (1zYQ...), PRIZEPICKS NBA CHEAT SHEET WITH
PROPS (1wJQ...), DvP source (1Ygy...), and optionally NBA FANTASY SCORE (10D5...),
and writes 'PP+CD TEST' into 1wJQkHC1Vvqlrq65lklvpA47-pBFgKawu5bCy7yFwWFI.

External workbooks required:
- 1wJQkHC1Vvqlrq65lklvpA47-pBFgKawu5bCy7yFwWFI (Editor)
- 1Ygy5kBGv4m6cO3VXPKO-ATB02IeA6vqUp8PaGnWNmqA (Viewer)
- 10D5kVNKJ0bX-TcANMvkPlV1A5tRR6NBpPs-mlX88KWQ (Viewer, optional fallback to empty)
"""
import math
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import unicodedata
from typing import Any

from .sheets_helper import (
    DVP_SPREADSHEET_ID,
    FANTASY_SPREADSHEET_ID,
    GID_COMBO_DATA,
    GID_DVP,
    GID_FANTASY_SCORE,
    GID_INJURIES,
    GID_OPP_PLUS_MINUS,
    GID_PRIZEPICKS,
    GID_UD_FILTER,
    MAIN_SPREADSHEET_ID,
    PP_SPREADSHEET_ID,
    SheetAccessError,
    SheetsStore,
    StepSkipped,
    cell_str,
    cell_val,
    to_float,
)

LIVE_TAB = "PP+CD"

INCLUDE_COLS = [
    "Average Line", "Average No-Vig Over %", "Average No-Vig Under %", "Percent Difference",
    "Max No-Vig %", "Bet Tag", "Player Image", "Game Start Time", "Fav", "Spread", "O/U",
    "Game Short Title", "Scheduled At", "Match Progress", "Venue Name", "Venue Type",
    "Broadcasts", "Max No-Vig % Price", "True Price", "Date", "True Point Average Line",
]

COMMON_COLS = [
    "Player Image", "Game Start Time", "Fav", "Spread", "O/U", "Game Short Title",
    "Scheduled At", "Match Progress", "Venue Name", "Venue Type", "Broadcasts",
    "Max No-Vig % Price", "Date",
]

UD_STAT_MAP = {
    "points": "points", "rebounds": "rebounds", "assists": "assists",
    "3-pt made": "3-pointersmade", "steals": "steals", "blocked shots": "blocks",
    "turnovers": "turnovers", "pts+rebs+asts": "pts+rebs+asts",
    "pts+rebs": "pts+rebs", "pts+asts": "pts+asts", "rebs+asts": "rebs+asts",
    "blks+stls": "blocks+steals", "fantasy score": "fantasypoints",
    "points (combo)": "points", "fg attempted": "fgattempted", "1q points": "1qpoints",
}

TEAM_CODES = {
    "atlanta hawks": "ATL", "brooklyn nets": "BKN", "boston celtics": "BOS", "charlotte hornets": "CHA",
    "chicago bulls": "CHI", "cleveland cavaliers": "CLE", "dallas mavericks": "DAL", "denver nuggets": "DEN",
    "detroit pistons": "DET", "golden state warriors": "GSW", "houston rockets": "HOU", "indiana pacers": "IND",
    "los angeles clippers": "LAC", "los angeles lakers": "LAL", "memphis grizzlies": "MEM", "miami heat": "MIA",
    "milwaukee bucks": "MIL", "minnesota timberwolves": "MIN", "new orleans pelicans": "NOP", "new york knicks": "NYK",
    "oklahoma city thunder": "OKC", "orlando magic": "ORL", "philadelphia 76ers": "PHI", "phoenix suns": "PHX",
    "portland trail blazers": "POR", "sacramento kings": "SAC", "san antonio spurs": "SAS", "toronto raptors": "TOR",
    "utah jazz": "UTA", "washington wizards": "WAS",
    "atl": "ATL", "bkn": "BKN", "bos": "BOS", "cha": "CHA", "chi": "CHI", "cle": "CLE", "dal": "DAL",
    "den": "DEN", "det": "DET", "gsw": "GSW", "hou": "HOU", "ind": "IND", "lac": "LAC", "lal": "LAL",
    "mem": "MEM", "mia": "MIA", "mil": "MIL", "min": "MIN", "nop": "NOP", "nyk": "NYK", "okc": "OKC",
    "orl": "ORL", "phi": "PHI", "phx": "PHX", "pho": "PHX", "por": "POR", "sac": "SAC", "sas": "SAS",
    "sa": "SAS", "tor": "TOR", "uta": "UTA", "was": "WAS",
}

CODE_TO_FULL = {
    "ATL": "Atlanta Hawks", "BKN": "Brooklyn Nets", "BOS": "Boston Celtics", "CHA": "Charlotte Hornets",
    "CHI": "Chicago Bulls", "CLE": "Cleveland Cavaliers", "DAL": "Dallas Mavericks", "DEN": "Denver Nuggets",
    "DET": "Detroit Pistons", "GSW": "Golden State Warriors", "HOU": "Houston Rockets", "IND": "Indiana Pacers",
    "LAC": "Los Angeles Clippers", "LAL": "Los Angeles Lakers", "MEM": "Memphis Grizzlies", "MIA": "Miami Heat",
    "MIL": "Milwaukee Bucks", "MIN": "Minnesota Timberwolves", "NOP": "New Orleans Pelicans", "NYK": "New York Knicks",
    "OKC": "Oklahoma City Thunder", "ORL": "Orlando Magic", "PHI": "Philadelphia 76ers", "PHX": "Phoenix Suns",
    "POR": "Portland Trail Blazers", "SAC": "Sacramento Kings", "SAS": "San Antonio Spurs", "TOR": "Toronto Raptors",
    "UTA": "Utah Jazz", "WAS": "Washington Wizards",
}

OPP_STAT_MAP = {
    "points": "POINTS", "rebounds": "REBOUNDS", "assists": "ASISSTS", "3-pt made": "3S",
    "steals": "STL", "blocked shots": "BLK", "turnovers": "TO", "pts+rebs": "PTS+REBS",
    "pts+asts": "PTS+ASTS", "pts+rebs+asts": "PTS+REBS+ASTS", "rebs+asts": "REBS+ASTS",
    "blks+stls": "BLKS+STLS", "fantasy score": "FANTASY SCORE", "points (combo)": "POINTS",
}

MARKET_MAP = {
    "pts+rebs+asts": "player_points_rebounds_assists",
    "fantasy score": "player_fantasy_score",
    "pts+rebs": "player_points_rebounds",
    "pts+asts": "player_points_assists",
    "rebs+asts": "player_rebounds_assists",
    "points": "player_points",
    "assists": "player_assists",
    "rebounds": "player_rebounds",
    "blocked shots": "player_blocks",
    "steals": "player_steals",
    "3-pt made": "player_threes",
    "free throws made": "player_free_throws_made",
    "turnovers": "player_turnovers",
    "blks+stls": "player_blocks_steals",
    "points (combo)": "player_points",
    "assists - 1st 3 minutes": "player_assists - 1st 3 minutes",
    "points - 1st 3 minutes": "player_points - 1st 3 minutes",
    "rebounds - 1st 3 minutes": "player_rebounds - 1st 3 minutes",
}

STAT_TO_AVG_COLS = {
    "points": ["PTS"], "rebounds": ["TRB"], "assists": ["AST"], "3-pt made": ["3P"],
    "steals": ["STL"], "blocked shots": ["BLK"], "turnovers": ["TOV"],
    "blks+stls": ["BLK", "STL"], "pts+rebs+asts": ["PTS", "TRB", "AST"],
    "pts+rebs": ["PTS", "TRB"], "pts+asts": ["PTS", "AST"], "rebs+asts": ["TRB", "AST"],
    "fantasy score": ["Fantasy Score"], "points (combo)": ["PTS"],
}

STAT_TO_COLS = {
    "points": ["PTS"], "rebounds": ["REB"], "assists": ["AST"], "3-pt made": ["3S"],
    "steals": ["STL"], "blocked shots": ["BLK"], "turnovers": ["TO"],
    "blks+stls": ["BLK", "STL"], "pts+rebs+asts": ["PRA"], "pts+rebs": ["PR"],
    "pts+asts": ["PA"], "rebs+asts": ["RA"], "fantasy score": ["FTPS"], "points (combo)": ["PTS"],
}

STAT_TO_RANK_COLS = {
    "PTS": "PTS DVP RANK", "REB": "REB DVP RANK", "AST": "AST DVP RANK", "3S": "3S DVP RANK",
    "STL": "STL DVP RANK", "BLK": "BLK DVP RANK", "TO": "TO DVP RANK", "FTPS": "FTPS DVP RANK",
    "PRA": "PRA RANK", "PR": "PR RANK", "PA": "PA RANK", "RA": "RA RANK",
}

NAME_MAP = {
    "nic claxton": "nicolas claxton",
    "mo bamba": "mohamed bamba",
}


def normalize_name(name: Any) -> str:
    if not name:
        return ""
    s = str(name).lower().strip()
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.replace(".", "").replace("\x60", "").replace("'", "")
    s = re.sub(r"\s+(jr|sr|ii|iii|iv)(\.?)$", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return NAME_MAP.get(s, s)


def poisson_cdf(k: int, mu: float) -> float:
    if mu < 0 or k < 0:
        return 0.0
    total = 0.0
    term = 1.0
    for i in range(k + 1):
        total += term
        term *= mu / (i + 1)
    return total * math.exp(-mu)


def get_dvp_keys(position: str, opp_code: str) -> list[str]:
    if not position:
        return []
    pos = position.replace("-", "").upper()
    if pos == "G":
        return [f"{opp_code}PG", f"{opp_code}SG"]
    if pos == "F":
        return [f"{opp_code}PF", f"{opp_code}SF"]
    if pos in ("GF", "FG"):
        return [f"{opp_code}PG", f"{opp_code}SG", f"{opp_code}PF", f"{opp_code}SF"]
    if pos in ("CF", "FC"):
        return [f"{opp_code}C", f"{opp_code}PF"]
    keys = []
    if "C" in pos:
        keys.append(f"{opp_code}C")
    if "PF" in pos:
        keys.append(f"{opp_code}PF")
    if "SF" in pos:
        keys.append(f"{opp_code}SF")
    if "PG" in pos:
        keys.append(f"{opp_code}PG")
    if "SG" in pos:
        keys.append(f"{opp_code}SG")
    return keys


def _idx(headers: list[Any], name: str) -> int:
    try:
        return headers.index(name)
    except ValueError:
        return -1


def transform(
    pp_data: list[list[Any]],
    combo_data: list[list[Any]],
    injuries_data: list[list[Any]],
    lineups_data: list[list[Any]],
    final_proj_data: list[list[Any]],
    dvp_data: list[list[Any]],
    average_data: list[list[Any]],
    dvp2_data: list[list[Any]],
    opp_data: list[list[Any]],
    ud_data: list[list[Any]],
    fantasy_data: list[list[Any]],
) -> list[list[Any]]:
    if not pp_data or not combo_data:
        return []

    fantasy_sums: dict[str, float] = {}
    fantasy_cnts: dict[str, int] = {}
    for row in fantasy_data[1:]:
        pl = normalize_name(cell_val(row, 0, ""))
        sc = to_float(cell_val(row, 1, ""))
        if pl and sc is not None:
            fantasy_sums[pl] = fantasy_sums.get(pl, 0.0) + sc
            fantasy_cnts[pl] = fantasy_cnts.get(pl, 0) + 1
    fantasy_map = {k: fantasy_sums[k] / fantasy_cnts[k] for k in fantasy_sums}

    combo_h = combo_data[0]
    cd_desc_idx = _idx(combo_h, "description")
    cd_mkt_idx = _idx(combo_h, "market")
    combo_map: dict[str, list[Any]] = {}
    for row in combo_data[1:]:
        desc = cell_str(row, cd_desc_idx).strip()
        mkt = cell_str(row, cd_mkt_idx).strip()
        combo_map[f"{normalize_name(desc)}|{mkt.lower()}"] = row

    player_fallback_map: dict[str, list[Any]] = {}
    for k, row in combo_map.items():
        p_part = k.split("|", 1)[0]
        if p_part not in player_fallback_map:
            player_fallback_map[p_part] = row

    inj_h = injuries_data[0] if injuries_data else []
    inj_map: dict[str, dict[str, Any]] = {}
    i_n, i_e, i_s, i_c = _idx(inj_h, "Name"), _idx(inj_h, "EST. Return Date"), _idx(inj_h, "Status"), _idx(inj_h, "Comment")
    for row in injuries_data[1:]:
        pl = normalize_name(cell_val(row, i_n, ""))
        if pl:
            inj_map[pl] = {
                "estReturn": cell_val(row, i_e, ""),
                "status": cell_val(row, i_s, ""),
                "comment": cell_val(row, i_c, ""),
            }

    lin_h = lineups_data[0] if lineups_data else []
    l_pidx = _idx(lin_h, "Player")
    starters_set = {
        normalize_name(cell_val(row, l_pidx, ""))
        for row in lineups_data[1:]
        if normalize_name(cell_val(row, l_pidx, ""))
    }

    fp_h = final_proj_data[0] if final_proj_data else []
    fp_p, fp_opp, fp_pp, fp_min = _idx(fp_h, "Player"), _idx(fp_h, "Opp"), _idx(fp_h, "PrizePicks"), _idx(fp_h, "MIN Avg")
    fp_map: dict[str, dict[str, Any]] = {}
    for row in final_proj_data[1:]:
        pl = normalize_name(cell_val(row, fp_p, ""))
        if not pl:
            continue
        entry = {
            "opp": cell_val(row, fp_opp, ""),
            "prizepicks": cell_val(row, fp_pp, ""),
            "minAvg": cell_val(row, fp_min, ""),
        }
        if pl not in fp_map:
            fp_map[pl] = entry
        else:
            for k in ("opp", "prizepicks", "minAvg"):
                if entry[k]:
                    fp_map[pl][k] = entry[k]

    avg_h = average_data[0] if average_data else []
    avg_p, avg_mp, avg_pos = _idx(avg_h, "Player"), _idx(avg_h, "MP"), _idx(avg_h, "Pos")
    avg_map: dict[str, list[Any]] = {}
    for row in average_data[1:]:
        pl = normalize_name(cell_val(row, avg_p, ""))
        if pl:
            avg_map[pl] = row

    ud_h = ud_data[0] if ud_data else []
    ud_p, ud_st, ud_v = _idx(ud_h, "Player Name"), _idx(ud_h, "Stat Description"), _idx(ud_h, "Stat Value")
    ud_map: dict[str, float] = {}
    for row in ud_data[1:]:
        pl = normalize_name(cell_val(row, ud_p, ""))
        st = re.sub(r"\s+", "", cell_str(row, ud_st).lower().strip())
        if pl and st:
            ud_map[f"{pl}|{st}"] = to_float(cell_val(row, ud_v, 0), 0.0) or 0.0

    dvp_h = dvp_data[0] if dvp_data else []
    dvp_map: dict[str, list[Any]] = {}
    for row in dvp_data[1:]:
        dk = cell_str(row, 1).upper().strip()
        if dk:
            dvp_map[dk] = row

    opp_h = opp_data[0] if opp_data else []
    opp_map: dict[str, list[Any]] = {}
    for row in opp_data[1:]:
        pos = cell_str(row, 0).strip().upper()
        team = cell_str(row, 1).strip().upper()
        if pos and team:
            opp_map[f"{pos}*{team}"] = row

    # Game info fallback map
    home_i, away_i = _idx(combo_h, "home_team"), _idx(combo_h, "away_team")
    ginfo_cols = {
        "gameStart": _idx(combo_h, "Game Start Time"),
        "fav": _idx(combo_h, "Fav"),
        "spread": _idx(combo_h, "Spread"),
        "ou": _idx(combo_h, "O/U"),
        "shortTitle": _idx(combo_h, "Game Short Title"),
        "scheduled": _idx(combo_h, "Scheduled At"),
        "progress": _idx(combo_h, "Match Progress"),
        "venue": _idx(combo_h, "Venue Name"),
        "venueType": _idx(combo_h, "Venue Type"),
        "broadcasts": _idx(combo_h, "Broadcasts"),
        "maxVigPrice": _idx(combo_h, "Max No-Vig % Price"),
        "truePrice": _idx(combo_h, "True Price"),
        "date": _idx(combo_h, "Date"),
    }
    game_info_map: dict[str, dict[str, Any]] = {}
    for row in combo_data[1:]:
        hl = cell_str(row, home_i).lower().strip()
        al = cell_str(row, away_i).lower().strip()
        hc = TEAM_CODES.get(hl, hl.upper())
        ac = TEAM_CODES.get(al, al.upper())
        hf = CODE_TO_FULL.get(hc, hl).lower()
        af = CODE_TO_FULL.get(ac, al).lower()
        gk = f"{hf} vs {af}"
        if gk not in game_info_map:
            tp_raw = to_float(cell_val(row, ginfo_cols["truePrice"], ""))
            game_info_map[gk] = {
                k: (tp_raw if (k == "truePrice" and tp_raw is not None) else ("" if k == "truePrice" else cell_val(row, idx, "")))
                for k, idx in ginfo_cols.items()
            }

    include_indices = [_idx(combo_h, c) for c in INCLUDE_COLS]
    inc_idx = {c: i for i, c in enumerate(INCLUDE_COLS)}
    true_pt_i = inc_idx["True Point Average Line"]
    avg_line_i = inc_idx["Average Line"]
    bet_tag_i = inc_idx["Bet Tag"]
    nvo_i = inc_idx["Average No-Vig Over %"]
    gst_i = inc_idx["Game Start Time"]

    pp_headers = list(pp_data[0])
    new_headers = (
        pp_headers
        + INCLUDE_COLS
        + ["EST. Return Date", "Injury Status", "Comment", "Starter"]
        + ["Opp", "PrizePicks", "MIN Avg"]
        + ["Edge % Over", "Edge % Under", "Edge %", "DvP Projection", "DVP Rank", "Opp +/-", "DVP Bet"]
        + ["Average Projected", "DVP Adjusted", "Total Projection", "Underdog Line", "Callout Bet Tag"]
        + ["NBA Fantasy Score"]
    )
    out: list[list[Any]] = [new_headers]

    line_idx = _idx(pp_headers, "Line Score")
    stat_idx = _idx(pp_headers, "Stat Type")
    player_idx = _idx(pp_headers, "Player Name")
    pos_idx = _idx(pp_headers, "Position")
    team_idx = _idx(pp_headers, "Team")
    odds_type_idx = _idx(pp_headers, "Odds Type")

    for raw_pp_row in pp_data[1:]:
        pp_row = list(raw_pp_row)
        pp_row.extend([""] * (len(pp_headers) - len(pp_row)))
        player = normalize_name(cell_val(pp_row, player_idx, ""))
        stat_type = cell_str(pp_row, stat_idx).lower()
        line = to_float(cell_val(pp_row, line_idx, ""))
        position = cell_str(pp_row, pos_idx).strip()
        team = cell_str(pp_row, team_idx).upper().strip()
        odds_type = cell_str(pp_row, odds_type_idx).lower().strip()

        is_fantasy = stat_type == "fantasy score"
        is_combo = "(combo)" in stat_type
        base_stat_type = re.sub(r"\s*combocombocombo\s*", "", stat_type).lower()
        market = MARKET_MAP.get(base_stat_type)

        added_vals: list[Any] = [""] * len(INCLUDE_COLS)
        if market:
            mrow = combo_map.get(f"{player}|{market.lower()}")
            if mrow is not None:
                added_vals = [cell_val(mrow, idx, "") if idx >= 0 else "" for idx in include_indices]
            else:
                arow = player_fallback_map.get(player)
                if arow is not None:
                    for col in COMMON_COLS:
                        ai, ci = inc_idx[col], _idx(combo_h, col)
                        if ci >= 0:
                            added_vals[ai] = cell_val(arow, ci, "")

        players = [normalize_name(p.strip()) for p in player.split("+")] if (is_combo and "+" in player) else [player]

        sum_true_proj = 0.0
        sum_min_avg = 0.0
        sum_dvp_proj = 0.0
        sum_dvp_rank = 0.0
        dvp_rank_cnt = 0
        sum_avg_proj = 0.0
        sum_dvp_pm = 0.0
        combo_opp = ""
        combo_pp = ""
        combo_starter = "Yes"
        combo_inj = {"estReturn": "", "status": "", "comment": ""}
        has_injury = False
        first_sub_added = None
        nba_fs = 0.0

        for s, sub_p in enumerate(players):
            nba_fs += fantasy_map.get(sub_p, 0.0)
            sub_true_proj = 0.0
            if market:
                mrow = combo_map.get(f"{sub_p}|{market.lower()}")
                if mrow is not None:
                    sub_added = [cell_val(mrow, idx, "") if idx >= 0 else "" for idx in include_indices]
                    sub_true_proj = to_float(sub_added[true_pt_i], 0.0) or 0.0
                    if s == 0:
                        first_sub_added = sub_added
            if is_fantasy:
                sub_true_proj = fantasy_map.get(sub_p, 0.0)
            sum_true_proj += sub_true_proj

            sfp = fp_map.get(sub_p) or {"opp": "", "prizepicks": "", "minAvg": ""}
            sub_min = to_float(sfp["minAvg"])
            sum_min_avg += sub_min or 0.0
            if s == 0:
                combo_opp = str(sfp["opp"])
                combo_pp = str(sfp["prizepicks"])
            else:
                if combo_opp != str(sfp["opp"]):
                    combo_opp = "Multiple"
                combo_pp += f" + {sfp['prizepicks']}"

            if sub_p not in starters_set:
                combo_starter = "No"

            sinj = inj_map.get(sub_p) or {"estReturn": "", "status": "", "comment": ""}
            if sinj["status"]:
                has_injury = True
                for k in ("estReturn", "status", "comment"):
                    combo_inj[k] = (combo_inj[k] + " / " + str(sinj[k])) if combo_inj[k] else str(sinj[k])

            sub_opp_clean = re.sub(r"^[@vs]\s*", "", str(sfp["opp"] or "").strip(), flags=re.IGNORECASE).strip()
            sub_opp_code = TEAM_CODES.get(sub_opp_clean.lower(), "")
            if not sub_opp_code and len(sub_opp_clean) == 3:
                sub_opp_code = sub_opp_clean.upper()

            sub_avg_row = avg_map.get(sub_p)
            sub_pos = (
                cell_str(sub_avg_row, avg_pos).strip().replace("-", "")
                if sub_avg_row is not None
                else position.replace("-", "")
            )

            sub_cols = STAT_TO_COLS.get(base_stat_type)
            if sub_cols and sub_opp_code and sub_min is not None:
                dkeys = get_dvp_keys(sub_pos, sub_opp_code)
                sub_tot, sub_rtot, sub_cnt = 0.0, 0.0, 0
                for dk in dkeys:
                    drow = dvp_map.get(dk)
                    if drow:
                        scol_sum, srank_sum = 0.0, 0.0
                        for col in sub_cols:
                            cidx = _idx(dvp_h, col)
                            if cidx >= 0:
                                scol_sum += to_float(cell_val(drow, cidx, 0), 0.0) or 0.0
                            rcol = STAT_TO_RANK_COLS.get(col)
                            if rcol:
                                ridx = _idx(dvp_h, rcol)
                                if ridx >= 0:
                                    srank_sum += to_float(cell_val(drow, ridx, 0), 0.0) or 0.0
                        sub_tot += scol_sum
                        sub_rtot += srank_sum / len(sub_cols)
                        sub_cnt += 1
                if sub_cnt > 0:
                    sum_dvp_proj += (sub_tot / sub_cnt / 48.0) * sub_min
                    sum_dvp_rank += sub_rtot / sub_cnt
                    dvp_rank_cnt += 1

            if sub_opp_code:
                orow = opp_map.get(f"{sub_pos.replace('-', '').upper()}*{sub_opp_code}")
                opp_col = OPP_STAT_MAP.get(base_stat_type)
                if orow and opp_col:
                    oidx = _idx(opp_h, opp_col)
                    if oidx >= 0:
                        sum_dvp_pm += to_float(cell_val(orow, oidx, 0), 0.0) or 0.0

            sub_avg_cols = STAT_TO_AVG_COLS.get(base_stat_type)
            sub_mp = (to_float(cell_val(sub_avg_row, avg_mp, 0), 0.0) or 0.0) if sub_avg_row else 0.0
            if sub_avg_cols and sub_avg_row and sub_mp > 0 and sub_min is not None:
                asum = sum(
                    (to_float(cell_val(sub_avg_row, _idx(avg_h, ac), 0), 0.0) or 0.0)
                    for ac in sub_avg_cols
                    if _idx(avg_h, ac) >= 0
                )
                sum_avg_proj += (asum / sub_mp) * sub_min

        if not is_combo and first_sub_added is not None:
            added_vals = list(first_sub_added)
        added_vals[true_pt_i] = sum_true_proj

        if not is_combo or not has_injury:
            combo_inj = inj_map.get(player) or {"estReturn": "", "status": "", "comment": ""}

        dvp_rank: Any = (sum_dvp_rank / dvp_rank_cnt) if dvp_rank_cnt > 0 else ""
        dvp_bet = "over" if sum_dvp_pm > 0 else ("under" if sum_dvp_pm < 0 else "")
        dvp_adj = sum_avg_proj + sum_dvp_pm

        avg_line_f = to_float(added_vals[avg_line_i])
        valid_projs = [v for v in (sum_avg_proj, dvp_adj, sum_true_proj, avg_line_f) if v is not None and v > 0]
        total_proj: Any = (sum(valid_projs) / len(valid_projs)) if valid_projs else ""

        ud_stat = re.sub(r"\s+", "", (UD_STAT_MAP.get(base_stat_type, base_stat_type)).lower())
        sum_ud_line = sum(ud_map.get(f"{sp}|{ud_stat}", 0.0) for sp in players)

        if added_vals[gst_i] == "":
            full_team = CODE_TO_FULL.get(team, team).lower()
            full_opp = CODE_TO_FULL.get(combo_opp.upper(), combo_opp.upper()).lower()
            gi = game_info_map.get(f"{full_team} vs {full_opp}") or game_info_map.get(f"{full_opp} vs {full_team}")
            if gi:
                added_vals[gst_i] = gi["gameStart"]
                added_vals[inc_idx["Fav"]] = gi["fav"]
                added_vals[inc_idx["Spread"]] = gi["spread"]
                added_vals[inc_idx["O/U"]] = gi["ou"]
                added_vals[inc_idx["Game Short Title"]] = gi["shortTitle"]
                added_vals[inc_idx["Scheduled At"]] = gi["scheduled"]
                added_vals[inc_idx["Match Progress"]] = gi["progress"]
                added_vals[inc_idx["Venue Name"]] = gi["venue"]
                added_vals[inc_idx["Venue Type"]] = gi["venueType"]
                added_vals[inc_idx["Broadcasts"]] = gi["broadcasts"]
                added_vals[inc_idx["Max No-Vig % Price"]] = gi["maxVigPrice"]
                added_vals[inc_idx["True Price"]] = gi["truePrice"]
                added_vals[inc_idx["Date"]] = gi["date"]

        edge_over: Any = ""
        edge_under: Any = ""
        edge: Any = ""
        bet_tag = added_vals[bet_tag_i]
        avg_line_f = to_float(added_vals[avg_line_i])
        true_pt_f = to_float(added_vals[true_pt_i])
        nvo_f = to_float(added_vals[nvo_i])
        proj_for_edge = true_pt_f if is_fantasy else avg_line_f
        book_over = 50.0 if (is_fantasy or nvo_f is None) else nvo_f
        has_valid_proj = proj_for_edge is not None and proj_for_edge != 0 and line is not None and line != 0

        if has_valid_proj:
            if odds_type in ("goblin", "demon"):
                edge_over = (1.0 - poisson_cdf(math.floor(line), proj_for_edge)) * 100.0
                edge_under = ""
                edge = edge_over
                bet_tag = "Over"
            else:
                edge_over = min(100.0, max(0.0, (proj_for_edge / line) * book_over))
                edge_under = 100.0 - edge_over
                if edge_over >= edge_under:
                    bet_tag = "Over"
                    edge = edge_over
                else:
                    bet_tag = "Under"
                    edge = edge_under

        if is_fantasy and has_valid_proj:
            edge = (edge + 50.0) / 2.0
            if bet_tag == "Over":
                edge_over = edge
                edge_under = 100.0 - edge
            else:
                edge_under = edge
                edge_over = 100.0 - edge

        added_vals[bet_tag_i] = bet_tag

        callout = "Push"
        if bet_tag and line is not None:
            bets = []
            for v in (sum_avg_proj, dvp_adj, sum_true_proj, avg_line_f, sum_ud_line):
                if v is not None and v > 0:
                    bets.append("Over" if v > line else "Under")
            all_cnt = len(bets)
            match_cnt = sum(1 for b in bets if b == bet_tag)
            if all_cnt > 0:
                if all_cnt == 5 and match_cnt == 5:
                    callout = "Ideal Bet" if (isinstance(edge, (int, float)) and edge > 54) else "Best Bet"
                elif match_cnt == all_cnt - 1:
                    callout = "Great Bet"
                elif match_cnt == all_cnt - 2:
                    callout = "Good Bet"

        if pos_idx >= 0 and pos_idx < len(pp_row):
            pp_row[pos_idx] = str(pp_row[pos_idx] or "").replace("-", "")

        out.append(
            pp_row
            + added_vals
            + [combo_inj["estReturn"], combo_inj["status"], combo_inj["comment"], combo_starter]
            + [combo_opp, combo_pp, sum_min_avg]
            + [edge_over, edge_under, edge, sum_dvp_proj, dvp_rank, sum_dvp_pm, dvp_bet]
            + [sum_avg_proj, dvp_adj, total_proj, sum_ud_line, callout]
            + [nba_fs]
        )
    return out



CT = ZoneInfo("America/Chicago")
ET = ZoneInfo("America/New_York")


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or not re.search(r"(Z|[+-]\d{2}:\d{2})$", text):
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def _iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_eastern_wall(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", value.strip())
    for fmt in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p"):
        try:
            naive = datetime.strptime(text, fmt)
        except ValueError:
            continue
        return naive.replace(tzinfo=ET).astimezone(timezone.utc)
    return None


def _serial_datetime(value: Any) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 20000 < value < 100000:
        return None
    seconds = round(float(value) * 86400)
    return datetime(1899, 12, 30) + timedelta(seconds=seconds)


def _parse_day(value: Any):
    serial = _serial_datetime(value)
    if serial is not None:
        return serial.date()
    if not isinstance(value, str):
        return None
    text = value.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _parse_clock(value: Any):
    """Return seconds since midnight for a Sheets time or clock string."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 0 <= value < 1:
            return round(float(value) * 86400) % 86400
        return None
    if isinstance(value, str):
        text = re.sub(r"\s+", " ", value.strip()).upper()
        for fmt in ("%I:%M %p", "%I:%M:%S %p", "%H:%M", "%H:%M:%S", "%I:%M%p"):
            try:
                t = datetime.strptime(text, fmt)
                return t.hour * 3600 + t.minute * 60 + t.second
            except ValueError:
                continue
    return None


def _id_text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip() if value is not None else ""


def _corrected_prizepicks(grid: list[list[Any]]) -> dict[str, datetime]:
    """Date and Start Time (CST) produced by the Python PrizePicks step."""
    if not grid:
        return {}
    h = [str(x) for x in grid[0]]
    if not all(n in h for n in ("Data ID", "Date", "Start Time (CST)")):
        return {}
    di, day_i, ti = h.index("Data ID"), h.index("Date"), h.index("Start Time (CST)")
    out = {}
    for row in grid[1:]:
        day = _parse_day(cell_val(row, day_i, ""))
        clock = _parse_clock(cell_val(row, ti, ""))
        key = _id_text(cell_val(row, di, ""))
        if day is not None and clock is not None and key:
            local = datetime.combine(day, datetime.min.time()) + timedelta(seconds=clock)
            out[key] = local.replace(tzinfo=CT).astimezone(timezone.utc)
    return out


def _combo_commence_times(combo: list[list[Any]]) -> dict[str, set[datetime]]:
    """Odds API game times by team, including games with no Underdog match."""
    out: dict[str, set[datetime]] = {}
    if not combo:
        return out
    h = [str(x) for x in combo[0]]
    ci, hi, ai = _idx(h, "commence_time"), _idx(h, "home_team"), _idx(h, "away_team")
    if min(ci, hi, ai) < 0:
        return out
    seen = set()
    for row in combo[1:]:
        key = (cell_val(row, ci, ""), cell_str(row, hi), cell_str(row, ai))
        try:
            if key in seen:
                continue
            seen.add(key)
        except TypeError:
            continue
        dt = _parse_iso(key[0])
        if dt is None:
            continue
        for team in key[1:]:
            low = team.lower().strip()
            code = TEAM_CODES.get(low, team.upper().strip())
            out.setdefault(code, set()).add(dt)
    return out


def correct_pp_times(
    grid: list[list[Any]],
    corrected_pp: list[list[Any]] | None = None,
    combo: list[list[Any]] | None = None,
) -> list[list[Any]]:
    """Correct PP+CD Start Time (CST) and write Game Start Time as ISO UTC.

    Live PrizePicks 'Start Time (CST)' is six hours early because the old script
    subtracted the CST offset and then formatted in GMT-6. The correct tip is
    taken from Scheduled At (ISO UTC). Without that, use Game Start Time (an
    Eastern wall-clock value, including Sheets serial numbers), then the corrected
    PrizePicks output from this run, then the corresponding Odds API commence_time.

    Game Start Time is written as ISO UTC with Z, matching Scheduled At.
    """
    if not grid:
        return grid
    headers = [str(h) for h in grid[0]]

    def idx(name: str) -> int:
        return headers.index(name) if name in headers else -1

    start_i = idx("Start Time (CST)")
    gst_i = idx("Game Start Time")
    sched_i = idx("Scheduled At")
    id_i = idx("Data ID")
    team_i = idx("Team")
    date_i = idx("Date")
    pp_times = _corrected_prizepicks(corrected_pp or [])
    odds_times = None
    out = [list(grid[0])]

    for row in grid[1:]:
        r = list(row)
        sched = _parse_iso(cell_val(r, sched_i, ""))
        tip = sched
        if tip is None:
            gst_raw = cell_val(r, gst_i, "")
            tip = _parse_iso(gst_raw) or _parse_eastern_wall(gst_raw)
            if tip is None:
                serial = _serial_datetime(gst_raw)
                # An exact midnight serial is only a date, not a known tip time.
                if serial is not None and (serial.hour or serial.minute or serial.second):
                    tip = serial.replace(tzinfo=ET).astimezone(timezone.utc)
        if tip is None:
            tip = pp_times.get(_id_text(cell_val(r, id_i, "")))
        if tip is None and combo:
            if odds_times is None:
                odds_times = _combo_commence_times(combo)
            day = _parse_day(cell_val(r, date_i, ""))
            team = cell_str(r, team_i).split("/")[0].lower().strip()
            code = TEAM_CODES.get(team, team.upper())
            candidates = {
                dt for dt in odds_times.get(code, set())
                if day is not None and dt.astimezone(CT).date() == day
            }
            if len(candidates) == 1:
                tip = next(iter(candidates))
        if tip is not None and start_i >= 0:
            while len(r) <= start_i:
                r.append("")
            local = tip.astimezone(CT)
            hour = local.hour % 12 or 12
            ampm = "AM" if local.hour < 12 else "PM"
            r[start_i] = f"{hour}:{local.minute:02d} {ampm}"
        if tip is not None and gst_i >= 0:
            while len(r) <= gst_i:
                r.append("")
            r[gst_i] = _iso_z(tip)
        out.append(r)
    return out


def run(store: SheetsStore) -> dict:
    pp = store.read_tab_by_gid(MAIN_SPREADSHEET_ID, GID_PRIZEPICKS, fallback_title="Prizepicks", label="NBA CHEAT SHEET AND PROPS")
    combo = store.read_tab_by_gid(MAIN_SPREADSHEET_ID, GID_COMBO_DATA, fallback_title="COMBO DATA", label="NBA CHEAT SHEET AND PROPS")
    injuries = store.read_tab_by_gid(MAIN_SPREADSHEET_ID, GID_INJURIES, fallback_title="INJURIES", label="NBA CHEAT SHEET AND PROPS")
    lineups = store.read_tab(MAIN_SPREADSHEET_ID, "STARTING LINEUPS PROJECTION", label="NBA CHEAT SHEET AND PROPS")
    final_proj = store.read_tab(MAIN_SPREADSHEET_ID, "FINAL PROJECTIONS", label="NBA CHEAT SHEET AND PROPS")
    ud = store.read_tab_by_gid(MAIN_SPREADSHEET_ID, GID_UD_FILTER, fallback_title="UD FILTER", label="NBA CHEAT SHEET AND PROPS")

    averages = store.read_tab(PP_SPREADSHEET_ID, "AVERAGES", label="PRIZEPICKS NBA CHEAT SHEET WITH PROPS")
    dvp2 = store.read_tab_by_index(PP_SPREADSHEET_ID, 0, label="PRIZEPICKS NBA CHEAT SHEET WITH PROPS")
    opp = store.read_tab_by_gid(PP_SPREADSHEET_ID, GID_OPP_PLUS_MINUS, fallback_title="OPP+/-", label="PRIZEPICKS NBA CHEAT SHEET WITH PROPS")
    dvp = store.read_tab_by_gid(DVP_SPREADSHEET_ID, GID_DVP, fallback_title="DVP", label="DvP source")

    if not pp or not combo or not injuries or not lineups or not final_proj or not ud or not averages or not dvp2 or not opp or not dvp:
        raise StepSkipped("One or more required source tabs for mergePPandCombo are missing/empty")

    fantasy: list[list[Any]] = []
    try:
        fantasy = store.read_tab_by_gid(
            FANTASY_SPREADSHEET_ID, GID_FANTASY_SCORE, fallback_title="NBA FANTASY SCORE", label="NBA FANTASY SCORE"
        )
    except SheetAccessError as e:
        print(f"  PP+CD warning: fantasy score sheet inaccessible ({e}); continuing without fantasy scores")

    corrected_pp = getattr(store, "outputs", {}).get((MAIN_SPREADSHEET_ID, "prizepicks"), [])
    if not corrected_pp and not getattr(store, "write_live", False):
        # Standalone test-mode run: reuse cached Prizepicks TEST data if present.
        corrected_pp = getattr(store, "_values", {}).get((MAIN_SPREADSHEET_ID, "prizepicks test"), [])
    grid = correct_pp_times(
        transform(pp, combo, injuries, lineups, final_proj, dvp, averages, dvp2, opp, ud, fantasy),
        corrected_pp=corrected_pp,
        combo=combo,
    )
    if len(grid) < 2:
        raise StepSkipped("PP+CD produced 0 rows; keeping previous tab")
    tab = store.write_test_tab(PP_SPREADSHEET_ID, LIVE_TAB, grid, label="PRIZEPICKS NBA CHEAT SHEET WITH PROPS")
    return {"tab": tab, "rows": len(grid) - 1}
