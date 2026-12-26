package org.rover.tianmen.preflight;

import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.Arrays;

/** Build coloured XYZ triangles once per route or truck load change, on the GL thread. */
final class DriveMesh {
    static final int STRIDE = 16;  // three little-endian floats and four colour bytes
    ByteBuffer data;
    private double x, y, z, cos = 1, sin;

    private DriveMesh(int vertices) {
        data = ByteBuffer.allocateDirect(vertices * STRIDE).order(ByteOrder.LITTLE_ENDIAN);
    }

    private void vertex(double[] v, int rgb) {
        if (data.remaining() < STRIDE) {
            ByteBuffer next = ByteBuffer.allocateDirect(data.capacity() * 2).order(ByteOrder.LITTLE_ENDIAN);
            data.flip();
            next.put(data);
            data = next;
        }
        data.putFloat((float)v[0]).putFloat((float)v[1]).putFloat((float)v[2])
                .putInt(Integer.reverseBytes(rgb << 8 | 255));
    }

    private void triangle(double[] a, double[] b, double[] c, int rgb) {
        vertex(a, rgb);
        vertex(b, rgb);
        vertex(c, rgb);
    }

    private void quad(double[] a, double[] b, double[] c, double[] d, int rgb) {
        triangle(a,b,c,rgb);
        triangle(a,c,d,rgb);
    }

    private double[] local(double forward, double left, double height) {
        return new double[]{x + forward*cos - left*sin, y + forward*sin + left*cos, z + height};
    }

    private static int shade(int rgb, double scale) {
        int r = (int)Math.min(255, (rgb >> 16) * scale);
        int g = (int)Math.min(255, ((rgb >> 8) & 255) * scale);
        int b = (int)Math.min(255, (rgb & 255) * scale);
        return r << 16 | g << 8 | b;
    }

    private void box(double a, double b, double l, double r, double bottom, double top, int color) {
        double[] p = local(a,l,bottom), q = local(b,l,bottom), t = local(b,r,bottom), s = local(a,r,bottom);
        double[] u = local(a,l,top), v = local(b,l,top), w = local(b,r,top), h = local(a,r,top);
        quad(p,q,v,u,shade(color,.89));
        quad(q,t,w,v,shade(color,.79));
        quad(t,s,h,w,color);
        quad(s,p,u,h,shade(color,.94));
        quad(u,v,w,h,shade(color,1.12));
        quad(p,q,t,s,shade(color,.62));
    }

    private void tire(double axle, double side, double width) {
        double outer = side * width, inner = side * (width - .34);
        for (int i = 0; i < 12; ++i) {
            double from = i * Math.PI / 6, to = (i+1) * Math.PI / 6;
            double x0 = Math.cos(from), x1 = Math.cos(to), y0 = Math.sin(from), y1 = Math.sin(to);
            double[] p = local(axle + .49*x0, outer, .49 + .49*y0);
            double[] q = local(axle + .49*x1, outer, .49 + .49*y1);
            quad(p,q,local(axle+.49*x1,inner,.49+.49*y1),local(axle+.49*x0,inner,.49+.49*y0),
                    shade(0x242d31,1+.18*y0));
            double[] hub0=local(axle+.26*x0,outer,.49+.26*y0), hub1=local(axle+.26*x1,outer,.49+.26*y1);
            quad(p,q,hub1,hub0,0x20292c);
            triangle(hub0,hub1,local(axle,outer,.49),0x647579);
        }
    }

