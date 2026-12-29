"""Preserve date/time values and copy live-tab formatting into TEST tabs only."""
import re
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")
EPOCH = datetime(1899, 12, 30)

DATE_COLUMNS = {
    "date", "combined date", "prizepicks date", "underdog date", "match date",
    "est. return date",
}
DATETIME_COLUMNS = {"game start time", "game start time (drafttable)"}
TIME_COLUMNS = {"start time (cst)", "prizepicks start time", "underdog start time"}


def _column_kind(header: Any) -> str:
    h = str(header).strip().lower()
    if h in DATE_COLUMNS:
        return "date"
    if h in DATETIME_COLUMNS:
        return "datetime"
    if h in TIME_COLUMNS:
        return "time"
    return ""


def _serial(dt: datetime) -> int | float:
    x = (dt.replace(tzinfo=None) - EPOCH).total_seconds() / 86400.0
    return int(x) if x.is_integer() else x


def _date_serial(value: Any, kind: str, now: datetime) -> int | float | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if not isinstance(value, str):
        return None
    s = re.sub(r"\s+", " ", value.strip())
    if not s:
        return None
    try:
        if kind == "time":
            for fmt in ("%I:%M %p", "%I:%M%p", "%I:%M:%S %p", "%I:%M:%S%p", "%H:%M", "%H:%M:%S"):
                try:
                    t = datetime.strptime(s.upper(), fmt)
                except ValueError:
                    continue
                return (t.hour * 3600 + t.minute * 60 + t.second) / 86400.0
            return None

        normalized = re.sub(r"(?<=\d)(AM|PM)$", r" \1", s, flags=re.IGNORECASE)
        for fmt in (
            "%m/%d/%Y", "%Y-%m-%d", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M",
            "%m/%d/%Y %I:%M %p", "%m/%d/%Y %I:%M:%S %p",
            "%b %d %Y", "%b %d, %Y",
        ):
            try:
                return _serial(datetime.strptime(normalized, fmt))
            except ValueError:
                continue
        if re.fullmatch(r"\d{1,2}/\d{1,2}", s):
            m, d = (int(x) for x in s.split("/"))
            return _serial(datetime(now.year, m, d))
        if re.fullmatch(r"[A-Za-z]{3} \d{1,2}", s):
            return _serial(datetime.strptime(f"{s} {now.year}", "%b %d %Y"))
    except (ValueError, OverflowError):
        return None
    return None


def normalize_date_columns(grid: list[list[Any]], now: datetime | None = None) -> list[list[Any]]:
    """Store date/time column values as serials, as Apps Script writes do."""
    if not grid:
        return grid
    now = now or datetime.now(CT)
    out = [list(grid[0])] + [list(r) for r in grid[1:]]
    for i, header in enumerate(out[0]):
        kind = _column_kind(header)
        if not kind:
            continue
        for row in out[1:]:
            if i >= len(row) or not isinstance(row[i], str):
                continue
            converted = _date_serial(row[i], kind, now)
            if converted is not None:
                row[i] = converted
    return out


def _keyed(headers: list[Any]) -> list[tuple[str, int]]:
    seen: dict[str, int] = {}
    out = []
    for h in headers:
        key = str(h)
        n = seen.get(key, 0)
        seen[key] = n + 1
        out.append((key, n))
    return out


