#!/usr/bin/env python3
"""Read-only comparison of each NBA chain TEST tab with its live tab.

Prints a Markdown report to the job log and appends it to GITHUB_STEP_SUMMARY.
This module has no spreadsheet write operations.
"""
import json
import math
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

# step, tab, workbook ("main" or "pp"), matching key columns
TABS = [
    ("drafttable", "DRAFTTABLE", "main", ("Draftable ID",)),
    ("combine_props", "Combined", "main", ("Player Name", "Stat Type", "Combined Date")),
    ("ud_filter", "UD FILTER", "main", ("Player Name", "Stat Description")),
    ("prizepicks", "Prizepicks", "main", ("Data ID",)),
    ("projections", "PROJECTIONS", "main", ("Player",)),
    ("combo_data", "COMBO DATA", "main", ("bookmaker", "market", "description", "point")),
    ("final_projections", "FINAL PROJECTIONS", "main", ("Player",)),
    ("cheat_sheet", "CHEAT SHEET", "main", ("Draftable ID",)),
    ("lineups", "STARTING LINEUPS PROJECTION", "main", ("Team", "Player")),
    ("dfs_cheat_sheet", "NBA DFS CHEAT SHEET", "main", ("Draftable ID",)),
    ("pp_combo", "PP+CD", "pp", ("Data ID",)),
]

CT = ZoneInfo("America/Chicago")
READONLY_SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
DATE_HEADERS = {
    "date", "combined date", "prizepicks date", "underdog date", "match date",
    "est. return date", "game start time", "game start time (drafttable)",
}
TIME_HEADERS = {"start time (cst)", "prizepicks start time", "underdog start time"}
EPOCH = datetime(1899, 12, 30)


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or (
        isinstance(v, float) and math.isnan(v)
    )


def _number(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(float(v)) else None
    if isinstance(v, str):
        s = v.strip()
        if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", s):
            try:
                n = float(s)
                return n if math.isfinite(n) else None
            except ValueError:
                return None
    return None


_date_cache: dict[tuple[str, str], Any] = {}


def canonical(v: Any, header: str = "") -> Any:
    """Normalize equivalent numbers, dates, and times for comparison."""
    if _blank(v):
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    h = header.lower()
    if h in DATE_HEADERS or h in TIME_HEADERS:
        cache_key = ("time" if h in TIME_HEADERS else "date", repr(v))
        if cache_key not in _date_cache:
            _date_cache[cache_key] = _canonical_date(v, h in TIME_HEADERS)
        return _date_cache[cache_key]
    return _plain(v)


def _plain(v: Any) -> Any:
    n = _number(v)
    if n is not None:
        return n
    s = str(v).strip()
    if s.lower() in ("true", "false"):
        return s.lower()
    return s


def _canonical_date(v: Any, is_time: bool) -> Any:
    n = _number(v)
    if n is not None:
        if (is_time and 0 <= n < 1) or (not is_time and 0 <= n < 100000):
            return ("time" if is_time else "date", round(n * 86400))
        return n
    s = str(v).strip()
    try:
        if is_time:
            for fmt in ("%I:%M %p", "%I:%M:%S %p", "%H:%M", "%H:%M:%S"):
                try:
                    d = datetime.strptime(s.upper(), fmt)
                    return ("time", d.hour * 3600 + d.minute * 60 + d.second)
                except ValueError:
                    pass
            return s
        normalized = re.sub(r"(?<=\d)(AM|PM)$", r" \1", s, flags=re.IGNORECASE)
        m = re.match(r"^\w{3} (\w{3} \d{1,2} \d{4} \d{2}:\d{2}:\d{2}) GMT", normalized)
        if m:
            d = datetime.strptime(m.group(1), "%b %d %Y %H:%M:%S")
            return ("date", round((d - EPOCH).total_seconds()))
        for fmt in (
            "%m/%d/%Y", "%Y-%m-%d", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M",
            "%m/%d/%Y %I:%M %p", "%m/%d/%Y %I:%M:%S %p",
        ):
            try:
                d = datetime.strptime(normalized, fmt)
                return ("date", round((d - EPOCH).total_seconds()))
            except ValueError:
                pass
    except (ValueError, OverflowError):
        pass
    return s


def equal(a: Any, b: Any) -> bool:
    if a == b:
        return True
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6)
    return False


