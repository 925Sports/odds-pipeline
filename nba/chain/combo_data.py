"""Step 6: Port of updateComboData -> COMBO DATA TEST.

Reads PLAYER PROPS, PROJECTIONS, FINAL PROJECTIONS (case-insensitive match for
'Final Projections'), UD FILTER, and SPORTSBOOK LOGOS from NBA CHEAT SHEET AND
PROPS and writes the 46-column result to 'COMBO DATA TEST'.

Faithfully preserves the one-pass cycle (reads previous FINAL PROJECTIONS) and
all statistical/no-vig/edge formulas from the Apps Script.
"""
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .sheets_helper import (
    MAIN_SPREADSHEET_ID,
    SheetsStore,
    StepSkipped,
    cell_str,
    cell_val,
    js_fixed,
    js_round,
    to_float,
)

LIVE_TAB = "COMBO DATA"

HEADERS = [
    "commence_time", "bookmaker", "last_update", "home_team", "away_team",
    "market", "description", "point", "Over Price", "Under Price",
    "Over %", "Under %", "No-Vig Over %", "No-Vig Under %", "True Point", "Average Line",
    "Average Over %", "Average Under %", "Average No-Vig Over %", "Average No-Vig Under %", "Percent Difference",
    "Max No-Vig %", "Bet Tag", "Projection", "Projection vs Point", "% Edge", "Correlates", "Max No-Vig Diff", "Adjusted % Edge",
    "Prop Type", "Player Image", "Game Start Time", "Fav", "Spread", "O/U", "Game Short Title", "Scheduled At", "Match Progress",
    "Venue Name", "Venue Type", "Broadcasts", "Max No-Vig % Price", "True Price", "Date",
    "True Point Average Line", "Bookmaker Logo",
]

MARKET_TO_COL = {
    "player_pass_attempts": "PASS_ATT Avg",
    "player_pass_completions": "PASS_CMP Avg",
    "player_pass_interceptions": "INT Avg",
    "player_pass_tds": "PASS_TD Avg",
    "player_pass_yds": "PASS_YDS Avg",
    "player_receptions": "REC Avg",
    "player_reception_yds": "REC_YDS Avg",
    "player_rush_attempts": "RUSH_ATT Avg",
    "player_rush_yds": "RUSH_YDS Avg",
    "player_rush_tds": "RUSH_TD Avg",
    "player_reception_tds": "REC_TD Avg",
}

SPECIAL_SPORTSBOOKS = {"pick6", "prizepicks", "underdog", "betopenly", "novig", "fliff", "prophetx"}
COUNT_SUFFIXES = ("_tds", "_receptions", "_attempts", "_completions", "_interceptions", "_field_goals")
DEFAULT_PLAYER_IMAGE = "https://www.freeiconspng.com/img/1934"


def norm_s_inv(p: float) -> float:
    a1, a2, a3 = -39.6968302866538, 220.946098424521, -275.928510446969
    a4, a5, a6 = 138.357751867269, -30.6647980661472, 2.50662827745924
    b1, b2, b3 = -54.4760987982241, 161.585836858041, -155.698979859887
    b4, b5 = 66.8013118877197, -13.2806815528857
    c1, c2, c3 = -7.78489400243029e-3, -0.322396458041136, -2.40075827716184
    c4, c5, c6 = -2.54973253934373, 4.37466414146497, 2.93816398269878
    d1, d2, d3, d4 = 7.78469570904146e-3, 0.32246712907004, 2.445134137143, 3.75440866190742
    p_low = 0.02425
    p_high = 1.0 - p_low
    if p <= 0.0 or p >= 1.0:
        return float("nan")
    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c1 * q + c2) * q + c3) * q + c4) * q + c5) * q + c6) / (
            (((d1 * q + d2) * q + d3) * q + d4) * q + 1.0
        )
    if p <= p_high:
        q = p - 0.5
        r = q * q
        return (((((a1 * r + a2) * r + a3) * r + a4) * r + a5) * r + a6) * q / (
            ((((b1 * r + b2) * r + b3) * r + b4) * r + b5) * r + 1.0
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c1 * q + c2) * q + c3) * q + c4) * q + c5) * q + c6) / (
        (((d1 * q + d2) * q + d3) * q + d4) * q + 1.0
    )


