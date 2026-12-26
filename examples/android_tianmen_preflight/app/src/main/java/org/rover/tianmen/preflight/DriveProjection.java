package org.rover.tianmen.preflight;

/** Metres and radians, positive lateral to the left (same as mountain_road). */
final class DriveProjection {
    /** All coordinates in Android pixels, including the GL mirror borders drawn on Canvas. */
    static final class Frame {
        final int[] edges;
        final int mirrorTop, mirrorSeam, mirrorBottom, mirrorLeft, mirrorRight, mirrorWidth;
        final int mapLeft, mapBottom;
        final float dashY, cabX, cabY, chaseX, chaseY, focal;

        Frame(int w, int h, int[] insets) {
            edges=insets;
            int wheel=edges[0], top=edges[1], right=edges[2], bottom=edges[3];
            int gap=Math.max(1,Math.round(Math.min(w,h)*.012f));
            int freeW=Math.max(1,w-wheel-right), freeH=Math.max(1,h-top-bottom);
            int clearBottom=Math.max(wheel,bottom);
            int above=Math.max(1,h-top-clearBottom);
            // On short panes the uninterrupted rectangle above the wheel is larger.
            boolean overWheel=above*(w-right-gap)>freeW*freeH;
            mapLeft=overWheel ? gap : wheel;
            mapBottom=overWheel ? clearBottom : bottom;
            dashY=Math.max(top+2,Math.min(.77f*h,h-bottom+gap));
            int pair=Math.max(2,Math.min((int)(.305*h),above-2*gap));
            mirrorTop=Math.max(top+gap,Math.min((int)(.347*h),h-clearBottom-gap-pair));
            mirrorSeam=mirrorTop+Math.round(.62f*pair);
            mirrorBottom=mirrorTop+pair;
            mirrorLeft=Math.max(gap,Math.round(.036f*w));
            mirrorWidth=Math.max(1,Math.round(Math.min(w*.12f,pair*.46f)));
            mirrorRight=w-Math.max(right+gap,mirrorLeft)-mirrorWidth;
            cabX=(mirrorLeft+mirrorWidth+mirrorRight)*.5f;
            cabY=(mirrorTop+mirrorBottom)*.5f;
            focal=Math.max(1f,Math.min(Math.min(1.02f*h,.85f*w),Math.min(freeW*2.65f,freeH*1.9f)));
            chaseX=wheel+freeW*.5f;
            chaseY=top+.5f*freeH;
        }
    }

    final double[][] road;
    final double[][] gaps;
    final double centerX, centerY, centerZ, span;

    DriveProjection(double[][] points, double[][] railGaps) {
        road = points;
        gaps = railGaps;
        double minX = points[0][0], maxX = minX, minY = points[0][1], maxY = minY;
        double minZ = points[0][8], maxZ = minZ;
        for (double[] p : points) {
            minX = Math.min(minX, p[0]);
            maxX = Math.max(maxX, p[0]);
            minY = Math.min(minY, p[1]);
            maxY = Math.max(maxY, p[1]);
            minZ = Math.min(minZ, p[8]);
            maxZ = Math.max(maxZ, p[8]);
        }
        centerX = (minX + maxX) / 2;
        centerY = (minY + maxY) / 2;
        centerZ = (minZ + maxZ) / 2;
        span = Math.max(50, Math.hypot(maxX - minX, maxY - minY) + maxZ - minZ);
    }

    private float[][] surface;
    private double left, bottom, step;
    static final int SUBDIVISIONS = 6;
    static final int TILE_VERTICES = 6 * SUBDIVISIONS * SUBDIVISIONS;
    int cols, rows;

    // Keep the final cut height field, not the original survey. A high point in the survey may
    // have been removed for a station. Using the old height there would jerk the camera upward.
    void setSurface(double[][][] nodes, double spacing) {
        left = nodes[0][0][0];
        bottom = nodes[0][0][1];
        step = spacing;
        cols = (nodes[0].length-1)/SUBDIVISIONS;
        rows = (nodes.length-1)/SUBDIVISIONS;
        surface = new float[nodes.length][nodes[0].length];
        for (int j = 0; j < nodes.length; j++) {
            for (int i = 0; i < nodes[j].length; i++) surface[j][i] = (float)nodes[j][i][2];
        }
    }

    // Half-open tile ranges for the small rear cameras, using the same coordinates as floor().
    void visibleTiles(double x, double y, double radius, int[] range) {
        double size=step*SUBDIVISIONS;
        range[0]=Math.max(0,(int)Math.floor((x-left-radius)/size));
        range[1]=Math.max(0,(int)Math.floor((y-bottom-radius)/size));
        range[2]=Math.min(cols,1+(int)Math.floor((x-left+radius)/size));
        range[3]=Math.min(rows,1+(int)Math.floor((y-bottom+radius)/size));
    }

    double floor(double x, double y) {
        if (surface == null) return Double.NEGATIVE_INFINITY;
        double u=(x-left)/step, v=(y-bottom)/step;
        int i=(int)Math.floor(u), j=(int)Math.floor(v);
        if (i<0 || j<0 || i+1>=surface[0].length || j+1>=surface.length) return Double.NEGATIVE_INFINITY;
        u-=i; v-=j;
        double a=surface[j][i], b=surface[j][i+1], c=surface[j+1][i+1], d=surface[j+1][i];
        return u >= v ? a + (b-a)*u + (c-b)*v : a + (c-d)*u + (d-a)*v;
    }

    boolean guarded(double station) {
        for (double[] gap : gaps) if (gap[0] <= station && station <= gap[1]) return false;
        return true;
    }

    double position(double station, int component) {
        int lo = 0, hi = road.length - 1;
        while (lo + 1 < hi) {
            int mid = (lo + hi) >>> 1;
            if (road[mid][3] < station) lo = mid;
            else hi = mid;
        }
        double[] a = road[lo], b = road[hi];
        double u = Math.max(0, Math.min(1, (station-a[3]) / (b[3]-a[3])));
        return a[component] + u * (b[component] - a[component]);
    }

    double heading(double station) {
        // Vector from road centre to the left edge is the normal to the road.
        return Math.atan2(position(station, 0) - position(station, 4),
                          position(station, 5) - position(station, 1));
    }

    // The same pitched eye and 16-m sight line as mountain_mirrors.driver_view.
    static float[] driver(double x, double y, double z, double yaw, double pitch, double length, double width) {
        double c = Math.cos(pitch), s = Math.sin(pitch), dx = Math.cos(yaw), dy = Math.sin(yaw);
        double offset = .36 * length * c - 2.72 * s;
        return new float[] {(float)(x + dx * offset - dy * .2 * width),
                (float)(y + dy * offset + dx * .2 * width), (float)(z + .36 * length * s + 2.72 * c)};
    }
}
