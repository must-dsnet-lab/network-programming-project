package org.rover.tianmen.preflight;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.os.SystemClock;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;

import org.json.JSONObject;

/** One seat's viewport. The caller owns the simulation and sends snapshots to every pane. */
public final class DrivePane extends ViewGroup {
    public interface Listener {
        void onInput(String seat, float throttle, float brake, float steer,
                     boolean reverse, int limit, String gear);
        void onAction(String seat, String action);
        void onMenu(String seat);
    }

    private static final int INK = 0xff102125, TEXT = 0xfff2f7f5, MINT = 0xff7fd8ca;
    private static final int SURFACE = 0xe314282b, ACCENT = 0xffffc662, WARNING = 0xffff9082;
    private final Listener callback;
    private final String seat;
    private final boolean compact;
    private final float density;
    private final DriveMap map;
    private final Instruments instruments;
    private final WheelPad wheel;
    private final TouchDrive controls = new TouchDrive();
    private final DriveGuidance guidance;
    private final Key reverse, brake, forward, limit, park, cargo;
    private final Key menu, perspective, overview, recenter, swap;
    private final Key[] drivingKeys;
    private boolean enabled = true, backing, parked = true, loaded, serviced;
    private float speed, health = 100;
    private long previous;
    private String trip = "运输", instruction = "正在同步车辆", peer = "", distance = "";
    private int guidanceColor = ACCENT;
    private float end, start;
    private boolean roadReady;

    public DrivePane(Context context, String seat, boolean compact, Listener listener) {
        super(context);
        this.seat = seat;
        guidance = new DriveGuidance(seat);
        this.compact = compact;
        this.callback = listener;
        density = getResources().getDisplayMetrics().density;
        setMotionEventSplittingEnabled(true);
        setBackgroundColor(INK);
        map = new DriveMap(context);
        map.setSeat(seat);
        addView(map);
        instruments = new Instruments(context);
        addView(instruments);
        wheel = new WheelPad(context);
        addView(wheel);
        reverse = key("倒车", SURFACE, null);
        brake = key("制动", 0xe460322f, null);
        forward = key("油门", ACCENT, null);
        limit = key(controls.limitLabel(parked, backing), SURFACE, null);
        park = key("解除驻车", SURFACE, () -> callback.onAction(seat, "park"));
        cargo = key("A".equals(seat) ? "卸货" : "装货", SURFACE,
                () -> callback.onAction(seat, "cargo"));
        drivingKeys = new Key[]{reverse, brake, forward, limit, park, cargo};
        menu = key("菜单", SURFACE, () -> {
            releaseInputs();
            callback.onMenu(seat);
        });
        perspective = key("视角", SURFACE, map::cycleView);
        overview = key("全图", SURFACE, map::toggleOverview);
        recenter = key("镜正", SURFACE, map::resetCamera);
        swap = key("换车", SURFACE, map::toggleTruck);
    }

    public void setRoad(JSONObject road) {
        map.setRoad(road);
        roadReady = road != null;
        if (roadReady) {
            start = (float) road.optDouble("start_m", 0);
            end = (float) road.optDouble("end_m", 0);
        }
        guidance.bayStart = roadReady ? road.optDouble("bay_start_m", 0) : 0;
        guidance.bayEnd = roadReady ? road.optDouble("bay_end_m", 0) : 0;
    }

    public void setOnline(boolean online) {
        controls.online = guidance.online = online;
    }

    public void setDrivingEnabled(boolean allowed) {
        if (enabled == allowed) return;
        enabled = allowed;
        if (!enabled) releaseInputs();
        wheel.setEnabled(enabled);
        for (Key key : drivingKeys) key.setEnabled(enabled);
        if (allowed) pump();
    }