def norm_cdf(z: float) -> float:
    if z < -6.0:
        return 0.0
    if z > 6.0:
        return 1.0
    b1, b2, b3, b4, b5 = 0.31938153, -0.356563782, 1.781477937, -1.821255978, 1.330274429
    p = 0.2316419
    c2 = 0.3989423
    a = abs(z)
    t = 1.0 / (1.0 + a * p)
    b = c2 * math.exp((-z) * (z / 2.0))
    n = ((((b5 * t + b4) * t + b3) * t + b2) * t + b1) * t
    n = 1.0 - b * n
    if z < 0:
        n = 1.0 - n
    return n


def poisson_cdf(k: int, lam: float) -> float:
    if lam <= 0:
        return 1.0 if k >= 0 else 0.0
    term = math.exp(-lam)
    total = term
    for i in range(1, k + 1):
        term *= lam / i
        total += term
    return total


def _norm_player(name: Any) -> str:
    s = str(name or "").lower()
    s = re.sub(r"\s+(jr\.?|sr\.?|ii|iii|iv|d/st|dst|def)$", "", s)
    return s.strip()


def _market_sd(market_lower: str) -> float:
    if market_lower.endswith("pass_yds"):
        return 80.0
    if market_lower.endswith("rush_yds") or market_lower.endswith("rush_reception_yds"):
        return 50.0
    if market_lower.endswith("reception_yds"):
        return 40.0
    if market_lower.endswith("longest"):
        return 15.0
    if "tackles" in market_lower:
        return 5.4
    return 0.0


def _solve_true_point(market_lower: str, point: float, over_p: float, under_p: float) -> str:
    if market_lower.endswith(COUNT_SUFFIXES):
        k_f = point - 0.5
        if math.floor(k_f) == k_f and k_f >= 0:
            k = int(k_f)
            low, high = 0.0, 1000.0
            while high - low > 1e-5:
                mid = (low + high) / 2.0
                if poisson_cdf(k, mid) > under_p:
                    low = mid
                else:
                    high = mid
            return js_fixed((low + high) / 2.0, 2)
        return ""
    sd = _market_sd(market_lower)
    if sd > 0:
        z = norm_s_inv(over_p)
        if not math.isnan(z):
            return js_fixed(point + sd * z, 2)
    return ""


def _format_scheduled_date(val: Any) -> str:
    if val is None or val == "":
        return ""
    if isinstance(val, datetime):
        if val.tzinfo is not None:
            val = val.astimezone(ZoneInfo("America/Chicago"))
        return f"{val.month}/{val.day}/{val.year}"
    if isinstance(val, (int, float)) and 30000 < val < 100000:
        dt = datetime(1899, 12, 30, tzinfo=timezone.utc) + timedelta(days=float(val))
        return f"{dt.month}/{dt.day}/{dt.year}"
    s = str(val).strip()
    if not s:
        return ""
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(ZoneInfo("America/Chicago"))
        return f"{dt.month}/{dt.day}/{dt.year}"
    except ValueError:
        pass
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return f"{int(m.group(1))}/{int(m.group(2))}/{m.group(3)}"
    return ""


