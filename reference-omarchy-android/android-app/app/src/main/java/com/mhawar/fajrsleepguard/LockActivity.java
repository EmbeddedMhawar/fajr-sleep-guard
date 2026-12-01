package com.mhawar.fajrsleepguard;

import android.app.Activity;
import android.content.Context;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.window.OnBackInvokedDispatcher;

public class LockActivity extends Activity {
    public static volatile boolean isActive = false;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private long shownAtMs = 0L;

    private final Runnable tickRunnable = new Runnable() {
        @Override
        public void run() {
            if (!LockController.shouldEnforceLock(LockActivity.this)) {
                finish();
                return;
            }
            long now = System.currentTimeMillis();
            if (now - shownAtMs > 3000L) {
                if (LockController.turnScreenOffNow(LockActivity.this)) {
                    finish();
                    return;
                }
            }
            handler.postDelayed(this, 250L);
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setShowWhenLocked(true);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN);

        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.TIRAMISU) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, () -> {}
            );
        }

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        root.setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
        );

        TextView msg = new TextView(this);
        msg.setText(SleepScheduleStore.getLockMessage(this));
        msg.setTextColor(Color.parseColor("#444444"));
        msg.setTextSize(18f);
        msg.setGravity(Gravity.CENTER);

        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.CENTER
        );
        root.addView(msg, lp);
        setContentView(root);
        shownAtMs = System.currentTimeMillis();
    }

    @Override
    protected void onResume() {
        super.onResume();
        isActive = true;
        shownAtMs = System.currentTimeMillis();
        handler.removeCallbacks(tickRunnable);
        handler.post(tickRunnable);
    }

    @Override
    protected void onPause() {
        isActive = false;
        handler.removeCallbacks(tickRunnable);
        super.onPause();
        PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
        if (pm != null && pm.isInteractive() && LockController.shouldEnforceLock(this)) {
            handler.postDelayed(() -> {
                PowerManager pm2 = (PowerManager) getSystemService(Context.POWER_SERVICE);
                if (pm2 != null && pm2.isInteractive() && LockController.shouldEnforceLock(LockActivity.this)) {
                    LockController.showLockScreen(LockActivity.this);
                }
            }, 250L);
        }
    }

    @Override
    public void onBackPressed() {
        // Blocked during sleep/morning lock
    }
}
