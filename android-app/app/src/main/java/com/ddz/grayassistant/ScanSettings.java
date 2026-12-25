package com.ddz.grayassistant;

import android.content.Context;
import android.content.SharedPreferences;

final class ScanSettings {
    static final int DEFAULT_SECONDS = 2;
    static final int MIN_SECONDS = 1;
    static final int MAX_SECONDS = 10;
    private static final String INTERVAL_KEY = "interval_seconds";

    private final SharedPreferences preferences;

    ScanSettings(Context context) {
        preferences = context.getSharedPreferences("scan_settings", Context.MODE_PRIVATE);
    }

    int intervalSeconds() {
        int seconds = preferences.getInt(INTERVAL_KEY, DEFAULT_SECONDS);
        return Math.max(MIN_SECONDS, Math.min(MAX_SECONDS, seconds));
    }

    void setIntervalSeconds(int seconds) {
        preferences.edit().putInt(INTERVAL_KEY, seconds).apply();
    }
}
