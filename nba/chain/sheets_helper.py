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
    """Format a float to fixed decimals like JS Number.toFixed."""
    return f"{x:.{digits}f}"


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


class SheetsStore:
    """Cached gspread wrapper with read-by-name/gid and TEST-tab-only writes."""

    def __init__(self, gc):
        self.gc = gc
        self._books: dict[str, Any] = {}

    def open_book(self, spreadsheet_id: str, label: str = ""):
        if spreadsheet_id in self._books:
            return self._books[spreadsheet_id]
        try:
            ss = self.gc.open_by_key(spreadsheet_id)
        except (PermissionError, SpreadsheetNotFound) as e:
            raise SheetAccessError(
                f"Cannot open spreadsheet {spreadsheet_id} ({label or 'unknown'}): "
                f"share it with {SERVICE_ACCOUNT_EMAIL} ({e})"
            ) from e
        except APIError as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status in (403, 404):
                raise SheetAccessError(
                    f"HTTP {status} opening spreadsheet {spreadsheet_id} ({label or 'unknown'}): "
                    f"share it with {SERVICE_ACCOUNT_EMAIL}"
                ) from e
            raise
        self._books[spreadsheet_id] = ss
        return ss

    def _find_worksheet(self, ss, title: str):
        try:
            return ss.worksheet(title)
        except WorksheetNotFound:
            target = title.strip().lower()
            for ws in ss.worksheets():
                if ws.title.strip().lower() == target:
                    return ws
            return None

    def read_tab(self, spreadsheet_id: str, title: str, label: str = "") -> list[list[Any]]:
        ss = self.open_book(spreadsheet_id, label=label)
        ws = self._find_worksheet(ss, title)
        if ws is None:
            return []
        return ws.get_values(value_render_option="UNFORMATTED_VALUE")

    def read_tab_by_gid(
        self,
        spreadsheet_id: str,
        gid: int,
        fallback_title: str | None = None,
        label: str = "",
    ) -> list[list[Any]]:
        ss = self.open_book(spreadsheet_id, label=label)
        for ws in ss.worksheets():
            if ws.id == gid:
                return ws.get_values(value_render_option="UNFORMATTED_VALUE")
        if fallback_title:
            ws = self._find_worksheet(ss, fallback_title)
            if ws is not None:
                return ws.get_values(value_render_option="UNFORMATTED_VALUE")
        return []

    def read_tab_by_index(self, spreadsheet_id: str, index: int, label: str = "") -> list[list[Any]]:
        ss = self.open_book(spreadsheet_id, label=label)
        sheets = ss.worksheets()
        if index < 0 or index >= len(sheets):
            return []
        return sheets[index].get_values(value_render_option="UNFORMATTED_VALUE")

    def write_test_tab(
        self,
        spreadsheet_id: str,
        live_tab_name: str,
        grid: list[list[Any]],
        label: str = "",
    ) -> str:
        """Write grid ONLY to '<live_tab_name> TEST'. Never touches live tabs."""
        target = test_tab_name(live_tab_name)
        if not target.endswith(" TEST"):
            raise ValueError(f"Refusing to write non-TEST tab: {target!r}")
        from .tab_format import normalize_date_columns

        clean = normalize_date_columns(_sanitize_grid(grid))
        if not clean:
            return target
        ss = self.open_book(spreadsheet_id, label=label)
        cols = len(clean[0])
        try:
            ws = ss.worksheet(target)
        except WorksheetNotFound:
            print(f"  creating tab '{target}'")
            try:
                ws = ss.add_worksheet(title=target, rows=max(1000, len(clean) + 10), cols=cols)
            except APIError as e:
                status = getattr(getattr(e, "response", None), "status_code", None)
                if status == 403:
                    raise SheetAccessError(
                        f"HTTP 403 creating tab '{target}' in {spreadsheet_id} ({label or 'unknown'}): "
                        f"grant Editor access to {SERVICE_ACCOUNT_EMAIL}"
                    ) from e
                raise
        try:
            if ws.row_count < len(clean) or ws.col_count < cols:
                ws.resize(rows=max(ws.row_count, len(clean) + 10), cols=max(ws.col_count, cols))
            old_rows = ws.row_count
            old_cols = ws.col_count
            ws.update(values=clean, range_name="A1", value_input_option="RAW")
            if old_rows > len(clean):
                ws.batch_clear([f"A{len(clean) + 1}:{_col_letter(old_cols)}{old_rows}"])
            if old_cols > cols:
                ws.batch_clear([f"{_col_letter(cols + 1)}1:{_col_letter(old_cols)}{len(clean)}"])
            self._format_test_tab(ss, ws, live_tab_name, clean)
        except APIError as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status == 403:
                raise SheetAccessError(
                    f"HTTP 403 writing tab '{target}' in {spreadsheet_id} ({label or 'unknown'}): "
                    f"grant Editor access to {SERVICE_ACCOUNT_EMAIL}"
                ) from e
            raise
        return target

    def _format_test_tab(self, ss, ws, live_tab_name: str, grid: list[list[Any]]) -> None:
        from .tab_format import format_requests, live_formats

        if not str(ws.title).endswith(" TEST"):
            raise ValueError(f"Refusing to format non-TEST tab: {ws.title!r}")
        live_name = live_tab_name[:-5] if live_tab_name.endswith(" TEST") else live_tab_name
        try:
            live_ws = self._find_worksheet(ss, live_name)
            source = live_formats(ss, live_ws, len(grid[0]), _col_letter) if live_ws is not None else {}
        except APIError as e:
            print(f"  warning: could not read formatting from '{live_name}' ({e}); using default formats")
            source = {}
        try:
            requests = format_requests(ws, live_name, grid, source)
            if requests:
                ss.batch_update({"requests": requests})
        except APIError as e:
            print(f"  warning: data written to '{ws.title}', but formatting failed ({e})")
