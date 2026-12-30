"""Step 8: Port of createCheatSheet -> CHEAT SHEET TEST.

Reads Combined, COMBO DATA, DRAFTTABLE, and FINAL PROJECTIONS from
NBA CHEAT SHEET AND PROPS and writes the 39-column cheat sheet to
'CHEAT SHEET TEST'.
"""
import math
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import unicodedata
from typing import Any

from .sheets_helper import (
    MAIN_SPREADSHEET_ID,
    SheetsStore,
    StepSkipped,
    cell_str,
    cell_val,
    js_fixed,
    to_float,
)

LIVE_TAB = "CHEAT SHEET"

HEADERS = [
    "Player Name", "Position", "Team", "Slate Type", "Date", "Role", "Salary", "Draftable ID",
    "Projected FP", "Combined FP", "Value", "Implied FP",
    "Points", "Rebounds", "Assists", "Threes", "Blocks", "Steals", "Turnovers",
    "PointsReboundsAssists", "PointsRebounds", "PointsAssists", "ReboundsAssists",
    "FreeThrowsAttempts", "FreeThrowsMade", "FieldGoals", "AssistsQ1", "ReboundsQ1",
    "PointsQ1", "BlocksSteals", "Fantasy Score", "Headshot URL", "Game Start Time",
    "Match Title (Underdog)", "Game Short Title (Underdog)", "Venue Name (Underdog)",
    "Venue Type (Underdog)", "Broadcasts (Underdog)", "Game Start Time (DRAFTTABLE)",
]

STAT_TYPE_MAPPING = {
    "player_points": "Points",
    "player_points_q1": "PointsQ1",
    "player_rebounds": "Rebounds",
    "player_rebounds_q1": "ReboundsQ1",
    "player_assists": "Assists",
    "player_assists_q1": "AssistsQ1",
    "player_threes": "Threes",
    "player_blocks": "Blocks",
    "player_steals": "Steals",
    "player_blocks_steals": "BlocksSteals",
    "player_turnovers": "Turnovers",
    "player_points_rebounds_assists": "PointsReboundsAssists",
    "player_points_rebounds": "PointsRebounds",
    "player_points_assists": "PointsAssists",
    "player_rebounds_assists": "ReboundsAssists",
    "player_field_goals": "FieldGoals",
    "player_frees_made": "FreeThrowsMade",
    "player_frees_attempts": "FreeThrowsAttempts",
    "fantasy points": "Fantasy Score",
    "fantasy score": "Fantasy Score",
}

NAME_MAPPING = {
    "ronald holland ii": "ron holland",
    "rj barrett": "rj barrett",
    "r j barrett": "rj barrett",
}

RELEVANT_STATS = [
    "Points", "Rebounds", "Assists", "Threes", "Blocks", "Steals", "Turnovers",
    "PointsReboundsAssists", "PointsRebounds", "PointsAssists", "ReboundsAssists",
    "FreeThrowsAttempts", "FreeThrowsMade", "FieldGoals", "AssistsQ1", "ReboundsQ1",
    "PointsQ1", "BlocksSteals", "Fantasy Score",
]

COMBO_LIST = [
    ("PointsRebounds", ["Points", "Rebounds"]),
    ("PointsAssists", ["Points", "Assists"]),
    ("ReboundsAssists", ["Rebounds", "Assists"]),
    ("BlocksSteals", ["Blocks", "Steals"]),
    ("PointsReboundsAssists", ["Points", "Rebounds", "Assists"]),
]


def get_player_key(player_name: Any) -> str:
    if not player_name or not isinstance(player_name, str) or not player_name.strip():
        return ""
    s = re.sub(r"\s*\([A-Z]{3}\)$", "", player_name, flags=re.IGNORECASE).strip()
    norm = unicodedata.normalize("NFD", s.lower())
    norm = "".join(ch for ch in norm if unicodedata.category(ch) != "Mn")
    norm = norm.replace("\u2019", "'").replace("-", " ").replace(".", "")
    norm = re.sub(r"[^a-z' ]", "", norm).strip()
    words = [w for w in norm.split() if w]
    if len(words) > 1 and len(words[0]) == 1 and len(words[1]) == 1:
        words[0] += words[1]
        del words[1]
        norm = " ".join(words)
    norm = re.sub(r"\s+(jr|sr|ii|iii|iv|v|vi|vii|viii|ix|x)$", "", norm).strip()
    return norm


