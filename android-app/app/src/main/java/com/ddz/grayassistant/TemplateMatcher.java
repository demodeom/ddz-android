package com.ddz.grayassistant;

import android.content.res.AssetManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Rect;

import org.json.JSONArray;
import org.json.JSONObject;
import org.opencv.android.Utils;
import org.opencv.core.Core;
import org.opencv.core.Mat;
import org.opencv.imgproc.Imgproc;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.function.BooleanSupplier;

final class TemplateMatcher implements AutoCloseable {
    private record Template(String name, Mat pixels, double minNcc, double maxRmse) {}
    record Match(String name, Rect box, double ncc, double rmse, int templateIndex,
                 double minNcc, double maxRmse) {}
    record Scan(Match best, Match qualified) {}
    record Verification(double stability, double templateError) {}

    private final List<Template> templates = new ArrayList<>();
    private final Mat previousScreen = new Mat();
    private Scan previousScan;
    final double maxChange;

    TemplateMatcher(AssetManager assets) throws Exception {
        JSONObject config;
        try (InputStream stream = assets.open("match_gray_config.json")) {
            config = new JSONObject(new String(stream.readAllBytes(), StandardCharsets.UTF_8));
        }
        JSONObject matching = config.getJSONObject("matching");
        double defaultMinNcc = threshold(matching, "ncc_threshold");
        double defaultMaxRmse = threshold(matching, "rmse_threshold");
        maxChange = threshold(matching, "stable_rmse_threshold");
        JSONArray entries = config.getJSONArray("templates");
        if (entries.length() == 0) throw new IllegalArgumentException("配置中没有模板");
        try {
            for (int i = 0; i < entries.length(); i++) {
                JSONObject entry = entries.getJSONObject(i);
                String name = entry.getString("name");
                double minNcc = entry.has("ncc_threshold") ? threshold(entry, "ncc_threshold") : defaultMinNcc;
                double maxRmse = entry.has("rmse_threshold") ? threshold(entry, "rmse_threshold") : defaultMaxRmse;
                try (InputStream stream = assets.open("templates/" + entry.getString("file"))) {
                    Bitmap bitmap = BitmapFactory.decodeStream(stream);
                    if (bitmap == null) throw new IOException("无法读取模板：" + name);
                    try {
                        templates.add(new Template(name, grayscale(bitmap), minNcc, maxRmse));
                    } finally {
                        bitmap.recycle();
                    }
                }
            }
        } catch (Exception error) {
            close();
            throw error;
        }
    }

    private static double threshold(JSONObject config, String key) throws Exception {
        double value = config.getDouble(key);
        if (!(value >= 0 && value <= 1)) throw new IllegalArgumentException("无效的阈值：" + key);
        return value;
    }

    static Mat grayscale(Bitmap bitmap) {
        Mat rgba = new Mat();
        Mat gray = new Mat();
        try {
            Utils.bitmapToMat(bitmap, rgba);
            Imgproc.cvtColor(rgba, gray, Imgproc.COLOR_RGBA2GRAY);
            return gray;
        } catch (RuntimeException error) {
            gray.release();
            throw error;
        } finally {
            rgba.release();
        }
    }

    int count() { return templates.size(); }

    Scan scan(Mat screen, BooleanSupplier stopped) {
        // Reuse results only when every grayscale pixel is identical. Animated or changed
        // regions still use the same full-resolution search and thresholds.
        if (previousScan != null && previousScreen.rows() == screen.rows()
                && previousScreen.cols() == screen.cols()
                && Core.norm(previousScreen, screen, Core.NORM_INF) == 0) {
            return previousScan;
        }
        Match best = null;
        Match qualified = null;
        Mat scores = new Mat();
        try {
            for (int i = 0; i < templates.size() && !stopped.getAsBoolean(); i++) {
                Template template = templates.get(i);
                int width = template.pixels.cols();
                int height = template.pixels.rows();
                if (width > screen.cols() || height > screen.rows()) continue;
                Imgproc.matchTemplate(screen, template.pixels, scores, Imgproc.TM_CCOEFF_NORMED);
                Core.MinMaxLocResult peak = Core.minMaxLoc(scores);
                if (!Double.isFinite(peak.maxVal)) continue;
                int x = (int) peak.maxLoc.x;
                int y = (int) peak.maxLoc.y;
                Rect box = new Rect(x, y, x + width, y + height);
                Mat region = crop(screen, box);
                double error;
                try {
                    error = rmse(region, template.pixels);
                } finally {
                    region.release();
                }
                Match match = new Match(template.name, box, peak.maxVal, error, i,
                        template.minNcc, template.maxRmse);
                if (better(match, best)) best = match;
                if (match.ncc >= match.minNcc && match.rmse <= match.maxRmse && better(match, qualified)) {
                    qualified = match;
                }
            }
            Scan result = new Scan(best, qualified);
            if (!stopped.getAsBoolean()) {
                previousScan = null;
                screen.copyTo(previousScreen);
                previousScan = result;
            }
            return result;
        } finally {
            scores.release();
        }
    }

    private static boolean better(Match match, Match previous) {
        return previous == null || match.ncc > previous.ncc
                || (match.ncc == previous.ncc && match.rmse < previous.rmse);
    }

    Verification verify(Mat before, Mat after, Match match) {
        Mat region = crop(after, match.box);
        try {
            return new Verification(rmse(before, region), rmse(templates.get(match.templateIndex).pixels, region));
        } finally {
            region.release();
        }
    }

    static Mat crop(Mat screen, Rect box) {
        return screen.submat(box.top, box.bottom, box.left, box.right);
    }

    private static double rmse(Mat first, Mat second) {
        return Core.norm(first, second, Core.NORM_L2) / (255 * Math.sqrt(first.total()));
    }

    void clearScanCache() {
        previousScan = null;
        previousScreen.release();
    }

    @Override public void close() {
        clearScanCache();
        for (Template template : templates) template.pixels.release();
        templates.clear();
    }
}