    public void setState(JSONObject root) {
        if (root == null) return;
        JSONObject view = root.optJSONObject("view");
        JSONObject world = view == null ? null : view.optJSONObject("state");
        if (controls.online && (root.optBoolean("recovery_active") || !root.optBoolean("lan_available", true))) {
            guidance.offline = true;
            guidance.locked = root.optBoolean("reset_required");
            refreshInstruction();
            return;
        }
        if (world == null) return;
        map.setSnapshot(root);
        JSONObject cars = world.optJSONObject("vehicles");
        JSONObject car = cars == null ? null : cars.optJSONObject(seat);
        if (car == null) return;
        JSONObject truck = car.optJSONObject("truck"), impact = car.optJSONObject("impact");
        if (truck == null) return;
        speed = (float) truck.optDouble("speed_mps", 0);
        boolean previousBacking = backing, previousParked = parked;
        backing = truck.optBoolean("reversing");
        health = impact == null ? 100 : (float) impact.optDouble("health", 100);
        parked = car.optBoolean("parking_brake");
        if (previousBacking != backing || previousParked != parked || guidance.offline) refreshGear();
        loaded = car.optBoolean("loaded");
        serviced = car.optBoolean("cargo_serviced");
        park.caption(parked ? "解除驻车" : "驻车");
        cargo.caption(serviced ? "已完成" : "A".equals(seat) ? "卸货" : "装货");
        cargo.setEnabled(enabled && !serviced);
        trip = switch (world.optString("route")) {
            case "short" -> "短途";
            case "medium" -> "中途";
            case "long" -> "长途";
            default -> "运输";
        };
        boolean up = "A".equals(seat);
        String other = up ? "B" : "A";
        JSONObject partner = cars.optJSONObject(other);
        JSONObject roles = view.optJSONObject("controls");
        JSONObject driver = roles == null ? null : roles.optJSONObject(other);
        JSONObject peerTruck = partner == null ? null : partner.optJSONObject("truck");
        guidance.connected = driver != null && driver.optBoolean("connected");
        guidance.fault = driver != null && driver.optBoolean("fault_latched");
        guidance.left = driver != null && driver.optBoolean("left");
        guidance.ai = driver != null && driver.optBoolean("ai");
        guidance.peerServiced = partner != null && partner.optBoolean("cargo_serviced");
        guidance.peerParked = partner != null && partner.optBoolean("parking_brake");
        guidance.peerSpeed = peerTruck == null ? 0 : peerTruck.optDouble("speed_mps", 0);
        JSONObject destinations = root.optJSONObject("destinations");
        JSONObject target = destinations == null ? null : destinations.optJSONObject(seat);
        double station = truck.optDouble("s_m", 0);
        int remaining = (int) Math.ceil(Math.abs((up ? end : start) - station));
        if (target != null) remaining = (int) Math.ceil(Math.max(0, target.optDouble("remaining_m", remaining)));
        distance = target != null || roadReady ? "距站 " + remaining + " m" : "";
        JSONObject result = world.optJSONObject("result");
        JSONObject partnerImpact = partner == null ? null : partner.optJSONObject("impact");
        JSONObject mine = roles == null ? null : roles.optJSONObject(seat);
        guidance.finished = result != null;
        guidance.succeeded = result != null && result.optBoolean("succeeded");
        guidance.falling = impact != null && !impact.isNull("fall") ? seat
                : partnerImpact != null && !partnerImpact.isNull("fall") ? other : "";
        guidance.locked = mine != null && mine.optBoolean("fault_latched");
        guidance.started = world.optDouble("elapsed_s", 0) > 0;
        guidance.offline = controls.online && guidance.started && !guidance.finished &&
                (mine == null || !mine.optBoolean("connected") || guidance.locked);
        guidance.paused = !view.isNull("pause_reason") && !view.optString("pause_reason").isEmpty();
        guidance.waitingForPeer = controls.online && !guidance.started
                && (driver == null || !driver.optBoolean("receiving"));
        guidance.serviced = serviced;
        guidance.ready = target != null && target.optBoolean("ready");
        guidance.parked = parked;
        guidance.speed = speed;
        guidance.limit = controls.limit;
        guidance.station = station;
        guidance.phase = world.optString("passing_phase");
        guidance.assigned = world.optString("yielding_truck");
        refreshInstruction();
    }

