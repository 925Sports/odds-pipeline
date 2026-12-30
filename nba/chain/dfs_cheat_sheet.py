"""Step 10: Port of combineSheetsSafely + updateDFSCheatWithPPFantasy -> NBA DFS CHEAT SHEET TEST.

Runs both scripts together in memory so 'NBA DFS CHEAT SHEET TEST' always
contains the full combined + enriched layout (matching the live pipeline where
combineSheetsSafely immediately calls updateDFSCheatWithPPFantasy).

External workbooks required (Viewer):
- 1wJQkHC1Vvqlrq65lklvpA47-pBFgKawu5bCy7yFwWFI (AVERAGES, OPP+/- gid 1101594081)
- 1Ygy5kBGv4m6cO3VXPKO-ATB02IeA6vqUp8PaGnWNmqA (DvP gid 1925314800)
- 10D5kVNKJ0bX-TcANMvkPlV1A5tRR6NBpPs-mlX88KWQ (NBA FANTASY SCORE gid 1641579501)
"""
import re
import unicodedata
from typing import Any

from .sheets_helper import (
    DVP_SPREADSHEET_ID,
    FANTASY_SPREADSHEET_ID,
    GID_DVP,
    GID_FANTASY_SCORE,
    GID_INJURIES,
    GID_OPP_PLUS_MINUS,
    GID_UD_FILTER,
    MAIN_SPREADSHEET_ID,
    PP_SPREADSHEET_ID,
    SheetsStore,
    StepSkipped,
    cell_str,
    cell_val,
    to_float,
)

LIVE_TAB = "NBA DFS CHEAT SHEET"

COLUMNS_TO_ADD = [
    "EST. Return Date",
    "Injury Status",
    "Comment",
    "Starter",
    "Opp",
    "PrizePicks",
    "MIN Avg",
    "DvP Projection",
    "DVP Rank",
    "Opp +/-",
    "Average Projected",
    "DVP Adjusted",
    "Total Projection",
    "Underdog Line",
    "NBA Fantasy Score",
]

NAME_MAP = {
    "nic claxton": "nicolas claxton",
    "bub carrington": "carlton carrington",
    "mo bamba": "mohamed bamba",
}


def _clean_join_name(name: Any) -> str:
    s = str(name or "").lower()
    s = re.sub(r"[^a-z ]", "", s).replace("\x60", "'").strip()
    return s


