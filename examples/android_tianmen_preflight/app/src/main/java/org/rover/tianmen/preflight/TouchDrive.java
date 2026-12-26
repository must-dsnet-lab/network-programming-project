package org.rover.tianmen.preflight;

/** One driver's touch state. Timing and speed bands follow the desktop mountain controls. */
final class TouchDrive {
    private static final int[] BANDS = {0, 6, 14, 24, 36, 48};
    boolean online, forward, reverse, brake;
    boolean braking, reversing;
    float steer, transmittedSteer, pedal;
    int limit;
    private long lowerAt = -1;
    private boolean repeated, dragging, tracking;
    private float previousX, previousY;

    float wheelDegrees() {
        // Screen angles increase clockwise. The shared simulation uses positive steering for left.
        return -720f * steer;
    }

    void beginWheel(float x, float y) {
        dragging = true;
        tracking = false;
        moveWheel(x, y);
    }

    /** Coordinates are relative to the wheel centre, in radii. The hub has no usable angle. */
    void moveWheel(float x, float y) {
        if (!dragging) return;
        if (x*x + y*y < .22f * .22f) {
            tracking = false;
            return;
        }
        if (tracking) {
            // Signed shortest arc remains continuous through the +/-180 degree boundary.
            double delta = Math.atan2(previousX * y - previousY * x, previousX * x + previousY * y);
            steer = (float) Math.max(-1, Math.min(1, steer - delta / (4 * Math.PI)));
        }
        previousX = x;
        previousY = y;
        tracking = true;
    }

    void releaseWheel() {
        dragging = false;
    }

    void shift(boolean down, long now) {
        if (down) {
            lowerAt = now + 500;
            repeated = false;
        } else if (lowerAt >= 0) {
            if (!repeated) {
                limit = Math.min(100, Math.max(0, limit + (now < lowerAt ? 20 : -20)));
            }
            lowerAt = -1;
        }
    }

    void cancelShift() {
        lowerAt = -1;
    }

    String limitLabel(boolean parked, boolean backing) {
        if (!parked && backing) return "R 挡 · 限速 4.5 km/h";
        return (parked ? "P" : "D") + " 挡 · 限速 " + BANDS[limit / 20] + " km/h";
    }

    void tick(long now, float dt, float speed, boolean backing) {
        if (lowerAt >= 0 && now >= lowerAt) {
            repeated = true;
            limit = Math.max(0, limit - 20);
            lowerAt = now + 300;
        }
        if (!dragging) {
            float angle = Math.abs(steer);
            float rate = Math.max(.27f, Math.min(1.25f, 3.4f * angle));
            steer = Math.copySign(Math.max(0, angle - rate * dt), steer);
        }

        boolean changing = forward != reverse && speed > 0 && reverse != backing;
        braking = brake || (forward && reverse) || (online && changing);
        boolean back = reverse && !forward && !braking;
        if (back != reversing) pedal = 0;
        reversing = back;
        transmittedSteer = steer;
        if (braking || forward == reverse || limit == 0) pedal = 0;
        else if (online) pedal = Math.min(1f, pedal + 1.4f * dt);
        else pedal = 1;
        // The offline simulation integrates pedal pressure and damps the steering itself.
        if (online) transmittedSteer *= Math.max(.32f, 4f / Math.max(4f, speed));
    }

    void release() {
        releaseWheel();
        forward = reverse = brake = false;
        braking = reversing = false;
        steer = transmittedSteer = pedal = 0;
        cancelShift();
    }
}
