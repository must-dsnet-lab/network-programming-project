package org.rover.tianmen.preflight;

/** Each seat owns its own action set, steering integrator and speed selector. */
public final class TouchDriveTest {
    public static void main(String[] args) {
        TouchDrive a = new TouchDrive(), b = new TouchDrive();
        assert args.length == 7;
        for (int band = 0; band <= 5; band++) {
            a.limit = band * 20;
            assert a.limitLabel(false, false).equals("D 挡 · 限速 " + args[band] + " km/h");
            assert a.limitLabel(true, true).equals("P 挡 · 限速 " + args[band] + " km/h");
            assert a.limitLabel(false, true).equals("R 挡 · 限速 " + args[6] + " km/h");
        }
        a.limit = 0;
        assert a.limit == 0;
        a.shift(true, 0);
        a.shift(false, 100);
        assert a.limit == 20 && b.limit == 0;
        a.shift(true, 110);
        a.shift(false, 130);
        a.shift(true, 200);
        a.tick(699, 0.01f, 0, false);
        assert a.limit == 40;
        a.tick(700, 0.01f, 0, false);
        assert a.limit == 20;
        a.tick(1000, 0.01f, 0, false);
        a.shift(false, 1100);
        assert a.limit == 0;
        a.shift(true, 1200);
        a.shift(false, 1300);
        assert a.limitLabel(true, false).equals("P 挡 · 限速 6 km/h");
        assert a.limitLabel(false, false).equals("D 挡 · 限速 6 km/h");
        assert a.limitLabel(false, true).equals("R 挡 · 限速 4.5 km/h");
        a.forward = true;
        a.beginWheel(0, -1);
        b.beginWheel(0, -1);
        // Independent finger rotation. A counterclockwise, B clockwise.
        a.moveWheel(-1, 0);
        a.moveWheel(0, 1);
        b.moveWheel(1, 0);
        for (int i = 0; i < 10; i++) {
            a.tick(1400 + i * 50, .05f, 0, false);
            b.tick(1400 + i * 50, .05f, 0, false);
        }
        assert Math.abs(a.steer - .25f) < .0001f && b.steer == -.125f;
        assert a.pedal == 1 && b.pedal == 0;
        a.tick(1950, .05f, 0, false);
        assert Math.abs(a.steer - .25f) < .0001f;
        a.releaseWheel();
        a.tick(2000, .05f, 0, false);
        assert a.steer > 0 && a.steer < .25f;
        a.reverse = true;
        a.tick(2050, .05f, 0, false);
        assert a.braking && a.pedal == 0;
        a.forward = false;
        a.tick(2100, .05f, 0, false);
        assert a.reversing && !a.braking;
        a.shift(true, 2200);
        a.release();
        a.tick(2900, .05f, 0, false);
        assert a.limit == 20 && a.steer == 0 && !a.reversing && !a.reverse;
        assert b.steer == -.125f;
        a.online = true;
        a.forward = true;
        a.beginWheel(0, -1);
        a.moveWheel(-1, 0);
        a.tick(3000, .05f, 8, false);
        assert Math.abs(a.pedal - .07f) < .001f;
        assert Math.abs(a.transmittedSteer - .0625f) < .0001f;
        a.forward = false;
        a.reverse = true;
        a.tick(3050, .05f, 8, false);
        assert a.braking && a.pedal == 0;
        a.tick(3100, .05f, 0, false);
        assert a.reversing && a.pedal > 0;
        a.limit = 100;
        assert a.limitLabel(false, false).equals("D 挡 · 限速 48 km/h");
        a.release();
        for (int sign : new int[]{1, -1}) {
            a.beginWheel(1, 0);
            for (int i = 1; i <= 75; i++) {
                double angle = Math.toRadians(sign * i * 10);
                a.moveWheel((float) Math.cos(angle), (float) Math.sin(angle));
                assert Math.round(a.wheelDegrees()) == sign * Math.min(i * 10, 720);
            }
            // No dead travel after mechanical lock, no jump through the hub or on regrip.
            a.moveWheel(1, 0);
            assert Math.round(a.wheelDegrees()) == sign * 690;
            a.moveWheel(0, 0);
            a.moveWheel(-1, 0);
            assert Math.round(a.wheelDegrees()) == sign * 690;
            a.releaseWheel();
            a.tick(3250, .05f, 0, false);
            float residual = a.steer;
            assert Math.abs(residual) > .5 && Math.abs(residual) < 690f/720;
            a.beginWheel(0, -1);
            a.tick(3330, .05f, 0, false);
            assert residual == a.steer;
            a.releaseWheel();
            for (int i = 0; i < 60; i++) a.tick(3400 + i * 50, .05f, 0, false);
            assert a.steer == 0;
        }
    }
}
