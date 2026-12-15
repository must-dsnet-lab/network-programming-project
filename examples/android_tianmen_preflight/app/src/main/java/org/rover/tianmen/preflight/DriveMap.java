package org.rover.tianmen.preflight;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.DashPathEffect;
import android.graphics.Paint;
import android.graphics.Path;
import android.view.View;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** A vehicle-following view of the road geometry used by the room simulation. */
public final class DriveMap extends View {
    private static final int BACKGROUND = Color.rgb(16, 28, 31);
    private static final int PAVEMENT = Color.rgb(60, 76, 80);
    private static final int EDGE = Color.rgb(231, 233, 214);
    private static final int STATION = Color.rgb(56, 104, 92);
    private static final int BAY = Color.rgb(99, 85, 60);
    private static final int CENTER_LINE = Color.rgb(197, 180, 135);
    private static final int TRUCK_A = Color.rgb(238, 183, 91);
    private static final int TRUCK_B = Color.rgb(117, 214, 205);
    private static final double NEAR_STATION_RANGE_M = 85.0;

    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path path = new Path();
    private final DashPathEffect centerDash;
    private final List<double[]> points = new ArrayList<>();
    private JSONObject room;
    private double startM;
    private double endM;
    private double bayStartM;
    private double bayEndM;
    private double stationHalfLengthM;
    private double originX;
    private double originY;
    private double heading;
    private double sinHeading;
    private double cosHeading;
    private float centerX;
    private float centerY;
    private float scale;

    public DriveMap(Context context) {
        super(context);
        centerDash = new DashPathEffect(new float[]{dp(7), dp(9)}, 0);
    }

    public void setRoad(JSONObject road) {
        points.clear();
        if (road != null) {
            startM = road.optDouble("start_m", Double.NaN);
            endM = road.optDouble("end_m", Double.NaN);
            bayStartM = road.optDouble("bay_start_m", Double.NaN);
            bayEndM = road.optDouble("bay_end_m", Double.NaN);
            stationHalfLengthM = road.optDouble("station_half_length_m", 14.0);
            JSONArray rows = road.optJSONArray("points");
            if (rows != null) {
                for (int index = 0; index < rows.length(); index++) {
                    JSONArray source = rows.optJSONArray(index);
                    if (source == null || source.length() < 8) {
                        continue;
                    }
                    double[] point = new double[8];
                    for (int component = 0; component < point.length; component++) {
                        point[component] = source.optDouble(component, Double.NaN);
                    }
                    if (validPoint(point)) {
                        points.add(point);
                    }
                }
            }
        }
        invalidate();
    }

    public void setSnapshot(JSONObject session) {
        room = session;
        invalidate();
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        canvas.drawColor(BACKGROUND);
        String seat = room == null ? "" : room.optString("seat");
        JSONObject snapshot = room == null ? null : room.optJSONObject("view");
        JSONObject state = snapshot == null ? null : snapshot.optJSONObject("state");
        JSONObject vehicles = state == null ? null : state.optJSONObject("vehicles");
        JSONObject own = truck(vehicles, seat);
        if (own == null || points.size() < 2) {
            paint.setColor(EDGE);
            paint.setTextSize(dp(14));
            paint.setTextAlign(Paint.Align.CENTER);
            canvas.drawText("正在核对本局的账号和驾驶位…", getWidth() / 2f, getHeight() / 2f, paint);
            return;
        }
        originX = own.optDouble("x_m");
        originY = own.optDouble("y_m");
        heading = own.optDouble("heading_rad");
        double station = own.optDouble("s_m");
        if (!Double.isFinite(originX) || !Double.isFinite(originY) || !Double.isFinite(heading)
                || !Double.isFinite(station)) {
            return;
        }
        sinHeading = Math.sin(heading);
        cosHeading = Math.cos(heading);
        centerX = getWidth() / 2f;
        centerY = getHeight() * 0.64f;
        scale = Math.min(getHeight() / 34f, getWidth() / 22f);
        int first = 0;
        int end = points.size();
        while (first + 1 < end && points.get(first + 1)[3] < station - NEAR_STATION_RANGE_M) {
            first++;
        }
        while (end - 2 > first && points.get(end - 2)[3] > station + NEAR_STATION_RANGE_M) {
            end--;
        }
        drawRoad(canvas, first, end);
        String otherSeat = "A".equals(seat) ? "B" : "A";
        JSONObject other = truck(vehicles, otherSeat);
        if (other != null && Math.abs(other.optDouble("s_m") - station) <= NEAR_STATION_RANGE_M) {
            drawTruck(canvas, other, otherSeat, false);
        }
        drawTruck(canvas, own, seat, true);
        drawScale(canvas);
    }

