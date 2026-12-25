package com.ddz.grayassistant;

import android.app.Activity;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.TextView;

public final class MainActivity extends Activity {
    private static final int PAGE = 0xFFF0F5F2;
    private static final int MUTED = 0xFF4A6158;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        int ink = getColor(R.color.brand_ink);
        getWindow().getDecorView().getWindowInsetsController().setSystemBarsAppearance(
                android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS,
                android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS);
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(PAGE);
        scroll.setFillViewport(true);
        scroll.setOnApplyWindowInsetsListener((view, insets) -> {
            var bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return WindowInsets.CONSUMED;
        });
        LinearLayout page = column();
        page.setPadding(dp(20), dp(20), dp(20), dp(24));
        scroll.addView(page);

        LinearLayout hero = panel(ink);
        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.logo_mark);
        logo.setBackground(shape(0xFF214D40, 18));
        logo.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        hero.addView(logo, new LinearLayout.LayoutParams(dp(64), dp(64)));
        add(hero, text(getString(R.string.app_name), 25, Color.WHITE, true), 14);
        add(hero, text("本机识别 · 浮窗控制", 14, getColor(R.color.brand_mint), false), 6);
        add(page, hero, 0);

        ScanSettings settings = new ScanSettings(this);
        LinearLayout timing = panel(Color.WHITE);
        add(timing, text("截图间隔", 19, ink, true), 0);
        TextView value = text("", 30, ink, true);
        add(timing, value, 8);
        SeekBar slider = new SeekBar(this);
        slider.setContentDescription("截图间隔（秒）");
        slider.setMin(ScanSettings.MIN_SECONDS);
        slider.setMax(ScanSettings.MAX_SECONDS);
        slider.setProgress(settings.intervalSeconds());
        slider.setProgressTintList(ColorStateList.valueOf(ink));
        slider.setThumbTintList(ColorStateList.valueOf(ink));
        slider.setMinimumHeight(dp(48));
        showInterval(value, slider.getProgress());
        slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override public void onProgressChanged(SeekBar bar, int seconds, boolean fromUser) {
                showInterval(value, seconds);
                if (fromUser) settings.setIntervalSeconds(seconds);
            }

            @Override public void onStartTrackingTouch(SeekBar bar) {}
            @Override public void onStopTrackingTouch(SeekBar bar) {}
        });
        add(timing, slider, 0);
        add(timing, text("可调 1–10 秒，默认 2 秒。间隔越长越省电；未命中时额外等待 1 秒。",
                14, MUTED, false), 2);
        add(page, timing, 14);

        LinearLayout setup = panel(Color.WHITE);
        add(setup, text("开始使用", 19, ink, true), 0);
        add(setup, text("在无障碍设置中启用助手，然后进入 ddz，点击浮窗开始。切出游戏或锁屏时自动暂停。",
                14, MUTED, false), 8);
        Button open = new Button(this);
        open.setText("打开无障碍设置");
        open.setTextColor(Color.WHITE);
        open.setTextSize(15);
        open.setAllCaps(false);
        open.setGravity(Gravity.CENTER);
        open.setMinHeight(dp(48));
        open.setBackground(new RippleDrawable(ColorStateList.valueOf(0x33FFFFFF), shape(ink, 14), null));
        open.setOnClickListener(v -> startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        add(setup, open, 14);
        add(page, setup, 14);
        setContentView(scroll);
    }

    private static void showInterval(TextView value, int seconds) {
        value.setText(seconds + " 秒");
    }

    private LinearLayout column() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    private LinearLayout panel(int color) {
        LinearLayout panel = column();
        panel.setPadding(dp(20), dp(18), dp(20), dp(18));
        panel.setBackground(shape(color, 22));
        return panel;
    }

    private TextView text(String content, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(content);
        view.setTextSize(size);
        view.setTextColor(color);
        if (bold) view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return view;
    }

    private void add(LinearLayout parent, View child, int top) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        params.topMargin = dp(top);
        parent.addView(child, params);
    }

    private GradientDrawable shape(int color, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
