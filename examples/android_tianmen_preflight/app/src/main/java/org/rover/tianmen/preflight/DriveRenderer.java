package org.rover.tianmen.preflight;

import android.opengl.GLSurfaceView;
import android.opengl.Matrix;
import org.json.JSONArray;
import org.json.JSONObject;

import javax.microedition.khronos.egl.EGLConfig;
import javax.microedition.khronos.opengles.GL10;

import static android.opengl.GLES20.*;
import static java.lang.Math.*;

/** One on-demand GL scene per driver's pane. It never owns or advances the simulation. */
final class DriveRenderer implements GLSurfaceView.Renderer {
    private static final String VERTEX =
            "uniform mat4 vp; uniform highp vec3 origin; uniform float haze; attribute vec3 position; attribute vec4 tint; varying mediump vec3 rgb;"
            + "void main(){ gl_Position=vp*vec4(position-origin,1.);"
            + "rgb=mix(tint.rgb,vec3(.66,.78,.80),smoothstep(120.,420.,gl_Position.w)*haze); }";
    private static final String FRAGMENT =
            "precision mediump float; varying mediump vec3 rgb; void main(){gl_FragColor=vec4(rgb,1.);}";
    private final int[] buffers = new int[4], counts = new int[4];
    private final float[] view = new float[16], projection = new float[16], vp = new float[16];
    volatile float[] mapProjection;
    private final float[] obj = new float[16], transform = new float[16];
    private int program, matrix, origin, haze, width, height, route;
    private DriveProjection path;
    private JSONObject meshSource;
    private final JSONObject[] trucks = new JSONObject[2];
    private final Boolean[] loaded = new Boolean[2];
    private final Runnable invalidatePins;
    private final int[] region = new int[4];
    private double eyeX, eyeY, eyeZ, terrainRadius;

    DriveRenderer(Runnable invalidatePins) {
        this.invalidatePins = invalidatePins;
    }

    // The UI only publishes fully constructed objects. OpenGL state is GL-thread confined.
    volatile JSONObject road, vehicles;
    volatile int watched;
    volatile boolean overview, cab;
    volatile double yaw, pitch, zoom = 1, panX, panY;
    volatile int[] mapInsets=new int[4];
    volatile DriveProjection.Frame frame;
    volatile double baseMapYaw, mapPixelsPerSpan=1;
    private MapFit fit;
    static final double MAP_PITCH=atan2(.78,hypot(.12,.33));

    /** Fit the projected road edges, including stations and passing bays, inside the clear HUD area. */
    static final class MapFit {
        final DriveProjection.Frame layout;
        double yaw, x, y, scale;
        MapFit(DriveProjection path, int width, int height, DriveProjection.Frame frame) {
            layout=frame;
            double radius=.025*min(width,height);
            double clearW=max(1,width-frame.mapLeft-frame.edges[2]-3*radius);
            // A extends above the road and B below, each by 1.45 + 1.12 pin radii.
            double clearH=max(1,height-frame.edges[1]-frame.mapBottom-5.8*radius);
            double rise=sin(MAP_PITCH), run=cos(MAP_PITCH);
            for (int i=0;i<72;i++) {
                double angle=toRadians(i*5), c=cos(angle), s=sin(angle);
                double left=Double.MAX_VALUE, right=-left, low=left, high=-left;
                for (double[] p:path.road) {
                    double altitude=(p[8]-path.centerZ)*run;
                    for (int edge=4;edge<=6;edge+=2) {
                        double dx=p[edge]-path.centerX, dy=p[edge+1]-path.centerY;
                        double u=-s*dx+c*dy, v=altitude-rise*(c*dx+s*dy);
                        left=min(left,u); right=max(right,u);
                        low=min(low,v); high=max(high,v);
                    }
                }
                double pixels=min(clearW/max(1,right-left),clearH/max(1,high-low));
                if (pixels<=scale) continue;
                scale=pixels;
                yaw=angle;
                x=(left+right)*.5;
                y=(low+high)*.5;
            }
        }
    }

    private static int shader(int type, String source) {
        int result = glCreateShader(type);
        glShaderSource(result,source);
        glCompileShader(result);
        int[] status = new int[1];
        glGetShaderiv(result,GL_COMPILE_STATUS,status,0);
        if(status[0]==0) throw new IllegalStateException(glGetShaderInfoLog(result));
        return result;
    }

