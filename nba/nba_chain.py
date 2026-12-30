#!/usr/bin/env python3
"""Run the ported NBA Google Apps Script processing chain.

By default every step writes ONLY to a '<TAB> TEST' tab. Set CHAIN_WRITE_LIVE=true
to write the existing live tabs in place. That switch is off unless enabled.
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

# Upstream steps whose output this step reads.
DEPENDS = {
    "drafttable": (),
    "ud_filter": (),
    "prizepicks": (),
    "projections": (),
    "combine_props": ("prizepicks", "ud_filter"),
    "combo_data": ("projections", "ud_filter"),
    "final_projections": ("projections", "combo_data", "drafttable"),
    "cheat_sheet": ("combine_props", "combo_data", "drafttable", "final_projections"),
    "lineups": ("final_projections",),
    "dfs_cheat_sheet": ("cheat_sheet", "final_projections", "lineups", "ud_filter"),
    "pp_combo": ("prizepicks", "combo_data", "lineups", "final_projections", "ud_filter"),
}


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
    bad: dict[str, str] = {}
    mode = "LIVE tabs in place" if getattr(store, "write_live", False) else "TEST tabs only"
    print(f"NBA chain tick at {ts} | {mode}{' | FORCED' if force else ''}")

    for name, fn in STEPS:
        if selected is not None and name not in selected:
            continue
        blockers = [d for d in DEPENDS.get(name, ()) if d in bad]
        if blockers:
            reason = "upstream step failed or was skipped: " + ", ".join(blockers)
            print(f"  SKIP  {name:18s}: {reason}")
            skipped.append((name, reason))
            bad[name] = reason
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
            bad[name] = str(e)
        except Exception as e:
            print(f"  FAIL  {name:18s}: {e}")
            failed.append((name, str(e)))
            bad[name] = str(e)

    print(f"Summary: {len(ok)} ok, {len(skipped)} skipped, {len(failed)} failed")
    if skipped:
        print("Skipped steps: " + ", ".join(name for name, _ in skipped))
    if failed:
        print("Failed steps: " + ", ".join(name for name, _ in failed))
    ids = getattr(store, "tab_ids", [])
    if ids:
        print("Tab gids:")
        for _sid, title, gid in ids:
            print(f"  {title}: {gid}")
    if not getattr(store, "write_live", False) and hasattr(store, "list_cached_test_tabs"):
        written = {(sid, title) for sid, title, _gid in ids}
        for sid, title, gid in store.list_cached_test_tabs():
            if (sid, title) not in written:
                print(f"  gid {title}: {gid} (existing tab; not written this run)")
    return {"ok": ok, "skipped": skipped, "failed": failed, "quiet": False}


def main():
    force = config.env_flag("FORCE", False)
    write_live = config.env_flag("CHAIN_WRITE_LIVE", False)
    raw_steps = os.environ.get("STEPS", "").strip()
    only_steps = [s.strip() for s in raw_steps.split(",") if s.strip()] if raw_steps else None
    gc = sheets_io.open_client()
    store = SheetsStore(gc, write_live=write_live)
    summary = run_chain(store, force=force, only_steps=only_steps)
    export_failed = False
    export_path = os.environ.get("DFS_CSV_PATH", "").strip()
    if export_path and not summary.get("quiet"):
        from pathlib import Path
        from export_dfs_csv import export_dfs_csv
        try:
            export_dfs_csv(store, summary, Path(export_path))
        except Exception as e:
            print(f"DFS CSV export failed: {e}")
            export_failed = True
    sys.exit(1 if summary["failed"] or export_failed else 0)


if __name__ == "__main__":
    main()