    private void refreshInstruction() {
        peer = guidance.partner();
        instruction = guidance.text();
        guidanceColor = guidance.warning ? WARNING : guidance.positive ? MINT : ACCENT;
        if (guidance.offline) limit.caption("控制中断");
        instruments.invalidate();
    }

    private void refreshGear() {
        limit.caption(controls.limitLabel(parked, backing));
    }

    private void press(Key key, boolean down, boolean canceled) {
        long now = SystemClock.uptimeMillis();
        pump();
        if (key == reverse) controls.reverse = down;
        else if (key == forward) controls.forward = down;
        else if (key == brake) controls.brake = down;
        else if (key == limit) {
            if (canceled) controls.cancelShift();
            else controls.shift(down, now);
            refreshGear();
        }
        pump();
    }

    private final Runnable animation = this::pump;

    private void pump() {
        removeCallbacks(animation);
        if (!enabled) return;
        long now = SystemClock.uptimeMillis();
        int oldLimit = controls.limit;
        controls.tick(now, previous == 0 ? 0 : Math.min(.08f, (now - previous) / 1000f), speed, backing);
        if (controls.limit != oldLimit) refreshGear();
        callback.onInput(seat, controls.pedal, controls.braking ? 1 : 0, controls.transmittedSteer,
                controls.reversing, controls.limit, "D");
        wheel.invalidate();
        if (controls.steer != 0 || controls.forward
                || controls.reverse || limit.isPressed()) {
            previous = now;
            postOnAnimation(animation);
        } else previous = 0;
    }

    void resetTrip() {
        parked = true;
        backing = false;
        controls.limit = 0;
        releaseInputs();
        refreshGear();
        map.setSeat(seat);
        map.resetCamera();
    }

    public void releaseInputs() {
        removeCallbacks(animation);
        previous = 0;
        controls.release();
        wheel.pointer = -1;
        wheel.setPressed(false);
        for (Key key : drivingKeys) key.cancel();
        wheel.invalidate();
        instruments.invalidate();
        callback.onInput(seat, 0, 1, 0, false, controls.limit, "D");
    }