    // Windows, lights and grille subdivide the shell. Stacking boxes even 1 cm apart can
    // collapse to the same depth value on a phone at the normal chase camera distance.
    private void cab(double rear, double front, double half, int color) {
        double[] levels={1.18,1.46,1.49,1.66,1.86,2.52,3.04,3.21};
        double[] columns={-half,-1.14,-.79,-.64,.64,.79,1.14,half};
        for (int i=1;i<levels.length;i++) {
            double lo=levels[i-1],hi=levels[i];
            boolean glass=lo==2.52;
            for (int j=1;j<columns.length;j++) {
                double a=columns[j-1],b=columns[j];
                boolean lamp=(j==2 || j==6) && lo>=1.46 && hi<=1.66;
                boolean grille=j==4 && lo>=1.49 && hi<=1.86;
                int panel=glass ? 0x475c61 : lamp ? 0xe9e6d5 : grille ? 0x354046 : color;
                quad(local(front,a,lo),local(front,b,lo),local(front,b,hi),local(front,a,hi),shade(panel,.79));
            }
            for (int side : new int[]{-1,1}) {
                double y=side*half;
                double frame=glass ? rear+.14 : rear;
                double tint=side<0 ? .89 : 1;
                if (glass) quad(local(rear,y,lo),local(frame,y,lo),local(frame,y,hi),local(rear,y,hi),shade(color,tint));
                quad(local(frame,y,lo),local(front,y,lo),local(front,y,hi),local(frame,y,hi),
                        shade(glass ? 0x475c61 : color,tint));
            }
        }
        quad(local(rear,-half,1.18),local(rear,half,1.18),local(rear,half,3.21),local(rear,-half,3.21),shade(color,.94));
        for (double z:new double[]{1.18,3.21}) {
            quad(local(rear,-half,z),local(rear,half,z),local(front,half,z),local(front,-half,z),
                    shade(color,z==1.18 ? .62 : 1.12));
        }
    }

    static DriveMesh truck(boolean a, double length, double width, boolean loaded, int route) {
        DriveMesh m = new DriveMesh(3000);
        double back = -length/2, front = length/2, cab = front*.36, half = width/2;
        int color = a ? 0xd9aa58 : 0x6eb5b1;
        m.box(back,front,-half*.87,half*.87,.42,1.18,0x252f32);
        m.cab(cab,front,half,color);
        m.box(back+.08,cab-.14,-half,half,1.18,1.30,0x526163);
        m.box(back+.08,back+.21,-half+.13,half-.13,1.30,1.96,color);
        m.box(cab-.27,cab-.14,-half+.13,half-.13,1.30,2.23,color);
        for (int side : new int[]{-1,1}) {
            m.box(back+.08,cab-.14,side*(half-.13),side*half,1.30,2.03,color);
            m.box(back-.02,back,side*.74,side*1.06,.74,.89,0xe25941);
            for (double axle : new double[]{-.78,-.48,.66}) m.tire(axle*front,side,half);
        }
        if (loaded) {
            double dx = (cab-back-.62) / 4;
            for (int i = 0; i < 4; ++i) {
                double p = back+.31+i*dx, q = p+dx-.04;
                for (int k = 0; k < 2; ++k) {
                    double s = (k-1)*(half-.20);
                    int material = route == 0 ? 0xada997 : route == 1 ? 0x9c7c55 : 0x827b70;
                    m.box(p,q,s+.02,s+half-.22,1.30,2.19 + .09*((i+k)%2),material);
                    if (route != 2) m.box(p+.11,p+.16,s+.01,s+half-.21,2.19+.09*((i+k)%2),2.21+.09*((i+k)%2),0x605d50);
                }
            }
        }
        return m;
    }

    // p[4..7] are the true left and right contact edges, including the widened bays.
    private static double[] cross(double[] p, double lateral, double rise) {
        return new double[]{p[0]+(p[4]-p[0])*lateral/p[2], p[1]+(p[5]-p[1])*lateral/p[2], p[8]+rise};
    }

    private static double right(double[] p) {
        return -Math.hypot(p[6]-p[0],p[7]-p[1]);
    }

    private void strip(double[] a, double[] b, double a0, double a1, double b0, double b1, double z, int color) {
        quad(cross(a,a0,z),cross(a,a1,z),cross(b,b1,z),cross(b,b0,z),color);
    }

    private void wall(double[] a, double[] b, double edgeA, double edgeB, double bottom, double top, int color) {
        quad(cross(a,edgeA,bottom),cross(b,edgeB,bottom),cross(b,edgeB,top),cross(a,edgeA,top),color);
    }