    @Override public void onSurfaceCreated(GL10 unused, EGLConfig config) {
        meshSource=null;
        path=null;
        int vertex=shader(GL_VERTEX_SHADER,VERTEX), fragment=shader(GL_FRAGMENT_SHADER,FRAGMENT);
        program=glCreateProgram();
        glAttachShader(program,vertex);
        glAttachShader(program,fragment);
        glBindAttribLocation(program,0,"position");
        glBindAttribLocation(program,1,"tint");
        glLinkProgram(program);
        glDeleteShader(vertex);
        glDeleteShader(fragment);
        int[] status=new int[1];
        glGetProgramiv(program,GL_LINK_STATUS,status,0);
        if(status[0]==0) throw new IllegalStateException(glGetProgramInfoLog(program));
        glUseProgram(program);
        matrix=glGetUniformLocation(program,"vp");
        origin=glGetUniformLocation(program,"origin");
        haze=glGetUniformLocation(program,"haze");
        glGenBuffers(4,buffers,0);
        glEnableVertexAttribArray(0);
        glEnableVertexAttribArray(1);
        glEnable(GL_DEPTH_TEST);
        glClearColor(.63f,.79f,.87f,1);
    }

    @Override public void onSurfaceChanged(GL10 unused,int w,int h) {
        frame=null;
        fit=null;
        width=w;
        height=h;
    }

    private void upload(int index, DriveMesh mesh) {
        if(mesh==null) {counts[index]=0; return;}
        int size=mesh.data.position();
        counts[index]=size/DriveMesh.STRIDE;
        mesh.data.flip();
        glBindBuffer(GL_ARRAY_BUFFER,buffers[index]);
        glBufferData(GL_ARRAY_BUFFER,size,mesh.data,GL_STATIC_DRAW);
    }

    private void draw(int index) {
        if(counts[index]==0) return;
        glBindBuffer(GL_ARRAY_BUFFER,buffers[index]);
        glVertexAttribPointer(0,3,GL_FLOAT,false,DriveMesh.STRIDE,0);
        glVertexAttribPointer(1,4,GL_UNSIGNED_BYTE,true,DriveMesh.STRIDE,12);
        if (index!=0 || terrainRadius==0) {
            glDrawArrays(GL_TRIANGLES,0,counts[index]);
            return;
        }
        path.visibleTiles(eyeX,eyeY,terrainRadius,region);
        int vertices=DriveProjection.TILE_VERTICES;
        for (int row=region[1]; row<region[3] && region[0]<region[2]; row++) {
            glDrawArrays(GL_TRIANGLES,(row*path.cols+region[0])*vertices,(region[2]-region[0])*vertices);
        }
        int water=path.rows*path.cols*vertices;
        if (water<counts[0]) glDrawArrays(GL_TRIANGLES,water,counts[0]-water);
    }

    private static double[][] rows(JSONArray source,int components) {
        double[][] result=new double[source==null?0:source.length()][components];
        for(int i=0;i<result.length;i++) {
            JSONArray item=source.optJSONArray(i);
            if(item==null || item.length()<components) return new double[0][];
            for(int k=0;k<components;k++) {
                result[i][k]=item.optDouble(k);
                if(!Double.isFinite(result[i][k])) return new double[0][];
            }
        }
        return result;
    }

    private void load(JSONObject next) {
        fit=null;
        meshSource=next;
        loaded[0]=loaded[1]=null;
        path=null;
        if(next==null) return;
        double[][] points=rows(next.optJSONArray("points"),9);
        if(points.length<2) return;
        for (int i=0;i<points.length;i++) {
            if (points[i][2]<=0 || (i>0 && points[i][3]<=points[i-1][3])) return;
        }
        path=new DriveProjection(points,rows(next.optJSONArray("rail_gaps"),2));
        double start=next.optDouble("start_m"), end=next.optDouble("end_m");
        route=start<100?2:start<5000?1:0;
        JSONObject terrain=next.optJSONObject("terrain");
        JSONArray heights=terrain==null ? null : terrain.optJSONArray("heights");
        JSONArray first=heights==null ? null : heights.optJSONArray(0);
        upload(0,first==null ? null : DriveMesh.ground(path,rows(heights,first.length()),
                terrain.optDouble("x"),terrain.optDouble("y"),terrain.optDouble("step"),
                rows(next.optJSONArray("water"),3)));
        upload(1,DriveMesh.road(path,start,end,next.optDouble("station_half_length_m",14),
                next.optDouble("bay_start_m"),next.optDouble("bay_end_m")));
    }

    private static float num(JSONObject truck,String key) {
        return (float)truck.optDouble(key,0);
    }

