package com.mhawar.fajrsleepguard;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.util.ArrayList;
import java.util.List;

public final class SleepScheduleStore {
    private static final String PREFS = "fsg_prefs";
    private static final String KEY_TEST_UNTIL = "test_until_ms";
    private static final String KEY_ALARM_RINGING = "alarm_ringing";
    private static final String KEY_WAKE_NIGHT_OF = "wake_night_of";
    private static final String KEY_GRACE_UNTIL = "grace_until_ms";
    private static final String KEY_MORNING_BLOCK_UNTIL = "morning_block_until_ms";

    public static final int DEFAULT_POST_WAKE_GRACE_SEC = 30;
    public static final int DEFAULT_POST_WAKE_BLOCK_MIN = 60;

    public static final class NightWindow {
        public String nightOf;
        public long ishaMs;
        public long bedtimeMs;
        public long wakeAtMs;
        public long fajrMs;
    }

    private SleepScheduleStore() {}

    public static void syncFromExternalFiles(Context ctx) {
        File extDir = ctx.getExternalFilesDir(null);
        if (extDir == null) return;
        for (String name : new String[]{"schedule.json", "config.json"}) {
            File src = new File(extDir, name);
            if (src.exists() && src.isFile() && src.length() > 0) {
                copyFile(src, new File(ctx.getFilesDir(), name));
            }
        }
        syncWakeEventFromExternal(ctx);
    }

    private static void syncWakeEventFromExternal(Context ctx) {
        File extDir = ctx.getExternalFilesDir(null);
        if (extDir == null) return;
        File f = new File(extDir, "wake_event.json");
        if (!f.exists() || f.length() == 0) return;
        String raw = readFile(f);
        if (raw == null) return;
        try {
            JSONObject o = new JSONObject(raw);
            String nightOf = o.optString("night_of", "");
            long graceUntil = o.optLong("grace_until_ms", 0L);
            long blockUntil = o.optLong("morning_block_until_ms", 0L);
            if (!nightOf.isEmpty() && blockUntil > 0L) {
                SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
                long existingBlock = sp.getLong(KEY_MORNING_BLOCK_UNTIL, 0L);
                if (!nightOf.equals(sp.getString(KEY_WAKE_NIGHT_OF, "")) || blockUntil > existingBlock) {
                    sp.edit()
                            .putString(KEY_WAKE_NIGHT_OF, nightOf)
                            .putLong(KEY_GRACE_UNTIL, graceUntil)
                            .putLong(KEY_MORNING_BLOCK_UNTIL, blockUntil)
                            .apply();
                }
            }
        } catch (Exception ignored) {}
    }

    private static void copyFile(File src, File dst) {
        try (FileInputStream in = new FileInputStream(src);
             FileOutputStream out = new FileOutputStream(dst)) {
            byte[] buf = new byte[4096];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
        } catch (Exception ignored) {}
    }

    private static String readJsonText(Context ctx, String name) {
        File extDir = ctx.getExternalFilesDir(null);
        if (extDir != null) {
            File ext = new File(extDir, name);
            if (ext.exists() && ext.length() > 0) {
                String s = readFile(ext);
                if (s != null) return s;
            }
        }
        File internal = new File(ctx.getFilesDir(), name);
        return internal.exists() ? readFile(internal) : null;
    }

    private static String readFile(File f) {
        try (FileInputStream in = new FileInputStream(f);
             ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[4096];
            int n;
            while ((n = in.read(buf)) > 0) {
                out.write(buf, 0, n);
            }
            return out.toString(StandardCharsets.UTF_8.name());
        } catch (Exception e) {
            return null;
        }
    }

    public static int getPostWakeGraceSec(Context ctx) {
        try {
            String raw = readJsonText(ctx, "config.json");
            if (raw != null) {
                return new JSONObject(raw).optInt("post_wake_grace_sec", DEFAULT_POST_WAKE_GRACE_SEC);
            }
        } catch (Exception ignored) {}
        return DEFAULT_POST_WAKE_GRACE_SEC;
    }

    public static int getPostWakeBlockMin(Context ctx) {
        try {
            String raw = readJsonText(ctx, "config.json");
            if (raw != null) {
                return new JSONObject(raw).optInt("post_wake_block_min", DEFAULT_POST_WAKE_BLOCK_MIN);
            }
        } catch (Exception ignored) {}
        return DEFAULT_POST_WAKE_BLOCK_MIN;
    }

    public static String getLockMessage(Context ctx) {
        try {
            String raw = readJsonText(ctx, "config.json");
            if (raw != null) {
                return new JSONObject(raw).optString("lock_message", "you're free enjoy");
            }
        } catch (Exception ignored) {}
        return "you're free enjoy";
    }

