# Adaptive Isha-to-Fajr Scheduling Algorithm

## 1. Configuration Schema (`config.json`)

```json
{
  "city": "Casablanca",
  "country": "Morocco",
  "latitude": 33.5731,
  "longitude": -7.5898,
  "timezone": "Africa/Casablanca",
  "prayer_method": 21,
  "wake_offset_before_fajr_min": 10,
  "isha_wind_down_min": 30,
  "pre_sleep_lock_min": 60,
  "max_target_sleep_min": 510,
  "min_target_sleep_min": 360,
  "max_daily_shift_min": 25,
  "lock_message": "you're free enjoy",
  "wake_button_label": "I have woken up",
  "post_wake_grace_sec": 30,
  "post_wake_block_min": 60
}
```

Every parameter above is editable anytime in `config.json`.

---

## 2. Daily Prayer Time Resolution

1. Fetch 30 days ahead from the Aladhan API (`https://api.aladhan.com/v1/calendarByCity/{year}/{month}?city=...&country=...&method={prayer_method}`) and store in `prayer_cache.json`.
2. Refresh cache whenever `< 7` future days remain.
3. **Offline fallback:** If network is unavailable and a date is missing from `prayer_cache.json`, compute `Fajr` and `Isha` locally using solar declination / equation-of-time astronomical formulas for `(latitude, longitude)` and the configured twilight angles (e.g., Morocco Habous Method 21: Fajr `19°`, Isha `17°`).

---

## 3. Computing Tonight's Window

Given tonight's `isha_dt` and tomorrow morning's `fajr_dt`:

1. **Personal Optimal Sleep Duration (`optimal_sleep_min`):**
   - Compute median duration across the user's highest-scoring nights (`sleep_score >= 95` if `>= 5` nights exist, else `>= 90`), clamped to `[min_target_sleep_min, max_target_sleep_min]`.
2. **Ideal Converged Target:**
   - `ideal_wake = fajr_dt - timedelta(minutes=wake_offset_before_fajr_min)`
   - `earliest_after_isha = isha_dt + timedelta(minutes=isha_wind_down_min)`
   - `ideal_sleep = max(earliest_after_isha, ideal_wake - timedelta(minutes=optimal_sleep_min))`
3. **Circadian-Coupled Tonight Window (Skill Agent or Fallback):**
   - Anchor `bed_anchor` to the median `bedtime` of the last `5` normal nights (`sleep_duration_min >= 240`).
   - Step `desired_sleep` earlier by `<= max_daily_shift_min` (`25 min/day`) toward `ideal_sleep` (the daily Skill agent may refine this based on sleep debt, deep/REM recovery, and score trends).
   - Set `wake_dt = max(ideal_wake, desired_sleep + timedelta(minutes=optimal_sleep_min))` so sleep duration stays near the user's fresh-wake optimum.
   - Set `lock_at = max(earliest_after_isha, desired_sleep - timedelta(minutes=pre_sleep_lock_min))`.
4. **Output (`schedule.json`):**
   ```json
   {
     "generated_at": "2026-11-26T13:10:00+01:00",
     "night_of": "2026-11-26",
     "isha": "2026-11-26T19:22:00+01:00",
     "fajr": "2026-11-27T06:41:00+01:00",
     "bedtime": "2026-11-26T23:39:00+01:00",
     "ideal_bedtime": "2026-11-26T22:01:00+01:00",
     "wake_at": "2026-11-27T06:31:00+01:00",
     "expected_sleep_min": 412,
     "days_to_converge_est": 5,
     "upcoming_7d": [...]
   }
   ```
   Including `upcoming_7d` lets the PC and Phone operate autonomously for up to a week even if sync is offline.

---

## 4. Zero-Bypass Lock & Morning Wake Flow

Shared identically by PC and Phone adapters:
- **Nighttime Lock (`now in [bedtime, wake_at)`):**
  - Screen is off / pure black (`brightness = 0` or `lockNow()`) displaying only `"you're free enjoy"` (`lock_message`), with **no emergency unlock button**.
- **Morning Confirmation (`now >= wake_at`):**
  - Displays one button: **`"I have woken up"`** (`wake_button_label`), ringing the alarm on the phone.
- **Post-Wake Grace & 1-Hour Block (Both Phone & PC):**
  - Confirming `"I have woken up"` sets `grace_until = now + 30s` and `morning_block_until = grace_until + 60 min` (synced between Phone and PC).
  - During `[now, grace_until)`: both devices are unlocked for **30 seconds**.
  - During `[grace_until, morning_block_until)`: both devices lock again with the pure-black `"you're free enjoy"` screen / screen-off for **1 hour**, then unlock for the day.
