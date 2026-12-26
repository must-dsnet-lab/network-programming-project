package org.rover.tianmen.preflight;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Shader;
import android.opengl.GLSurfaceView;
import android.view.MotionEvent;
import android.widget.FrameLayout;

import org.json.JSONObject;

import javax.microedition.khronos.egl.EGL10;
import javax.microedition.khronos.egl.EGLConfig;
import javax.microedition.khronos.egl.EGLDisplay;

import static java.lang.Math.*;

/** Each pane owns its camera, gestures and GL surface. The driver's seat never changes on inspection. */
public final class DriveMap extends FrameLayout {
    private final DriveRenderer renderer = new DriveRenderer(this::postInvalidateOnAnimation);
    private final GLSurfaceView surface;
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path dash = new Path();
    private LinearGradient trim;
    private int seat;
    private boolean seatFixed, lookingAtPeer, paused;
    private float lastX, lastY, distance, angle;
    private double savedYaw, savedPitch, savedZoom;

    public DriveMap(Context context) {
        super(context);
        surface = new GLSurfaceView(context);
        surface.setEGLContextClientVersion(2);
        surface.setEGLConfigChooser(DriveMap::chooseSurface);
        surface.setRenderer(renderer);
        surface.setRenderMode(GLSurfaceView.RENDERMODE_WHEN_DIRTY);
        addView(surface, new LayoutParams(LayoutParams.MATCH_PARENT,LayoutParams.MATCH_PARENT));
        home();
    }

    // Keep a 16-bit depth fallback for older devices. Never require multisampling.
    private static EGLConfig chooseSurface(EGL10 egl, EGLDisplay display) {
        int[] count=new int[1];
        EGLConfig[] result=new EGLConfig[1];
        for (int depth:new int[]{24,16}) {
            for (int samples:new int[]{2,0}) {
                int[] attributes={
                        EGL10.EGL_RENDERABLE_TYPE,4, // OpenGL ES 2
                        EGL10.EGL_RED_SIZE,8, EGL10.EGL_GREEN_SIZE,8, EGL10.EGL_BLUE_SIZE,8,
                        EGL10.EGL_SURFACE_TYPE,EGL10.EGL_WINDOW_BIT, EGL10.EGL_DEPTH_SIZE,depth,
                        EGL10.EGL_SAMPLES,samples, EGL10.EGL_NONE};
                if (egl.eglChooseConfig(display,attributes,result,1,count) && count[0]>0) return result[0];
            }
        }
        throw new IllegalStateException("没有适用的 OpenGL ES 2 深度缓冲区");
    }

    @Override protected void onWindowVisibilityChanged(int visibility) {
        super.onWindowVisibilityChanged(visibility);
        if (surface == null) return;
        if (visibility != VISIBLE && !paused) {
            paused = true;
            surface.onPause();
        } else if (visibility == VISIBLE && paused) {
            paused = false;
            surface.onResume();
            refresh();
        }
    }

    private void refresh() {
        if (!paused) surface.requestRender();
        invalidate();
    }

    /** Physical pixels covered by this pane's HUD, rail and pedals on each edge. */
    public void setMapInsets(int left, int top, int right, int bottom) {
        int[] old=renderer.mapInsets;
        if (old[0]==left && old[1]==top && old[2]==right && old[3]==bottom) return;
        renderer.mapInsets=new int[]{left,top,right,bottom};
        refresh();
    }

    public void setRoad(JSONObject next) {
        if (renderer.road == next) return;
        renderer.road = next;
        if (next == null) {
            renderer.vehicles = null;
            renderer.cab = renderer.overview = lookingAtPeer = false;
            home();
        }
        refresh();
    }

    public void setSeat(String id) {
        seatFixed = true;
        seat = "B".equals(id) ? 1 : 0;
        renderer.watched = seat;
        lookingAtPeer = false;
        renderer.overview = false;
        refresh();
    }

    private static boolean unchanged(JSONObject next, JSONObject previous, String id) {
        JSONObject a = next.optJSONObject(id), b = previous.optJSONObject(id);
        if (a == null || b == null || a.optBoolean("loaded") != b.optBoolean("loaded")) return false;
        JSONObject p=a.optJSONObject("truck"), q=b.optJSONObject("truck");
        return p != null && q != null
                && p.optDouble("x_m")==q.optDouble("x_m") && p.optDouble("y_m")==q.optDouble("y_m")
                && p.optDouble("z_m")==q.optDouble("z_m") && p.optDouble("s_m")==q.optDouble("s_m")
                && p.optDouble("pitch_rad")==q.optDouble("pitch_rad")
                && p.optDouble("heading_rad")==q.optDouble("heading_rad");
    }

