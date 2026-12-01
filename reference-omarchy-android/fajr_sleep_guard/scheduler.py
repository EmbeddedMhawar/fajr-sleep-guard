"""Adaptive data-driven Isha-to-Fajr sleep scheduler."""

from __future__ import annotations

import datetime as dt
import statistics
from typing import Any
from zoneinfo import ZoneInfo

from .config import HISTORY_PATH, SCHEDULE_PATH, load_config, load_json, save_json
from .prayer import ensure_prayer_cache, get_day_prayers


def _parse_clock_min(time_str: str) -> int | None:
    """Parse clock time like '09:14 AM' or '05:31' into minutes since midnight (0..1439)."""
    if not time_str:
        return None
    for fmt in ("%I:%M %p", "%H:%M"):
        try:
            t = dt.datetime.strptime(time_str.strip(), fmt).time()
            return t.hour * 60 + t.minute
        except ValueError:
            pass
    return None


def _parse_bedtime_rel_min(bed_str: str) -> int | None:
    """Minutes relative to midnight: 22:30 -> -90, 01:59 AM -> +119."""
    m = _parse_clock_min(bed_str)
    if m is None:
        return None
    return m - 1440 if m >= 15 * 60 else m


def compute_personal_sleep_profile(history: list[dict[str, Any]], cfg: dict[str, Any]) -> dict[str, Any]:
    """Derive personal optimal sleep duration and recent circadian baselines from history."""
    valid = [
        r for r in history
        if isinstance(r, dict)
        and (r.get("sleep_duration_min") or 0) >= 240
        and r.get("bedtime")
        and r.get("wake_time")
    ]
    min_sleep = int(cfg.get("min_target_sleep_min", 360))
    max_sleep = int(cfg.get("max_target_sleep_min", 510))

    high_score = [r["sleep_duration_min"] for r in valid if (r.get("sleep_score") or 0) >= 90]
    top_score = [r["sleep_duration_min"] for r in valid if (r.get("sleep_score") or 0) >= 95]
    if len(top_score) >= 5:
        optimal_min = round(statistics.median(top_score))
    elif high_score:
        optimal_min = round(statistics.median(high_score))
    elif valid:
        optimal_min = round(statistics.median(r["sleep_duration_min"] for r in valid))
    else:
        optimal_min = 470
    optimal_min = max(min_sleep, min(max_sleep, optimal_min))

    recent = valid[:5]
    bed_rels = [m for m in (_parse_bedtime_rel_min(r["bedtime"]) for r in recent) if m is not None]
    wake_mins = [m for m in (_parse_clock_min(r["wake_time"]) for r in recent) if m is not None]
    bed_anchor_rel = round(statistics.median(bed_rels)) if bed_rels else None
    wake_anchor_min = round(statistics.median(wake_mins)) if wake_mins else None

    return {
        "valid_nights": len(valid),
        "optimal_sleep_min": optimal_min,
        "recent_bed_anchor_rel_min": bed_anchor_rel,
        "recent_wake_anchor_min": wake_anchor_min,
    }


