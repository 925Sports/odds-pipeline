#!/usr/bin/env python3
"""Run the ported NBA Google Apps Script processing chain (TEST tabs only).

Every step writes ONLY to a '<TAB> TEST' tab so live tabs and downstream
consumers (betting dashboard, nba-dfs-data / NBA Tools) are never touched.
Zero Odds API credits are used by this chain.
"""
import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import config
import sheets_io
from chain import (
    cheat_sheet,
    combine_props,
    combo_data,
    dfs_cheat_sheet,
    drafttable,
    final_projections,
    lineups,
    pp_combo,
    prizepicks,
    projections,
    ud_filter,
)
from chain.sheets_helper import SheetsStore, StepSkipped

CT = ZoneInfo("America/Chicago")

# Ordered in dependency order
STEPS = [
    ("drafttable", drafttable.run),
    ("combine_props", combine_props.run),
    ("ud_filter", ud_filter.run),
    ("prizepicks", prizepicks.run),
    ("projections", projections.run),
    ("combo_data", combo_data.run),
    ("final_projections", final_projections.run),
    ("cheat_sheet", cheat_sheet.run),
    ("lineups", lineups.run),
    ("dfs_cheat_sheet", dfs_cheat_sheet.run),
    ("pp_combo", pp_combo.run),
]


def in_quiet_hours(now_utc: datetime) -> bool:
    h = now_utc.astimezone(CT).hour
    return config.QUIET_START_HOUR <= h < config.QUIET_END_HOUR


def run_chain(
    store: SheetsStore,
    now_utc: datetime | None = None,
    force: bool = False,
    only_steps: list[str] | None = None,
) -> dict:
    now = now_utc or datetime.now(timezone.utc)
    ts = now.astimezone(CT).strftime("%Y-%m-%d %H:%M CT")
    if not force and in_quiet_hours(now):
        print(f"NBA chain tick at {ts}: quiet hours (2-6 AM CT), skipping")
        return {"ok": [], "skipped": [], "failed": [], "quiet": True}

    selected = set(only_steps) if only_steps else None
    ok, skipped, failed = [], [], []
    print(f"NBA chain tick at {ts} | TEST tabs only{' | FORCED' if force else ''}")

    for name, fn in STEPS:
        if selected is not None and name not in selected:
            continue
        try:
            res = fn(store)
            tab = res.get("tab", "?")
            rows = res.get("rows", 0)
            print(f"  OK    {name:18s} -> '{tab}' ({rows} rows)")
            ok.append((name, res))
        except StepSkipped as e:
            print(f"  SKIP  {name:18s}: {e}")
            skipped.append((name, str(e)))
        except Exception as e:
            print(f"  FAIL  {name:18s}: {e}")
            failed.append((name, str(e)))

    print(f"Summary: {len(ok)} ok, {len(skipped)} skipped, {len(failed)} failed")
    return {"ok": ok, "skipped": skipped, "failed": failed, "quiet": False}


def main():
    force = config.env_flag("FORCE", False)
    raw_steps = os.environ.get("STEPS", "").strip()
    only_steps = [s.strip() for s in raw_steps.split(",") if s.strip()] if raw_steps else None
    gc = sheets_io.open_client()
    store = SheetsStore(gc)
    summary = run_chain(store, force=force, only_steps=only_steps)
    sys.exit(1 if summary["failed"] else 0)


if __name__ == "__main__":
    main()