def poisson_cdf(lam: float, k: int) -> float:
    if lam <= 0:
        return 1.0
    total = 1.0
    term = 1.0
    for i in range(1, k + 1):
        term *= lam / i
        total += term
    return math.exp(-lam) * total


def _calc_probs(idx: int, cur_num: int, cur_prob: float, results: list[float], keys: list[str], p: dict[str, float]):
    if idx == len(keys):
        results[cur_num] += cur_prob
        return
    ps = p[keys[idx]]
    _calc_probs(idx + 1, cur_num + 1, cur_prob * ps, results, keys, p)
    _calc_probs(idx + 1, cur_num, cur_prob * (1.0 - ps), results, keys, p)


def _idx(headers: list[Any], name: str) -> int:
    try:
        return headers.index(name)
    except ValueError:
        return -1


def _display_date(psr_date: Any) -> Any:
    """Match Apps Script Date.toString() for a DraftKings date from Google Sheets."""
    if not re.fullmatch(r"\d+(?:\.\d+)?", str(psr_date)):
        return psr_date
    serial = float(psr_date)
    if not 30000 < serial < 100000:
        return psr_date
    dt = (datetime(1899, 12, 30) + timedelta(days=serial)).replace(tzinfo=ZoneInfo("America/Chicago"))
    zone = "Central Daylight Time" if dt.dst() else "Central Standard Time"
    return dt.strftime("%a %b %d %Y %H:%M:%S GMT%z") + f" ({zone})"


