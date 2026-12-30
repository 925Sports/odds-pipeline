#!/usr/bin/env python3
"""NBA odds pilot: replaces the NBA props and NBA game odds Apps Script pulls.

One run = one "tick". The workflow wakes it every 5 minutes; this script decides
what is actually due, based on how long until each game tips off.
"""
import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import config
import links_io
import pacing
import sheet_format as sf
from odds_client import OddsApi, OddsApiError

OUT_DIR = Path(__file__).resolve().parent / "out"
STATE_FILE = Path(os.environ.get("STATE_FILE", OUT_DIR / "pilot_state.json"))


def now_utc():
    override = os.environ.get("NOW_UTC")  # only for testing, e.g. 2026-12-29T20:00:00Z
    return pacing.parse_iso(override) if override else datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ------------------------------------------------------------------ state
class StateStore:
    """Last-pull times. Google Sheet tab in Actions, local JSON file in dry runs."""

    def __init__(self, gc=None):
        self.gc = gc
        self.ws = None

    def load(self):
        if self.gc is None:
            if STATE_FILE.exists():
                return json.loads(STATE_FILE.read_text() or "{}")
            return {}
        import sheets_io
        ss = self.gc.open_by_key(config.STATE_SPREADSHEET_ID)
        self.ws = sheets_io.get_or_create_tab(ss, config.STATE_TAB, rows=10, cols=2)
        val = self.ws.acell("A1").value
        try:
            return json.loads(val) if val else {}
        except json.JSONDecodeError:
            print("  state tab unreadable; starting fresh")
            return {}

    def save(self, state):
        text = json.dumps(state, sort_keys=True)
        if self.gc is None:
            STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
            STATE_FILE.write_text(text)
            return
        self.ws.update(values=[[text]], range_name="A1", value_input_option="RAW")


# ------------------------------------------------------------------ output
class SheetOutput:
    def __init__(self, gc=None):
        self.gc = gc

    def read(self, spreadsheet_id, tab, csv_name):
        if self.gc is None:
            p = OUT_DIR / csv_name
            if not p.exists():
                return []
            with p.open(newline="") as f:
                return [coerce(r) for r in csv.reader(f)]
        import sheets_io
        return sheets_io.read_tab(self.gc.open_by_key(spreadsheet_id), tab)

    def write(self, spreadsheet_id, tab, csv_name, grid):
        if self.gc is None:
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            with (OUT_DIR / csv_name).open("w", newline="") as f:
                csv.writer(f).writerows(grid)
            print(f"  wrote {len(grid)} rows to out/{csv_name}")
            return
        import sheets_io
        sheets_io.write_tab(self.gc.open_by_key(spreadsheet_id), tab, grid)
        print(f"  wrote {len(grid)} rows to tab '{tab}'")


def coerce(row):
    out = []
    for v in row:
        if v == "":
            out.append("")
            continue
        try:
            n = float(v)
            out.append(int(n) if n.is_integer() and "." not in v and "e" not in v.lower() else n)
        except ValueError:
            out.append(v)
    return out


def meta_from(api, old_meta):
    if api.last_used is not None or api.last_remaining is not None:
        return sf.meta_rows(num(api.last_used), num(api.last_remaining))
    return old_meta or sf.meta_rows(None, None)


