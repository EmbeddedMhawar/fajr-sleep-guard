"""Hyprland / Wayland GTK4 Layer-Shell pure-black lock guard + morning wake flow."""

from __future__ import annotations

import ctypes
import datetime as dt
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ctypes.CDLL("libgtk4-layer-shell.so")
import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell  # noqa: E402

from .config import GUARD_STATE_PATH, SCHEDULE_PATH, load_config, load_json, save_json  # noqa: E402
from .scheduler import generate_schedule  # noqa: E402

CSS = b"""
window, .lock-root {
    background-color: #000000;
}
label.lock-msg {
    color: #444444;
    font-size: 18px;
    font-weight: 400;
}
button.wake-btn {
    background-color: #141414;
    color: #e0e0e0;
    border: 1px solid #3a3a3a;
    border-radius: 999px;
    padding: 20px 40px;
    font-size: 18px;
    font-weight: 500;
    min-width: 240px;
    min-height: 70px;
    box-shadow: none;
}
button.wake-btn:hover {
    background-color: #1f1f1f;
    border-color: #666666;
}
"""


def _brightness_get() -> int | None:
    try:
        r = subprocess.run(["brightnessctl", "get"], capture_output=True, text=True, timeout=3)
        if r.returncode == 0:
            return int(r.stdout.strip())
    except Exception:
        pass
    return None


def _brightness_max() -> int:
    try:
        r = subprocess.run(["brightnessctl", "max"], capture_output=True, text=True, timeout=3)
        if r.returncode == 0:
            return max(1, int(r.stdout.strip()))
    except Exception:
        pass
    return 100


def _brightness_set(value: str | int) -> bool:
    try:
        r = subprocess.run(["brightnessctl", "-q", "set", str(value)], capture_output=True, timeout=3)
        return r.returncode == 0
    except Exception:
        return False


def _dpms_off() -> None:
    try:
        subprocess.run(["hyprctl", "dispatch", "dpms", "off"], capture_output=True, timeout=2)
    except Exception:
        pass


def _find_alarm_sound() -> str | None:
    candidates = [
        Path.home() / ".local/share/fajr-alarm/alarm.wav",
        Path("/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga"),
        Path("/usr/share/sounds/freedesktop/stereo/bell.oga"),
    ]
    for c in candidates:
        if c.exists() and c.stat().st_size > 0:
            return str(c)
    return None


def _first_adb_device() -> str | None:
    try:
        r = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=2)
        for line in r.stdout.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                return parts[0]
    except Exception:
        pass
    return None


