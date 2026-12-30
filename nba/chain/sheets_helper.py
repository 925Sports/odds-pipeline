"""Shared Google Sheets helpers, workbook IDs, and TEST-tab safety guards."""
import math
import re
from typing import Any

import gspread
from gspread.exceptions import APIError, SpreadsheetNotFound, WorksheetNotFound

# ---------------------------------------------------------------- workbooks
MAIN_SPREADSHEET_ID = "1zYQqcsZ_XNeKpIgpX5SgPUTJ0FQfWH9c01bbV7YcTEo"     # NBA CHEAT SHEET AND PROPS
PP_SPREADSHEET_ID = "1wJQkHC1Vvqlrq65lklvpA47-pBFgKawu5bCy7yFwWFI"       # PRIZEPICKS NBA CHEAT SHEET WITH PROPS
UD_SOURCE_SPREADSHEET_ID = "1_e5Vt_yLVWdj9dyFSYTt0dvGUZQfBMTCfuEB7jNEdRM" # Underdog source (UNDERDOG FILTER)
DVP_SPREADSHEET_ID = "1Ygy5kBGv4m6cO3VXPKO-ATB02IeA6vqUp8PaGnWNmqA"      # DvP source
FANTASY_SPREADSHEET_ID = "10D5kVNKJ0bX-TcANMvkPlV1A5tRR6NBpPs-mlX88KWQ"  # NBA FANTASY SCORE

SERVICE_ACCOUNT_EMAIL = "github-sheets@sports-data-519219.iam.gserviceaccount.com"

# ---------------------------------------------------------------- known gids
GID_PRIZEPICKS = 677795276
GID_COMBO_DATA = 1009829399
GID_INJURIES = 358433454
GID_UD_FILTER = 1254100508
GID_OPP_PLUS_MINUS = 1101594081
GID_DVP = 1925314800
GID_FANTASY_SCORE = 1641579501


class StepSkipped(Exception):
    """Raised when a step cannot run due to missing share/secret/prereq."""


class SheetAccessError(StepSkipped):
    """Raised when the service account lacks access to a Google Sheet."""


def test_tab_name(live_name: str) -> str:
    """Return the '<TAB> TEST' name for a live tab."""
    if live_name.endswith(" TEST"):
        return live_name
    return f"{live_name} TEST"


