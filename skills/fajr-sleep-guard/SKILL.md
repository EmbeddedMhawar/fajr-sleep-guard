---
name: fajr-sleep-guard
description: >-
  Design, deploy, and daily-optimize an automated sleep-consistency and Fajr
  wake-up system across the user's PC and phone. Use when setting up sleep
  tracking ingestion, pure-black zero-bypass lock enforcement on any OS,
  morning wake confirmation (30s grace then 1h block), or daily sleep
  optimization from wearable data to always wake up fresh toward Fajr.
---

# Fajr Sleep Guard

Two modes: **Setup Mode** (first-time installation on any PC/phone/tracker) and **Daily Fresh-Wake Optimization Mode** (used by the daily scheduled automation or on demand to pick tonight's optimal sleep & wake times from real sleep data).

---

## Mode A: Daily Fresh-Wake Optimization (When Already Installed)

Run this workflow whenever triggered by the daily automation or asked to optimize tonight's schedule:

1. **Pull Raw Data & Context:**
   - Run `fajr-sleep-sync --sync-only` (if the phone is unavailable or already synced today, run `fajr-sleep-sync --sync-only --no-zepp`) and read `~/.local/share/fajr-sleep-guard/sleep_history.json` (last 14–90 days) as needed.
2. **Analyze Personal Freshness Signals:**
   - **Personal Optimal Duration:** Derive the user's true sweet-spot duration from their highest-scoring nights (`sleep_score >= 95`, falling back to `>= 90` median) rather than assuming a generic fixed number like `8h 30m`.
   - **Circadian Onset & Wake Trend:** Inspect the last 5–7 nights' actual `bedtime` and `wake_time` (ignoring single-day noise; notice if oversleeping `9h+` lowered scores or delayed next-night onset).
   - **Sleep Debt & Quality:** Check `deep_sleep_pct`, `rem_pct`, `awake_min`, and yesterday's shortfall/surplus vs. personal optimal duration.
   - **Isha-to-Fajr Bounds:** Read `earliest_lock_after_isha` (`Isha + 30m`) and `ideal_wake_before_fajr` (`Fajr - 10m`).
3. **Choose Tonight's Optimal Times (to Wake Up Fresh & Shift Smoothly):**
   - Pick `desired_sleep` realistic for the user's current circadian onset (typically `15–30 min` earlier than their recent 4–5 day onset baseline, or slightly earlier if carrying real sleep debt—never forcing an impossible `>60–90 min` jump that leaves them lying awake).
   - Pick `wake` = `desired_sleep + optimal_sleep_min` (adjusted slightly for sleep debt recovery or ~90m cycle alignment, stepping smoothly toward `Fajr - 10m`, clamped `>= Fajr - 10m` once converged).
   - Ensure `lock_at` (`desired_sleep - 60m`) is `>= Isha + 30m`.
4. **Apply & Verify:**
   - Run `fajr-sleep-sync --no-zepp --sleep HH:MM --wake HH:MM` (24h format) to write `schedule.json` and push it to the phone (`schedule.json` + Fajr wake alarm).
   - Run `fajr-sleep-status` and concisely report today's synced sleep, why these times were chosen, and tonight's `Lock` / `Sleep` / `Wake` schedule.

**Completion criterion:** Latest sleep data is inspected, `fajr-sleep-sync --no-zepp --sleep ... --wake ...` succeeded, and `fajr-sleep-status` confirms the updated active window.

---

## Mode B: First-Time Setup (Any OS / Phone / Tracker)

### Step 1: Confirm Defaults vs. Custom Rules

Present the recommended contract below and ask whether to **use defaults (editable anytime in `config.json`)** or **customize from scratch**:
- **Wake Target:** `Fajr - 10 min`, with an auto-scheduled alarm on the phone.
- **Bedtime Goal (Isha-to-Fajr Maximization):** Maximize sleep between `Isha + 30 min` and `Fajr - 10 min`, using the user's data-derived optimal duration (or `7h 50m–8h 30m` ceiling in winter). In summer when nights shrink, sleep anchors right after Isha.
- **1-Hour Pre-Sleep Screen Lock:** PC and phone lock **1 hour before desired sleep time** (`pre_sleep_lock_min = 60`, never earlier than `Isha + 30 min`).
- **Effortless Gradual Shift:** Step circadian onset and wake earlier gradually (`~20–30 min/day`) based on real sleep data—never an abrupt multi-hour jump.
- **Pure-Black Zero-Bypass Lock (Phone & PC):** Right at lock time, screens go **off / pure black** showing only `"you're free enjoy"` with **no emergency button**.
- **Morning Wake Flow (Phone & PC):** At wake time, the alarm/screen displays one button **`"I have woken up"`**. Tapping it grants **30 seconds** of usage, then locks **both Phone and PC** with the pure-black `"you're free enjoy"` screen for **1 hour** before unlocking for the day. Incoming phone calls and alarms always ring through.

### Step 2: Probe Environment

Inspect PC OS/display (`Linux Wayland/X11`, `macOS`, `Windows`), ask/detect Phone OS (`Android`, `iOS`) and sleep source (`Zepp Life`, `Health Connect`, `Apple Health`, `Garmin`, `Fitbit`, `Oura`, or manual), and confirm city/prayer method (`Method 21` Morocco Habous, `ISNA`, `MWL`, etc.).

### Step 3: Load References & Deploy

Read [`references/algorithm.md`](references/algorithm.md) and [`references/platform-adapters.md`](references/platform-adapters.md) (or reuse `../../reference-omarchy-android/` on Omarchy/Hyprland + Android + Zepp Life). Build the sleep collector, scheduler + daily optimization automation, PC lock guard, and phone lock/alarm app, then verify live.
