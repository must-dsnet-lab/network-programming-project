package org.rover.tianmen.check;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;
import java.util.ArrayList;
import java.util.List;

/** Opt-in test APK for a disposable emulator. Drives only its own offline test round. */
public final class DualTouchCheck extends Instrumentation {
    private Activity game;

    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        start();
    }

    private void collect(View v, String label, List<View> matches) {
        if (!v.isShown() || !v.isEnabled()) return;
        if (label.contentEquals(v instanceof TextView ? ((TextView)v).getText() :
                String.valueOf(v.getContentDescription()))) matches.add(v);
        if (v instanceof ViewGroup) {
            ViewGroup parent = (ViewGroup)v;
            for (int i=0; i<parent.getChildCount(); i++) collect(parent.getChildAt(i), label, matches);
        }
    }

    private List<View> await(String label, int count) {
        long end = SystemClock.uptimeMillis() + 15000;
        List<View> matches = new ArrayList<>();
        do {
            runOnMainSync(() -> {
                matches.clear();
                if (game.hasWindowFocus()) collect(game.getWindow().getDecorView(), label, matches);
            });
            if (matches.size()==count) return matches;
            SystemClock.sleep(75);
        } while (SystemClock.uptimeMillis()<end);
        throw new AssertionError(label + " expected " + count + " got " + matches.size());
    }

    private void clickAll(String label, int count) {
        List<View> keys = await(label, count);
        runOnMainSync(() -> {
            for (View v : keys) {
                while (!v.isClickable() && v.getParent() instanceof View) v=(View)v.getParent();
                v.performClick();
            }
        });
        waitForIdleSync();
    }

    private void send(long start, int action, int... ids) {
        gesture(start, action, 0, ids);
    }

    private void gesture(long start, int action, double angle, int... ids) {
        MotionEvent.PointerProperties[] fingers = new MotionEvent.PointerProperties[ids.length];
        MotionEvent.PointerCoords[] points = new MotionEvent.PointerCoords[ids.length];
        runOnMainSync(() -> {
            List<View> pedals = new ArrayList<>();
            List<View> wheels = new ArrayList<>();
            collect(game.getWindow().getDecorView(), "油门", pedals);
            collect(game.getWindow().getDecorView(), "方向盘", wheels);
            for (int i=0; i<ids.length; i++) {
                View v = ids[i] < 2 ? pedals.get(ids[i]) : wheels.get(ids[i] - 2);
                int[] xy = new int[2];
                v.getLocationOnScreen(xy);
                fingers[i] = new MotionEvent.PointerProperties();
                fingers[i].id = ids[i];
                fingers[i].toolType = MotionEvent.TOOL_TYPE_FINGER;
                points[i] = new MotionEvent.PointerCoords();
                points[i].x = xy[0]+v.getWidth()/2f;
                points[i].y = xy[1]+v.getHeight()/2f;
                if (ids[i] >= 2) {
                    float radius = .4f * v.getWidth();
                    points[i].x += radius * Math.sin(ids[i] == 2 ? angle : -angle);
                    points[i].y -= radius * Math.cos(angle);
                }
                points[i].pressure = 1;
                points[i].size = .1f;
            }
        });
        MotionEvent e = MotionEvent.obtain(start, SystemClock.uptimeMillis(), action, ids.length,
                fingers, points, 0, 0, 1, 1, 0, 0, InputDevice.SOURCE_TOUCHSCREEN, 0);
        try { sendPointerSync(e); } finally { e.recycle(); }
    }

    private void verify(boolean first, boolean second) {
        verifyHeld("油门", first, second);
    }

    private void verifyHeld(String label, boolean first, boolean second) {
        List<View> pedals = await(label, 2);
        boolean[] pressed = new boolean[2];
        runOnMainSync(() -> {
            for (int i=0; i<2; i++) pressed[i]=pedals.get(i).isPressed();
        });
        if (pressed[0]!=first || pressed[1]!=second)
            throw new AssertionError(label + " state " + pressed[0] + "/" + pressed[1]);
    }

    @Override public void onStart() {
        Bundle proof = new Bundle();
        int code = Activity.RESULT_CANCELED;
        try {
            Intent launch = getTargetContext().getPackageManager()
                    .getLaunchIntentForPackage(getTargetContext().getPackageName());
            game = startActivitySync(launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            clickAll("同机双人", 1);
            clickAll("开启双窗", 1);
            clickAll("解除驻车", 2);
            await("驻车", 2);
            List<View> limits = await("D 挡 · 限速 0 km/h", 2);
            // Short taps exercise the actual shift-on-release path in both windows.
            for (View v : limits) {
                float[] centre = new float[2];
                runOnMainSync(() -> {
                    int[] p=new int[2];
                    v.getLocationOnScreen(p);
                    centre[0]=p[0]+v.getWidth()/2f;
                    centre[1]=p[1]+v.getHeight()/2f;
                });
                long now=SystemClock.uptimeMillis();
                for (int action : new int[]{MotionEvent.ACTION_DOWN,MotionEvent.ACTION_UP}) {
                    MotionEvent event=MotionEvent.obtain(now,SystemClock.uptimeMillis(),action,centre[0],centre[1],0);
                    event.setSource(InputDevice.SOURCE_TOUCHSCREEN);
                    try { sendPointerSync(event); } finally { event.recycle(); }
                }
            }
            await("D 挡 · 限速 6 km/h", 2);
            // Both players can turn through two full revolutions while holding their own pedals.
            long turn = SystemClock.uptimeMillis();
            send(turn, MotionEvent.ACTION_DOWN, 2);
            send(turn, MotionEvent.ACTION_POINTER_DOWN | (1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT), 2, 0);
            send(turn, MotionEvent.ACTION_POINTER_DOWN | (2 << MotionEvent.ACTION_POINTER_INDEX_SHIFT), 2, 0, 3);
            send(turn, MotionEvent.ACTION_POINTER_DOWN | (3 << MotionEvent.ACTION_POINTER_INDEX_SHIFT), 2, 0, 3, 1);
            for (int step = 1; step <= 48; step++) {
                gesture(turn, MotionEvent.ACTION_MOVE, step * Math.PI / 12, 2, 0, 3, 1);
                SystemClock.sleep(8);
            }
            verifyHeld("方向盘", true, true);
            verify(true, true);
            send(turn, MotionEvent.ACTION_POINTER_UP, 2, 0, 3, 1);
            verifyHeld("方向盘", false, true);
            verify(true, true);
            send(turn, MotionEvent.ACTION_POINTER_UP | (2 << MotionEvent.ACTION_POINTER_INDEX_SHIFT), 0, 3, 1);
            verifyHeld("方向盘", false, true);
            verify(true, false);
            send(turn, MotionEvent.ACTION_POINTER_UP, 0, 3);
            send(turn, MotionEvent.ACTION_UP, 3);
            verifyHeld("方向盘", false, false);
            verify(false, false);
            for (int i=0; i<2; i++) {
                long start = SystemClock.uptimeMillis();
                send(start, MotionEvent.ACTION_DOWN, i);
                verify(i==0, i==1);
                send(start, MotionEvent.ACTION_POINTER_DOWN | (1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT), i, 1-i);
                SystemClock.sleep(1800);
                verify(true, true);
                send(start, MotionEvent.ACTION_POINTER_UP, i, 1-i);
                SystemClock.sleep(400);
                verify(i!=0, i!=1);
                send(start, MotionEvent.ACTION_UP, 1-i);
                verify(false, false);
            }
            proof.putString("result","PASS: four-finger steering and pedals, both release orders and speed selectors");
            code=Activity.RESULT_OK;
        } catch (Throwable t) {
            proof.putString("failure", t.toString());
        } finally {
            if (game!=null) runOnMainSync(game::finish);
            finish(code, proof);
        }
    }
}