def num(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return v


# ------------------------------------------------------------------ main
def run(api=None, gc=None):
    now = now_utc()
    live = config.WRITE_TO_LIVE_TABS
    props_tab = config.PROPS_TAB_LIVE if live else config.PROPS_TAB_TEST
    game_tab = config.GAME_TAB_LIVE if live else config.GAME_TAB_TEST
    props_ss = config.PROPS_LIVE_SPREADSHEET_ID if live else config.PROPS_SPREADSHEET_ID
    print(f"NBA odds pilot tick at {iso(now)} | target tabs: '{props_tab}', '{game_tab}'"
          f"{' | DRY RUN (CSV only)' if gc is None else ''}{' | FORCED' if config.FORCE else ''}")

    store = StateStore(gc)
    out = SheetOutput(gc)
    state = store.load()
    api = api or OddsApi(os.environ.get("ODDS_API_KEY", ""))

    events = api.events() or []
    events = sorted(events, key=lambda e: (pacing.parse_iso(e["commence_time"]), e["id"]))
    print(f"  {len(events)} NBA events listed")
    order = [e["id"] for e in events]
    listed = set(order)
    failures = []
    pulled_link_events = []

    # ---------------- props ----------------
    decisions = pacing.decide_props(events, state, now, force=config.FORCE)
    old_meta, old_rows = sf.split_existing(out.read(props_ss, props_tab, "player_props.csv"))
    new_rows = {eid: rows for eid, rows in old_rows.items() if eid in listed}
    props_state = {k: v for k, v in state.get("props", {}).items() if k in listed}
    pulled = 0
    for e in events:
        pull, reason = decisions[e["id"]]
        label = f"{e.get('away_team')} @ {e.get('home_team')}"
        if not pull:
            print(f"  props skip  {label}: {reason}")
            continue
        try:
            data = api.event_props(e["id"])
        except OddsApiError as err:
            failures.append(str(err))
            print(f"  props FAIL  {label}: {err}")
            continue
        if isinstance(data, dict):
            pulled_link_events.append(data)
        rows = sf.event_rows(data if isinstance(data, dict) else {})
        props_state[e["id"]] = iso(now)
        pulled += 1
        if rows:
            new_rows[e["id"]] = rows
            print(f"  props pull  {label}: {len(rows)} rows ({reason})")
        else:
            # Nothing posted yet. Keep whatever was there before.
            print(f"  props pull  {label}: no props returned ({reason})")
    if pulled or set(old_rows) - listed:
        grid = sf.build_grid(meta_from(api, old_meta), new_rows, order)
        out.write(props_ss, props_tab, "player_props.csv", grid)
    else:
        print("  props: nothing due, tab left as is")
    state["props"] = props_state

    # ---------------- game odds ----------------
    pull, reason = pacing.decide_game(events, state, now, force=config.FORCE)
    if pull:
        try:
            data = api.game_odds() or []
            if not data:
                # Don't blank the tab on an empty response (empty responses are free).
                print("  game odds: empty response, tab left as is")
                state["game"] = iso(now)
                data = None
            rows_by_event = {}
            for ev in data or []:
                pulled_link_events.append(ev)
                rows_by_event[ev["id"]] = sf.event_rows(ev)
            game_order = [eid for eid in order if eid in rows_by_event] + \
                         [eid for eid in rows_by_event if eid not in listed]
            if data is not None:
                old_meta_g, _ = sf.split_existing(out.read(config.GAME_SPREADSHEET_ID, game_tab, "odds.csv"))
                grid = sf.build_grid(meta_from(api, old_meta_g), rows_by_event, game_order)
                out.write(config.GAME_SPREADSHEET_ID, game_tab, "odds.csv", grid)
                state["game"] = iso(now)
                print(f"  game odds pull: {sum(len(r) for r in rows_by_event.values())} rows ({reason})")
        except OddsApiError as err:
            failures.append(str(err))
            print(f"  game odds FAIL: {err}")
    else:
        print(f"  game odds skip: {reason}")

    if pulled_link_events or listed:
        try:
            links_io.merge_and_save_links(
                links_io.default_links_path(), iso(now), order, pulled_link_events
            )
        except Exception as err:
            print(f"  links JSON write skipped: {err}")

    state["last_tick"] = iso(now)
    store.save(state)
    print(f"Credits used this run: {api.credits_spent} | account used={api.last_used} remaining={api.last_remaining}")
    if failures:
        print(f"{len(failures)} call(s) failed")
        return 1
    return 0


def main():
    gc = None
    if not config.DRY_RUN:
        import sheets_io
        gc = sheets_io.open_client()
    try:
        sys.exit(run(gc=gc))
    except OddsApiError as e:
        print(f"Odds API error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