    public void setSnapshot(JSONObject session) {
        if (!seatFixed && session != null) seat = "B".equals(session.optString("seat")) ? 1 : 0;
        renderer.watched = lookingAtPeer ? 1 - seat : seat;
        JSONObject view = session == null ? null : session.optJSONObject("view");
        JSONObject state = view == null ? null : view.optJSONObject("state");
        JSONObject pair = state == null ? null : state.optJSONObject("vehicles");
        JSONObject previous = renderer.vehicles;
        if (seatFixed && pair != null && previous != null && unchanged(pair, previous, "A")
                && unchanged(pair, previous, "B")) return;
        renderer.vehicles = pair;
        refresh();
    }

    public String viewLabel() {
        if (renderer.overview) return "全图";
        return (renderer.cab ? "驾驶室 " : "跟车 ") + (renderer.watched == 0 ? "A" : "B");
    }

    private void home() {
        renderer.panX = renderer.panY = 0;
        renderer.zoom = 1;
        renderer.yaw = 0;
        renderer.pitch = renderer.overview ? DriveRenderer.MAP_PITCH : renderer.cab ? 0 : atan2(5.4,hypot(15.5,1.45));
    }

    public void cycleView() {
        renderer.overview = false;
        renderer.cab = !renderer.cab;
        home();
        refresh();
    }

    public void toggleOverview() {
        if (!renderer.overview) {
            savedYaw = renderer.yaw;
            savedPitch = renderer.pitch;
            savedZoom = renderer.zoom;
            renderer.overview = true;
            home();
        } else {
            renderer.yaw = savedYaw;
            renderer.pitch = savedPitch;
            renderer.zoom = savedZoom;
            renderer.overview = false;
        }
        refresh();
    }

    public void resetCamera() {
        if (!renderer.overview) renderer.cab = false;
        home();
        refresh();
    }