def live_formats(ss, live_ws, width: int, col_letter) -> dict[tuple[str, int], dict[str, Any]]:
    """Read-only: return header and representative data formats from the live tab."""
    rows = min(10, live_ws.row_count)
    cols = min(width, live_ws.col_count)
    if rows < 1 or cols < 1:
        return {}
    title = live_ws.title.replace("'", "''")
    end = col_letter(cols)
    meta = ss.fetch_sheet_metadata({
        "includeGridData": True,
        "ranges": [f"'{title}'!A1:{end}{rows}"],
        "fields": "sheets(properties(sheetId),data(rowData(values(userEnteredValue,userEnteredFormat))))",
    })
    data = []
    for sh in meta.get("sheets", []):
        if sh.get("properties", {}).get("sheetId") == live_ws.id:
            chunks = sh.get("data") or []
            if chunks:
                data = chunks[0].get("rowData") or []
            break
    if not data:
        return {}

    def cells(r):
        return r.get("values") or []

    header_cells = cells(data[0])
    headers = []
    for cell in header_cells:
        v = cell.get("userEnteredValue") or {}
        headers.append(next(iter(v.values()), ""))
    result = {}
    for i, key in enumerate(_keyed(headers)):
        chosen: dict[str, Any] = {}
        for r in data[1:]:
            cs = cells(r)
            if i < len(cs):
                fmt = cs[i].get("userEnteredFormat") or {}
                if fmt.get("numberFormat"):
                    chosen = fmt
                    break
                if fmt and not chosen:
                    chosen = fmt
        result[key] = {
            "header": header_cells[i].get("userEnteredFormat") or {},
            "data": chosen,
        }
    return result


def _default_number_format(tab: str, header: Any, values: list[Any]) -> dict[str, str] | None:
    kind = _column_kind(header)
    nums = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if tab == "Prizepicks" and header == "Implied Probability":
        return {"type": "NUMBER", "pattern": "0.0000"}
    if not kind or not nums:
        return None
    if kind == "time":
        return {"type": "TIME", "pattern": "h:mm am/pm"}
    if tab == "Prizepicks" and header == "Date":
        return {"type": "DATE", "pattern": "yyyy-mm-dd"}
    if any(float(v) % 1 != 0 for v in nums):
        return {"type": "DATE_TIME", "pattern": "m/d/yyyy h:mm:ss"}
    return {"type": "DATE", "pattern": "m/d/yyyy"}


def format_requests(
    target_ws,
    live_tab_name: str,
    grid: list[list[Any]],
    source: dict[tuple[str, int], dict[str, Any]],
) -> list[dict[str, Any]]:
    if not str(target_ws.title).endswith(" TEST"):
        raise ValueError(f"Refusing to format non-TEST tab: {target_ws.title!r}")
    requests: list[dict[str, Any]] = []

    def add(col: int, start: int, end: int, fmt: dict[str, Any]):
        if end <= start:
            return
        requests.append({
            "repeatCell": {
                "range": {
                    "sheetId": target_ws.id,
                    "startRowIndex": start,
                    "endRowIndex": end,
                    "startColumnIndex": col,
                    "endColumnIndex": col + 1,
                },
                "cell": {"userEnteredFormat": fmt},
                "fields": ",".join("userEnteredFormat." + k for k in sorted(fmt)),
            }
        })

    for i, key in enumerate(_keyed(grid[0])):
        header = grid[0][i]
        src = source.get(key) or {}
        header_fmt = dict(src.get("header") or {})
        data_fmt = dict(src.get("data") or {})
        if live_tab_name == "Combined" and not header_fmt:
            header_fmt = {"textFormat": {"bold": True}}

        nf = data_fmt.get("numberFormat")
        # The live PP+CD tab displays some numeric odds as 1899 dates.
        # Do not copy that accidental date format onto a non-date column.
        if nf and nf.get("type") in ("DATE", "TIME", "DATE_TIME") and not _column_kind(header):
            if str(header).strip().lower() == "true price":
                data_fmt["numberFormat"] = {"type": "NUMBER", "pattern": "0.##"}

        values = [r[i] for r in grid[1:] if i < len(r)]
        default = _default_number_format(live_tab_name, header, values)
        if default and not data_fmt.get("numberFormat"):
            data_fmt["numberFormat"] = default

        if header_fmt:
            add(i, 0, 1, header_fmt)
        if data_fmt:
            add(i, 1, len(grid), data_fmt)
    return requests