def transform(
    combined_rows: list[list[Any]],
    combo_rows: list[list[Any]],
    drafttable_rows: list[list[Any]],
    final_proj_rows: list[list[Any]],
) -> list[list[Any]]:
    if not combined_rows or not combo_rows or not drafttable_rows or not final_proj_rows:
        return []

    comb_h = combined_rows[0]
    c_pname = _idx(comb_h, "Player Name")
    c_stat = _idx(comb_h, "Stat Type")
    c_date = _idx(comb_h, "Combined Date")
    if c_pname < 0 or c_stat < 0 or c_date < 0:
        return []
    c_pp_start = _idx(comb_h, "PrizePicks Start Time")
    c_ud_start = _idx(comb_h, "Underdog Scheduled At")
    c_mt = _idx(comb_h, "Match Title (Underdog)")
    c_gst = _idx(comb_h, "Game Short Title (Underdog)")
    c_vn = _idx(comb_h, "Venue Name (Underdog)")
    c_vt = _idx(comb_h, "Venue Type (Underdog)")
    c_bc = _idx(comb_h, "Broadcasts (Underdog)")

    cd_h = combo_rows[0]
    cd_pname = _idx(cd_h, "description")
    cd_stat = _idx(cd_h, "market")
    cd_proj = _idx(cd_h, "True Point Average Line")
    cd_date = _idx(cd_h, "Date")
    if cd_pname < 0 or cd_stat < 0 or cd_proj < 0 or cd_date < 0:
        return []
    cd_sched = _idx(cd_h, "Scheduled At")
    cd_gst = _idx(cd_h, "Game Short Title")
    cd_vn = _idx(cd_h, "Venue Name")
    cd_vt = _idx(cd_h, "Venue Type")
    cd_bc = _idx(cd_h, "Broadcasts")

    pd_h = drafttable_rows[0]
    pd_pname = _idx(pd_h, "Player Name")
    pd_pos = _idx(pd_h, "Position")
    pd_team = _idx(pd_h, "Team")
    pd_sal = _idx(pd_h, "Salary")
    pd_did = _idx(pd_h, "Draftable ID")
    pd_img = _idx(pd_h, "Player Image")
    pd_slate = _idx(pd_h, "Slate Type")
    pd_role = _idx(pd_h, "Slate Header")
    pd_date = _idx(pd_h, "Date")
    pd_gst = _idx(pd_h, "Game Start Time")
    pd_status = _idx(pd_h, "Status")
    if pd_pname < 0 or pd_slate < 0 or pd_role < 0 or pd_date < 0:
        return []

    fp_h = final_proj_rows[0]
    fp_pname = _idx(fp_h, "Player")
    fp_pos = _idx(fp_h, "Position")
    fp_team = _idx(fp_h, "Team")
    fp_dk = _idx(fp_h, "DraftKings")
    if fp_pname < 0 or fp_pos < 0 or fp_team < 0 or fp_dk < 0:
        return []

    player_proj_map: dict[str, float] = {}
    dst_proj_map: dict[str, float] = {}
    for row in final_proj_rows[1:]:
        pl = cell_str(row, fp_pname)
        pos = cell_str(row, fp_pos)
        team = cell_str(row, fp_team)
        dk = to_float(cell_val(row, fp_dk, 0), 0.0) or 0.0
        if pos in ("DST", "DEF"):
            if team:
                dst_proj_map[team.upper()] = dk
        else:
            key = get_player_key(pl)
            if key:
                player_proj_map[key] = dk

    player_game_info: dict[str, dict[str, dict[str, Any]]] = {}
    team_to_match_title: dict[str, dict[str, str]] = {}

    def _merge_game_info(pk: str, gdate: str, info: dict[str, Any]):
        by_date = player_game_info.setdefault(pk, {})
        if gdate not in by_date:
            by_date[gdate] = dict(info)
        else:
            for k, v in info.items():
                if not by_date[gdate].get(k) and v:
                    by_date[gdate][k] = v
        mt = str(info.get("matchTitle") or "").strip()
        if mt and mt.lower() != "n/a":
            parts = mt.split(" @ ")
            if len(parts) == 2:
                dmap = team_to_match_title.setdefault(gdate, {})
                dmap[parts[0].strip().upper()] = mt
                dmap[parts[1].strip().upper()] = mt

    for row in combined_rows[1:]:
        pk = get_player_key(cell_str(row, c_pname))
        if not pk:
            continue
        gdate = cell_str(row, c_date).strip()
        gst = cell_val(row, c_ud_start, "") or cell_val(row, c_pp_start, "")
        _merge_game_info(pk, gdate, {
            "gameStartTime": gst,
            "matchTitle": cell_val(row, c_mt, "") if c_mt >= 0 else "",
            "gameShortTitle": cell_val(row, c_gst, "") if c_gst >= 0 else "",
            "venueName": cell_val(row, c_vn, "") if c_vn >= 0 else "",
            "venueType": cell_val(row, c_vt, "") if c_vt >= 0 else "",
            "broadcasts": cell_val(row, c_bc, "") if c_bc >= 0 else "",
        })

    player_prop_lists: dict[str, dict[str, dict[str, list[float]]]] = {}
    for row in combo_rows[1:]:
        desc = cell_str(row, cd_pname)
        pl = desc.split(" - ")[0].strip() if " - " in desc else desc.strip()
        pk = get_player_key(pl)
        if not pk:
            continue
        st_raw = cell_str(row, cd_stat)
        if not st_raw:
            continue
        st_lower = re.sub(r"\s+", "", st_raw.lower())
        std_stat = STAT_TYPE_MAPPING.get(st_lower, st_raw)
        proj_v = to_float(cell_val(row, cd_proj, ""))
        if proj_v is None:
            continue
        gdate = cell_str(row, cd_date).strip()
        player_prop_lists.setdefault(pk, {}).setdefault(gdate, {}).setdefault(std_stat, []).append(proj_v)

        gshort = cell_val(row, cd_gst, "") if cd_gst >= 0 else ""
        _merge_game_info(pk, gdate, {
            "gameStartTime": cell_val(row, cd_sched, "") if cd_sched >= 0 else "",
            "matchTitle": gshort,
            "gameShortTitle": gshort,
            "venueName": cell_val(row, cd_vn, "") if cd_vn >= 0 else "",
            "venueType": cell_val(row, cd_vt, "") if cd_vt >= 0 else "",
            "broadcasts": cell_val(row, cd_bc, "") if cd_bc >= 0 else "",
        })

    player_prop_stats: dict[str, dict[str, dict[str, float]]] = {}
    for pk, by_date in player_prop_lists.items():
        player_prop_stats[pk] = {}
        for dt, st_map in by_date.items():
            player_prop_stats[pk][dt] = {st: sum(vs) / len(vs) for st, vs in st_map.items() if vs}

    # Group DRAFTTABLE rows for main-slate deduplication
    player_groups: dict[str, list[dict[str, Any]]] = {}
    for row in drafttable_rows[1:]:
        pl = cell_str(row, pd_pname)
        pk = get_player_key(pl)
        if not pk:
            continue
        salary = to_float(cell_val(row, pd_sal, ""))
        did = cell_val(row, pd_did, "")
        slate_type = cell_str(row, pd_slate)
        role = cell_str(row, pd_role)
        date = cell_str(row, pd_date).strip()
        if slate_type and salary is not None and salary > 0 and did != "":
            psr = {
                "playerKey": pk,
                "originalName": pl,
                "position": cell_str(row, pd_pos),
                "team": cell_str(row, pd_team),
                "playerImage": cell_val(row, pd_img, ""),
                "slateType": slate_type,
                "date": date,
                "role": role,
                "salary": salary,
                "draftableId": did,
                "pdGameStartTime": cell_val(row, pd_gst, "") if pd_gst >= 0 else "",
                "status": cell_str(row, pd_status) if pd_status >= 0 else "",
            }
            gkey = f"{pk}|{date}|{slate_type}|{role}"
            player_groups.setdefault(gkey, []).append(psr)

    player_slate_roles: list[dict[str, Any]] = []
    for group in player_groups.values():
        if len(group) > 1 and "main" in group[0]["slateType"].lower():
            group.sort(key=lambda x: int(to_float(x["draftableId"], 0) or 0))
            player_slate_roles.append(group[0])
        else:
            player_slate_roles.extend(group)

    data_rows: list[list[Any]] = []
    for psr in player_slate_roles:
        pk = psr["playerKey"]
        stats_key = pk
        if stats_key not in player_prop_stats and pk in NAME_MAPPING:
            stats_key = NAME_MAPPING[pk]
        ginfo = (player_game_info.get(pk) or {}).get(psr["date"]) or {
            "gameStartTime": "", "matchTitle": "", "gameShortTitle": "",
            "venueName": "", "venueType": "", "broadcasts": "",
        }
        # Use a working copy for this slate. Apps Script shares the player's stats
        # across slates: the first processed row displays only direct values, and
        # later rows for the same player and date also display inferred values.
        stored_stats = (player_prop_stats.get(stats_key) or {}).get(psr["date"])
        stats = dict(stored_stats or {})

        raw_stat_cols = [stats.get(s, "") or "" for s in RELEVANT_STATS]

        proj = player_proj_map.get(pk) or (player_proj_map.get(NAME_MAPPING[pk], 0.0) if pk in NAME_MAPPING else 0.0)
        if psr["position"] in ("DST", "DEF"):
            fantasy_pts = dst_proj_map.get(psr["team"].upper(), 0.0)
        elif stats:
            if stats.get("Fantasy Score"):
                fantasy_pts = stats["Fantasy Score"]
            else:
                changed = True
                iters = 5
                while changed and iters > 0:
                    changed = False
                    for combo_name, comps in COMBO_LIST:
                        if stats.get(combo_name):
                            sum_proj = stats[combo_name]
                            known_sum = sum(stats[c] for c in comps if c in stats)
                            missing = [c for c in comps if c not in stats]
                            if len(missing) == 1:
                                inferred = sum_proj - known_sum
                                if inferred >= 0:
                                    stats[missing[0]] = inferred
                                    changed = True
                    iters -= 1

                p_pts = stats.get("Points", 0.0)
                p_3s = stats.get("Threes", 0.0)
                p_reb = stats.get("Rebounds", 0.0)
                p_ast = stats.get("Assists", 0.0)
                p_blk = stats.get("Blocks", 0.0)
                p_stl = stats.get("Steals", 0.0)
                p_to = stats.get("Turnovers", 0.0)
                base_fp = (
                    p_pts * 1.0 + p_3s * 0.5 + p_reb * 1.25 + p_ast * 1.5
                    + p_stl * 2.0 + p_blk * 2.0 - p_to * 0.5
                )
                lambdas = {"Points": p_pts, "Rebounds": p_reb, "Assists": p_ast, "Blocks": p_blk, "Steals": p_stl}
                p_ge10 = {cat: (1.0 - poisson_cdf(lam, 9)) if lam > 0 else 0.0 for cat, lam in lambdas.items()}
                cat_keys = list(p_ge10.keys())
                res_probs = [0.0] * (len(cat_keys) + 1)
                _calc_probs(0, 0, 1.0, res_probs, cat_keys, p_ge10)
                prob_ge2 = sum(res_probs[2:])
                prob_ge3 = sum(res_probs[3:])
                fantasy_pts = base_fp + 1.5 * prob_ge2 + 3.0 * prob_ge3
        else:
            fantasy_pts = proj

        if math.isnan(fantasy_pts) or fantasy_pts < 0:
            fantasy_pts = 0.0
        if psr["position"] != "DST" and psr["status"] in ("OUT", "D"):
            fantasy_pts = 0.0

        if stored_stats is not None:
            stored_stats.update(stats)

        implied_fp = psr["salary"] / 1000.0 * 3.0
        if fantasy_pts > 0:
            n_stats = sum(1 for s in RELEVANT_STATS if s in stats)
            weight = 0.8 + 0.2 * (n_stats / len(RELEVANT_STATS))
            fp_combined = weight * fantasy_pts + (1.0 - weight) * implied_fp
        else:
            fp_combined = 0.0

        value = fantasy_pts / (psr["salary"] / 1000.0) if fantasy_pts > 0 else 0.0

        display_role = psr["role"]
        if "showdown" in psr["slateType"].lower():
            use_mt = str(ginfo.get("matchTitle") or "").strip()
            if not use_mt or use_mt.lower() == "n/a":
                use_mt = (team_to_match_title.get(psr["date"]) or {}).get(psr["team"].upper(), "")
            if use_mt:
                display_role = psr["role"].replace("( @ )", f"({use_mt})")

        data_rows.append([
            psr["originalName"],
            psr["position"],
            psr["team"],
            psr["slateType"],
            _display_date(psr["date"]),
            f"{psr['slateType']} {display_role}",
            js_fixed(psr["salary"], 0),
            psr["draftableId"],
            js_fixed(fantasy_pts, 2),
            js_fixed(fp_combined, 2),
            js_fixed(value, 2),
            js_fixed(implied_fp, 2),
            *raw_stat_cols,
            psr["playerImage"],
            ginfo.get("gameStartTime") or "",
            ginfo.get("matchTitle") or "",
            ginfo.get("gameShortTitle") or "",
            ginfo.get("venueName") or "",
            ginfo.get("venueType") or "",
            ginfo.get("broadcasts") or "",
            psr["pdGameStartTime"],
        ])

    data_rows.sort(key=lambda r: -(to_float(r[9], 0.0) or 0.0))
    return [HEADERS] + data_rows if data_rows else []


def run(store: SheetsStore) -> dict:
    combined = store.read_tab(MAIN_SPREADSHEET_ID, "Combined", label="NBA CHEAT SHEET AND PROPS")
    combo = store.read_tab(MAIN_SPREADSHEET_ID, "COMBO DATA", label="NBA CHEAT SHEET AND PROPS")
    dt = store.read_tab(MAIN_SPREADSHEET_ID, "DRAFTTABLE", label="NBA CHEAT SHEET AND PROPS")
    fp = store.read_tab(MAIN_SPREADSHEET_ID, "FINAL PROJECTIONS", label="NBA CHEAT SHEET AND PROPS")
    if not combined or not combo or not dt or not fp:
        raise StepSkipped("One or more required tabs (Combined, COMBO DATA, DRAFTTABLE, FINAL PROJECTIONS) are missing/empty")
    grid = transform(combined, combo, dt, fp)
    if len(grid) <= 1:
        raise StepSkipped("CHEAT SHEET produced 0 rows; keeping previous tab")
    tab = store.write_test_tab(MAIN_SPREADSHEET_ID, LIVE_TAB, grid, label="NBA CHEAT SHEET AND PROPS")
    return {"tab": tab, "rows": len(grid) - 1}