def _columns(headers: list[Any]) -> list[tuple[str, int]]:
    seen: Counter = Counter()
    out = []
    for h in headers:
        name = "" if h is None else str(h)
        seen[name] += 1
        out.append((name, seen[name]))
    return out


def _col_label(col: tuple[str, int]) -> str:
    return col[0] if col[1] == 1 else f"{col[0]} ({col[1]})"


def _split(grid: list[list[Any]]) -> tuple[list[str], list[list[Any]]]:
    if not grid:
        return [], []
    headers = ["" if h is None else str(h) for h in grid[0]]
    while headers and headers[-1] == "":
        headers.pop()
    rows = [r for r in grid[1:] if any(not _blank(c) for c in r)]
    return headers, rows


def _get(row: list[Any], idx: int) -> Any:
    return row[idx] if 0 <= idx < len(row) else ""


def _key_text(v: Any, header: str) -> str:
    c = canonical(v, header)
    if isinstance(c, float) and c.is_integer():
        return str(int(c))
    return str(c).strip().lower()


def _index(rows: list[list[Any]], headers: list[str], keys: tuple[str, ...]):
    indices = [headers.index(k) for k in keys]
    seen: Counter = Counter()
    out = {}
    duplicates = 0
    for row in rows:
        base = tuple(_key_text(_get(row, i), k) for k, i in zip(keys, indices))
        n = seen[base]
        seen[base] += 1
        if n:
            duplicates += 1
        out[(base, n)] = row
    return out, duplicates


def _display(v: Any) -> str:
    if v is None or v == "":
        return "(blank)"
    s = re.sub(r"\s+", " ", str(v))
    return s if len(s) <= 120 else s[:117] + "..."


def describe(row: list[Any], headers: list[str], keys: tuple[str, ...]) -> str:
    names = list(keys)
    if not any(k in ("Player Name", "Player") for k in keys):
        names += [n for n in ("Player Name", "Player", "Stat Type") if n in headers]
    return ", ".join(f"{n}={_display(_get(row, headers.index(n)))}" for n in names)


def _time_or_date_display(v: Any, header: str) -> str:
    if isinstance(v, (int, float)) and not isinstance(v, bool) and header.lower() in DATE_HEADERS | TIME_HEADERS:
        c = canonical(v, header)
        if isinstance(c, tuple):
            try:
                if c[0] == "time":
                    secs = int(c[1])
                    return f"{secs // 3600:02d}:{(secs % 3600) // 60:02d}:{secs % 60:02d}"
                d = EPOCH + timedelta(seconds=c[1])
                return d.strftime("%Y-%m-%d") if c[1] % 86400 == 0 else d.strftime("%Y-%m-%d %H:%M:%S")
            except (ValueError, OverflowError):
                pass
    return _display(v)