    private void drawRoad(Canvas canvas, int first, int end) {
        path.reset();
        for (int i = first; i < end; i++) {
            addPoint(points.get(i), 4, i == first);
        }
        for (int i = end - 1; i >= first; i--) {
            addPoint(points.get(i), 6, false);
        }
        path.close();
        fill(canvas, PAVEMENT);
        for (int i = first; i + 1 < end; i++) {
            double[] near = points.get(i);
            double[] far = points.get(i + 1);
            double middleM = (near[3] + far[3]) / 2;
            boolean inStation = Math.abs(middleM - startM) <= stationHalfLengthM
                    || Math.abs(middleM - endM) <= stationHalfLengthM;
            if (inStation || (middleM >= bayStartM && middleM <= bayEndM)) {
                boolean bay = !inStation;
                path.reset();
                addPoint(near, bay ? 0 : 4, true);
                addPoint(far, bay ? 0 : 4, false);
                addPoint(far, 6, false);
                addPoint(near, 6, false);
                path.close();
                fill(canvas, bay ? BAY : STATION);
            }
        }
        contour(canvas, first, end, 4, EDGE, null);
        contour(canvas, first, end, 6, EDGE, null);
        contour(canvas, first, end, 0, CENTER_LINE, centerDash);
    }

    private void contour(Canvas canvas, int first, int end, int edge, int color, DashPathEffect dash) {
        path.reset();
        for (int i = first; i < end; i++) {
            addPoint(points.get(i), edge, i == first);
        }
        paint.setColor(color);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeJoin(Paint.Join.ROUND);
        paint.setStrokeWidth(dp(1.1f));
        paint.setPathEffect(dash);
        canvas.drawPath(path, paint);
        paint.setPathEffect(null);
        paint.setStyle(Paint.Style.FILL);
    }

    private void drawTruck(Canvas canvas, JSONObject truck, String seat, boolean own) {
        JSONObject dimensions = truck.optJSONObject("dimensions");
        double x = truck.optDouble("x_m");
        double y = truck.optDouble("y_m");
        double orientation = truck.optDouble("heading_rad");
        double width = dimensions == null ? 0.0 : dimensions.optDouble("width_m");
        double length = dimensions == null ? 0.0 : dimensions.optDouble("length_m");
        if (!Double.isFinite(x) || !Double.isFinite(y) || !Double.isFinite(orientation)
                || !(width > 0.0 && length > 0.0)) {
            return;
        }
        float halfWidth = (float) width * scale / 2f;
        float halfLength = (float) length * scale / 2f;
        canvas.save();
        canvas.translate(projectX(x, y), projectY(x, y));
        canvas.rotate((float) Math.toDegrees(heading - orientation));
        paint.setColor("A".equals(seat) ? TRUCK_A : TRUCK_B);
        canvas.drawRoundRect(-halfWidth, -halfLength, halfWidth, halfLength, dp(2), dp(2), paint);
        paint.setColor(BACKGROUND);
        canvas.drawRect(-halfWidth * 0.76f, -halfLength * 0.78f,
                halfWidth * 0.76f, -halfLength * 0.46f, paint);
        if (own) {
            paint.setColor(EDGE);
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(dp(1.1f));
            canvas.drawRoundRect(-halfWidth, -halfLength, halfWidth, halfLength, dp(2), dp(2), paint);
            paint.setStyle(Paint.Style.FILL);
        }
        paint.setColor(BACKGROUND);
        paint.setTextAlign(Paint.Align.CENTER);
        paint.setTextSize(dp(11));
        canvas.drawText(seat, 0, dp(4), paint);
        canvas.restore();
    }

    private void drawScale(Canvas canvas) {
        paint.setColor(EDGE);
        paint.setStrokeWidth(dp(1));
        float left = dp(12);
        float bottom = getHeight() - dp(12);
        canvas.drawLine(left, bottom, left + 10 * scale, bottom, paint);
        paint.setTextAlign(Paint.Align.LEFT);
        paint.setTextSize(dp(10));
        canvas.drawText("10 m", left, bottom - dp(4), paint);
    }

    private void fill(Canvas canvas, int color) {
        paint.setColor(color);
        paint.setStyle(Paint.Style.FILL);
        canvas.drawPath(path, paint);
    }

    private void addPoint(double[] point, int offset, boolean first) {
        float x = projectX(point[offset], point[offset + 1]);
        float y = projectY(point[offset], point[offset + 1]);
        if (first) {
            path.moveTo(x, y);
        } else {
            path.lineTo(x, y);
        }
    }

    private float projectX(double x, double y) {
        return centerX + (float) ((x - originX) * sinHeading - (y - originY) * cosHeading) * scale;
    }

    private float projectY(double x, double y) {
        return centerY - (float) ((x - originX) * cosHeading + (y - originY) * sinHeading) * scale;
    }

    private static JSONObject truck(JSONObject vehicles, String seat) {
        JSONObject vehicle = vehicles == null ? null : vehicles.optJSONObject(seat);
        return vehicle == null ? null : vehicle.optJSONObject("truck");
    }

    private static boolean validPoint(double[] point) {
        for (double component : point) {
            if (!Double.isFinite(component)) {
                return false;
            }
        }
        return true;
    }

    private float dp(float value) {
        return value * getResources().getDisplayMetrics().density;
    }
}