    // Paint is part of the graded road surface. All strips share vertices with their
    // neighbours, including the four exact station boundaries on curved approaches.
    private void pavement(double[] p, double[] q, double start, double end, double halfLength,
                          double bay0, double bay1, boolean dash) {
        double s=(p[3]+q[3])*.5;
        boolean inLower=Math.abs(s-start)<halfLength, inUpper=Math.abs(s-end)<halfLength;
        boolean stationLine=Math.abs(Math.abs(s-start)-halfLength)<.12 || Math.abs(Math.abs(s-end)-halfLength)<.12;
        boolean bayLine=Math.abs(s-bay0)<.12 || Math.abs(s-bay1)<.12;
        double r=right(p), t=right(q), l=p[2], u=q[2];
        int asphalt=inLower ? 0x786c48 : inUpper ? 0x486e69 : 0x444b50;
        int boundary=0xe8c88e, road=stationLine ? boundary : asphalt;
        int center=dash && !inLower && !inUpper && !stationLine ? 0xd4d3be : road;
        int edge=stationLine ? boundary : 0xeee3c7;
        strip(p,q,r,r+.07,t,t+.07,0,road);
        strip(p,q,r+.07,r+.17,t+.07,t+.17,0,edge);
        double a=r+.17,b=t+.17;
        if (-r>l+.17 || -t>u+.17) {
            double lo=Math.max(a,-l-.045),hi=Math.max(a,-l+.045);
            double low=Math.max(b,-u-.045),high=Math.max(b,-u+.045);
            strip(p,q,a,lo,b,low,0,bayLine ? boundary : 0x546666);
            strip(p,q,lo,hi,low,high,0,0xdeb77d);
            a=hi; b=high;
        }
        strip(p,q,a,-.055,b,-.055,0,road);
        strip(p,q,-.055,.055,-.055,.055,0,center);
        strip(p,q,.055,l-.17,.055,u-.17,0,road);
        strip(p,q,l-.17,l-.07,u-.17,u-.07,0,edge);
        strip(p,q,l-.07,l,u-.07,u,0,road);
    }

    static DriveMesh road(DriveProjection path, double start, double end, double halfLength, double bay0, double bay1) {
        DriveMesh mesh = new DriveMesh(105 * path.road.length + 3600);
        double[] cuts = new double[12];
        int k=0;
        for (double line:new double[]{start-halfLength,start+halfLength,end-halfLength,end+halfLength,bay0,bay1}) {
            cuts[k++]=line-.12;
            cuts[k++]=line+.12;
        }
        Arrays.sort(cuts);
        for (int i = 1; i < path.road.length; i++) {
            double[] p = path.road[i-1], q = path.road[i];
            double s = .5*(p[3]+q[3]);
            double r = right(p), t = right(q), l = p[2], u = q[2];
            boolean low = Math.abs(s-start)<halfLength, high = Math.abs(s-end)<halfLength;
            boolean dash=(int)(s/3)%2==0;
            double[] last=p;
            for (double cut:cuts) {
                if (cut<=last[3] || cut>=q[3]) continue;
                double[] next=interpolate(p,q,(cut-p[3])/(q[3]-p[3]));
                mesh.pavement(last,next,start,end,halfLength,bay0,bay1,dash);
                last=next;
            }
            mesh.pavement(last,q,start,end,halfLength,bay0,bay1,dash);
            mesh.wall(p,q,r,t,-5,0,0x71736a);
            mesh.wall(p,q,l,u,-5,0,0x777c77);
            if (path.guarded(s)) {
                mesh.wall(p,q,r,t,.50,.84,0xbbc0b4);
                mesh.strip(p,q,r,r+.10,t,t+.10,.84,0xd8d9c5);
                mesh.quad(cross(p,r,0),cross(p,r,.50),cross(p,r+.11,.50),cross(p,r+.11,0),0x81938e);
                double f = Math.min(1,.16/(q[3]-p[3]));
                double[] support = interpolate(p,q,f);
                mesh.wall(p,support,r,right(support),0,.50,0x81938e);
            }
            if (!low && !high) {
                mesh.wall(p,q,l,u,0,.74,0x878980);
                mesh.strip(p,q,l,l+.21,u,u+.21,.74,0xb8b8a7);
            }
        }
        mesh.station(path,start,false);
        mesh.station(path,end,true);
        return mesh;
    }

    private static double[] interpolate(double[] a, double[] b, double f) {
        double[] out = new double[9];
        for (int i=0;i<9;i++) out[i] = a[i]+(b[i]-a[i])*f;
        return out;
    }