    public static List<NightWindow> loadWindows(Context ctx) {
        List<NightWindow> out = new ArrayList<>();
        try {
            String raw = readJsonText(ctx, "schedule.json");
            if (raw != null) {
                JSONObject root = new JSONObject(raw);
                JSONArray arr = root.optJSONArray("nights");
                if (arr != null) {
                    for (int i = 0; i < arr.length(); i++) {
                        JSONObject o = arr.getJSONObject(i);
                        NightWindow w = new NightWindow();
                        w.nightOf = o.getString("night_of");
                        w.ishaMs = Instant.parse(o.getString("isha")).toEpochMilli();
                        w.bedtimeMs = Instant.parse(o.getString("bedtime")).toEpochMilli();
                        w.wakeAtMs = Instant.parse(o.getString("wake_at")).toEpochMilli();
                        w.fajrMs = Instant.parse(o.getString("fajr")).toEpochMilli();
                        out.add(w);
                    }
                }
            }
        } catch (Exception ignored) {}

        if (out.isEmpty()) {
            out.addAll(computeOfflineFallbackWindows(ctx));
        }
        return out;
    }

    private static List<NightWindow> computeOfflineFallbackWindows(Context ctx) {
        double lat = 33.5883;
        double lon = -7.6114;
        String tzId = "Africa/Casablanca";
        int wakeOffsetMin = 10;
        int ishaWindDownMin = 30;
        int maxSleepMin = 470;
        int preLockMin = 60;
        try {
            String cfgRaw = readJsonText(ctx, "config.json");
            if (cfgRaw != null) {
                JSONObject cfg = new JSONObject(cfgRaw);
                lat = cfg.optDouble("latitude", lat);
                lon = cfg.optDouble("longitude", lon);
                tzId = cfg.optString("timezone", tzId);
                wakeOffsetMin = cfg.optInt("wake_offset_before_fajr_min", wakeOffsetMin);
                ishaWindDownMin = cfg.optInt("isha_wind_down_min", ishaWindDownMin);
                maxSleepMin = cfg.optInt("max_target_sleep_min", maxSleepMin);
                preLockMin = cfg.optInt("pre_sleep_lock_min", preLockMin);
            }
        } catch (Exception ignored) {}

        ZoneId tz = ZoneId.of(tzId);
        LocalDate today = LocalDate.now(tz);
        List<NightWindow> list = new ArrayList<>();
        for (int offset = -1; offset <= 2; offset++) {
            LocalDate nd = today.plusDays(offset);
            long[] tonight = computeSolarTwilightEpoch(nd, lat, lon);
            long[] morning = computeSolarTwilightEpoch(nd.plusDays(1), lat, lon);
            long ishaMs = tonight[1];
            long fajrMs = morning[0];
            long wakeMs = fajrMs - wakeOffsetMin * 60_000L;
            long earliestBed = ishaMs + ishaWindDownMin * 60_000L;
            long desiredSleep = Math.max(earliestBed, wakeMs - maxSleepMin * 60_000L);
            NightWindow w = new NightWindow();
            w.nightOf = nd.toString();
            w.ishaMs = ishaMs;
            w.fajrMs = fajrMs;
            w.wakeAtMs = wakeMs;
            w.bedtimeMs = Math.max(earliestBed, desiredSleep - preLockMin * 60_000L);
            list.add(w);
        }
        return list;
    }