def compare_grids(
    live_grid: list[list[Any]],
    test_grid: list[list[Any]],
    keys: tuple[str, ...],
    cheat_sheet: bool = False,
) -> dict[str, Any]:
    lh, live = _split(live_grid)
    th, test = _split(test_grid)
    lc, tc = _columns(lh), _columns(th)
    result: dict[str, Any] = {
        "live_rows": len(live),
        "test_rows": len(test),
        "headers_match": lh == th,
        "live_headers": lh,
        "test_headers": th,
        "keys": keys,
        "matched": 0,
        "live_only": 0,
        "test_only": 0,
        "duplicate_live": 0,
        "duplicate_test": 0,
        "different_rows": 0,
        "columns": {},
        "examples": [],
        "unmatched_examples": [],
    }

    active_keys = tuple(k for k in keys if k in lh and k in th)
    if not active_keys:
        common = [h for h in lh if h and h in th]
        active_keys = tuple(common[:1])
    result["keys"] = active_keys
    result["missing_keys"] = [k for k in keys if k not in active_keys]

    if active_keys:
        L, result["duplicate_live"] = _index(live, lh, active_keys)
        T, result["duplicate_test"] = _index(test, th, active_keys)
    else:
        L, T = {}, {}

    matched = [k for k in L if k in T]
    live_only = [k for k in L if k not in T]
    test_only = [k for k in T if k not in L]
    result.update(matched=len(matched), live_only=len(live_only), test_only=len(test_only))

    live_pos = {c: i for i, c in enumerate(lc)}
    test_pos = {c: i for i, c in enumerate(tc)}
    common_cols = [(c, live_pos[c], test_pos[c]) for c in lc if c in test_pos]

    counts: Counter = Counter()
    samples: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    for k in matched:
        a, b = L[k], T[k]
        changed = False
        for col, li, ti in common_cols:
            av, bv = _get(a, li), _get(b, ti)
            if type(av) is type(bv) and av == bv:
                continue
            name = col[0]
            if equal(canonical(av, name), canonical(bv, name)):
                continue
            changed = True
            label = _col_label(col)
            counts[label] += 1
            if len(samples[label]) < 5:
                samples[label].append((
                    describe(a, lh, active_keys),
                    _time_or_date_display(av, name),
                    _time_or_date_display(bv, name),
                ))
        if changed:
            result["different_rows"] += 1

    result["columns"] = {_col_label(c): counts[_col_label(c)] for c, _, _ in common_cols}

    # Spread examples across columns and rows, starting with the most frequent differences.
    ordered = sorted(samples, key=lambda c: -counts[c])
    examples = result["examples"]
    used_rows: set[str] = set()
    for allow_same in (False, True):
        for depth in range(5):
            for col in ordered:
                if len(examples) >= 5:
                    break
                if depth >= len(samples[col]):
                    continue
                who, a, b = samples[col][depth]
                if not allow_same and who in used_rows:
                    continue
                item = {"row": who, "column": col, "live": a, "test": b}
                if item not in examples:
                    examples.append(item)
                    used_rows.add(who)
            if len(examples) >= 5:
                break
        if len(examples) >= 5:
            break

    for k in live_only[:3]:
        result["unmatched_examples"].append("live only: " + describe(L[k], lh, active_keys))
    for k in test_only[:3]:
        result["unmatched_examples"].append("test only: " + describe(T[k], th, active_keys))

    if cheat_sheet:
        z: dict[str, Any] = {"live_examples": [], "test_examples": []}
        for side, rows, headers in (("live", live, lh), ("test", test, th)):
            if "Projected FP" in headers:
                i = headers.index("Projected FP")
                z[side] = sum(1 for r in rows if _number(_get(r, i)) == 0)
                z[side + "_blank"] = sum(1 for r in rows if _blank(_get(r, i)))
            else:
                z[side] = None
                z[side + "_blank"] = None
        if z["live"] is not None and z["test"] is not None:
            li, ti = lh.index("Projected FP"), th.index("Projected FP")
            for side, table, other, i, j, headers in (
                ("live", L, T, li, ti, lh),
                ("test", T, L, ti, li, th),
            ):
                zeros = [(k, r) for k, r in table.items() if _number(_get(r, i)) == 0]
                # Prefer examples where the other side is nonzero.
                zeros.sort(key=lambda kr: not (
                    kr[0] in other and _number(_get(other[kr[0]], j)) not in (0, None)
                ))
                for k, r in zeros[:5]:
                    other_v = _display(_get(other[k], j)) if k in other else "(no matching row)"
                    lv = "0" if side == "live" else other_v
                    tv = "0" if side == "test" else other_v
                    z[side + "_examples"].append(f"{describe(r, headers, active_keys)}: live={lv}, test={tv}")
        result["zero_projected"] = z
    return result


def _text(v: Any) -> str:
    """Render data safely in Markdown."""
    s = _display(v)
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("|", "&#124;").replace(chr(96), "'"))


def _pct(n: int, d: int) -> str:
    return f"{100.0 * n / d:.1f}%" if d else "n/a"