def _resolve_hhmm_for_night(hhmm: str, night_date: dt.date, tz: ZoneInfo, is_wake: bool) -> dt.datetime:
    m = _parse_clock_min(hhmm)
    if m is None:
        raise ValueError(f"Invalid time format: {hhmm!r} (expected HH:MM)")
    base_date = night_date + dt.timedelta(days=1) if (is_wake or m < 15 * 60) else night_date
    return dt.datetime.combine(base_date, dt.time(m // 60, m % 60), tzinfo=tz)


def build_night_window(
    night_date: dt.date,
    cfg: dict[str, Any],
    cache: dict[str, dict[str, str]],
    bed_anchor_rel_min: int | None,
    optimal_sleep_min: int,
    tz: ZoneInfo,
    override_sleep_hhmm: str | None = None,
    override_wake_hhmm: str | None = None,
) -> dict[str, Any]:
    prayers_tonight = get_day_prayers(night_date, cfg, cache)
    prayers_morning = get_day_prayers(night_date + dt.timedelta(days=1), cfg, cache)

    isha_dt = prayers_tonight["isha"]
    fajr_dt = prayers_morning["fajr"]
    ideal_wake = fajr_dt - dt.timedelta(minutes=int(cfg.get("wake_offset_before_fajr_min", 10)))

    earliest_after_isha = isha_dt + dt.timedelta(minutes=int(cfg.get("isha_wind_down_min", 30)))
    pre_lock_min = int(cfg.get("pre_sleep_lock_min", 60))
    max_shift = int(cfg.get("max_daily_shift_min", 25))

    ideal_sleep = max(earliest_after_isha, ideal_wake - dt.timedelta(minutes=optimal_sleep_min))
    ideal_lock_dt = max(earliest_after_isha, ideal_sleep - dt.timedelta(minutes=pre_lock_min))

    morning_midnight = dt.datetime.combine(night_date + dt.timedelta(days=1), dt.time(0, 0), tzinfo=tz)

    if override_sleep_hhmm and override_wake_hhmm:
        desired_sleep = max(earliest_after_isha, _resolve_hhmm_for_night(override_sleep_hhmm, night_date, tz, False))
        wake_dt = max(ideal_wake, _resolve_hhmm_for_night(override_wake_hhmm, night_date, tz, True))
    else:
        if bed_anchor_rel_min is None:
            desired_sleep = ideal_sleep
        else:
            anchor_sleep_dt = morning_midnight + dt.timedelta(minutes=bed_anchor_rel_min)
            if anchor_sleep_dt <= ideal_sleep:
                desired_sleep = ideal_sleep
            else:
                desired_sleep = max(ideal_sleep, anchor_sleep_dt - dt.timedelta(minutes=max_shift))
        wake_dt = max(ideal_wake, desired_sleep + dt.timedelta(minutes=optimal_sleep_min))

    lock_dt = max(earliest_after_isha, desired_sleep - dt.timedelta(minutes=pre_lock_min))
    expected_sleep_min = max(0, int((wake_dt - desired_sleep).total_seconds() // 60))

    return {
        "night_of": night_date.strftime("%Y-%m-%d"),
        "isha": isha_dt.replace(microsecond=0).isoformat(),
        "fajr": fajr_dt.replace(microsecond=0).isoformat(),
        "ideal_wake_at": ideal_wake.replace(microsecond=0).isoformat(),
        "wake_at": wake_dt.replace(microsecond=0).isoformat(),
        "ideal_sleep_at": ideal_sleep.replace(microsecond=0).isoformat(),
        "desired_sleep_at": desired_sleep.replace(microsecond=0).isoformat(),
        "ideal_bedtime": ideal_lock_dt.replace(microsecond=0).isoformat(),
        "bedtime": lock_dt.replace(microsecond=0).isoformat(),
        "expected_sleep_min": expected_sleep_min,
        "prayer_source": prayers_morning["source"],
        "source": "skill-agent" if (override_sleep_hhmm and override_wake_hhmm) else "adaptive-fallback",
    }


def generate_schedule(
    cfg: dict[str, Any] | None = None,
    tonight_sleep_hhmm: str | None = None,
    tonight_wake_hhmm: str | None = None,
) -> dict[str, Any]:
    if cfg is None:
        cfg = load_config()
    tz = ZoneInfo(cfg.get("timezone", "Africa/Casablanca"))
    now = dt.datetime.now(tz)
    cache = ensure_prayer_cache(cfg, days_ahead=30)
    history = load_json(HISTORY_PATH, default=[])
    if not isinstance(history, list):
        history = []

    profile = compute_personal_sleep_profile(history, cfg)
    optimal_sleep_min = profile["optimal_sleep_min"]
    cur_bed_anchor = profile["recent_bed_anchor_rel_min"]
    max_shift = int(cfg.get("max_daily_shift_min", 25))

    today = now.date()
    nights: list[dict[str, Any]] = []

    for offset in range(-1, 10):
        nd = today + dt.timedelta(days=offset)
        if offset == 0 and tonight_sleep_hhmm and tonight_wake_hhmm:
            w = build_night_window(
                nd, cfg, cache, cur_bed_anchor, optimal_sleep_min, tz,
                override_sleep_hhmm=tonight_sleep_hhmm,
                override_wake_hhmm=tonight_wake_hhmm,
            )
            # Project subsequent offline days starting from the agent's chosen bedtime
            chosen_sleep = dt.datetime.fromisoformat(w["desired_sleep_at"])
            next_mid = dt.datetime.combine(nd + dt.timedelta(days=1), dt.time(0, 0), tzinfo=tz)
            cur_bed_anchor = int((chosen_sleep - next_mid).total_seconds() // 60)
        else:
            w = build_night_window(nd, cfg, cache, cur_bed_anchor, optimal_sleep_min, tz)
            if offset >= 0 and cur_bed_anchor is not None:
                sleep_dt = dt.datetime.fromisoformat(w["desired_sleep_at"])
                ideal_sleep_dt = dt.datetime.fromisoformat(w["ideal_sleep_at"])
                if sleep_dt > ideal_sleep_dt:
                    cur_bed_anchor -= max_shift
        nights.append(w)

    yesterday_win = nights[0]
    tonight_win = nights[1]
    primary = yesterday_win if now < dt.datetime.fromisoformat(yesterday_win["wake_at"]) else tonight_win

    wake_dt = dt.datetime.fromisoformat(tonight_win["wake_at"])
    ideal_wake_dt = dt.datetime.fromisoformat(tonight_win["ideal_wake_at"])
    gap_min = max(0, int((wake_dt - ideal_wake_dt).total_seconds() // 60))
    days_to_converge = (gap_min + max_shift - 1) // max_shift if max_shift > 0 and gap_min > 0 else 0

    schedule = {
        "generated_at": now.replace(microsecond=0).isoformat(),
        "timezone": cfg.get("timezone", "Africa/Casablanca"),
        "city": cfg.get("city", "Casablanca"),
        "country": cfg.get("country", "Morocco"),
        "optimal_sleep_min": optimal_sleep_min,
        "recent_bed_anchor_rel_min": profile["recent_bed_anchor_rel_min"],
        "recent_wake_anchor_min": profile["recent_wake_anchor_min"],
        "days_to_converge_est": days_to_converge,
        "lock_message": cfg.get("lock_message", "you're free enjoy"),
        "post_wake_grace_sec": int(cfg.get("post_wake_grace_sec", 30)),
        "post_wake_block_min": int(cfg.get("post_wake_block_min", 60)),
        "active_window": primary,
        "tonight": tonight_win,
        "nights": nights,
    }
    save_json(SCHEDULE_PATH, schedule)
    return schedule
