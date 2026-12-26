package org.rover.tianmen.preflight;

/** One immutable touch sample, passed from the UI thread to the simulation worker. */
final class SeatCommand {
    static final SeatCommand BRAKE = new SeatCommand(0, 1, 0, false, 0, "D");
    final float throttle, brake, steering;
    final boolean reverse;
    final int limit;
    final String gear;
    SeatCommand(float throttle, float brake, float steering, boolean reverse, int limit, String gear) {
        this.throttle = throttle;
        this.brake = brake;
        this.steering = steering;
        this.reverse = reverse;
        this.limit = limit;
        this.gear = gear;
    }
}