    @Override protected void onDetachedFromWindow() {
        releaseInputs();
        super.onDetachedFromWindow();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused) releaseInputs();
    }

    private int dp(float value) {
        return Math.round(value * density);
    }

    private Key key(String label, int color, Runnable click) {
        Key key = new Key(label, color, click);
        addView(key);
        return key;
    }

    private void place(View child, int x, int y, int width, int height) {
        child.measure(MeasureSpec.makeMeasureSpec(Math.max(1, width), MeasureSpec.EXACTLY),
                MeasureSpec.makeMeasureSpec(Math.max(1, height), MeasureSpec.EXACTLY));
        child.layout(x, y, x + width, y + height);
    }

    @Override protected void onMeasure(int w, int h) {
        setMeasuredDimension(MeasureSpec.getSize(w), MeasureSpec.getSize(h));
    }

    private int margin, headerHeight, menuWidth;
    private float unit;

    @Override protected void onLayout(boolean changed, int l, int t, int r, int b) {
        int w = r - l, h = b - t;
        unit = Math.min(compact ? 1.2f : 1.38f, Math.min(w / (350f * density), h / (340f * density)));
        unit = Math.max(.60f, unit);
        margin = dp(8 * unit);
        int gap = dp(5 * unit);
        headerHeight = dp(56 * unit);
        menuWidth = dp(55 * unit);
        place(map, 0, 0, w, h);
        place(instruments, 0, 0, w, h);

        int bottom = h - margin;
        int diameter = Math.min(dp(222), Math.round(Math.min(w * .33f, h * .435f)));
        place(wheel, margin, bottom - diameter, diameter, diameter);

        // Keep the five camera/menu keys in their own column in every perspective.
        int railX = w - margin - menuWidth;
        int railTop = margin + headerHeight + gap;
        int rail = Math.min(dp(39 * unit), (bottom - railTop - 3 * gap) / 4);
        place(menu, railX, margin, menuWidth, headerHeight);
        place(perspective, railX, railTop, menuWidth, rail);
        place(overview, railX, railTop + rail + gap, menuWidth, rail);
        place(recenter, railX, railTop + 2 * (rail + gap), menuWidth, rail);
        place(swap, railX, railTop + 3 * (rail + gap), menuWidth, rail);

        int pedalW = dp(72 * unit);
        int pedalH = Math.min(dp(53 * unit), (bottom - railTop - dp(31 * unit) - 3 * gap) / 3);
        int pitch = pedalH + gap;
        // On the MatePad both stacks fit on the right edge, even when sharing
        // the screen. Reserve a second column only for short phone viewports.
        int railBottom = railTop + 4 * rail + 3 * gap;
        boolean stack = railBottom + gap <= bottom - pedalH - 2 * pitch;
        int pedalX = (stack ? w - margin : railX - gap) - pedalW;
        place(reverse, pedalX, bottom - pedalH - 2 * pitch, pedalW, pedalH);
        place(brake, pedalX, bottom - pedalH - pitch, pedalW, pedalH);
        place(forward, pedalX, bottom - pedalH, pedalW, pedalH);

        int controlWidth = Math.min(dp(168 * unit), pedalX - margin - diameter - 2 * gap);
        int controlX = pedalX - gap - controlWidth;
        int controlY;
        if (controlWidth < dp(122 * unit)) {
            controlY = bottom - pedalH - 2 * pitch;
            place(limit, controlX, controlY, controlWidth, pedalH);
            place(park, controlX, controlY + pitch, controlWidth, pedalH);
            place(cargo, controlX, controlY + 2 * pitch, controlWidth, pedalH);
        } else {
            controlY = bottom - pedalH - pitch;
            place(limit, controlX, controlY, controlWidth, pedalH);
            int parkW = (controlWidth - gap) * 3 / 5;
            place(park, controlX, bottom - pedalH, parkW, pedalH);
            place(cargo, controlX + parkW + gap, bottom - pedalH, controlWidth - parkW - gap, pedalH);
        }
        map.setMapInsets(margin + diameter + gap, railTop, w - Math.min(railX, pedalX) + gap, h - controlY + gap);
    }

    private final Paint ink = new Paint(Paint.ANTI_ALIAS_FLAG);

    private void write(Canvas c, String text, int color, float x, float center, float size,
                       float available, boolean bold, boolean centered) {
        if (available < 2 || text == null || text.isEmpty()) return;
        ink.setColor(color);
        ink.setTypeface(bold ? Typeface.DEFAULT_BOLD : Typeface.DEFAULT);
        ink.setTextAlign(centered ? Paint.Align.CENTER : Paint.Align.LEFT);
        ink.setTextSize(size * unit * density);
        float width = ink.measureText(text);
        if (width > available) ink.setTextSize(ink.getTextSize() * available / width);
        c.drawText(text, x, center - (ink.ascent() + ink.descent()) / 2, ink);
    }

    private final class WheelPad extends View {
        private int pointer = -1;
        private final Paint rim = new Paint(Paint.ANTI_ALIAS_FLAG);

        WheelPad(Context context) {
            super(context);
            setContentDescription("方向盘");
            rim.setStrokeCap(Paint.Cap.ROUND);
        }

        @Override protected void onDraw(Canvas c) {
            float r = getWidth() / 2f;
            int tint = isPressed() ? ACCENT : MINT;
            int saved = c.save();
            c.translate(r, r);
            c.rotate(controls.wheelDegrees());
            rim.setStyle(Paint.Style.FILL);
            rim.setColor(0x45102125);
            c.drawCircle(0, 0, r * .97f, rim);
            rim.setColor(SURFACE);
            rim.setStrokeWidth(.145f * r);
            for (int angle = 0; angle <= 180; angle += 90) {
                int spoke = c.save();
                c.rotate(angle);
                c.drawLine(.29f * r, 0, .86f * r, 0, rim);
                c.restoreToCount(spoke);
            }
            rim.setStyle(Paint.Style.STROKE);
            rim.setStrokeWidth(.175f * r);
            c.drawCircle(0, 0, r * .885f, rim);
            rim.setColor(tint);
            rim.setStrokeWidth(.021f * r);
            c.drawCircle(0, 0, r * .975f, rim);
            rim.setStrokeWidth(.045f * r);
            c.drawArc(-.88f*r, -.88f*r, .88f*r, .88f*r, -26, 52, false, rim);
            c.drawArc(-.88f*r, -.88f*r, .88f*r, .88f*r, 154, 52, false, rim);
            rim.setStrokeWidth(.078f * r);
            rim.setColor(ACCENT);
            c.drawLine(0, -.95f*r, 0, -.78f*r, rim);
            c.restoreToCount(saved);

            rim.setStyle(Paint.Style.FILL);
            rim.setColor(0xf0102125);
            c.drawCircle(r, r, .43f*r, rim);
            int angle = Math.round(controls.wheelDegrees());
            String direction = angle == 0 ? "回正" : angle < 0 ? "左" : "右";
            write(c, direction, tint, r, .87f*r, 12, .65f*r, true, true);
            write(c, Math.abs(angle) + "°", TEXT, r, 1.12f*r, 14, .7f*r, true, true);
        }

        @Override public boolean onTouchEvent(MotionEvent event) {
            int action = event.getActionMasked();
            float radius = getWidth() * .5f;
            if (action == MotionEvent.ACTION_DOWN) {
                float x = event.getX() / radius - 1, y = event.getY() / radius - 1;
                if (!enabled || x*x + y*y > 1.08f) return false;
                pointer = event.getPointerId(0);
                setPressed(true);
                controls.beginWheel(x, y);
                pump();
                return true;
            }
            if (pointer < 0) return false;
            int index = event.findPointerIndex(pointer);
            if (index >= 0 && action != MotionEvent.ACTION_CANCEL) {
                // Process coalesced touch samples so a fast turn is not mistaken for the smaller arc.
                for (int i = 0; i < event.getHistorySize(); i++) {
                    controls.moveWheel(event.getHistoricalX(index, i) / radius - 1,
                            event.getHistoricalY(index, i) / radius - 1);
                }
                controls.moveWheel(event.getX(index) / radius - 1, event.getY(index) / radius - 1);
            }
            if (index < 0 || action == MotionEvent.ACTION_CANCEL || action == MotionEvent.ACTION_UP
                    || action == MotionEvent.ACTION_POINTER_UP && event.getActionIndex() == index) {
                pointer = -1;
                setPressed(false);
                controls.releaseWheel();
            }
            pump();
            return true;
        }
    }

    private final class Instruments extends View {
        Instruments(Context context) {
            super(context);
        }

        @Override protected void onDraw(Canvas c) {
            float inset = 8 * density * unit;
            float x = margin, top = margin;
            float right = getWidth() - margin - menuWidth - inset / 2;
            float radius = inset * .82f;
            ink.setColor(SURFACE);
            c.drawRoundRect(x, top, right, top + headerHeight, radius, radius, ink);
            float row = top + headerHeight * .31f;
            float row2 = top + headerHeight * .73f;
            float first = (right - x) * .25f;
            float second = (right - x) * .375f;
            float third = right - x - first - second;
            int tint = "A".equals(seat) ? ACCENT : MINT;
            String cargoState = serviced ? "A".equals(seat) ? "已卸货" : "已装货" : loaded ? "满载" : "空载";
            write(c, seat + " 车 · " + (guidance.offline ? "离线" : cargoState), tint, x + inset, row,
                    13, first - inset * 2, true, false);
            int tenths = Math.round(speed * 36);
            write(c, guidance.offline ? "— km/h" : (tenths / 10) + "." + (tenths % 10) + " km/h",
                    TEXT, x + inset, row2, 15, first - inset * 2, true, false);
            x += first;
            String observed = map.viewLabel() + " · " + trip;
            write(c, guidance.offline ? observed : observed + " " + distance, TEXT, x, row, 12,
                    second - inset, false, false);
            write(c, instruction, guidanceColor, x, row2, 13, second - inset, true, false);
            x += second;
            int durability = Math.round(health * 10);
            String own = (parked ? "P 驻车" : backing ? "R 倒车" : "D 前进")
                    + " · 耐久 " + durability/10 + "." + durability%10 + "%";
            if (guidance.offline) own = guidance.locked ? "保护停车" : "本车控制中断";
            write(c, own, guidance.offline || health <= 25 ? WARNING : TEXT, x, row,
                    12, third - inset, false, false);
            write(c, peer, guidance.peerWarning ? WARNING : MINT, x, row2,
                    12, third - inset, guidance.peerWarning, false);
        }
    }

    /** Separate pointer ownership prevents an adjacent pedal's release from dropping steering. */
    private final class Key extends View {
        private String label;
        private final int color;
        private final Runnable click;
        private int pointer = -1;

        Key(String text, int color, Runnable click) {
            super(DrivePane.this.getContext());
            this.color = color;
            this.click = click;
            caption(text);
            setClickable(true);
        }

        void caption(String text) {
            if (!text.equals(label)) {
                label = text;
                setContentDescription(text);
                invalidate();
            }
        }

        void cancel() {
            pointer = -1;
            setPressed(false);
            invalidate();
        }

        @Override protected void onDraw(Canvas c) {
            float corner = dp(7 * unit);
            boolean on = isPressed();
            ink.setColor(on ? MINT : color);
            c.drawRoundRect(0, 0, getWidth(), getHeight(), corner, corner, ink);
            ink.setColor(on ? INK : 0x607ccac2);
            ink.setStrokeWidth(Math.max(1, density * .8f));
            ink.setStyle(Paint.Style.STROKE);
            c.drawRoundRect(1, 1, getWidth() - 1, getHeight() - 1, corner, corner, ink);
            ink.setStyle(Paint.Style.FILL);
            if (this == limit && getWidth() < dp(144 * unit) && label.contains(" · ")) {
                int divider = label.indexOf(" · ");
                write(c, label.substring(0, divider), on ? INK : TEXT, getWidth()/2f, getHeight()*.31f,
                        13, getWidth() - dp(6*unit), true, true);
                write(c, label.substring(divider + 3), on ? INK : ACCENT, getWidth()/2f, getHeight()*.69f,
                        12, getWidth() - dp(6*unit), true, true);
                return;
            }
            write(c, label, on || color == ACCENT ? INK : this == limit ? ACCENT : TEXT,
                    getWidth() / 2f, getHeight() / 2f, getHeight() > dp(42 * unit) ? 15 : 13,
                    getWidth() - dp(9 * unit), true, true);
        }

        @Override public void setEnabled(boolean value) {
            if (isEnabled() == value) return;
            super.setEnabled(value);
            setAlpha(value ? 1f : .55f);
        }

        @Override public boolean performClick() {
            super.performClick();
            if (isEnabled() && click != null) {
                click.run();
                instruments.invalidate();
            }
            return true;
        }

        @Override public boolean onTouchEvent(MotionEvent event) {
            if (!isEnabled()) return true;
            int kind = event.getActionMasked();
            if (kind == MotionEvent.ACTION_DOWN) {
                pointer = event.getPointerId(0);
                setPressed(true);
                invalidate();
                if (click == null) press(this, true, false);
                return true;
            }
            if (pointer < 0) return true;
            int index = event.findPointerIndex(pointer);
            boolean cancel = kind == MotionEvent.ACTION_CANCEL || index < 0;
            if (!cancel) {
                float slop = dp(14);
                float x = event.getX(index), y = event.getY(index);
                cancel = x < -slop || y < -slop || x > getWidth() + slop || y > getHeight() + slop;
            }
            if (cancel || kind == MotionEvent.ACTION_UP ||
                    (kind == MotionEvent.ACTION_POINTER_UP && index == event.getActionIndex())) {
                cancel();
                if (click == null) press(this, false, cancel);
                else if (!cancel) performClick();
            }
            return true;
        }
    }
}