    private void station(DriveProjection path, double center, boolean summit) {
        x=path.position(center,0); y=path.position(center,1); z=path.position(center,8);
        double heading = path.heading(center);
        cos=Math.cos(heading); sin=Math.sin(heading);
        double edge = path.position(center,2);
        int roof = summit ? 0x476877 : center<100 ? 0x4d5250 : 0x3c6555;
        double length = !summit && center<100 ? 12.8 : 7;
        box(-length-2,length+3,edge,edge+10,-5,.08,0x92958a);
        box(-length,length,edge+2.3,edge+7.2,.08,4.2,0xc2af87);
        box(-length-.4,length+.4,edge+1.7,edge+7.6,4.2,4.6,roof);
        for (double door=-length+1;door<length-2;door+=5.4) {
            box(door,door+3.4,edge+2.24,edge+2.31,.11,3.4,0x62574a);
            for(int n=1;n<6;n++) box(door,door+3.4,edge+2.20,edge+2.24,n*.55,n*.55+.048,0x968976);
            box(door-.15,door+3.55,edge+.98,edge+2.31,3.45,3.64,roof);
        }
        for (int i=0;i<3;i++) box(length+.25,length+2.35,edge+.6+i*2.2,edge+2.55+i*2.2,.08,1.6,0xa38662);
    }

    // Bilinear survey elevations. Cut only cells touched by the approach and its road shoulders.
    static DriveMesh ground(DriveProjection path, double[][] rows, double x0, double y0, double spacing, double[][] water) {
        if (rows.length<2 || rows[0].length<2 || !(spacing>0)) return null;
        int n=DriveProjection.SUBDIVISIONS, w=(rows[0].length-1)*n+1, h=(rows.length-1)*n+1;
        double step=spacing/n;
        double[][][] grid = new double[h][w][3];
        for (int j=0;j<h;j++) {
            int r=Math.min(j/n,rows.length-2);
            double[] a=rows[r], b=rows[r+1];
            double fy=j/(double)n-r;
            for (int i=0;i<w;i++) {
                int k=Math.min(i/n,a.length-2);
                double fx=i/(double)n-k;
                double[] v=grid[j][i];
                v[0]=x0+i*step;
                v[1]=y0+j*step;
                v[2]=((1-fx)*a[k]+fx*a[k+1])*(1-fy)+((1-fx)*b[k]+fx*b[k+1])*fy;
            }
        }
        for (double[] p:path.road) {
            double reach=Math.max(-right(p),p[2])+step*1.56;
            int cx=(int)((p[0]-x0)/step), cy=(int)((p[1]-y0)/step);
            int count=1+(int)(reach/step);
            for (int j=Math.max(0,cy-count);j<=Math.min(h-1,cy+count);j++) {
                for (int i=Math.max(0,cx-count);i<=Math.min(w-1,cx+count);i++) {
                    double[] v=grid[j][i];
                    if (Math.hypot(v[0]-p[0],v[1]-p[1])<=reach) v[2]=Math.min(v[2],p[8]-.53);
                }
            }
        }
        path.setSurface(grid,step);
        DriveMesh mesh = new DriveMesh((h-1)*(w-1)*6+8192);
        // Contiguous survey tiles allow each mirror to draw its surroundings in a few calls.
        for(int row=0;row<h-1;row+=n) for(int col=0;col<w-1;col+=n) {
            for(int j=row+1;j<=row+n;j++) for(int i=col+1;i<=col+n;i++) {
                double[] a=grid[j-1][i-1], b=grid[j-1][i], c=grid[j][i], d=grid[j][i-1];
                double sx=(b[2]-a[2]+c[2]-d[2])/(2*step), sy=(d[2]-a[2]+c[2]-b[2])/(2*step);
                double slope=Math.hypot(sx,sy);
                double rock=Math.min(1,Math.max(0,(slope-.42)/.65));
                int base=((84+(int)(39*rock))<<16)|((112+(int)(11*rock))<<8)|(68+(int)(40*rock));
                int color=shade(base,1.04+.16*(sx-sy)/Math.hypot(1,slope));
                mesh.quad(a,b,c,d,color);
            }
        }
        for(int i=1;i<water.length;i++) {
            double[] a=water[i-1], b=water[i];
            double dx=b[0]-a[0], dy=b[1]-a[1];
            double scale=2.5/Math.max(.01,Math.hypot(dx,dy));
            mesh.quad(bank(a,dy*scale,-dx*scale),bank(a,-dy*scale,dx*scale),
                    bank(b,-dy*scale,dx*scale),bank(b,dy*scale,-dx*scale),0x287e83);
        }
        return mesh;
    }

    private static double[] bank(double[] v,double dx,double dy) {
        return new double[]{v[0]+dx,v[1]+dy,v[2]+.12};
    }
}
