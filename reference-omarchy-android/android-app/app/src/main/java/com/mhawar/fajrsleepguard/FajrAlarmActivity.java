package com.mhawar.fajrsleepguard;

import android.app.Activity;
import android.content.Context;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioAttributes;
import android.media.Ringtone;
import android.media.RingtoneManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.view.Gravity;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

public class FajrAlarmActivity extends Activity {
    private Ringtone ringtone;
    private Vibrator vibrator;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setShowWhenLocked(true);
        setTurnScreenOn(true);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        SleepScheduleStore.setAlarmRinging(this, true);
        SleepScheduleStore.clearTestLock(this);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setBackgroundColor(Color.BLACK);
        root.setPadding(64, 64, 64, 64);

        TextView title = new TextView(this);
        title.setText("Fajr Wake-Up");
        title.setTextColor(Color.WHITE);
        title.setTextSize(28f);
        title.setGravity(Gravity.CENTER);

        TextView sub = new TextView(this);
        sub.setText("Confirm to get 30s, then 1h screen-free morning");
        sub.setTextColor(Color.parseColor("#888888"));
        sub.setTextSize(14f);
        sub.setGravity(Gravity.CENTER);
        sub.setPadding(0, 16, 0, 64);

        Button wakeBtn = new Button(this);
        wakeBtn.setText("I have woken up");
        wakeBtn.setAllCaps(false);
        wakeBtn.setTextColor(Color.WHITE);
        wakeBtn.setTextSize(18f);
        wakeBtn.setPadding(80, 44, 80, 44);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(Color.parseColor("#181818"));
        bg.setStroke(2, Color.parseColor("#444444"));
        bg.setCornerRadius(999f);
        wakeBtn.setBackground(bg);
        wakeBtn.setOnClickListener(v -> confirmWakeAndFinish());

        root.addView(title);
        root.addView(sub);
        root.addView(wakeBtn);
        setContentView(root);

        startAlarmSound();
    }

    private void startAlarmSound() {
        try {
            Uri uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM);
            if (uri == null) uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION);
            ringtone = RingtoneManager.getRingtone(this, uri);
            if (ringtone != null) {
                ringtone.setAudioAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_ALARM)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build());
                ringtone.play();
            }
        } catch (Exception ignored) {}

        try {
            vibrator = (Vibrator) getSystemService(Context.VIBRATOR_SERVICE);
            if (vibrator != null) {
                vibrator.vibrate(VibrationEffect.createWaveform(new long[]{0, 600, 400}, 0));
            }
        } catch (Exception ignored) {}
    }

    private void stopSound() {
        if (ringtone != null) {
            try { ringtone.stop(); } catch (Exception ignored) {}
        }
        if (vibrator != null) {
            try { vibrator.cancel(); } catch (Exception ignored) {}
        }
    }

    private void confirmWakeAndFinish() {
        stopSound();
        SleepScheduleStore.confirmWokenUp(this);
        SleepScheduleStore.setAlarmRinging(this, false);
        SleepGuardService.scheduleNextFajrAlarm(this);
        finish();
    }

    @Override
    public void onBackPressed() {
        // Require tapping "I have woken up"
    }

    @Override
    protected void onDestroy() {
        stopSound();
        SleepScheduleStore.setAlarmRinging(this, false);
        super.onDestroy();
    }
}
