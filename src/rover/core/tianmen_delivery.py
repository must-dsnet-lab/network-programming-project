"""Selectable mountain haul legs on the scaled Tianmen alignment."""

from dataclasses import dataclass, replace

from rover.core.mountain_impacts import Difficulty
from rover.core.mountain_road import RoadPoint
from rover.core.mountain_traffic import MountainTrafficSimulation, TruckId
from rover.core.tianmen_scene import TianmenScene, tianmen_scene


_STATION_HALF_LENGTH_M = 14.0
_STATION_TAPER_M = 16.0
_STATION_WIDTH_M = 18.0
_BAY_HALF_LENGTH_M = 17.0
_BAY_TAPER_M = 12.0
_BAY_WIDTH_M = 4.4


@dataclass(frozen=True)
class DeliveryRoute:
    key: str
    label: str
    start_label: str
    start_m: float
    bay_center_m: float
    end_m: float = 5950.0

    @property
    def length_m(self) -> float:
        return self.end_m - self.start_m

    def station_zone(self, *, worksite: bool) -> tuple[float, float]:
        station_m = self.end_m if worksite else self.start_m
        return station_m - _STATION_HALF_LENGTH_M, station_m + _STATION_HALF_LENGTH_M


DELIVERY_ROUTES = (
    DeliveryRoute("short", "短途", "上段补给站", 5175.0, 5645.0),
    DeliveryRoute("medium", "中途", "山腰转运站", 4075.0, 4800.0),
    DeliveryRoute("long", "长途", "山脚总站", 50.0, 3050.0),
)


def build_delivery(
    route: str, difficulty: str = "normal", ai_truck: TruckId | None = "B",
    *, bay_practice: bool = False,
) -> tuple[TianmenScene, MountainTrafficSimulation]:
    """Open a mission while keeping the surveyed road and terrain in one coordinate system."""
    itinerary = next((option for option in DELIVERY_ROUTES if option.key == route), None)
    if itinerary is None:
        raise ValueError(f"unknown Tianmen delivery route: {route}")
    scene = tianmen_scene(scaled_truck=True)
    road = replace(
        scene.road,
        samples=tuple(_widen_station(point, itinerary.start_m) for point in scene.road.samples),
        bay_start_m=itinerary.bay_center_m - _BAY_HALF_LENGTH_M,
        bay_end_m=itinerary.bay_center_m + _BAY_HALF_LENGTH_M,
        _bay_taper_m=_BAY_TAPER_M,
        _bay_extra_width_m=_BAY_WIDTH_M,
    )
    return replace(scene, road=road), MountainTrafficSimulation(
        road, ai_truck=ai_truck, bay_practice=bay_practice, transport_demo=True,
        delivery=itinerary, difficulty=Difficulty(difficulty),
    )


def _widen_station(point: RoadPoint, station_m: float) -> RoadPoint:
    distance = abs(point.s_m - station_m) - _STATION_HALF_LENGTH_M
    weight = max(0.0, min(1.0, 1.0 - distance / _STATION_TAPER_M))
    blend = weight * weight * (3.0 - 2.0 * weight)
    return replace(point, width_m=point.width_m + max(0.0, _STATION_WIDTH_M - point.width_m) * blend)
