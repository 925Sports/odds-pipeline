"""Tip-time pacing decisions. Pure functions, no network, easy to test."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import config


def parse_iso(s):
    """Odds API ISO timestamps look like 2026-12-30T00:10:00Z."""
    if isinstance(s, datetime):
        return s if s.tzinfo else s.replace(tzinfo=timezone.utc)
    s = str(s).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def hours_until(commence, now):
    return (parse_iso(commence) - now).total_seconds() / 3600.0


def props_interval_minutes(hours_to_tip):
    """Minutes between props pulls for a game this far from tip. None = skip."""
    if hours_to_tip <= 0:
        return None  # started
    if config.PROPS_MAX_HOURS_AHEAD is not None and hours_to_tip > config.PROPS_MAX_HOURS_AHEAD:
        return None
    for threshold, minutes in config.PROPS_TIERS:
        if hours_to_tip > threshold:
            return minutes
    return config.PROPS_TIERS[-1][1]


def in_quiet_hours(now):
    h = now.astimezone(ZoneInfo(config.TIMEZONE)).hour
    start, end = config.QUIET_START_HOUR, config.QUIET_END_HOUR
    if start <= end:
        return start <= h < end
    return h >= start or h < end  # wraps midnight


def quiet_blocks(now, commence_times):
    """True if quiet hours apply and no game starts within the override window."""
    if not in_quiet_hours(now):
        return False
    for c in commence_times:
        h = hours_until(c, now)
        if 0 < h <= config.QUIET_OVERRIDE_HOURS:
            return False
    return True


def is_due(last_iso, now, interval_min):
    if not last_iso:
        return True
    elapsed = (now - parse_iso(last_iso)).total_seconds() / 60.0
    return elapsed >= interval_min - config.GRACE_MINUTES


def decide_props(events, state, now, force=False):
    """Return {event_id: (pull: bool, reason: str)} for each listed event."""
    props_state = state.get("props", {})
    upcoming = [e["commence_time"] for e in events if hours_until(e["commence_time"], now) > 0]
    quiet = quiet_blocks(now, upcoming)
    out = {}
    for e in events:
        eid = e["id"]
        h = hours_until(e["commence_time"], now)
        interval = props_interval_minutes(h)
        if interval is None:
            out[eid] = (False, "started" if h <= 0 else "too far ahead")
        elif force:
            out[eid] = (True, "forced")
        elif quiet:
            out[eid] = (False, "quiet hours")
        elif is_due(props_state.get(eid), now, interval):
            out[eid] = (True, f"{h:.1f}h to tip, every {interval} min")
        else:
            out[eid] = (False, f"not due yet (every {interval} min)")
    return out


def game_interval_minutes(events, now):
    """Interval for the bulk game odds call, or None to skip."""
    if not events:
        return None
    future = [hours_until(e["commence_time"], now) for e in events]
    future = [h for h in future if h > 0]
    if future:
        nxt = min(future)
        return config.GAME_NEAR_INTERVAL_MIN if nxt <= config.GAME_NEAR_HOURS else config.GAME_EARLY_INTERVAL_MIN
    # Every listed game has started: keep going for a while so live rows stay fresh.
    last_tip = max(parse_iso(e["commence_time"]) for e in events)
    if now - last_tip <= timedelta(hours=config.GAME_KEEP_LIVE_HOURS):
        return config.GAME_NEAR_INTERVAL_MIN
    return None


def decide_game(events, state, now, force=False):
    interval = game_interval_minutes(events, now)
    if interval is None:
        return (False, "no upcoming games")
    if force:
        return (True, "forced")
    upcoming = [e["commence_time"] for e in events if hours_until(e["commence_time"], now) > 0]
    if quiet_blocks(now, upcoming or [e["commence_time"] for e in events]):
        return (False, "quiet hours")
    if is_due(state.get("game"), now, interval):
        return (True, f"every {interval} min")
    return (False, f"not due yet (every {interval} min)")
