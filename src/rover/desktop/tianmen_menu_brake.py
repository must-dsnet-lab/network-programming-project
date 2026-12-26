"""Decide whether a LAN driver's open menu needs a single parking request."""

from rover.core.mountain_traffic import TrafficVehicle


class MenuBrake:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._seen = False
        self._requested = False

    def update(self, vehicle: TrafficVehicle) -> bool:
        """Call once per new authoritative snapshot after cancelling pending inputs."""
        # A park request toggles the brake. Ignore the snapshot in flight when the
        # menu opened, then avoid toggling again while waiting for the reply.
        first = not self._seen
        self._seen = True
        if first or self._requested or vehicle.parking_brake or vehicle.truck.speed_mps != 0.0:
            return False
        self._requested = True
        return True