    private void truck(int i, JSONObject vehicle) {
        JSONObject t=vehicle==null ? null : vehicle.optJSONObject("truck");
        trucks[i]=t;
        if(t==null) return;
        boolean cargo=vehicle.optBoolean("loaded");
        if(loaded[i]!=null && loaded[i]==cargo) return;
        JSONObject dims=t.optJSONObject("dimensions");
        upload(i+2,DriveMesh.truck(i==0,dims==null?8.56:dims.optDouble("length_m",8.56),
                dims==null?2.54:dims.optDouble("width_m",2.54),cargo,route));
        loaded[i]=cargo;
    }

    @Override public void onDrawFrame(GL10 unused) {
        glViewport(0,0,width,height);
        glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
        JSONObject next=road, pair=vehicles;
        if(next!=meshSource) load(next);
        if(path==null || pair==null || width<=0 || height<=0) return;
        if (frame==null || frame.edges!=mapInsets) {
            frame=new DriveProjection.Frame(width,height,mapInsets);
            invalidatePins.run();
        }
        truck(0,pair.optJSONObject("A"));
        truck(1,pair.optJSONObject("B"));
        int seat=watched;
        JSONObject t=trucks[seat];
        if(t==null) return;
        double x=num(t,"x_m"), y=num(t,"y_m"), z=num(t,"z_m");
        double a=num(t,"heading_rad"), p=num(t,"pitch_rad"), s=num(t,"s_m");
        double rot=yaw, tilt=pitch;
        if(overview) {
            projectMap(rot,tilt);
            paint(-1,true);
            float[] absolute=vp.clone();
            Matrix.translateM(absolute,0,(float)-eyeX,(float)-eyeY,(float)-eyeZ);
            mapProjection=absolute;
            invalidatePins.run();
        } else if(cab) {
            JSONObject dims=t.optJSONObject("dimensions");
            double length=dims==null?8.56:dims.optDouble("length_m",8.56);
            double body=dims==null?2.54:dims.optDouble("width_m",2.54);
            float[] eye=DriveProjection.driver(x,y,z,a,p,length,body);
            double angle=a+rot;
            look(eye[0],eye[1],eye[2],eye[0]+16*cos(angle),eye[1]+16*sin(angle),
                    eye[2]+16*tan(p+tilt-atan2(1.7,16)));
            project(width,height,true,false,0);
            paint(seat,false);
            mirrors(x,y,z,a,p,length,body);
        } else {
            double roadHeading=path.heading(s);
            int direction=cos(roadHeading-a)>=0?1:-1;
            double heading=roadHeading+(direction<0?PI:0)+atan2(1.45,15.5)+rot;
            double range=16.477/zoom, reach=range*cos(tilt);
            double ex=x-reach*cos(heading), ey=y-reach*sin(heading);
            double ez=z+1.4+range*sin(tilt);
            // Lift the chase camera along steep terrain without changing the vehicle pose.
            for (int i=1;i<=16;i++) {
                double f=i/16.;
                double floor=path.floor(x+(ex-x)*f,y+(ey-y)*f);
                ez=max(ez,z+1.4+(floor+.5-z-1.4)/f);
            }
            double ahead=s+13*direction, weight=pow(max(0,cos(rot)),2)*min(1,reach/15.57);
            double dx=path.position(ahead,0)-x+.45*direction*sin(path.heading(ahead));
            double dy=path.position(ahead,1)-y-.45*direction*cos(path.heading(ahead));
            look(ex,ey,ez,x+dx*weight,y+dy*weight,z+1.4+(path.position(ahead,8)-z-.4)*weight);
            project(width,height,false,false,(float)weight);
            paint(-1,false);
        }
    }

    private void look(double x,double y,double z,double tx,double ty,double tz) {
        eyeX=x;
        eyeY=y;
        eyeZ=z;
        // Project relative to the eye. A large absolute world translation in the projection
        // matrix costs depth precision near the upper station, over a kilometre from origin.
        Matrix.setLookAtM(view,0,0,0,0,(float)(tx-x),(float)(ty-y),(float)(tz-z),0,0,1);
    }

