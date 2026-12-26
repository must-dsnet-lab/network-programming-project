"""Check the Android camera and road sampler against the desktop metre convention."""
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rover.core.tianmen_delivery import build_delivery


@unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "JDK required for Android camera math")
class AndroidDriveProjection(unittest.TestCase):
    def test_station_edges_and_truck_panels_have_one_surface(self):
        root = Path(__file__).resolve().parents[1]
        package = root / "examples/android_tianmen_preflight/app/src/main/java/org/rover/tianmen/preflight"
        with tempfile.TemporaryDirectory() as out:
            subprocess.run(["javac", "-encoding", "UTF-8", "-d", out,
                            str(package / "DriveProjection.java"), str(package / "DriveMesh.java"),
                            str(root / "tests/android/DriveMeshTest.java")], check=True)
            for case in ("stations", "cab"):
                with self.subTest(case=case):
                    subprocess.run(["java", "-ea", "-cp", out,
                                    "org.rover.tianmen.preflight.DriveMeshTest", case], check=True)

    def test_camera_position_and_gaps_across_every_route(self):
        root = Path(__file__).resolve().parents[1]
        package = root / "examples/android_tianmen_preflight/app/src/main/java/org/rover/tianmen/preflight"
        samples = []
        for route in ("short", "medium", "long"):
            _, sim = build_delivery(route)
            for seat in ("A", "B"):
                truck = sim.vehicle(seat).truck
                forward = 0.36 * truck.dimensions.length_m
                lateral = 0.2 * truck.dimensions.width_m
                rise, run = math.sin(truck.pitch_rad), math.cos(truck.pitch_rad)
                shift = forward * run - 2.72 * rise
                tx, ty = math.cos(truck.heading_rad), math.sin(truck.heading_rad)
                samples.append((truck.x_m, truck.y_m, truck.z_m, truck.heading_rad, truck.pitch_rad,
                                truck.dimensions.length_m, truck.dimensions.width_m,
                                truck.x_m + tx * shift - ty * lateral, truck.y_m + ty * shift + tx * lateral,
                                truck.z_m + forward * rise + 2.72 * run))
        with tempfile.TemporaryDirectory() as out:
            test = Path(out) / "ProjectionCheck.java"
            test.write_text("""package org.rover.tianmen.preflight;
public class ProjectionCheck {
    static void close(double a, double b) {
        if (!(Math.abs(a-b) < .0002)) throw new AssertionError(a + " vs " + b);
    }
    public static void main(String[] args) {
        double[][] samples = {""" + ",".join("{" + ",".join(map(str, row)) + "}" for row in samples) + """};
        for (double[] r : samples) {
            float[] eye = DriveProjection.driver(r[0],r[1],r[2],r[3],r[4],r[5],r[6]);
            for(int i=0;i<3;i++) close(eye[i],r[7+i]);
        }
        double[][] road = {{0,0,3,5398,0,3,0,-3,2}, {4,0,3,5402,4,3,4,-3,3}};
        DriveProjection path = new DriveProjection(road, new double[][]{{5400,5420}});
        close(path.position(5399,0), 1);
        close(path.position(5399,8), 2.25);
        close(path.position(5403,0), 4);
        close(path.position(5390,0), 0);
        close(path.heading(5399), 0);
        if (!path.guarded(5399) || path.guarded(5400) || path.guarded(5410) || !path.guarded(5421))
            throw new AssertionError("the valley-side gap must be open");
        double[][][] terrain=new double[19][25][3];
        terrain[0][0][0]=-12;
        terrain[0][0][1]=-6;
        terrain[1][1][2]=2;
        path.setSurface(terrain,1);
        close(path.floor(-11.75,-5.25), .5);
        int[] region=new int[4];
        path.visibleTiles(-3,3,4,region);
        if (region[0]!=0 || region[1]!=0 || region[2]!=3 || region[3]!=3)
            throw new AssertionError("mirror terrain range");
        path.visibleTiles(11,11,2,region);
        if (region[0]!=3 || region[1]!=2 || region[2]!=4 || region[3]!=3)
            throw new AssertionError("edge clipping range");
        // Both mirrors and the two vehicle pins must clear the wheel and the vertical pedals.
        for (int[] area : new int[][]{{340,300,123,61,128,160},{1080,1074,382,273,408,268},
                {1137,954,392,285,406,231},{1398,1750,480,325,480,263},{2800,1750,703,347,525,345}}) {
            int w=area[0], h=area[1], wheel=area[2], top=area[3], right=area[4], bottom=area[5];
            DriveProjection.Frame frame=new DriveProjection.Frame(w,h,new int[]{wheel,top,right,bottom});
            if (frame.mirrorTop<top || frame.mirrorBottom>h-Math.max(wheel,bottom)
                    || frame.mirrorRight+frame.mirrorWidth>w-right
                    || frame.mirrorLeft+frame.mirrorWidth>=frame.mirrorRight)
                throw new AssertionError("mirror under controls");
            if (frame.mapLeft<wheel && frame.mapBottom<wheel || frame.mapBottom<bottom)
                throw new AssertionError("map under controls");
            if (frame.mapLeft>=w-right || frame.mapBottom>=h-top)
                throw new AssertionError("missing map area");
        }
    }
}
""", encoding="utf-8")
            source = package / "DriveProjection.java"
            self.assertTrue(source.is_file(), "The Android driver camera must use the shared truck dimensions")
            subprocess.run(["javac", "-encoding", "UTF-8", "-d", out, str(source), str(test)], check=True)
            subprocess.run(["java", "-cp", out, "org.rover.tianmen.preflight.ProjectionCheck"], check=True)