def render_tab(step: str, tab: str, r: dict[str, Any]) -> list[str]:
    lines = [f"### {step}: {tab}", ""]
    if r.get("error"):
        return lines + [f"- Comparison unavailable: {_text(r['error'])}", ""]
    lines.append(
        f"- Rows: test **{r['test_rows']}**, live **{r['live_rows']}** "
        f"(difference {r['test_rows'] - r['live_rows']:+d})"
    )
    if r["headers_match"]:
        lines.append(f"- Headers and column order: **match** ({len(r['live_headers'])} columns)")
    else:
        lh, th = r["live_headers"], r["test_headers"]
        lines.append(
            f"- Headers and column order: **MISMATCH** (test {len(th)}, live {len(lh)} columns)"
        )
        shown = 0
        for i in range(max(len(lh), len(th))):
            a = lh[i] if i < len(lh) else "(missing)"
            b = th[i] if i < len(th) else "(missing)"
            if a != b:
                if shown < 10:
                    lines.append(f"  - Column {i + 1}: live={_text(a)}; test={_text(b)}")
                shown += 1
        if shown > 10:
            lines.append(f"  - ...and {shown - 10} more differing header positions")

    if r.get("missing_keys"):
        lines.append("- Key columns missing from one or both tabs: " + _text(", ".join(r["missing_keys"])))
    if r["keys"]:
        m = r["matched"]
        union = m + r["live_only"] + r["test_only"]
        lines.append(
            f"- Key match ({_text(' + '.join(r['keys']))}): **{m} matched**; "
            f"{_pct(m, r['live_rows'])} of live rows, {_pct(m, r['test_rows'])} of test rows, "
            f"{_pct(m, union)} of all keys; live only {r['live_only']}, test only {r['test_only']}"
        )
        if r["duplicate_live"] or r["duplicate_test"]:
            lines.append(
                f"- Duplicate keys (paired in order): test {r['duplicate_test']}, live {r['duplicate_live']}"
            )
        lines.append(f"- Matched rows with value differences: **{r['different_rows']}** of {m}")
    else:
        lines.append("- Key match: unavailable (no shared key columns)")

    diffs = [(c, n) for c, n in r["columns"].items() if n]
    if diffs:
        lines += ["", "| Column | Rows with different values |", "|---|---:|"]
        for c, n in diffs:
            lines.append(f"| {_text(c)} | {n} |")
        lines.append("")
    lines.append(
        f"- Columns compared: {len(r['columns'])}; with differences: {len(diffs)}; "
        f"identical: {len(r['columns']) - len(diffs)}"
    )
    if r["examples"]:
        lines.append("- Examples (live vs test):")
        for e in r["examples"]:
            lines.append(
                f"  - {_text(e['row'])} — **{_text(e['column'])}**: "
                f"live={_text(e['live'])}; test={_text(e['test'])}"
            )
    for e in r["unmatched_examples"]:
        lines.append(f"- Unmatched example — {_text(e)}")

    z = r.get("zero_projected")
    if z is not None:
        lines += ["", "- **Projected FP = 0:**"]
        for side in ("live", "test"):
            if z[side] is None:
                lines.append(f"  - {side}: Projected FP column unavailable")
            else:
                lines.append(f"  - {side}: **{z[side]}** rows with zero; {z[side + '_blank']} blank")
        for side in ("live", "test"):
            if z[side + "_examples"]:
                lines.append(f"  - {side} zero examples:")
                for e in z[side + "_examples"]:
                    lines.append(f"    - {_text(e)}")
    lines.append("")
    return lines


def _status(e: BaseException) -> int | None:
    return getattr(getattr(e, "response", None), "status_code", None)


def _retry(fn, sleep=time.sleep):
    for attempt in range(3):
        try:
            return fn()
        except Exception as e:
            if _status(e) in (409, 429, 500, 502, 503, 504) and attempt < 2:
                sleep(5 * (attempt + 1))
                continue
            raise


class ReadOnlySheets:
    """Minimal read-only Google Sheets accessor."""

    def __init__(self, gc):
        self.gc = gc
        self._worksheets: dict[str, dict[str, Any]] = {}

    def read(self, spreadsheet_id: str, title: str) -> list[list[Any]] | None:
        if spreadsheet_id not in self._worksheets:
            book = _retry(lambda: self.gc.open_by_key(spreadsheet_id))
            self._worksheets[spreadsheet_id] = {
                ws.title.strip().lower(): ws for ws in _retry(book.worksheets)
            }
        ws = self._worksheets[spreadsheet_id].get(title.strip().lower())
        if ws is None:
            return None
        return _retry(lambda: ws.get_values(value_render_option="UNFORMATTED_VALUE"))