def normalize_name(name: Any) -> str:
    if not name:
        return ""
    s = str(name).lower().strip()
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.replace(".", "").replace("\x60", "").replace("'", "")
    s = re.sub(r"\s+(jr|sr|ii|iii|iv)(.?)$", "", s)
    s = re.sub(r"\s*\([^)]*\)", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return NAME_MAP.get(s, s)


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


def combine_sheets_safely(
    cheat_data: list[list[Any]],
    final_data: list[list[Any]],
) -> list[list[Any]]:
    cheat_has = len(cheat_data) >= 2 and any(c != "" and c is not None for c in cheat_data[1])
    final_has = len(final_data) >= 2 and any(c != "" and c is not None for c in final_data[1])
    if not cheat_has or not final_has:
        return []

    final_headers = list(final_data[0])
    final_map: dict[str, list[Any]] = {}
    for row in final_data[1:]:
        key = f"{_clean_join_name(cell_val(row, 0, ''))}|{cell_str(row, 2).upper().strip()}"
        final_map[key] = row

    cheat_headers = list(cheat_data[0])
    added_headers = [h for h in final_headers if h not in cheat_headers]
    added_indices = [final_headers.index(h) for h in added_headers]
    new_headers = cheat_headers + added_headers

    out: list[list[Any]] = [new_headers]
    blank_final = [""] * len(final_headers)
    for c_row in cheat_data[1:]:
        key = f"{_clean_join_name(cell_val(c_row, 0, ''))}|{cell_str(c_row, 2).upper().strip()}"
        f_row = final_map.get(key, blank_final)
        added_vals = [cell_val(f_row, idx, "") for idx in added_indices]
        base = list(c_row)
        base.extend([""] * (len(cheat_headers) - len(base)))
        out.append(base + added_vals)
    return out


def enrich_with_pp_fantasy(
    dfs_data: list[list[Any]],
    injuries_data: list[list[Any]],
    lineups_data: list[list[Any]],
    final_proj_data: list[list[Any]],
    ud_data: list[list[Any]],
    average_data: list[list[Any]],
    opp_data: list[list[Any]],
    dvp_data: list[list[Any]],
    fantasy_data: list[list[Any]],
) -> list[list[Any]]:
    if len(dfs_data) < 2:
        return []

    dfs_headers = list(dfs_data[0])
    dfs_player_idx = _idx(dfs_headers, "Player Name")
    dfs_team_idx = _idx(dfs_headers, "Team")
    dfs_pos_idx = _idx(dfs_headers, "Position")
    first_opp_idx = _idx(dfs_headers, "Opp")
    if dfs_player_idx < 0 or dfs_team_idx < 0 or dfs_pos_idx < 0 or first_opp_idx < 0:
        return []

    inj_h = injuries_data[0] if injuries_data else []
    inj_map: dict[str, dict[str, Any]] = {}
    i_name, i_est, i_stat, i_com = _idx(inj_h, "Name"), _idx(inj_h, "EST. Return Date"), _idx(inj_h, "Status"), _idx(inj_h, "Comment")
    for row in injuries_data[1:]:
        pl = normalize_name(cell_val(row, i_name, ""))
        if pl:
            inj_map[pl] = {
                "estReturn": cell_val(row, i_est, ""),
                "status": cell_val(row, i_stat, ""),
                "comment": cell_val(row, i_com, ""),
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
        if pl:
            fp_map[pl] = {
                "opp": cell_val(row, fp_opp, ""),
                "prizepicks": cell_val(row, fp_pp, ""),
                "minAvg": cell_val(row, fp_min, ""),
            }

    avg_h = average_data[0] if average_data else []
    avg_p, avg_mp, avg_pos = _idx(avg_h, "Player"), _idx(avg_h, "MP"), _idx(avg_h, "Pos")
    avg_fs_idx = _idx(avg_h, "Fantasy Score")
    avg_map: dict[str, list[Any]] = {}
    for row in average_data[1:]:
        pl = normalize_name(cell_val(row, avg_p, ""))
        if pl:
            avg_map[pl] = row

    dvp_h = dvp_data[0] if dvp_data else []
    dvp_ftps_idx = _idx(dvp_h, "FTPS")
    dvp_rank_idx = _idx(dvp_h, "FTPS DVP RANK")
    dvp_map: dict[str, list[Any]] = {}
    for row in dvp_data[1:]:
        dk = cell_str(row, 1).upper().strip()
        if dk:
            dvp_map[dk] = row

    opp_h = opp_data[0] if opp_data else []
    opp_fs_idx = _idx(opp_h, "FANTASY SCORE")
    opp_map: dict[str, list[Any]] = {}
    for row in opp_data[1:]:
        pos = cell_str(row, 0).strip().upper()
        team = cell_str(row, 1).strip().upper()
        if pos and team:
            opp_map[f"{pos}*{team}"] = row

    fantasy_sums: dict[str, float] = {}
    fantasy_cnts: dict[str, int] = {}
    for row in fantasy_data[1:]:
        pl = normalize_name(cell_val(row, 0, ""))
        sc = to_float(cell_val(row, 1, ""))
        if pl and sc is not None:
            fantasy_sums[pl] = fantasy_sums.get(pl, 0.0) + sc
            fantasy_cnts[pl] = fantasy_cnts.get(pl, 0) + 1
    fantasy_map = {k: fantasy_sums[k] / fantasy_cnts[k] for k in fantasy_sums}

    ud_h = ud_data[0] if ud_data else []
    ud_p, ud_st, ud_v = _idx(ud_h, "Player Name"), _idx(ud_h, "Stat Description"), _idx(ud_h, "Stat Value")
    ud_map: dict[str, float] = {}
    for row in ud_data[1:]:
        pl = normalize_name(cell_val(row, ud_p, ""))
        st = re.sub(r"\s+", "", cell_str(row, ud_st).lower().strip())
        if pl and st:
            ud_map[f"{pl}|{st}"] = to_float(cell_val(row, ud_v, 0), 0.0) or 0.0

    new_headers = dfs_headers + COLUMNS_TO_ADD
    added_opp_idx = COLUMNS_TO_ADD.index("Opp")
    out: list[list[Any]] = [new_headers]

    for row in dfs_data[1:]:
        d_name = normalize_name(cell_val(row, dfs_player_idx, ""))
        d_pos = cell_str(row, dfs_pos_idx).replace("-", "").strip().upper()

        inj = inj_map.get(d_name) or {"estReturn": "", "status": "", "comment": ""}
        starter = "Yes" if d_name in starters_set else ""
        fp = fp_map.get(d_name) or {"opp": "", "prizepicks": "", "minAvg": ""}
        opp = fp["opp"] or cell_val(row, first_opp_idx, "")
        prizepicks = fp["prizepicks"]
        min_avg = to_float(fp["minAvg"], 0.0) or 0.0
        opp_clean = re.sub(r"^[@vs]\s*", "", str(opp or ""), flags=re.IGNORECASE).strip().upper()

        avg_row = avg_map.get(d_name)
        sub_pos = cell_str(avg_row, avg_pos).strip().replace("-", "").upper() if avg_row else d_pos
        sub_mp = (to_float(cell_val(avg_row, avg_mp, 0), 0.0) or 0.0) if avg_row else 0.0

        dvp_proj = 0.0
        dvp_rank: Any = ""
        if opp_clean and min_avg > 0:
            dkeys = get_dvp_keys(sub_pos, opp_clean)
            total, rank_total, cnt = 0.0, 0.0, 0
            for dk in dkeys:
                drow = dvp_map.get(dk)
                if drow:
                    total += (to_float(cell_val(drow, dvp_ftps_idx, 0), 0.0) or 0.0) if dvp_ftps_idx >= 0 else 0.0
                    rank_total += (to_float(cell_val(drow, dvp_rank_idx, 0), 0.0) or 0.0) if dvp_rank_idx >= 0 else 0.0
                    cnt += 1
            if cnt > 0:
                dvp_proj = (total / cnt / 48.0) * min_avg
                dvp_rank = rank_total / cnt

        dvp_pm = 0.0
        if opp_clean:
            orow = opp_map.get(f"{sub_pos}*{opp_clean}")
            if orow and opp_fs_idx >= 0:
                dvp_pm = to_float(cell_val(orow, opp_fs_idx, 0), 0.0) or 0.0

        avg_proj = 0.0
        if avg_row and sub_mp > 0 and avg_fs_idx >= 0:
            avg_sum = to_float(cell_val(avg_row, avg_fs_idx, 0), 0.0) or 0.0
            avg_proj = (avg_sum / sub_mp) * min_avg

        dvp_adj = avg_proj + dvp_pm
        nba_fs = fantasy_map.get(d_name, 0.0)
        valid_projs = [v for v in (avg_proj, dvp_adj, nba_fs) if v > 0]
        total_proj: Any = (sum(valid_projs) / len(valid_projs)) if valid_projs else ""
        ud_line = ud_map.get(f"{d_name}|fantasypoints", 0.0)

        pp_vals = [
            inj["estReturn"], inj["status"], inj["comment"], starter, opp,
            prizepicks, min_avg, dvp_proj, dvp_rank, dvp_pm, avg_proj,
            dvp_adj, total_proj, ud_line, nba_fs,
        ]
        if pp_vals[added_opp_idx] == "":
            pp_vals[added_opp_idx] = cell_val(row, first_opp_idx, "")
        base = list(row)
        base.extend([""] * (len(dfs_headers) - len(base)))
        out.append(base + pp_vals)
    return out


def run(store: SheetsStore) -> dict:
    cheat = store.read_tab(MAIN_SPREADSHEET_ID, "CHEAT SHEET", label="NBA CHEAT SHEET AND PROPS")
    final_proj = store.read_tab(MAIN_SPREADSHEET_ID, "FINAL PROJECTIONS", label="NBA CHEAT SHEET AND PROPS")
    base_grid = combine_sheets_safely(cheat, final_proj)
    if len(base_grid) < 2:
        raise StepSkipped("CHEAT SHEET or FINAL PROJECTIONS lacks data; skipping NBA DFS CHEAT SHEET")

    injuries = store.read_tab_by_gid(MAIN_SPREADSHEET_ID, GID_INJURIES, fallback_title="INJURIES", label="NBA CHEAT SHEET AND PROPS")
    ud = store.read_tab_by_gid(MAIN_SPREADSHEET_ID, GID_UD_FILTER, fallback_title="UD FILTER", label="NBA CHEAT SHEET AND PROPS")
    lineups = store.read_tab(MAIN_SPREADSHEET_ID, "STARTING LINEUPS PROJECTION", label="NBA CHEAT SHEET AND PROPS")

    averages = store.read_tab(PP_SPREADSHEET_ID, "AVERAGES", label="PRIZEPICKS NBA CHEAT SHEET WITH PROPS")
    opp = store.read_tab_by_gid(PP_SPREADSHEET_ID, GID_OPP_PLUS_MINUS, fallback_title="OPP+/-", label="PRIZEPICKS NBA CHEAT SHEET WITH PROPS")
    dvp = store.read_tab_by_gid(DVP_SPREADSHEET_ID, GID_DVP, fallback_title="DVP", label="DvP source")
    fantasy = store.read_tab_by_gid(FANTASY_SPREADSHEET_ID, GID_FANTASY_SCORE, fallback_title="NBA FANTASY SCORE", label="NBA FANTASY SCORE")

    if not injuries or not lineups or not ud or not averages or not opp or not dvp or not fantasy:
        raise StepSkipped("One or more required source tabs for updateDFSCheatWithPPFantasy are missing/empty")

    grid = enrich_with_pp_fantasy(base_grid, injuries, lineups, final_proj, ud, averages, opp, dvp, fantasy)
    if len(grid) < 2:
        raise StepSkipped("NBA DFS CHEAT SHEET enrichment produced 0 rows; keeping previous tab")
    from .game_odds import apply_to_dfs, export_if_configured, load_current_game_lines
    current = load_current_game_lines(store)
    export_if_configured(current)
    grid = apply_to_dfs(grid, current)
    tab = store.write_test_tab(MAIN_SPREADSHEET_ID, LIVE_TAB, grid, label="NBA CHEAT SHEET AND PROPS")
    return {"tab": tab, "rows": len(grid) - 1}