def transform(
    props_rows: list[list[Any]],
    proj_rows: list[list[Any]],
    final_proj_rows: list[list[Any]],
    ud_rows: list[list[Any]],
    logos_rows: list[list[Any]],
) -> list[list[Any]]:
    if len(props_rows) < 2:
        return []

    proj_headers = proj_rows[0] if proj_rows else []
    col_index = {h: i for i, h in enumerate(proj_headers)}
    player_map: dict[str, list[Any]] = {}
    for row in proj_rows[1:]:
        p = _norm_player(cell_val(row, 0, ""))
        player_map[p] = row

    final_headers = final_proj_rows[0] if final_proj_rows else []
    col_index_final = {h: i for i, h in enumerate(final_headers)}
    final_player_map: dict[str, list[Any]] = {}
    for row in final_proj_rows[1:]:
        p = _norm_player(cell_val(row, 0, ""))
        final_player_map[p] = row

    ud_headers = ud_rows[0] if ud_rows else []
    col_index_ud = {h: i for i, h in enumerate(ud_headers)}
    ud_player_map: dict[str, list[Any]] = {}
    ud_pname_idx = col_index_ud.get("Player Name", -1)
    if ud_pname_idx >= 0:
        for row in ud_rows[1:]:
            p = _norm_player(cell_val(row, ud_pname_idx, ""))
            if p:
                ud_player_map[p] = row

    logos_map: dict[str, str] = {}
    for row in logos_rows[1:]:
        platform = cell_str(row, 1).strip().lower()
        png_url = cell_str(row, 3).strip()
        png_url = re.sub(r" \(.*", "", png_url).strip('"')
        if platform and png_url:
            logos_map[platform] = png_url

    group_map: dict[str, dict[str, Any]] = {}
    for row in props_rows[1:]:
        if len(row) < 11:
            continue
        label = row[7]
        if label not in ("Over", "Under"):
            continue
        fields = [row[1], row[2], row[3], row[4], row[5], row[6], row[8], row[10]]
        gkey = "||".join(str(x) for x in fields)
        if gkey not in group_map:
            group_map[gkey] = {
                "fields": fields,
                "overPrice": "",
                "underPrice": "",
                "overProb": None,
                "underProb": None,
            }
        price = row[9]
        odds = to_float(price)
        prob = None
        if odds is not None:
            if odds > 0:
                prob = (100.0 / (odds + 100.0)) * 100.0
            elif odds < 0:
                o = -odds
                prob = (o / (o + 100.0)) * 100.0
        if label == "Over":
            group_map[gkey]["overPrice"] = price
            group_map[gkey]["overProb"] = prob
        else:
            group_map[gkey]["underPrice"] = price
            group_map[gkey]["underProb"] = prob

    prop_averages: dict[str, dict[str, Any]] = {}
    for item in group_map.values():
        over_p = item["overProb"]
        under_p = item["underProb"]
        over_s = js_fixed(over_p, 2) if over_p is not None else ""
        under_s = js_fixed(under_p, 2) if under_p is not None else ""
        nvo_s, nvu_s = "", ""
        if over_p is not None and under_p is not None and over_p > 0 and under_p > 0:
            tot = over_p + under_p
            nvo_s = js_fixed((over_p / tot) * 100.0, 2)
            nvu_s = js_fixed((under_p / tot) * 100.0, 2)
        f = item["fields"]
        pkey = "||".join(str(x) for x in (f[0], f[3], f[4], f[5], f[6]))
        if pkey not in prop_averages:
            prop_averages[pkey] = {"entries": []}
        pt_num = to_float(f[7])
        if pt_num is not None and over_s and under_s and nvo_s and nvu_s:
            prop_averages[pkey]["entries"].append({
                "point": pt_num,
                "overPerc": float(over_s),
                "underPerc": float(under_s),
                "noVigOver": float(nvo_s),
                "noVigUnder": float(nvu_s),
            })

    for info in prop_averages.values():
        entries = info["entries"]
        if not entries:
            continue
        points = sorted(e["point"] for e in entries)
        filtered = entries
        if len(points) >= 4:
            q1 = points[int(len(points) * 0.25)]
            q3 = points[int(len(points) * 0.75)]
            iqr = q3 - q1
            lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            filtered = [e for e in entries if lo <= e["point"] <= hi]
        cnt = len(filtered)
        if cnt > 0:
            info["avgLine"] = js_fixed(sum(e["point"] for e in filtered) / cnt, 2)
            info["avgOverPerc"] = js_fixed(sum(e["overPerc"] for e in filtered) / cnt, 2)
            info["avgUnderPerc"] = js_fixed(sum(e["underPerc"] for e in filtered) / cnt, 2)
            info["avgNoVigOver"] = js_fixed(sum(e["noVigOver"] for e in filtered) / cnt, 2)
            info["avgNoVigUnder"] = js_fixed(sum(e["noVigUnder"] for e in filtered) / cnt, 2)
        else:
            info["avgLine"] = info["avgOverPerc"] = info["avgUnderPerc"] = ""
            info["avgNoVigOver"] = info["avgNoVigUnder"] = ""

    output_data: list[list[Any]] = []
    for item in group_map.values():
        f = item["fields"]
        over_p = item["overProb"]
        under_p = item["underProb"]
        over_s = js_fixed(over_p, 2) if over_p is not None else ""
        under_s = js_fixed(under_p, 2) if under_p is not None else ""
        nvo_s, nvu_s = "", ""
        if over_p is not None and under_p is not None and over_p > 0 and under_p > 0:
            tot = over_p + under_p
            nvo_s = js_fixed((over_p / tot) * 100.0, 2)
            nvu_s = js_fixed((under_p / tot) * 100.0, 2)

        market = str(f[5])
        market_lower = market.lower()
        point_num = to_float(f[7])

        true_point = ""
        if nvo_s and point_num is not None:
            p_val = float(nvo_s) / 100.0
            if 0.0 < p_val < 1.0:
                true_point = _solve_true_point(market_lower, point_num, p_val, float(nvu_s) / 100.0)
        if true_point == "" and point_num is not None:
            true_point = js_fixed(point_num, 2)

        pkey = "||".join(str(x) for x in (f[0], f[3], f[4], f[5], f[6]))
        pa = prop_averages.get(pkey, {})
        avg_line = pa.get("avgLine", "")
        avg_over = pa.get("avgOverPerc", "")
        avg_under = pa.get("avgUnderPerc", "")
        avg_nvo = pa.get("avgNoVigOver", "")
        avg_nvu = pa.get("avgNoVigUnder", "")

        pct_diff = ""
        if over_s and under_s and avg_nvo and avg_nvu:
            op, up = float(over_s), float(under_s)
            pct_diff = js_fixed((float(avg_nvo) - op) if op > up else (float(avg_nvu) - up), 2)

        max_nv, bet_tag = "", ""
        if avg_nvo and avg_nvu:
            no_o, no_u = float(avg_nvo), float(avg_nvu)
            if no_o > no_u:
                max_nv, bet_tag = js_fixed(no_o, 2), "Over"
            else:
                max_nv, bet_tag = js_fixed(no_u, 2), "Under"

        max_nv_price: Any = ""
        if max_nv:
            prob = float(max_nv) / 100.0
            if 0.0 < prob < 1.0:
                if prob > 0.5:
                    max_nv_price = js_round(-100.0 * prob / (1.0 - prob))
                elif prob < 0.5:
                    max_nv_price = js_round(100.0 * (1.0 - prob) / prob)
                else:
                    max_nv_price = 100

        avg_line_num = to_float(avg_line)
        true_price: Any = ""
        if (
            point_num is not None and avg_line_num is not None
            and point_num != 0 and avg_line_num != 0 and max_nv_price != ""
        ):
            ratio = (avg_line_num / point_num) if point_num > avg_line_num else (point_num / avg_line_num)
            true_price = js_round(ratio * float(max_nv_price))

        adj_pct_edge = ""
        if max_nv and bet_tag and point_num is not None and avg_line_num is not None:
            if point_num == avg_line_num:
                adj_pct_edge = max_nv
            elif true_price != "":
                to_num = float(true_price)
                imp = (100.0 / (to_num + 100.0)) if to_num > 0 else ((-to_num) / (-to_num + 100.0) if to_num < 0 else 0.0)
                adj_pct_edge = js_fixed(imp * 100.0, 2)

        avg_true_point = ""
        if avg_nvo and avg_line_num is not None:
            p_avg = float(avg_nvo) / 100.0
            if 0.0 < p_avg < 1.0:
                avg_true_point = _solve_true_point(market_lower, avg_line_num, p_avg, (100.0 - float(avg_nvo)) / 100.0)

        norm_player = _norm_player(f[6])
        proj_row = player_map.get(norm_player)
        sheet_proj = ""
        if proj_row is not None:
            cname = MARKET_TO_COL.get(market)
            if cname and cname in col_index:
                val = cell_val(proj_row, col_index[cname], "")
                vnum = to_float(val)
                if val != "" and vnum is not None:
                    sheet_proj = js_fixed(vnum, 2)
            elif market == "player_rush_reception_yds":
                r_val = to_float(cell_val(proj_row, col_index.get("RUSH_YDS Avg", -1), 0), 0.0) or 0.0
                c_val = to_float(cell_val(proj_row, col_index.get("REC_YDS Avg", -1), 0), 0.0) or 0.0
                sheet_proj = js_fixed(r_val + c_val, 2)

        if avg_true_point:
            projection = avg_true_point
        elif sheet_proj and avg_line:
            projection = js_fixed((float(sheet_proj) + float(avg_line)) / 2.0, 2)
        elif sheet_proj:
            projection = sheet_proj
        elif avg_line:
            projection = avg_line
        else:
            projection = true_point

        proj_num = to_float(projection)
        proj_vs_point = js_fixed(proj_num - point_num, 2) if (proj_num is not None and point_num is not None) else ""

        pct_edge = ""
        if proj_num is not None and point_num is not None:
            proj_over_prob = 0.5
            if market_lower.endswith(COUNT_SUFFIXES):
                proj_over_prob = 1.0 - poisson_cdf(math.floor(point_num), proj_num)
            else:
                sd = _market_sd(market_lower)
                if sd > 0:
                    z = (point_num - proj_num) / sd
                    proj_over_prob = min(1.0, max(0.0, 1.0 - norm_cdf(z)))
            bet_prob = proj_over_prob if bet_tag == "Over" else (1.0 - proj_over_prob)
            if point_num == math.floor(point_num):
                bet_prob = (bet_prob + 0.5) / 2.0
            pct_edge = js_fixed(bet_prob * 100.0, 2)

        max_nv_diff = ""
        book_lower = str(f[1]).lower().strip()
        if adj_pct_edge and bet_tag:
            if book_lower in SPECIAL_SPORTSBOOKS:
                if avg_line and point_num is not None and avg_line_num is not None and point_num != avg_line_num:
                    max_nv_diff = js_fixed(float(adj_pct_edge) - 50.0, 2)
                elif bet_tag == "Over" and avg_nvo:
                    max_nv_diff = js_fixed(float(avg_nvo) - 50.0, 2)
                elif bet_tag == "Under" and avg_nvu:
                    max_nv_diff = js_fixed(float(avg_nvu) - 50.0, 2)
            else:
                edge_num = float(adj_pct_edge)
                if bet_tag == "Over" and over_s:
                    max_nv_diff = js_fixed(edge_num - float(over_s), 2)
                elif bet_tag == "Under" and under_s:
                    max_nv_diff = js_fixed(edge_num - float(under_s), 2)

        correlates = ""
        if proj_num is not None and point_num is not None and bet_tag:
            if bet_tag == "Over":
                correlates = "Yes" if proj_num > point_num else "No"
            elif bet_tag == "Under":
                correlates = "Yes" if proj_num < point_num else "No"

        prop_type = "Non-Standard" if (item["underPrice"] == "" or under_p is None) else "Standard"

        final_row = final_player_map.get(norm_player, [])
        player_image = cell_val(final_row, col_index_final.get("Player Image", -1), "") or DEFAULT_PLAYER_IMAGE
        game_start_time = cell_val(final_row, col_index_final.get("Game Start Time", -1), "")
        fav = cell_val(final_row, col_index_final.get("Fav", -1), "")
        spread = cell_val(final_row, col_index_final.get("Spread", -1), "")
        ou = cell_val(final_row, col_index_final.get("O/U", -1), "")

        ud_row = ud_player_map.get(norm_player, [])
        game_short = cell_val(ud_row, col_index_ud.get("Game Short Title", -1), "")
        scheduled_at = cell_val(ud_row, col_index_ud.get("Scheduled At", -1), "")
        match_progress = cell_val(ud_row, col_index_ud.get("Match Progress", -1), "")
        venue_name = cell_val(ud_row, col_index_ud.get("Venue Name", -1), "")
        venue_type = cell_val(ud_row, col_index_ud.get("Venue Type", -1), "")
        broadcasts = cell_val(ud_row, col_index_ud.get("Broadcasts", -1), "")
        formatted_date = _format_scheduled_date(scheduled_at)

        true_pt_avg_line = ""
        over_perc = avg_nvo or avg_over or over_s
        if avg_line_num is not None and over_perc:
            true_pt_avg_line = js_fixed(avg_line_num * (float(over_perc) / 100.0) * 2.0, 4)
        if true_pt_avg_line == "" and over_s and point_num is not None:
            true_pt_avg_line = js_fixed(point_num * (float(over_s) / 100.0) * 2.0, 4)

        logo = logos_map.get(book_lower, "")

        output_data.append(
            f + [
                item["overPrice"], item["underPrice"], over_s, under_s, nvo_s, nvu_s,
                true_point, avg_line, avg_over, avg_under, avg_nvo, avg_nvu, pct_diff,
                max_nv, bet_tag, projection, proj_vs_point, pct_edge, correlates,
                max_nv_diff, adj_pct_edge, prop_type, player_image, game_start_time,
                fav, spread, ou, game_short, scheduled_at, match_progress, venue_name,
                venue_type, broadcasts, max_nv_price, true_price, formatted_date,
                true_pt_avg_line, logo,
            ]
        )

    return [HEADERS] + output_data if output_data else []


