package org.rover.tianmen.preflight;

import java.nio.ByteBuffer;

/** Count surfaces along a ray at each marked feature, before depth quantization. */
final class DriveMeshTest {
    private static final int S = DriveMesh.STRIDE;

    private static void oneLayer(DriveMesh mesh, int axis, double u, double v, double depth, int rgb) {
        ByteBuffer buf = mesh.data;
        int count = 0;
        for (int a=0; a<buf.position(); a+=3*S) {
            int x = a + 4*((axis+1)%3), y = a + 4*((axis+2)%3), z = a + 4*axis;
            double px=buf.getFloat(x), py=buf.getFloat(y);
            double bx=buf.getFloat(x+S)-px, by=buf.getFloat(y+S)-py;
            double cx=buf.getFloat(x+2*S)-px, cy=buf.getFloat(y+2*S)-py;
            double det=bx*cy-by*cx;
            if (Math.abs(det)<1e-8) continue;
            double b=((u-px)*cy-(v-py)*cx)/det, c=((v-py)*bx-(u-px)*by)/det;
            if (b<0 || c<0 || b+c>1) continue;
            double d=(1-b-c)*buf.getFloat(z)+b*buf.getFloat(z+S)+c*buf.getFloat(z+2*S);
            if (Math.abs(d-depth)>.09) continue;
            count++;
            int tint = Integer.reverseBytes(buf.getInt(a+12)) >>> 8;
            if (Math.abs(d-depth)>.0002 || (rgb>=0 && tint!=rgb)) {
                throw new AssertionError("extra surface at " + d + " expected " + depth + " tint " + Integer.toHexString(tint));
            }
        }
        if (count!=1) throw new AssertionError("expected a single visible surface at "+u+", "+v+"; got "+count);
    }

    public static void main(String[] args) {
        if (args[0].equals("cab")) {
            for (boolean loaded : new boolean[]{true,false}) {
                DriveMesh truck=DriveMesh.truck(true,8.56,2.54,loaded,0);
                oneLayer(truck,0,.07,2.72,4.28,-1); // windscreen
                oneLayer(truck,1,2.78,3.53,1.27,-1); // side window
                oneLayer(truck,0,.21,1.66,4.28,-1); // grille
                oneLayer(truck,0,-.97,1.58,4.28,-1); // headlight
            }
            return;
        }
        double[][] nodes=new double[31][];
        for (int i=0; i<nodes.length; i++) {
            double x=i*4;
            nodes[i]=new double[]{x,0,9,x,x,9,x,-9,2+x*.09};
        }
        DriveProjection path=new DriveProjection(nodes,new double[0][]);
        DriveMesh road=DriveMesh.road(path,20,90,14,47,62);
        for (double line:new double[]{6,34,76,104}) {
            for (double across:new double[]{-7.2,-.25,4.6,8.24}) {
                double x=line+.033;
                oneLayer(road,2,x,across,2+x*.09,0xe8c88e);
            }
        }
        oneLayer(road,2,22.1,-8.88,2+22.1*.09,0xeee3c7);
        oneLayer(road,2,22.1,8.88,2+22.1*.09,0xeee3c7);
    }
}