def safe_error(e: BaseException) -> str:
    # Do not print raw exception messages, which may contain request details.
    status = _status(e)
    return type(e).__name__ + (f" (HTTP {status})" if status else "")


def build_report(reader, books: dict[str, str], selected: list[str] | None = None) -> str:
    sections: list[str] = []
    overview = [
        "## NBA TEST vs live comparison (read-only)",
        "",
        "Equivalent numeric values and date/time representations are treated as equal.",
        "",
        "| Step | Tab | Test rows | Live rows | Headers | Matched | Rows with differences |",
        "|---|---|---:|---:|---|---:|---:|",
    ]
    for step, tab, book, keys in TABS:
        if selected and step not in selected:
            continue
        try:
            sid = books[book]
            live = reader.read(sid, tab)
            test = reader.read(sid, tab + " TEST")
            missing = [
                name for name, data in ((tab, live), (tab + " TEST", test)) if data is None
            ]
            if missing:
                r = {"error": "Tab not found: " + ", ".join(missing)}
            else:
                r = compare_grids(live, test, keys, cheat_sheet=(tab == "CHEAT SHEET"))
        except Exception as e:
            r = {"error": safe_error(e)}
        sections.extend(render_tab(step, tab, r))
        if r.get("error"):
            overview.append(f"| {step} | {tab} | — | — | unavailable | — | — |")
        else:
            overview.append(
                f"| {step} | {tab} | {r['test_rows']} | {r['live_rows']} | "
                f"{'match' if r['headers_match'] else 'MISMATCH'} | "
                f"{r['matched']} ({_pct(r['matched'], r['live_rows'])}) | {r['different_rows']} |"
            )
    return "\n".join(overview + [""] + sections)


def open_readonly_client():
    import gspread
    from google.oauth2.service_account import Credentials

    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is not set")
    creds = Credentials.from_service_account_info(json.loads(raw), scopes=[READONLY_SCOPE])
    return gspread.authorize(creds)


def redact(text: str, env=None) -> str:
    env = os.environ if env is None else env
    secrets: list[str] = []
    for name, value in env.items():
        if not value:
            continue
        if not re.search(r"SECRET|TOKEN|PASSWORD|PRIVATE|API_KEY|CREDENTIAL|SERVICE_ACCOUNT", name, re.I):
            continue
        secrets.append(value)
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError):
            continue
        if isinstance(parsed, dict):
            for k in ("private_key", "private_key_id", "client_secret", "refresh_token"):
                if isinstance(parsed.get(k), str):
                    secrets.append(parsed[k])
    for s in sorted(set(secrets), key=len, reverse=True):
        if len(s) >= 4:
            text = text.replace(s, "[REDACTED]")
    # Prevent data from being interpreted as a GitHub Actions workflow command.
    return "\n".join(
        (" " + line if line.lstrip().startswith("::") else line).replace("##[", "## [")
        for line in text.splitlines()
    ) + "\n"


def emit(report: str) -> None:
    report = redact(report)
    print(report, end="")
    path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if path:
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(report)
        except Exception as e:
            print(f"Could not write comparison to GitHub step summary: {safe_error(e)}")


def main(reader=None, now_utc: datetime | None = None) -> int:
    try:
        import config
        from chain.sheets_helper import MAIN_SPREADSHEET_ID, PP_SPREADSHEET_ID

        now = now_utc or datetime.now(timezone.utc)
        if not config.env_flag("FORCE", False) and config.QUIET_START_HOUR <= now.astimezone(CT).hour < config.QUIET_END_HOUR:
            emit("## NBA TEST vs live comparison\n\nSkipped during quiet hours (2-6 AM CT).\n")
            return 0
        if reader is None:
            reader = ReadOnlySheets(open_readonly_client())
        selected = [s.strip() for s in os.environ.get("STEPS", "").split(",") if s.strip()]
        report = build_report(
            reader,
            {"main": MAIN_SPREADSHEET_ID, "pp": PP_SPREADSHEET_ID},
            selected=selected or None,
        )
        emit(report)
    except (Exception, SystemExit) as e:
        try:
            emit(f"## NBA TEST vs live comparison\n\nComparison unavailable: {safe_error(e)}\n")
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