    private void projectMap(double rotation,double tilt) {
        if (fit==null || frame!=fit.layout) {
            fit=new MapFit(path,width,height,frame);
            baseMapYaw=fit.yaw;
            mapPixelsPerSpan=max(1,fit.scale*path.span);
        }
        // The look-at target is the centre of the fitted route, not the centre of the full screen.
        double c=cos(fit.yaw), s=sin(fit.yaw), offset=fit.y/sin(MAP_PITCH);
        double cx=path.centerX-s*fit.x-c*offset+panX*path.span;
        double cy=path.centerY+c*fit.x-s*offset+panY*path.span;
        double dist=4*path.span, angle=rotation+fit.yaw;
        look(cx+dist*cos(tilt)*cos(angle),cy+dist*cos(tilt)*sin(angle),
                path.centerZ+dist*sin(tilt),cx,cy,path.centerZ);
        float unit=(float)(1/(fit.scale*zoom));
        float x=(width+frame.mapLeft-frame.edges[2])*.5f, y=(height+frame.edges[1]-frame.mapBottom)*.5f;
        Matrix.orthoM(projection,0,-x*unit,(width-x)*unit,(y-height)*unit,y*unit,1,(float)(2*dist));
        Matrix.multiplyMM(vp,0,projection,0,view,0);
        terrainRadius=0;
    }

    private void project(int w,int h,boolean driver,boolean mirror,float lookAhead) {
        terrainRadius=mirror ? 144 : 520;
        float near=mirror ? .35f : .8f;
        float focal=mirror ? h*.9f : driver ? min(h*1.02f,w*.85f)*.94f : frame.focal;
        float rx=.5f*w/focal*near, ry=.5f*h/focal*near;
        Matrix.frustumM(projection,0,-rx,rx,-ry,ry,near,mirror?120:520);
        if (!mirror) {
            projection[8]=1-2*(driver ? frame.cabX : frame.chaseX)/w;
            // Lift the rear bumper above the pedals when looking down the road, and
            // return the truck to the middle when orbiting around to see the cab.
            projection[9]=2*(driver ? frame.cabY : frame.chaseY-.172f*focal*lookAhead)/h-1;
        }
        if(mirror) projection[0]*=-1;
        Matrix.multiplyMM(vp,0,projection,0,view,0);
    }

    private void paint(int hidden,boolean map) {
        glUniform1f(haze,map ? 0f : 1f);
        glUniform3f(origin,(float)eyeX,(float)eyeY,(float)eyeZ);
        glUniformMatrix4fv(matrix,1,false,vp,0);
        draw(0);
        draw(1);
        glUniform3f(origin,0,0,0);
        for(int i=0;i<2;i++) {
            JSONObject t=trucks[i];
            if(t==null || hidden==i) continue;
            Matrix.setIdentityM(obj,0);
            Matrix.translateM(obj,0,num(t,"x_m")-(float)eyeX,num(t,"y_m")-(float)eyeY,num(t,"z_m")-(float)eyeZ);
            Matrix.rotateM(obj,0,(float)toDegrees(num(t,"heading_rad")),0,0,1);
            Matrix.rotateM(obj,0,(float)-toDegrees(num(t,"pitch_rad")),0,1,0);
            Matrix.multiplyMM(transform,0,vp,0,obj,0);
            glUniformMatrix4fv(matrix,1,false,transform,0);
            draw(2+i);
        }
    }

    private void mirrors(double x,double y,double z,double yaw,double pitch,double length,double body) {
        int w=frame.mirrorWidth;
        glEnable(GL_SCISSOR_TEST);
        for (int side=-1; side<=1; side+=2) {
            int edge=side>0 ? frame.mirrorLeft : frame.mirrorRight;
            double f=length*.39, l=side*(body*.5+.46);
            double xx=x+f*cos(yaw)-l*sin(yaw), yy=y+f*sin(yaw)+l*cos(yaw);
            for (int i=0; i<2; i++) {
                boolean wide = i==1;
                int h=wide ? frame.mirrorBottom-frame.mirrorSeam : frame.mirrorSeam-frame.mirrorTop;
                int bottom=height-(wide ? frame.mirrorBottom : frame.mirrorSeam);
                glViewport(edge,bottom,w,h);
                glScissor(edge,bottom,w,h);
                glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
                double distance=wide ? 5.5 : 24, lateral=side*(wide ? 2.8 : 6.2);
                double zz=z + (wide ? 2.40 : 2.65) + f*sin(pitch);
                look(xx,yy,zz,xx-distance*cos(yaw)-lateral*sin(yaw),yy-distance*sin(yaw)+lateral*cos(yaw),
                        zz - (wide ? 3.8 : 2) - distance*sin(pitch));
                project(w,h,false,true,0);
                paint(-1,false);
            }
        }
        glDisable(GL_SCISSOR_TEST);
    }
}
