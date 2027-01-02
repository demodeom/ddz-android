package com.ddz.grayassistant;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.app.KeyguardManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;
import android.util.TypedValue;
import android.view.Display;
import android.view.GestureDetector;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityWindowInfo;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.TextView;
import android.widget.Toast;

import org.opencv.android.OpenCVLoader;
import org.opencv.core.Mat;

import java.util.Locale;
import java.util.Objects;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

public final class MatchService extends AccessibilityService {
    private static final String TAG = "DdzGrayAssistant";
    private static final String TARGET = "com.qqgame.hlddz";
    private static final long SCREENSHOT_SPACING_MS = 450;
    private static final long WINDOW_SETTLE_MS = 100;
    private static final long SCAN_COOLDOWN_MS = 500;
    private static final long NO_MATCH_EXTRA_MS = 1_000;
    private static final int CHEST_CLICK_LIMIT = 4;

    private record Window(int id, Rect bounds, int rotation) {}
    private record ClickKey(Window window, String name, Rect box) {
        boolean isAdClose() {
            return name.startsWith("ad_close_icon");
        }

        int limit() {
            return name.equals("tap_chest_open") ? CHEST_CLICK_LIMIT : 1;
        }

        boolean repeats(ClickKey previous) {
            if (previous == null || !name.equals(previous.name) || !window.equals(previous.window)) return false;
            // The chest label can shift slightly while the reward screen animates.
            return limit() > 1 || box.equals(previous.box);
        }
    }

    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Runnable checkWindow = () -> updateWindow(foregroundGame());
    private final BroadcastReceiver screenEvents = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (!running) return;
            if (Intent.ACTION_SCREEN_OFF.equals(intent.getAction())) {
                main.removeCallbacks(checkWindow);
                updateWindow(null);
            } else {
                queueWindowCheck();
            }
        }
    };
    // Only the worker uses or closes the matcher. UI and accessibility APIs stay on main.
    private TemplateMatcher matcher;
    private Runnable scheduled;
    private final Runnable timerTick = this::onTimerTick;
    private FrameLayout overlay;
    private ImageButton toggleButton;
    private TextView timerText;
    private long timerStartedAt;
    private long elapsedMs;
    private WindowManager windowManager;
    private PowerManager powerManager;
    private KeyguardManager keyguardManager;
    private Window scanningWindow;
    private volatile long generation;
    private boolean running;
    private boolean ready;
    private boolean destroyed;
    private boolean screenshotPending;
    private long lastScreenshotRequest;
    private ScanSettings scanSettings;
    private int round;
    private ClickKey lastClick;
    private int consecutiveClicks;

    @Override protected void onServiceConnected() {
        super.onServiceConnected();
        if (overlay != null) return;
        scanSettings = new ScanSettings(this);
        windowManager = getSystemService(WindowManager.class);
        powerManager = getSystemService(PowerManager.class);
        keyguardManager = getSystemService(KeyguardManager.class);
        overlay = new FrameLayout(this);
        int size = Math.round(44 * getResources().getDisplayMetrics().density);
        toggleButton = new ImageButton(this);
        toggleButton.setScaleType(ImageButton.ScaleType.CENTER);
        toggleButton.setPadding(0, 0, 0, 0);
        updateToggleAppearance();
        FrameLayout.LayoutParams buttonParams = new FrameLayout.LayoutParams(size, size);
        overlay.addView(toggleButton, buttonParams);
        int pad = Math.round(10 * getResources().getDisplayMetrics().density);
        timerText = new TextView(this);
        timerText.setTypeface(Typeface.MONOSPACE);
        timerText.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        timerText.setTextColor(Color.WHITE);
        timerText.setGravity(Gravity.CENTER);
        timerText.setPadding(pad, pad / 2, pad, pad / 2);
        GradientDrawable timerBackground = new GradientDrawable();
        timerBackground.setCornerRadius(pad);
        timerBackground.setColor(Color.argb(190, 20, 20, 20));
        timerText.setBackground(timerBackground);
        timerText.setText("00:00:00");
        FrameLayout.LayoutParams timerParams = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.START | Gravity.TOP);
        timerParams.topMargin = size + pad / 2;
        overlay.addView(timerText, timerParams);
        GestureDetector timerGestures = new GestureDetector(this, new GestureDetector.SimpleOnGestureListener() {
            @Override public boolean onDown(MotionEvent event) { return true; }
            @Override public boolean onDoubleTap(MotionEvent event) {
                resetTimer();
                return true;
            }
        });
        timerText.setOnTouchListener((view, event) -> timerGestures.onTouchEvent(event));
        WindowManager.LayoutParams params = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE, PixelFormat.TRANSLUCENT);
        params.gravity = Gravity.TOP | Gravity.START;
        windowManager.addView(overlay, params);
        toggleButton.setEnabled(false);
        toggleButton.setOnClickListener(view -> toggle());
        installDragAndToggle(params);

        worker.execute(() -> {
            try {
                if (!OpenCVLoader.initLocal()) throw new IllegalStateException("OpenCV 初始化失败");
                matcher = new TemplateMatcher(getAssets());
                Log.i(TAG, String.format(Locale.ROOT,
                        "加载模板 %d 张，逐模板应用匹配阈值；画面变化RMSE≤%.3f",
                        matcher.count(), matcher.maxChange));
                main.post(() -> {
                    if (destroyed) return;
                    ready = true;
                    toggleButton.setEnabled(true);
                });
            } catch (Exception | LinkageError error) {
                Log.e(TAG, "加载模板失败", error);
                main.post(() -> {
                    if (!destroyed) Toast.makeText(this, "模板加载失败，请查看日志", Toast.LENGTH_LONG).show();
                });
            }
        });
    }

    private static GradientDrawable circle(int color) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setShape(GradientDrawable.OVAL);
        drawable.setColor(color);
        return drawable;
    }

    private void installDragAndToggle(WindowManager.LayoutParams params) {
        final float[] down = new float[2];
        final int[] origin = new int[2];
        final boolean[] dragging = new boolean[1];
        toggleButton.setOnTouchListener((view, event) -> {
            switch (event.getAction()) {
                case MotionEvent.ACTION_DOWN -> {
                    down[0] = event.getRawX();
                    down[1] = event.getRawY();
                    origin[0] = params.x;
                    origin[1] = params.y;
                    dragging[0] = false;
                    return true;
                }
                case MotionEvent.ACTION_MOVE -> {
                    float dx = event.getRawX() - down[0];
                    float dy = event.getRawY() - down[1];
                    int slop = android.view.ViewConfiguration.get(this).getScaledTouchSlop();
                    if (dragging[0] || Math.hypot(dx, dy) > slop) {
                        dragging[0] = true;
                        Rect screen = new Rect();
                        windowManager.getDefaultDisplay().getRectSize(screen);
                        int screenWidth = screen.width();
                        int screenHeight = screen.height();
                        params.x = Math.max(0, Math.min(screenWidth - view.getWidth(), origin[0] + Math.round(dx)));
                        params.y = Math.max(0, Math.min(screenHeight - view.getHeight(), origin[1] + Math.round(dy)));
                        windowManager.updateViewLayout(overlay, params);
                    }
                    return true;
                }
                case MotionEvent.ACTION_UP -> {
                    if (!dragging[0] && view.isEnabled()) view.performClick();
                    return true;
                }
                case MotionEvent.ACTION_CANCEL -> { return true; }
                default -> { return true; }
            }
        });
    }

    private void toggle() {
        if (running) stop();
        else start();
    }

    private void updateToggleAppearance() {
        if (toggleButton == null) return;
        toggleButton.setImageResource(running ? R.drawable.ic_overlay_pause : R.drawable.ic_overlay_play);
        toggleButton.setContentDescription(running ? "暂停匹配" : "开始匹配");
        toggleButton.setBackground(circle(running ? Color.rgb(190, 67, 58) : Color.rgb(42, 139, 86)));
    }

    private void start() {
        if (!ready || running) return;
        running = true;
        round = 0;
        IntentFilter filter = new IntentFilter(Intent.ACTION_SCREEN_OFF);
        filter.addAction(Intent.ACTION_SCREEN_ON);
        filter.addAction(Intent.ACTION_USER_PRESENT);
        registerReceiver(screenEvents, filter, Context.RECEIVER_NOT_EXPORTED);
        updateToggleAppearance();
        timerStartedAt = SystemClock.elapsedRealtime() - elapsedMs;
        main.removeCallbacks(timerTick);
        main.post(timerTick);
        Log.i(TAG, "开始：从第 1 轮重新匹配");
        checkWindow.run();
    }

    private void stop() {
        if (!running) return;
        running = false;
        elapsedMs = SystemClock.elapsedRealtime() - timerStartedAt;
        main.removeCallbacks(timerTick);
        updateTimerText();
        unregisterReceiver(screenEvents);
        main.removeCallbacks(checkWindow);
        updateWindow(null);
        updateToggleAppearance();
        Log.i(TAG, "停止：已取消后续截图和点击");
    }

    private void onTimerTick() {
        if (!running) return;
        updateTimerText();
        main.postDelayed(timerTick, 200);
    }

    private void resetTimer() {
        elapsedMs = 0;
        if (running) timerStartedAt = SystemClock.elapsedRealtime();
        updateTimerText();
    }

    private void updateTimerText() {
        if (timerText == null) return;
        long elapsed = running ? SystemClock.elapsedRealtime() - timerStartedAt : elapsedMs;
        long totalSeconds = Math.max(0, elapsed) / 1000;
        String text = String.format(Locale.ROOT, "%02d:%02d:%02d",
                totalSeconds / 3600, (totalSeconds / 60) % 60, totalSeconds % 60);
        if (!text.contentEquals(timerText.getText())) timerText.setText(text);
    }

    private void queueWindowCheck() {
        if (running && !main.hasCallbacks(checkWindow)) main.postDelayed(checkWindow, WINDOW_SETTLE_MS);
    }

    private void updateWindow(Window window) {
        if (Objects.equals(scanningWindow, window)) return;
        generation++;
        if (scheduled != null) main.removeCallbacks(scheduled);
        scheduled = null;
        lastClick = null;
        scanningWindow = window;
        worker.execute(matcher::clearScanCache);
        Log.i(TAG, window == null ? "游戏不在前台或屏幕已锁定，挂起扫描" : "游戏位于前台，开始扫描");
        if (window != null) scan(generation);
    }

    private boolean active(long run) { return running && generation == run; }

    private void schedule(long run, long delay, Runnable action) {
        if (!active(run)) return;
        scheduled = () -> {
            scheduled = null;
            if (active(run)) action.run();
        };
        main.postDelayed(scheduled, Math.max(0, delay));
    }

    private void next(long run, long started) {
        next(run, started, 0);
    }

    private void next(long run, long started, long extraDelay) {
        long interval = scanSettings.intervalSeconds() * 1000L + extraDelay;
        long remaining = interval - (SystemClock.uptimeMillis() - started);
        schedule(run, Math.max(SCAN_COOLDOWN_MS, remaining), () -> scan(run));
    }

    private Window foregroundGame() {
        if (!running || !powerManager.isInteractive() || keyguardManager.isKeyguardLocked()) return null;
        // Active root excludes other apps and dialogs that take over the active window.
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) return null;
        try {
            if (!TARGET.contentEquals(root.getPackageName() == null ? "" : root.getPackageName())) return null;
            AccessibilityWindowInfo window = root.getWindow();
            if (window == null) return null;
            try {
                if (window.getType() != AccessibilityWindowInfo.TYPE_APPLICATION
                        || window.getDisplayId() != Display.DEFAULT_DISPLAY || !window.isFocused()) return null;
                Rect bounds = new Rect();
                window.getBoundsInScreen(bounds);
                return bounds.isEmpty() ? null : new Window(window.getId(), bounds,
                        windowManager.getDefaultDisplay().getRotation());
            } finally {
                window.recycle();
            }
        } finally {
            root.recycle();
        }
    }

    private long screenshotDelay() {
        return Math.max(screenshotPending ? 100 : 0,
                lastScreenshotRequest + SCREENSHOT_SPACING_MS - SystemClock.uptimeMillis());
    }

    private void scan(long run) {
        long started = SystemClock.uptimeMillis();
        Window window = foregroundGame();
        if (!scanningWindow.equals(window)) {
            updateWindow(window);
            return;
        }
        long delay = screenshotDelay();
        if (delay > 0) {
            schedule(run, delay, () -> scan(run));
            return;
        }
        int number = ++round;
        screenshot(run, window, number, "匹配", frame -> {
            if (!active(run) || frame == null) {
                if (frame != null) frame.recycle();
                next(run, started);
                return;
            }
            worker.execute(() -> scanFrame(run, started, number, window, frame));
        });
    }

    private void scanFrame(long run, long started, int number, Window window, Bitmap frame) {
        Mat gray = null;
        try {
            if (generation != run) return;
            gray = TemplateMatcher.grayscale(frame);
            TemplateMatcher.Scan result = matcher.scan(gray, () -> generation != run);
            TemplateMatcher.Match pick = result.qualified();
            if (generation != run) return;
            if (pick == null) {
                if (Log.isLoggable(TAG, Log.DEBUG)) {
                    Log.d(TAG, "截图 #" + number + " 未命中，不点击：" + describe(result.best()));
                }
                main.post(() -> {
                    if (active(run)) lastClick = null;
                    next(run, started, NO_MATCH_EXTRA_MS);
                });
                return;
            }
            if (Log.isLoggable(TAG, Log.DEBUG)) {
                Log.d(TAG, "截图 #" + number + " 最佳匹配：" + describe(pick));
            }
            Mat region = TemplateMatcher.crop(gray, pick.box());
            main.post(() -> prepareVerification(run, started, number, window, pick, region));
        } catch (RuntimeException error) {
            Log.e(TAG, "匹配失败，跳过本轮", error);
            main.post(() -> next(run, started));
        } finally {
            if (gray != null) gray.release();
            frame.recycle();
        }
    }

    private static String describe(TemplateMatcher.Match match) {
        return match == null ? "无可用候选" : String.format(Locale.ROOT,
                "%s NCC=%.4f（≥%.3f）RMSE=%.4f（≤%.3f）框=%s",
                match.name(), match.ncc(), match.minNcc(), match.rmse(), match.maxRmse(), match.box());
    }

    private void prepareVerification(long run, long started, int number, Window window,
                                     TemplateMatcher.Match pick, Mat region) {
        ClickKey key = new ClickKey(window, pick.name(), pick.box());
        if (!active(run) || !window.equals(foregroundGame())
                || (!key.isAdClose() && key.repeats(lastClick) && consecutiveClicks >= key.limit())) {
            region.release();
            next(run, started);
            return;
        }
        // Do not retain a native Mat in a cancellable scheduled action.
        long delay = screenshotDelay();
        main.postDelayed(() -> {
            if (!active(run) || !window.equals(foregroundGame())) {
                region.release();
                next(run, started);
                return;
            }
            screenshot(run, window, number, "复核", frame -> {
                if (!active(run) || frame == null) {
                    if (frame != null) frame.recycle();
                    region.release();
                    next(run, started);
                    return;
                }
                worker.execute(() -> verifyFrame(run, started, key, pick, region, frame));
            });
        }, delay);
    }

    private void verifyFrame(long run, long started, ClickKey key, TemplateMatcher.Match pick,
                             Mat region, Bitmap frame) {
        Mat gray = null;
        try {
            if (generation != run) return;
            gray = TemplateMatcher.grayscale(frame);
            TemplateMatcher.Verification result = matcher.verify(region, gray, pick);
            boolean qualified = result.stability() <= matcher.maxChange && result.templateError() <= pick.maxRmse();
            Log.i(TAG, String.format(Locale.ROOT, "复核%s：%s 画面变化RMSE=%.4f 模板RMSE=%.4f（≤%.3f）",
                    qualified ? "通过" : "失败，不点击", pick.name(), result.stability(),
                    result.templateError(), pick.maxRmse()));
            main.post(() -> {
                if (!active(run)) return;
                if (!qualified || !click(run, started, key)) next(run, started);
            });
        } catch (RuntimeException error) {
            Log.e(TAG, "复核失败，跳过本轮", error);
            main.post(() -> next(run, started));
        } finally {
            if (gray != null) gray.release();
            region.release();
            frame.recycle();
        }
    }

    private void screenshot(long run, Window window, int number, String stage, Consumer<Bitmap> consume) {
        screenshotPending = true;
        lastScreenshotRequest = SystemClock.uptimeMillis();
        try {
            takeScreenshotOfWindow(window.id(), getMainExecutor(), new TakeScreenshotCallback() {
                @Override public void onSuccess(ScreenshotResult result) {
                    screenshotPending = false;
                    Bitmap frame = null;
                    try (var buffer = result.getHardwareBuffer()) {
                        // Window screenshots use window-local pixels. Reject unexpected dimensions.
                        if (active(run) && window.equals(foregroundGame())
                                && buffer.getWidth() == window.bounds().width()
                                && buffer.getHeight() == window.bounds().height()) {
                            Bitmap hardware = Bitmap.wrapHardwareBuffer(buffer, result.getColorSpace());
                            if (hardware != null) {
                                try {
                                    frame = hardware.copy(Bitmap.Config.ARGB_8888, false);
                                } finally {
                                    hardware.recycle();
                                }
                            }
                        }
                    } catch (RuntimeException error) {
                        Log.w(TAG, "读取截图失败", error);
                    }
                    consume.accept(frame);
                }

                @Override public void onFailure(int code) {
                    screenshotPending = false;
                    Log.w(TAG, "截图 #" + number + " " + stage + "失败，错误码=" + code);
                    consume.accept(null);
                }
            });
        } catch (RuntimeException error) {
            screenshotPending = false;
            Log.w(TAG, "请求截图失败", error);
            consume.accept(null);
        }
    }

    private boolean click(long run, long started, ClickKey key) {
        Window window = key.window();
        if (!window.equals(foregroundGame())) {
            Log.i(TAG, "点击取消：前台窗口已变化");
            return false;
        }
        int x = window.bounds().left + key.box().centerX();
        int y = window.bounds().top + key.box().centerY();
        Rect controls = new Rect();
        int[] location = new int[2];
        overlay.getLocationOnScreen(location);
        controls.set(location[0], location[1], location[0] + overlay.getWidth(), location[1] + overlay.getHeight());
        if (controls.contains(x, y)) {
            Log.i(TAG, "点击取消：坐标被浮窗覆盖");
            return false;
        }
        Path path = new Path();
        path.moveTo(x, y);
        GestureDescription gesture = new GestureDescription.Builder()
                .addStroke(new GestureDescription.StrokeDescription(path, 0, 50)).build();
        boolean sent = dispatchGesture(gesture, new GestureResultCallback() {
            @Override public void onCompleted(GestureDescription ignored) {
                if (active(run)) {
                    String count = "";
                    if (!key.isAdClose()) {
                        consecutiveClicks = key.repeats(lastClick) ? consecutiveClicks + 1 : 1;
                        count = " 连续点击=" + consecutiveClicks + "/" + key.limit();
                    }
                    lastClick = key;
                    Log.i(TAG, "点击成功：" + key.name() + " 坐标=(" + x + "," + y + ")" + count);
                }
                next(run, started);
            }

            @Override public void onCancelled(GestureDescription ignored) {
                Log.i(TAG, "点击被系统取消：" + key.name());
                next(run, started);
            }
        }, main);
        if (!sent) Log.w(TAG, "系统拒绝点击：" + key.name());
        return sent;
    }

    @Override public void onAccessibilityEvent(AccessibilityEvent event) { queueWindowCheck(); }
    @Override public void onInterrupt() { stop(); }

    @Override public void onDestroy() {
        stop();
        main.removeCallbacks(timerTick);
        destroyed = true;
        if (overlay != null) windowManager.removeView(overlay);
        worker.execute(() -> {
            if (matcher != null) matcher.close();
        });
        worker.shutdown();
        super.onDestroy();
    }
}