def run(store: SheetsStore) -> dict:
    props = store.read_tab(MAIN_SPREADSHEET_ID, "PLAYER PROPS", label="NBA CHEAT SHEET AND PROPS")
    proj = store.read_tab(MAIN_SPREADSHEET_ID, "PROJECTIONS", label="NBA CHEAT SHEET AND PROPS")
    final_proj = store.read_tab(MAIN_SPREADSHEET_ID, "Final Projections", label="NBA CHEAT SHEET AND PROPS")
    ud = store.read_tab(MAIN_SPREADSHEET_ID, "UD FILTER", label="NBA CHEAT SHEET AND PROPS")
    logos = store.read_tab(MAIN_SPREADSHEET_ID, "SPORTSBOOK LOGOS", label="NBA CHEAT SHEET AND PROPS")
    if not props:
        raise StepSkipped("'PLAYER PROPS' is empty or missing")
    grid = transform(props, proj, final_proj, ud, logos)
    if len(grid) <= 1:
        raise StepSkipped("COMBO DATA transform produced 0 rows; keeping previous tab")
    from .game_odds import apply_to_combo, load_current_game_lines
    grid = apply_to_combo(grid, load_current_game_lines(store), final_proj, proj, _norm_player)
    tab = store.write_test_tab(MAIN_SPREADSHEET_ID, LIVE_TAB, grid, label="NBA CHEAT SHEET AND PROPS")
    return {"tab": tab, "rows": len(grid) - 1}