def to_float(val: Any, default: float | None = None) -> float | None:
    """Parse a number loosely like JS parseFloat, returning default on failure."""
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return default if math.isnan(val) or math.isinf(val) else float(val)
    s = str(val).strip()
    if not s:
        return default
    try:
        f = float(s)
        return default if math.isnan(f) or math.isinf(f) else f
    except ValueError:
        m = re.match(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", s)
        if m:
            try:
                f = float(m.group(0))
                return default if math.isnan(f) or math.isinf(f) else f
            except ValueError:
                return default
        return default


def cell_str(row: list[Any], idx: int) -> str:
    """Safely read row[idx] as a string, or '' if out of range / None."""
    if idx < 0 or idx >= len(row) or row[idx] is None:
        return ""
    return str(row[idx])


def cell_val(row: list[Any], idx: int, default: Any = "") -> Any:
    """Safely read row[idx], returning default if out of range / None."""
    if idx < 0 or idx >= len(row) or row[idx] is None:
        return default
    return row[idx]


def js_round(x: float) -> int:
    """Match JS Math.round (half towards +infinity)."""
    return math.floor(x + 0.5)


def js_fixed(x: float, digits: int) -> str:
    """Format like JS Number.toFixed: exact binary value, ties away from zero."""
    if not math.isfinite(x) or abs(x) >= 1e21:
        return f"{x:.{digits}f}"
    from decimal import Decimal, ROUND_HALF_UP, localcontext
    with localcontext() as ctx:
        ctx.prec = 340
        d = Decimal.from_float(float(x))
        q = Decimal(1).scaleb(-digits)
        out = format(d.copy_abs().quantize(q, rounding=ROUND_HALF_UP), "f")
    return ("-" + out) if x < 0 else out


def _col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _sanitize_grid(grid: list[list[Any]]) -> list[list[Any]]:
    if not grid:
        return []
    width = max(len(r) for r in grid)
    out = []
    for row in grid:
        clean = []
        for v in row:
            if v is None:
                clean.append("")
            elif isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                clean.append("")
            else:
                clean.append(v)
        if len(clean) < width:
            clean.extend([""] * (width - len(clean)))
        out.append(clean)
    return out


RETRY_STATUSES = {409, 429, 500, 502, 503, 504}
WRITE_CHUNK_ROWS = 8000

# Tabs the chain itself produces. Used for in-memory handoff at cutover.
CHAIN_OUTPUT_TABS = {
    "drafttable", "combined", "ud filter", "prizepicks", "projections",
    "combo data", "final projections", "cheat sheet",
    "starting lineups projection", "nba dfs cheat sheet", "pp+cd",
    "failedleagues",
}


def api_status(exc: BaseException) -> int | None:
    return getattr(getattr(exc, "response", None), "status_code", None)


def with_retry(fn, *, attempts: int = 6, sleep=None, rng=None, label: str = ""):
    """Retry Sheets calls on 409/429/5xx with exponential backoff and jitter."""
    import random
    import time

    sleep = sleep or time.sleep
    rng = rng or random.random
    delay = 2.0
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except APIError as e:
            status = api_status(e)
            if status not in RETRY_STATUSES or attempt == attempts:
                raise
            wait = delay + rng() * delay
            # A per-minute read quota needs enough time for the window to reset.
            if status == 429:
                wait = max(wait, min(65.0, 15.0 * attempt))
            print(
                f"  Sheets API HTTP {status}{(' ' + label) if label else ''}; "
                f"retry {attempt}/{attempts - 1} in {wait:.1f}s"
            )
            sleep(wait)
            delay = min(delay * 2, 32.0)
    raise RuntimeError("unreachable")


def _quote_title(title: str) -> str:
    return "'" + str(title).replace("'", "''") + "'"


def _plain_draftable_id(value: Any) -> Any:
    if isinstance(value, bool) or value is None or value == "":
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    s = str(value).strip()
    if re.fullmatch(r"\d+\.0+", s):
        return s.split(".", 1)[0]
    if re.fullmatch(r"\d{1,3}(,\d{3})+", s):
        return s.replace(",", "")
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?[eE][+-]?\d+", s):
        try:
            n = float(s)
            if n.is_integer():
                return str(int(n))
        except ValueError:
            pass
    return value


def normalize_draftable_ids(grid: list[list[Any]]) -> list[list[Any]]:
    if not grid:
        return grid
    idxs = [i for i, h in enumerate(grid[0]) if str(h).strip().lower() == "draftable id"]
    if not idxs:
        return grid
    out = [list(grid[0])]
    for row in grid[1:]:
        r = list(row)
        for i in idxs:
            if i < len(r):
                r[i] = _plain_draftable_id(r[i])
        out.append(r)
    return out



ISO_COLUMNS = {
    "combo data": {"commence_time", "last_update", "scheduled at"},
    "pp+cd": {"scheduled at", "game start time"},
    "ud filter": {"scheduled at"},
}


def _serial_to_iso_z(value: Any) -> Any:
    """Turn a Sheets datetime serial back into ISO UTC with Z."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if value < 20000:
        return value
    from datetime import datetime, timedelta
    dt = datetime(1899, 12, 30) + timedelta(days=float(value))
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def preserve_iso_columns(grid: list[list[Any]], live_tab_name: str) -> list[list[Any]]:
    names = ISO_COLUMNS.get(live_tab_name.strip().lower())
    if not names or not grid:
        return grid
    idxs = [i for i, h in enumerate(grid[0]) if str(h).strip().lower() in names]
    if not idxs:
        return grid
    out = [list(grid[0])]
    for row in grid[1:]:
        r = list(row)
        for i in idxs:
            if i < len(r):
                r[i] = _serial_to_iso_z(r[i])
        out.append(r)
    return out


def _has_first_data_row(values: list[list[Any]]) -> bool:
    return len(values) >= 2 and any(c != "" and c is not None for c in values[1])


class SheetsStore:
    """Cached gspread wrapper. Writes TEST tabs unless cutover is enabled."""

    def __init__(self, gc, write_live: bool = False):
        self.gc = gc
        self.write_live = bool(write_live)
        self._books: dict[str, Any] = {}
        self._sheet_lists: dict[str, list[Any]] = {}
        self._values: dict[tuple[str, str], list[list[Any]]] = {}
        self._prefetched: set[str] = set()
        self.outputs: dict[tuple[str, str], list[list[Any]]] = {}
        self.tab_ids: list[tuple[str, str, int]] = []
        self._formats: dict[tuple[str, str], dict] = {}
        self._reread_empty: set[tuple[str, str]] = set()
        self._recovered: set[tuple[str, str]] = set()

    def open_book(self, spreadsheet_id: str, label: str = ""):
        if spreadsheet_id in self._books:
            return self._books[spreadsheet_id]
        try:
            ss = with_retry(lambda: self.gc.open_by_key(spreadsheet_id), label="open spreadsheet")
        except (PermissionError, SpreadsheetNotFound) as e:
            raise SheetAccessError(
                f"Cannot open spreadsheet {spreadsheet_id} ({label or 'unknown'}): "
                f"share it with {SERVICE_ACCOUNT_EMAIL} ({e})"
            ) from e
        except APIError as e:
            status = api_status(e)
            if status in (403, 404):
                raise SheetAccessError(
                    f"HTTP {status} opening spreadsheet {spreadsheet_id} ({label or 'unknown'}): "
                    f"share it with {SERVICE_ACCOUNT_EMAIL}"
                ) from e
            raise
        self._books[spreadsheet_id] = ss
        return ss

    def _worksheets(self, spreadsheet_id: str, ss) -> list[Any]:
        if spreadsheet_id not in self._sheet_lists:
            if hasattr(ss, "worksheets"):
                self._sheet_lists[spreadsheet_id] = list(with_retry(ss.worksheets, label="list tabs"))
            else:
                self._sheet_lists[spreadsheet_id] = []
        return self._sheet_lists[spreadsheet_id]

    def _remember(self, spreadsheet_id: str, ws) -> None:
        sheets = self._sheet_lists.setdefault(spreadsheet_id, [])
        if all(getattr(x, "id", None) != getattr(ws, "id", None) or x.title != ws.title for x in sheets):
            sheets.append(ws)

    def _find_worksheet(self, ss, title: str, spreadsheet_id: str | None = None):
        sid = spreadsheet_id or getattr(ss, "id", "")
        sheets = self._worksheets(sid, ss) if spreadsheet_id or hasattr(ss, "worksheets") else []
        target = title.strip().lower()
        for ws in sheets:
            if ws.title == title:
                return ws
        for ws in sheets:
            if ws.title.strip().lower() == target:
                return ws
        if sheets or not hasattr(ss, "worksheet"):
            return None
        try:
            ws = with_retry(lambda: ss.worksheet(title), label="find tab")
        except WorksheetNotFound:
            return None
        return ws

    def _prefetch(self, spreadsheet_id: str, ss) -> None:
        if spreadsheet_id in self._prefetched or not hasattr(ss, "values_batch_get"):
            self._prefetched.add(spreadsheet_id)
            return
        sheets = self._worksheets(spreadsheet_id, ss)
        if not sheets:
            self._prefetched.add(spreadsheet_id)
            return
        ranges = [_quote_title(ws.title) for ws in sheets]
        try:
            resp = with_retry(
                lambda: ss.values_batch_get(ranges, params={"valueRenderOption": "UNFORMATTED_VALUE"}),
                label="batch read",
            )
        except Exception as e:
            print(f"  note: batch read unavailable ({type(e).__name__}); reading tabs individually")
            self._prefetched.add(spreadsheet_id)
            return
        ranges_out = resp.get("valueRanges") or []
        for ws, vr in zip(sheets, ranges_out):
            self._values[(spreadsheet_id, ws.title.strip().lower())] = vr.get("values") or []
        self._prefetched.add(spreadsheet_id)

    def _read_ws(self, spreadsheet_id: str, ws) -> list[list[Any]]:
        name = ws.title.strip().lower()
        key = (spreadsheet_id, name)
        if key in self._values:
            values = self._values[key]
        else:
            values = with_retry(
                lambda: ws.get_values(value_render_option="UNFORMATTED_VALUE"),
                label=f"read {ws.title}",
            )
            self._values[key] = values

        # Legacy Apps Scripts clear data rows before refilling live tabs.
        # Don't keep using that temporarily empty snapshot for the whole run.
        if (
            spreadsheet_id == MAIN_SPREADSHEET_ID
            and name in CHAIN_OUTPUT_TABS
            and name != "failedleagues"
            and not _has_first_data_row(values)
        ):
            import time
            own = self.outputs.get(key)
            if own and _has_first_data_row(own):
                if key not in self._recovered:
                    print(f"  '{ws.title}' has no data; using this run's output for '{ws.title}'")
                    self._recovered.add(key)
                return own
            if key not in self._reread_empty:
                self._reread_empty.add(key)
                for delay in (2, 5):
                    print(f"  '{ws.title}' has no data; re-reading in {delay}s")
                    time.sleep(delay)
                    values = with_retry(
                        lambda: ws.get_values(value_render_option="UNFORMATTED_VALUE"),
                        label=f"re-read {ws.title}",
                    )
                    self._values[key] = values
                    if _has_first_data_row(values):
                        break
        return values

    def list_cached_test_tabs(self) -> list[tuple[str, str, int]]:
        """Return gids of existing TEST tabs without making API calls."""
        result = []
        for sid, sheets in self._sheet_lists.items():
            if sid not in (MAIN_SPREADSHEET_ID, PP_SPREADSHEET_ID):
                continue
            for ws in sheets:
                title = str(ws.title)
                if title.endswith(" TEST") and title[:-5].strip().lower() in CHAIN_OUTPUT_TABS:
                    gid = getattr(ws, "id", None)
                    if gid is not None:
                        result.append((sid, title, int(gid)))
        return result

    def _memory(self, spreadsheet_id: str, title: str):
        if not self.write_live:
            return None
        key = (spreadsheet_id, title.strip().lower())
        if key in self.outputs:
            return self.outputs[key]
        return None

    def read_tab(self, spreadsheet_id: str, title: str, label: str = "") -> list[list[Any]]:
        mem = self._memory(spreadsheet_id, title)
        if mem is not None:
            return mem
        ss = self.open_book(spreadsheet_id, label=label)
        self._prefetch(spreadsheet_id, ss)
        ws = self._find_worksheet(ss, title, spreadsheet_id)
        if ws is None:
            return []
        return self._read_ws(spreadsheet_id, ws)

    def read_tab_by_gid(
        self,
        spreadsheet_id: str,
        gid: int,
        fallback_title: str | None = None,
        label: str = "",
    ) -> list[list[Any]]:
        ss = self.open_book(spreadsheet_id, label=label)
        self._prefetch(spreadsheet_id, ss)
        for ws in self._worksheets(spreadsheet_id, ss):
            if ws.id == gid:
                mem = self._memory(spreadsheet_id, ws.title)
                if mem is not None:
                    return mem
                return self._read_ws(spreadsheet_id, ws)
        if fallback_title:
            return self.read_tab(spreadsheet_id, fallback_title, label=label)
        return []

    def read_tab_by_index(self, spreadsheet_id: str, index: int, label: str = "") -> list[list[Any]]:
        ss = self.open_book(spreadsheet_id, label=label)
        self._prefetch(spreadsheet_id, ss)
        sheets = self._worksheets(spreadsheet_id, ss)
        if index < 0 or index >= len(sheets):
            return []
        ws = sheets[index]
        mem = self._memory(spreadsheet_id, ws.title)
        if mem is not None:
            return mem
        return self._read_ws(spreadsheet_id, ws)

    def write_test_tab(
        self,
        spreadsheet_id: str,
        live_tab_name: str,
        grid: list[list[Any]],
        label: str = "",
    ) -> str:
        """Write to '<TAB> TEST', or in place to the live tab when cutover is on."""
        live_name = live_tab_name[:-5] if live_tab_name.endswith(" TEST") else live_tab_name
        if self.write_live:
            target = live_name
            if target.endswith(" TEST"):
                raise ValueError(f"Refusing unexpected TEST target during cutover: {target!r}")
        else:
            target = test_tab_name(live_name)
            if not target.endswith(" TEST"):
                raise ValueError(f"Refusing to write non-TEST tab: {target!r}")

        from .tab_format import normalize_date_columns

        clean = preserve_iso_columns(
            normalize_draftable_ids(normalize_date_columns(_sanitize_grid(grid))),
            live_name,
        )
        if not clean:
            return target

        # Remember the produced grid for downstream steps during cutover.
        self.outputs[(spreadsheet_id, live_name.strip().lower())] = clean

        ss = self.open_book(spreadsheet_id, label=label)
        cols = len(clean[0])
        created = False
        ws = self._find_worksheet(ss, target, spreadsheet_id)
        if ws is None:
            print(f"  creating tab '{target}'")
            try:
                ws = with_retry(
                    lambda: ss.add_worksheet(title=target, rows=max(1000, len(clean) + 10), cols=cols),
                    label=f"create {target}",
                )
                created = True
                self._sheet_lists.pop(spreadsheet_id, None)
                self._remember(spreadsheet_id, ws)
            except APIError as e:
                if api_status(e) == 403:
                    raise SheetAccessError(
                        f"HTTP 403 creating tab '{target}' in {spreadsheet_id} ({label or 'unknown'}): "
                        f"grant Editor access to {SERVICE_ACCOUNT_EMAIL}"
                    ) from e
                raise

        try:
            if ws.row_count < len(clean) or ws.col_count < cols:
                with_retry(
                    lambda: ws.resize(rows=max(ws.row_count, len(clean) + 10), cols=max(ws.col_count, cols)),
                    label=f"resize {target}",
                )
            old_rows = ws.row_count
            old_cols = ws.col_count
            self._write_values(ws, clean, live=self.write_live)
            if old_rows > len(clean):
                with_retry(
                    lambda: ws.batch_clear([f"A{len(clean) + 1}:{_col_letter(old_cols)}{old_rows}"]),
                    label=f"clear leftover rows {target}",
                )
            if old_cols > cols:
                with_retry(
                    lambda: ws.batch_clear([f"{_col_letter(cols + 1)}1:{_col_letter(old_cols)}{len(clean)}"]),
                    label=f"clear leftover cols {target}",
                )
            if not self.write_live:
                self._format_test_tab(ss, ws, live_name, clean)
        except APIError as e:
            if api_status(e) == 403:
                raise SheetAccessError(
                    f"HTTP 403 writing tab '{target}' in {spreadsheet_id} ({label or 'unknown'}): "
                    f"grant Editor access to {SERVICE_ACCOUNT_EMAIL}"
                ) from e
            raise

        self._values[(spreadsheet_id, target.strip().lower())] = clean
        gid = getattr(ws, "id", None)
        if gid is not None:
            self.tab_ids.append((spreadsheet_id, target, int(gid)))
            print(f"  gid {target}: {gid}")
        return target

    def _write_values(self, ws, clean: list[list[Any]], live: bool) -> None:
        """Overwrite in place. Never clear the tab before writing."""
        if live or len(clean) <= WRITE_CHUNK_ROWS:
            with_retry(
                lambda: ws.update(values=clean, range_name="A1", value_input_option="RAW"),
                label=f"write {ws.title}",
            )
            return
        # Large TEST tabs: overwrite chunks in place, without a prior clear.
        for start in range(0, len(clean), WRITE_CHUNK_ROWS):
            chunk = clean[start:start + WRITE_CHUNK_ROWS]
            row = start + 1
            with_retry(
                lambda chunk=chunk, row=row: ws.update(
                    values=chunk, range_name=f"A{row}", value_input_option="RAW"
                ),
                label=f"write {ws.title} rows {row}",
            )

    def _format_test_tab(self, ss, ws, live_tab_name: str, grid: list[list[Any]]) -> None:
        from .tab_format import format_requests, live_formats

        if not str(ws.title).endswith(" TEST"):
            raise ValueError(f"Refusing to format non-TEST tab: {ws.title!r}")
        live_name = live_tab_name[:-5] if live_tab_name.endswith(" TEST") else live_tab_name
        try:
            live_ws = self._find_worksheet(ss, live_name, getattr(ss, "id", None))
            # _find_worksheet needs spreadsheet id for cache; fall back to scan.
            if live_ws is None:
                for cand in self._worksheets(getattr(ss, "id", ""), ss):
                    if cand.title.strip().lower() == live_name.strip().lower():
                        live_ws = cand
                        break
            source = live_formats(ss, live_ws, len(grid[0]), _col_letter) if live_ws is not None else {}
        except APIError as e:
            print(f"  warning: could not read formatting from '{live_name}' ({e}); using default formats")
            source = {}
        try:
            requests = format_requests(ws, live_name, grid, source)
            if requests:
                with_retry(lambda: ss.batch_update({"requests": requests}), label=f"format {ws.title}")
        except APIError as e:
            print(f"  warning: data written to '{ws.title}', but formatting failed ({e})")