    public void toggleTruck() {
        lookingAtPeer = !lookingAtPeer;
        renderer.watched = lookingAtPeer ? 1-seat : seat;
        renderer.overview = false;
        home();
        refresh();
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        int action = e.getActionMasked();
        if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
            if (getParent()!=null) getParent().requestDisallowInterceptTouchEvent(false);
            distance = 0;
            return true;
        }
        if (action == MotionEvent.ACTION_DOWN) getParent().requestDisallowInterceptTouchEvent(true);
        if (action == MotionEvent.ACTION_POINTER_UP) {
            int other = e.getActionIndex()==0 ? 1 : 0;
            lastX=e.getX(other); lastY=e.getY(other); distance=0;
            return true;
        }
        float x=e.getX(), y=e.getY();
        double sensitivity=PI/max(1,getWidth());
        if (e.getPointerCount()>=2) {
            float dx = e.getX(1)-x, dy=e.getY(1)-y;
            float span=(float)hypot(dx,dy), turn=(float)atan2(dy,dx);
            x+=dx*.5f; y+=dy*.5f;
            if (action==MotionEvent.ACTION_MOVE && distance>4 && span>4 && (!renderer.cab || renderer.overview)) {
                renderer.yaw+=turn-angle;
                renderer.zoom=clamp(renderer.zoom*span/distance,.5,renderer.overview?24:1.65);
                renderer.pitch=clamp(renderer.pitch+(y-lastY)*sensitivity,
                        toRadians(renderer.overview?22:12),toRadians(renderer.overview?85:75));
            }
            distance=span;
            angle=turn;
        } else if (action == MotionEvent.ACTION_MOVE) {
            double dx=x-lastX, dy=y-lastY;
            if (renderer.overview) {
                double a=renderer.baseMapYaw+renderer.yaw, k=1/(renderer.zoom*renderer.mapPixelsPerSpan);
                dy/=sin(renderer.pitch);
                renderer.panX=clamp(renderer.panX+k*(sin(a)*dx-cos(a)*dy),-1,1);
                renderer.panY=clamp(renderer.panY-k*(cos(a)*dx+sin(a)*dy),-1,1);
            } else {
                renderer.yaw+=dx*sensitivity;
                if (renderer.cab) renderer.yaw=clamp(renderer.yaw,-1.42,1.42);
                renderer.pitch=clamp(renderer.pitch+dy*sensitivity,
                        renderer.cab?-.44:toRadians(12),renderer.cab?.44:toRadians(75));
            }
        }
        lastX=x; lastY=y;
        refresh();
        return true;
    }

    private static double clamp(double v,double lo,double hi) {
        return max(lo,min(hi,v));
    }

    @Override protected void onSizeChanged(int w,int h,int oldW,int oldH) {
        super.onSizeChanged(w,h,oldW,oldH);
        if(h>0) trim=new LinearGradient(0,h*.708f,0,h,0xff394749,0xff111d1f,Shader.TileMode.CLAMP);
    }

    private void mapPins(Canvas canvas, float[] vp, float w, float h) {
        float radius = min(w,h)*.025f;
        for (int i=0;i<2;i++) {
            String seat = i==0 ? "A" : "B";
            JSONObject vehicle=renderer.vehicles.optJSONObject(seat);
            JSONObject t=vehicle==null ? null : vehicle.optJSONObject("truck");
            if(t==null) continue;
            double x=t.optDouble("x_m"), y=t.optDouble("y_m"), z=t.optDouble("z_m");
            double depth=vp[3]*x+vp[7]*y+vp[11]*z+vp[15];
            if (depth<1) continue;
            float cx=(float)((1+(vp[0]*x+vp[4]*y+vp[8]*z+vp[12])/depth)*w*.5);
            float cy=(float)((1-(vp[1]*x+vp[5]*y+vp[9]*z+vp[13])/depth)*h*.5);
            float top=cy+(i==0 ? -1 : 1)*radius*1.45f;
            paint.setStyle(Paint.Style.FILL);
            paint.setColor(0xff102125);
            paint.setStrokeWidth(radius*.2f);
            canvas.drawLine(cx,cy,cx,top,paint);
            canvas.drawCircle(cx,top,radius*1.12f,paint);
            paint.setColor(i==0?0xffffc662:0xff7fd8ca);
            canvas.drawCircle(cx,top,radius,paint);
            paint.setTextSize(radius*1.36f);
            paint.setTextAlign(Paint.Align.CENTER);
            paint.setColor(0xff102125);
            canvas.drawText(seat,cx,top-(paint.ascent()+paint.descent())*.5f,paint);
        }
    }

    @Override protected void dispatchDraw(Canvas canvas) {
        super.dispatchDraw(canvas);
        float w=getWidth(),h=getHeight();
        if (renderer.vehicles==null || renderer.road==null) {
            paint.setStyle(Paint.Style.FILL);
            paint.setTextSize(min(w*.053f,h*.052f));
            paint.setTextAlign(Paint.Align.CENTER);
            paint.setColor(0xffdce6df);
            canvas.drawText("正在同步道路和车辆…",w*.5f,h*.5f,paint);
            return;
        }
        if (renderer.overview) {
            if (renderer.mapProjection != null) mapPins(canvas, renderer.mapProjection, w, h);
            return;
        }
        if (!renderer.cab) return;
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(0xff202e30);
        canvas.drawRect(0,0,w,h*.033f,paint);
        canvas.drawRect(0,0,w*.031f,h,paint);
        canvas.drawRect(w*.969f,0,w,h,paint);
        DriveProjection.Frame frame=renderer.frame;
        if (frame==null) return;
        dash.reset();
        dash.moveTo(0,frame.dashY);
        dash.cubicTo(w*.3f,frame.dashY+.04f*h,w*.72f,frame.dashY+.01f*h,w,frame.dashY-.01f*h);
        dash.lineTo(w,h); dash.lineTo(0,h); dash.close();
        paint.setShader(trim);
        canvas.drawPath(dash,paint);
        paint.setShader(null);
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(max(3,h*.009f));
        for (int side=-1; side<=1; side+=2) {
            int left = side>0 ? frame.mirrorLeft : frame.mirrorRight;
            int right = left + frame.mirrorWidth;
            canvas.drawRect(left,frame.mirrorTop,right,frame.mirrorBottom,paint);
            canvas.drawLine(left,frame.mirrorSeam,right,frame.mirrorSeam,paint);
        }
    }
}