def _pull_wake_event_from_android(pkg: str) -> dict[str, Any] | None:
    dev = _first_adb_device()
    if not dev:
        return None
    try:
        r = subprocess.run(
            ["adb", "-s", dev, "shell", f"cat /sdcard/Android/data/{pkg}/files/wake_event.json 2>/dev/null"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if r.returncode == 0 and r.stdout.strip().startswith("{"):
            return json.loads(r.stdout.strip())
    except Exception:
        pass
    return None


def _push_wake_event_to_android(pkg: str, payload: dict[str, Any]) -> None:
    dev = _first_adb_device()
    if not dev:
        return
    try:
        remote_dir = f"/sdcard/Android/data/{pkg}/files"
        raw = json.dumps(payload).replace("'", "'\"'\"'")
        subprocess.run(
            ["adb", "-s", dev, "shell", f"mkdir -p {remote_dir} && printf '%s\\n' '{raw}' > {remote_dir}/wake_event.json && am broadcast -a {pkg}.ACTION_SYNC_SCHEDULE -n {pkg}/.ScheduleSyncReceiver >/dev/null 2>&1"],
            check=False,
            capture_output=True,
            timeout=4,
        )
    except Exception:
        pass


class SleepLockDaemon:
    def __init__(self, app: Gtk.Application, test_seconds: int = 0) -> None:
        self.app = app
        self.test_seconds = test_seconds
        self.test_end_mono = time.monotonic() + test_seconds if test_seconds > 0 else 0.0
        self.windows: list[Gtk.Window] = []
        self.labels: list[Gtk.Label] = []
        self.wake_buttons: list[Gtk.Button] = []

        self.is_locked = False
        self.mode = ""  # "black" | "wake"
        self.saved_brightness: int | None = None
        self.last_peek_mono = 0.0
        self.last_adb_poll_mono = 0.0
        self.last_dim_attempt_mono = 0.0
        self.alarm_proc: subprocess.Popen[bytes] | None = None
        self.alarm_started_mono = 0.0
        self.saved_volume: str | None = None
        self.saved_muted: bool | None = None

        self._load_css()
        self._ensure_schedule()
        GLib.timeout_add(300, self._tick)

    def _load_css(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        display = Gdk.Display.get_default()
        if display:
            Gtk.StyleContext.add_provider_for_display(
                display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _ensure_schedule(self) -> dict[str, Any]:
        sched = load_json(SCHEDULE_PATH)
        if not isinstance(sched, dict) or not sched.get("nights"):
            sched = generate_schedule(load_config())
        return sched

    def _load_guard_state(self) -> dict[str, Any]:
        st = load_json(GUARD_STATE_PATH, default={})
        return st if isinstance(st, dict) else {}

    def _build_windows(self, mode: str, lock_msg: str, wake_label: str) -> None:
        self._destroy_windows()
        self.mode = mode
        display = Gdk.Display.get_default()
        monitors = display.get_monitors() if display else None
        n = monitors.get_n_items() if monitors else 1

        for idx in range(max(1, n)):
            win = Gtk.Window(application=self.app)
            win.set_decorated(False)
            win.add_css_class("lock-root")

            Gtk4LayerShell.init_for_window(win)
            Gtk4LayerShell.set_namespace(win, "fajr-sleep-guard")
            Gtk4LayerShell.set_layer(win, Gtk4LayerShell.Layer.OVERLAY)
            Gtk4LayerShell.set_keyboard_mode(win, Gtk4LayerShell.KeyboardMode.EXCLUSIVE)
            Gtk4LayerShell.set_exclusive_zone(win, -1)
            for edge in (
                Gtk4LayerShell.Edge.TOP,
                Gtk4LayerShell.Edge.BOTTOM,
                Gtk4LayerShell.Edge.LEFT,
                Gtk4LayerShell.Edge.RIGHT,
            ):
                Gtk4LayerShell.set_anchor(win, edge, True)
            if monitors and idx < monitors.get_n_items():
                Gtk4LayerShell.set_monitor(win, monitors.get_item(idx))

            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            box.set_valign(Gtk.Align.CENTER)
            box.set_halign(Gtk.Align.CENTER)
            box.add_css_class("lock-root")

            if mode == "wake":
                btn = Gtk.Button(label=wake_label)
                btn.add_css_class("wake-btn")
                btn.connect("clicked", self._on_wake_clicked)
                box.append(btn)
                self.wake_buttons.append(btn)
            else:
                lbl = Gtk.Label(label=lock_msg)
                lbl.add_css_class("lock-msg")
                box.append(lbl)
                self.labels.append(lbl)

            motion = Gtk.EventControllerMotion.new()
            motion.connect("motion", self._on_user_activity)
            win.add_controller(motion)

            key_ctrl = Gtk.EventControllerKey.new()
            key_ctrl.connect("key-pressed", self._on_key_pressed)
            win.add_controller(key_ctrl)

            win.set_child(box)
            win.present()
            self.windows.append(win)

    def _destroy_windows(self) -> None:
        for w in self.windows:
            try:
                w.close()
                w.destroy()
            except Exception:
                pass
        self.windows.clear()
        self.labels.clear()
        self.wake_buttons.clear()
        self.mode = ""

    def _on_user_activity(self, *_args: Any) -> None:
        if not self.is_locked:
            return
        now_m = time.monotonic()
        if now_m - self.last_peek_mono > 0.8:
            _brightness_set("25%" if self.mode == "wake" else "5%")
        self.last_peek_mono = now_m

    def _on_key_pressed(self, *_args: Any) -> bool:
        self._on_user_activity()
        return True

    def _on_wake_clicked(self, *_args: Any) -> None:
        cfg = load_config()
        sched = self._ensure_schedule()
        tz = ZoneInfo(sched.get("timezone", "Africa/Casablanca"))
        now = dt.datetime.now(tz)
        now_ms = int(now.timestamp() * 1000)
        grace_sec = int(cfg.get("post_wake_grace_sec", 30))
        block_min = int(cfg.get("post_wake_block_min", 60))

        night_of = self._recent_past_wake_night(sched, now) or now.date().isoformat()
        grace_until_ms = now_ms + grace_sec * 1000
        block_until_ms = grace_until_ms + block_min * 60_000

        st = self._load_guard_state()
        st.update({
            "wake_night_of": night_of,
            "woken_at_ms": now_ms,
            "grace_until_ms": grace_until_ms,
            "morning_block_until_ms": block_until_ms,
        })
        save_json(GUARD_STATE_PATH, st)
        _push_wake_event_to_android(
            cfg.get("android_package", "com.mhawar.fajrsleepguard"),
            {
                "night_of": night_of,
                "woken_at_ms": now_ms,
                "grace_until_ms": grace_until_ms,
                "morning_block_until_ms": block_until_ms,
            },
        )
        self._exit_lock()

    def _recent_past_wake_night(self, sched: dict[str, Any], now: dt.datetime) -> str | None:
        best_wake: dt.datetime | None = None
        best_night: str | None = None
        for w in sched.get("nights", []):
            wake = dt.datetime.fromisoformat(w["wake_at"])
            if wake <= now and (best_wake is None or wake > best_wake):
                best_wake = wake
                best_night = w["night_of"]
        return best_night

    def _sync_wake_event_if_needed(self, cfg: dict[str, Any], st: dict[str, Any]) -> dict[str, Any]:
        now_m = time.monotonic()
        if now_m - self.last_adb_poll_mono < 3.0:
            return st
        self.last_adb_poll_mono = now_m
        ev = _pull_wake_event_from_android(cfg.get("android_package", "com.mhawar.fajrsleepguard"))
        if ev and ev.get("night_of") and ev.get("morning_block_until_ms"):
            if ev["night_of"] != st.get("wake_night_of") or int(ev["morning_block_until_ms"]) > int(st.get("morning_block_until_ms") or 0):
                st["wake_night_of"] = ev["night_of"]
                st["woken_at_ms"] = ev.get("woken_at_ms", 0)
                st["grace_until_ms"] = ev.get("grace_until_ms", 0)
                st["morning_block_until_ms"] = ev["morning_block_until_ms"]
                save_json(GUARD_STATE_PATH, st)
        return st

    def _determine_lock_mode(self, cfg: dict[str, Any], sched: dict[str, Any], now: dt.datetime) -> str | None:
        if self.test_seconds > 0 and time.monotonic() < self.test_end_mono:
            return "black"

        # 1. Sleep timeframe [bedtime, wake_at)
        for w in sched.get("nights", []):
            bed = dt.datetime.fromisoformat(w["bedtime"])
            wake = dt.datetime.fromisoformat(w["wake_at"])
            if bed <= now < wake:
                return "black"

        # 2. Morning wake-up & 30s grace -> 1h block
        st = self._load_guard_state()
        now_ms = int(now.timestamp() * 1000)

        # Check recent past wake window (within 4 hours after wake_at)
        best_win = None
        best_wake = None
        for w in sched.get("nights", []):
            wake = dt.datetime.fromisoformat(w["wake_at"])
            if wake <= now and (best_wake is None or wake > best_wake):
                best_wake = wake
                best_win = w

        if best_win and best_wake and (now - best_wake) < dt.timedelta(hours=4):
            st = self._sync_wake_event_if_needed(cfg, st)
            if st.get("wake_night_of") != best_win["night_of"]:
                return "wake"

        grace_until = int(st.get("grace_until_ms") or 0)
        block_until = int(st.get("morning_block_until_ms") or 0)
        if grace_until <= now_ms < block_until:
            return "black"
        return None

    def _start_pc_alarm(self) -> None:
        if self.alarm_proc is not None and self.alarm_proc.poll() is None:
            return
        sound = _find_alarm_sound()
        if not sound:
            return
        try:
            r = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True, text=True, timeout=2)
            if r.returncode == 0:
                parts = r.stdout.strip().split()
                if len(parts) >= 2:
                    self.saved_volume = parts[1]
                self.saved_muted = "[MUTED]" in r.stdout
            subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"], capture_output=True, timeout=2)
            subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "1.0"], capture_output=True, timeout=2)
        except Exception:
            pass

        for cmd in (
            ["mpv", "--no-video", "--no-terminal", "--loop=inf", "--volume=100", sound],
            ["ffplay", "-nodisp", "-autoexit", "-loop", "0", "-loglevel", "quiet", sound],
            ["pw-play", sound],
        ):
            try:
                self.alarm_proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.alarm_started_mono = time.monotonic()
                return
            except FileNotFoundError:
                continue

    def _stop_pc_alarm(self) -> None:
        if self.alarm_proc is not None:
            try:
                if self.alarm_proc.poll() is None:
                    self.alarm_proc.send_signal(signal.SIGTERM)
                    self.alarm_proc.wait(timeout=2)
            except Exception:
                try:
                    self.alarm_proc.kill()
                except Exception:
                    pass
            self.alarm_proc = None

        if self.saved_volume is not None:
            try:
                subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", self.saved_volume], capture_output=True, timeout=2)
            except Exception:
                pass
            self.saved_volume = None
        if self.saved_muted is not None:
            try:
                subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if self.saved_muted else "0"], capture_output=True, timeout=2)
            except Exception:
                pass
            self.saved_muted = None

    def _enter_lock(self, mode: str, lock_msg: str, wake_label: str) -> None:
        st = self._load_guard_state()
        if not self.is_locked:
            cur = _brightness_get()
            if cur is not None and cur > 0:
                self.saved_brightness = cur
                st["saved_brightness"] = cur
                save_json(GUARD_STATE_PATH, st)
            elif st.get("saved_brightness"):
                self.saved_brightness = int(st["saved_brightness"])
            else:
                self.saved_brightness = int(_brightness_max() * 0.6)

        self.is_locked = True
        self.last_peek_mono = time.monotonic() if mode == "wake" else 0.0
        self.last_dim_attempt_mono = time.monotonic()
        if mode == "wake":
            _brightness_set("25%")
            self._start_pc_alarm()
        else:
            self._stop_pc_alarm()
            if not _brightness_set(0):
                _dpms_off()
        self._build_windows(mode, lock_msg, wake_label)

    def _exit_lock(self) -> None:
        if not self.is_locked:
            return
        self.is_locked = False
        self._stop_pc_alarm()
        self._destroy_windows()
        restore = self.saved_brightness
        if restore is None or restore <= 0:
            restore = int(_brightness_max() * 0.6)
        _brightness_set(restore)

    def _tick(self) -> bool:
        try:
            cfg = load_config()
            sched = self._ensure_schedule()
            tz = ZoneInfo(sched.get("timezone", "Africa/Casablanca"))
            now = dt.datetime.now(tz)

            desired_mode = self._determine_lock_mode(cfg, sched, now)
            if desired_mode is None:
                if self.is_locked:
                    self._exit_lock()
                if self.test_seconds > 0 and time.monotonic() >= self.test_end_mono:
                    self.app.quit()
                    return False
                return True

            if not self.is_locked or self.mode != desired_mode:
                self._enter_lock(
                    desired_mode,
                    cfg.get("lock_message", "you're free enjoy"),
                    cfg.get("wake_button_label", "I have woken up"),
                )

            if self.mode == "wake":
                # Auto-silence PC alarm after 10 minutes if nobody is at the PC
                if self.alarm_proc is not None and (time.monotonic() - self.alarm_started_mono > 600.0):
                    self._stop_pc_alarm()
            elif self.mode == "black":
                now_m = time.monotonic()
                if (now_m - self.last_peek_mono > 2.5) and (now_m - self.last_dim_attempt_mono > 2.0):
                    self.last_dim_attempt_mono = now_m
                    cur_b = _brightness_get()
                    if cur_b is None or cur_b > 0:
                        if not _brightness_set(0):
                            _dpms_off()
        except Exception as exc:
            print(f"[pc_guard] tick error: {exc}", file=sys.stderr)
        return True


def run_guard(test_seconds: int = 0) -> int:
    app = Gtk.Application(application_id="com.mhawar.fajrsleepguard.pc")
    daemon_holder: list[SleepLockDaemon] = []

    def on_activate(a: Gtk.Application) -> None:
        if not daemon_holder:
            a.hold()
            daemon_holder.append(SleepLockDaemon(a, test_seconds=test_seconds))

    app.connect("activate", on_activate)
    return app.run(None)