    private static long[] computeSolarTwilightEpoch(LocalDate date, double lat, double lon) {
        int a = (14 - date.getMonthValue()) / 12;
        int y = date.getYear() + 4800 - a;
        int m = date.getMonthValue() + 12 * a - 3;
        int jd = date.getDayOfMonth() + (153 * m + 2) / 5 + 365 * y + y / 4 - y / 100 + y / 400 - 32045;
        double d = jd - 2451545.0;
        double g = Math.toRadians((357.529 + 0.98560028 * d) % 360.0);
        double q = (280.459 + 0.98564736 * d) % 360.0;
        double L = Math.toRadians((q + 1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) % 360.0);
        double e = Math.toRadians(23.439 - 0.00000036 * d);
        double ra = (Math.toDegrees(Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L))) / 15.0) % 24.0;
        if (ra < 0) ra += 24.0;
        double decl = Math.asin(Math.sin(e) * Math.sin(L));
        double eqT = (q / 15.0) - ra;
        if (eqT > 12) eqT -= 24;
        else if (eqT < -12) eqT += 24;
        double solarNoonUtc = 12.0 - eqT - (lon / 15.0);

        double fajrH = solarNoonUtc - hourAngle(lat, decl, 19.0);
        double ishaH = solarNoonUtc + hourAngle(lat, decl, 17.0);

        long baseUtc = ZonedDateTime.of(date.getYear(), date.getMonthValue(), date.getDayOfMonth(),
                0, 0, 0, 0, ZoneId.of("UTC")).toInstant().toEpochMilli();
        return new long[]{
                baseUtc + Math.round(fajrH * 3600_000.0),
                baseUtc + Math.round(ishaH * 3600_000.0)
        };
    }

    private static double hourAngle(double latDeg, double declRad, double angleDeg) {
        double latR = Math.toRadians(latDeg);
        double num = -Math.sin(Math.toRadians(angleDeg)) - Math.sin(latR) * Math.sin(declRad);
        double den = Math.cos(latR) * Math.cos(declRad);
        double cosH = Math.max(-1.0, Math.min(1.0, num / den));
        return Math.toDegrees(Math.acos(cosH)) / 15.0;
    }

    public static void confirmWokenUp(Context ctx) {
        long now = System.currentTimeMillis();
        int graceSec = getPostWakeGraceSec(ctx);
        int blockMin = getPostWakeBlockMin(ctx);
        long graceUntil = now + graceSec * 1000L;
        long blockUntil = graceUntil + blockMin * 60_000L;

        NightWindow current = getMostRecentPastWakeWindow(ctx, now);
        String nightOf = current != null ? current.nightOf : LocalDate.now().minusDays(1).toString();

        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        sp.edit()
                .putString(KEY_WAKE_NIGHT_OF, nightOf)
                .putLong(KEY_GRACE_UNTIL, graceUntil)
                .putLong(KEY_MORNING_BLOCK_UNTIL, blockUntil)
                .apply();

        writeWakeEventExternal(ctx, nightOf, now, graceUntil, blockUntil);
    }

    private static void writeWakeEventExternal(Context ctx, String nightOf, long wokenMs, long graceUntilMs, long blockUntilMs) {
        File extDir = ctx.getExternalFilesDir(null);
        if (extDir == null) return;
        try {
            extDir.mkdirs();
            JSONObject o = new JSONObject();
            o.put("night_of", nightOf);
            o.put("woken_at_ms", wokenMs);
            o.put("grace_until_ms", graceUntilMs);
            o.put("morning_block_until_ms", blockUntilMs);
            File out = new File(extDir, "wake_event.json");
            try (FileOutputStream fos = new FileOutputStream(out)) {
                fos.write((o.toString(2) + "\n").getBytes(StandardCharsets.UTF_8));
            }
        } catch (Exception ignored) {}
    }

    private static NightWindow getMostRecentPastWakeWindow(Context ctx, long nowMs) {
        NightWindow best = null;
        for (NightWindow w : loadWindows(ctx)) {
            if (w.wakeAtMs <= nowMs && (best == null || w.wakeAtMs > best.wakeAtMs)) {
                best = w;
            }
        }
        return best;
    }

    public static boolean isLockActive(Context ctx, long nowMs) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        if (nowMs < sp.getLong(KEY_TEST_UNTIL, 0L)) {
            return true;
        }
        // 1. Sleep timeframe [bedtime, wake_at)
        for (NightWindow w : loadWindows(ctx)) {
            if (nowMs >= w.bedtimeMs && nowMs < w.wakeAtMs) {
                return true;
            }
        }
        // 2. Morning post-wake flow: 30s grace -> 1h block
        long graceUntil = sp.getLong(KEY_GRACE_UNTIL, 0L);
        long blockUntil = sp.getLong(KEY_MORNING_BLOCK_UNTIL, 0L);
        return nowMs >= graceUntil && nowMs < blockUntil;
    }

    public static boolean isAwaitingWakeConfirm(Context ctx, long nowMs) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String wokenNight = sp.getString(KEY_WAKE_NIGHT_OF, "");
        NightWindow recent = getMostRecentPastWakeWindow(ctx, nowMs);
        if (recent == null) return false;
        if (recent.nightOf.equals(wokenNight)) return false;
        // Within 4 hours after wake_at if user hasn't tapped "I have woken up" yet
        return nowMs >= recent.wakeAtMs && nowMs < recent.wakeAtMs + 4 * 3600_000L;
    }

    public static NightWindow getNextWakeWindow(Context ctx, long nowMs) {
        NightWindow best = null;
        for (NightWindow w : loadWindows(ctx)) {
            if (w.wakeAtMs > nowMs && (best == null || w.wakeAtMs < best.wakeAtMs)) {
                best = w;
            }
        }
        return best;
    }

    public static void startTestLock(Context ctx, int seconds) {
        long until = System.currentTimeMillis() + seconds * 1000L;
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putLong(KEY_TEST_UNTIL, until).apply();
    }

    public static void clearTestLock(Context ctx) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putLong(KEY_TEST_UNTIL, 0L).apply();
    }

    public static void setAlarmRinging(Context ctx, boolean ringing) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean(KEY_ALARM_RINGING, ringing).apply();
    }

    public static boolean isAlarmRinging(Context ctx) {
        return ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean(KEY_ALARM_RINGING, false);
    }

    public static long getMorningBlockRemainingSec(Context ctx, long nowMs) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        long graceUntil = sp.getLong(KEY_GRACE_UNTIL, 0L);
        long blockUntil = sp.getLong(KEY_MORNING_BLOCK_UNTIL, 0L);
        if (nowMs < graceUntil) return 0L;
        return Math.max(0L, (blockUntil - nowMs) / 1000L);
    }

    public static long getGraceRemainingSec(Context ctx, long nowMs) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        long graceUntil = sp.getLong(KEY_GRACE_UNTIL, 0L);
        return Math.max(0L, (graceUntil - nowMs) / 1000L);
    }
}
